"""Provide authenticated OCR intake, status, review, export and draft actions.

The input helpers validate selections and limit mutations to review fields.
Draft creation, private file attachment and job completion share a savepoint.
"""

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count, Sum
from frappe.utils import get_datetime

from frappe_ocr import access, documents, jobs
from frappe_ocr.engine import available, resolve
from frappe_ocr.integrations import mapping

READY = ("Needs Review", "Completed")


def _require(job, *statuses):
	if job.status not in statuses:
		frappe.throw(_("This action is not available while the job is {0}.").format(job.status))


def _check_version(job, expected_modified):
	if expected_modified and get_datetime(expected_modified) != get_datetime(job.modified):
		frappe.throw(_("This job changed. Reload it before reviewing."), frappe.TimestampMismatchError)


def _list(value):
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("Invalid JSON."))
	if not isinstance(value, list):
		frappe.throw(_("Expected a list."))
	return value


def _update(rows, changes, field):
	for change in _list(changes):
		if (
			not isinstance(change, dict)
			or type(change.get("idx")) is not int
			or not 1 <= change["idx"] <= len(rows)
		):
			frappe.throw(_("Invalid review row."))
		row = rows[change["idx"] - 1]
		value = change.get(field)
		if value is not None:
			if not isinstance(value, str):
				frappe.throw(_("Corrections must be text."))
			row.set(field, value)
		if field == "corrected_value" and "approved" in change:
			if change["approved"] not in (0, 1):
				frappe.throw(_("Invalid approval."))
			row.approved = int(change["approved"])


def _company(company):
	if company:
		frappe.get_doc("Company", company).check_permission("read")
	return company


def _reference(job: Document, profile: Document | None):
	if not (job.reference_doctype or job.reference_name):
		return
	if (
		not job.reference_name
		or not profile
		or not profile.allow_update
		or profile.target_doctype != job.reference_doctype
	):
		frappe.throw(_("Select a matching profile that allows draft updates."))
	doc = frappe.get_doc(job.reference_doctype, job.reference_name)
	doc.check_permission("read")
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("Only saved drafts can receive OCR values."))
	if job.is_new():
		job.reference_modified = doc.modified


@frappe.whitelist()
def profiles(doctype: str | None = None) -> list:
	access.authorize()
	filters = {"enabled": 1}
	if doctype:
		filters["target_doctype"] = doctype
	rows = frappe.get_list(
		"OCR Profile",
		filters=filters,
		fields=["name", "target_doctype", "engine", "mode", "allow_create", "allow_update"],
		limit_page_length=0,
	)
	return [
		row for row in rows if not row.target_doctype or frappe.has_permission(row.target_doctype, "read")
	]


@frappe.whitelist(methods=["POST"])
def health(engine: str = "Nuqta") -> dict:
	access.authorize()
	return resolve(access.settings(), engine).health()


@frappe.whitelist()
def engines() -> dict:
	access.authorize()
	config = access.settings()
	return {"available": available(config), "default_engine": config.default_engine}


@frappe.whitelist()
def get_job(name: str) -> dict:
	return access.get_job(name).as_dict()


@frappe.whitelist(methods=["POST"])
def create_job(
	file_name: str,
	profile: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	mode: str | None = None,
	page_range: str | None = None,
	force_ocr: int = 0,
	company: str | None = None,
	region: list | str | None = None,
	engine: str | None = None,
) -> dict:
	access.authorize()
	config = access.settings()
	file = access.source(file_name)
	documents.path_for(file, config)
	if region is not None:
		region = _list(region)
		documents.validate_region(region)
	if force_ocr not in (0, 1):
		frappe.throw(_("Invalid Force OCR option."))
	text_only = profile == "__text__"
	if not profile or profile == "__auto__":
		profile = config.default_profile
	selected = access.get_profile(None if text_only else profile)
	mode = mode or (selected.mode if selected else config.default_mode)
	if mode not in ("as-written", "bare", "markdown", "id"):
		frappe.throw(_("Invalid OCR mode."))
	engine = engine or (selected and selected.engine) or config.default_engine
	reader = resolve(config, engine, mode)
	job = frappe.new_doc("OCR Job")
	job.update(
		dict(
			source_file=file.name,
			file_url=file.file_url,
			source_hash=file.content_hash,
			profile=selected.name if selected else None,
			mode=mode,
			page_range=page_range,
			reference_doctype=reference_doctype or None,
			reference_name=reference_name or None,
			requested_by=frappe.session.user,
			company=_company(company),
			force_ocr=force_ocr,
			region=json.dumps(region) if region else None,
			engine=engine,
			model_version=reader.MODEL,
			classify=int(config.auto_classify and not selected and not text_only),
		)
	)
	_reference(job, selected)
	return jobs.start(job)


@frappe.whitelist(methods=["POST"])
def retry(name: str) -> dict:
	access.settings()
	job = access.get_job(name, lock=True)
	_require(job, "Failed", "Cancelled")
	return jobs.start(job)


@frappe.whitelist(methods=["POST"])
def cancel(name: str) -> dict:
	job = access.get_job(name, lock=True)
	if job.export_status == "Queued":
		job.export_status = "Cancelled"
		job.generation += 1
		return jobs.persist(job)
	_require(job, "Queued", "Processing")
	job.status = "Cancelled"
	job.generation += 1
	return jobs.persist(job)


@frappe.whitelist(methods=["POST"])
def save_review(
	name: str,
	pages: list | str | None = None,
	values: list | str | None = None,
	profile: str | None = None,
	company: str | None = None,
	expected_modified: str | None = None,
) -> dict:
	job = access.get_job(name, lock=True)
	_check_version(job, expected_modified)
	_require(job, *READY)
	if job.export_status == "Queued":
		frappe.throw(_("Wait for the PDF export to finish."))
	if company is not None:
		job.company = _company(company)
	changed = profile is not None and (job.profile or "") != profile
	if changed:
		_reference(job, access.get_profile(profile))
		job.profile = profile or None

	if pages is not None:
		prior = [p.corrected_text or p.raw_text for p in job.pages]
		_update(job.pages, pages, "corrected_text")
		if prior != [p.corrected_text or p.raw_text for p in job.pages]:
			changed = True
			job.searchable_pdf = ""
			job.export_status = ""
			job.error_message = ""
	if changed:
		jobs.extract(job)
	elif values is not None:
		_update(job.review_values, values, "corrected_value")
	job.status = "Needs Review"
	return jobs.persist(job)


@frappe.whitelist(methods=["POST"])
def reextract(name: str) -> dict:
	job = access.get_job(name, lock=True)
	_require(job, *READY)
	jobs.extract(job)
	return jobs.persist(job)


@frappe.whitelist(methods=["POST"])
def complete(name: str) -> dict:
	job = access.get_job(name, lock=True)
	_require(job, "Needs Review")
	job.status = "Completed"
	return jobs.persist(job)


@frappe.whitelist(methods=["POST"])
def apply(name: str, expected_modified: str | None = None) -> dict:
	job = access.get_job(name, lock=True)
	if job.status == "Applied":
		frappe.get_doc(job.target_doctype, job.target_name).check_permission("read")
		return {"doctype": job.target_doctype, "name": job.target_name}
	_require(job, *READY)
	_check_version(job, expected_modified)
	profile = frappe.get_doc("OCR Profile", job.profile, for_update=True) if job.profile else None
	if profile and (
		not job.profile_modified or get_datetime(profile.modified) != get_datetime(job.profile_modified)
	):
		frappe.throw(_("The OCR profile changed. Extract the values again."), frappe.TimestampMismatchError)
	frappe.db.savepoint("ocr_apply")
	try:
		target = mapping.apply(job, profile)
		if not frappe.db.exists(
			"File",
			{
				"attached_to_doctype": target.doctype,
				"attached_to_name": target.name,
				"file_url": job.file_url,
			},
		):
			access.source(job.source_file).create_attachment_copy(target.doctype, target.name)
		job.update({"status": "Applied", "target_doctype": target.doctype, "target_name": target.name})
		jobs.persist(job)
	except Exception:
		frappe.db.rollback(save_point="ocr_apply")
		raise
	return {"doctype": target.doctype, "name": target.name}


@frappe.whitelist(methods=["POST"])
def export_pdf(name: str) -> dict:
	job = access.get_job(name, lock=True)
	_require(job, *READY, "Applied")
	if job.export_status != "Queued":
		job.export_status = "Queued"
		job.error_message = ""
		jobs.persist(job)
		jobs.enqueue(job, "render_export")
	return {"name": job.name, "status": job.export_status}


@frappe.whitelist()
def statistics() -> dict:
	"""Count approved and edited fields without treating user edits as accuracy measurements."""
	access.authorize()
	job = frappe.qb.DocType("OCR Job")
	value = frappe.qb.DocType("OCR Review Value")
	owned = job.owner == frappe.session.user
	counts = (
		frappe.qb.from_(job)
		.select(job.status, Count(job.name), Sum(job.processed_pages), Sum(job.processing_time))
		.where(owned)
		.groupby(job.status)
		.run()
	)
	approved = (
		frappe.qb.from_(job)
		.join(value)
		.on((value.parent == job.name) & (value.parenttype == "OCR Job"))
		.where(owned & (value.approved == 1))
	)
	changed = (value.corrected_value != "") & (value.corrected_value != value.extracted_value)
	return {
		"counts": {row[0]: row[1] for row in counts},
		"pages": sum(row[2] or 0 for row in counts),
		"seconds": round(sum(row[3] or 0 for row in counts), 1),
		"approved": approved.select(Count(value.name)).run()[0][0],
		"corrected": approved.where(changed).select(Count(value.name)).run()[0][0],
	}
