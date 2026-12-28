"""Manage OCR state and run one page per background task.

Queue operations run after commit. Generation numbers discard late results from
cancelled runs. Extraction starts only when all selected pages have succeeded.
"""

from time import perf_counter

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count, Sum
from frappe.utils.background_jobs import get_queues_timeout

from frappe_ocr import access, documents
from frappe_ocr.engine.geometry import searchable_pdf
from frappe_ocr.integrations import mapping


def persist(job: Document) -> dict:
	job.flags.from_ocr = True
	job.save(ignore_permissions=True)
	event = {
		"name": job.name,
		"status": job.status,
		"progress": job.progress,
		"export_status": job.export_status,
	}
	for user in {frappe.session.user, job.requested_by}:
		frappe.publish_realtime("ocr_progress", event, user=user, after_commit=True)
	return event


def enqueue(job: Document, method: str) -> None:
	frappe.enqueue(
		"frappe_ocr.jobs." + method,
		queue="ocr" if "ocr" in get_queues_timeout() else "long",
		timeout=1800,
		enqueue_after_commit=True,
		name=job.name,
		generation=job.generation,
	)


def start(job: Document) -> dict:
	job.generation = (job.generation or 0) + 1
	job.status = "Queued"
	job.error_message = ""
	for row in job.pages:
		if row.status != "Completed":
			row.update({"attempts": 0, "status": "Pending", "error_message": ""})
	event = persist(job)
	enqueue(job, "prepare")
	return event


def _current(name, generation, status):
	job = frappe.get_doc("OCR Job", name, for_update=True)
	if job.generation == generation and job.status == status:
		return job


def _failure(name, generation, status, exc):
	job = _current(name, generation, status)
	if job:
		job.status = "Failed"
		job.error_message = _message(exc)
		persist(job)


def _message(exc):
	if isinstance(exc, frappe.ValidationError):
		return str(exc)[:500]
	if isinstance(exc, frappe.PermissionError):
		return _("Access to the document or file was revoked.")
	return _("Processing failed ({0}). Check the file and OCR service.").format(type(exc).__name__)


def prepare(name: str, generation: int) -> None:
	job = _current(name, generation, "Queued")
	if not job:
		return
	try:
		access.get_job(name)
		config = access.settings()
		if not job.pages:
			path = documents.path_for(access.source(job.source_file), config)
			for number in documents.inspect_file(path, job.page_range, config):
				job.append("pages", {"page_number": number, "status": "Pending"})
			job.total_pages = len(job.pages)
		job.status = "Processing"
		enqueue(job, "process_next")
		persist(job)
	except Exception as exc:
		_failure(name, generation, "Queued", exc)


def process_next(name: str, generation: int) -> None:
	try:
		job = access.get_job(name)
		if job.status != "Processing" or job.generation != generation:
			return
		page = next((p for p in job.pages if p.status == "Pending"), None)
		if not page:
			_finish(name, generation)
			return
		config = access.settings()
		path = documents.path_for(access.source(job.source_file), config)
		started = perf_counter()
		updates = {"attempts": page.attempts + 1}
		try:
			text, method = documents.transcribe(path, job, config, page.page_number)
			updates.update(status="Completed", raw_text=text, method=method, error_message="")
		except Exception as exc:
			status = "Failed" if updates["attempts"] > config.maximum_retries else "Pending"
			updates.update(status=status, error_message=_message(exc))
		elapsed = perf_counter() - started
		locked = _current(name, generation, "Processing")
		if not locked:
			return
		row = locked.pages[page.idx - 1]
		if row.status != "Pending" or row.attempts != page.attempts:
			return
		row.update(updates)
		row.processing_time += elapsed
		locked.processing_time += elapsed
		locked.processed_pages = sum(p.status == "Completed" for p in locked.pages)
		locked.progress = 100 * locked.processed_pages / locked.total_pages
		persist(locked)
		enqueue(locked, "process_next")
	except Exception as exc:
		_failure(name, generation, "Processing", exc)


def _finish(name, generation):
	job = _current(name, generation, "Processing")
	if not job:
		return
	failed = next((p for p in job.pages if p.status == "Failed"), None)
	if failed:
		job.status = "Failed"
		job.error_message = _("Page {0}: {1}").format(failed.page_number, failed.error_message)
	else:
		if not job.profile and job.classify:
			job.profile = _classify(job)
		extract(job)
	persist(job)


def extract(job: Document) -> None:
	profile = access.get_profile(job.profile)
	job.profile_modified = profile.modified if profile else None
	job.set("review_values", mapping.extract(job, profile))
	job.status = "Needs Review"


def _classify(job):
	text = "\n".join(page.raw_text for page in job.pages).casefold()
	scores = {}
	for profile in frappe.get_list(
		"OCR Profile",
		filters={"enabled": 1},
		fields=["name", "keywords", "target_doctype"],
		limit_page_length=0,
	):
		if profile.target_doctype and not frappe.has_permission(profile.target_doctype, "read"):
			continue
		score = sum(
			1
			for term in (profile.keywords or "").split("|")
			if term.strip() and term.strip().casefold() in text
		)
		if score:
			scores[profile.name] = score
	matches = [name for name, score in scores.items() if score == max(scores.values())]
	return matches[0] if len(matches) == 1 else None


def render_export(name: str, generation: int) -> None:
	try:
		job = access.get_job(name)
		if job.generation != generation or job.export_status != "Queued":
			return
		config = access.settings()
		path = documents.path_for(access.source(job.source_file), config)
		content = searchable_pdf(
			(documents.load_page(path, job, config, p.page_number, render=True) for p in job.pages),
			(p.corrected_text or p.raw_text for p in job.pages),
			dpi=config.image_resolution if path.suffix.lower() == ".pdf" else 200,
		)
		job = access.get_job(name, lock=True)
		if job.generation != generation or job.export_status != "Queued":
			return
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{name}.pdf",
				"is_private": 1,
				"content": content,
				"attached_to_doctype": "OCR Job",
				"attached_to_name": name,
			}
		).insert(ignore_permissions=True)
		file.db_set("owner", "Administrator", update_modified=False)
		job.searchable_pdf = file.file_url
		job.export_status = "Ready"
	except Exception as exc:
		job = frappe.get_doc("OCR Job", name, for_update=True)
		if job.generation != generation:
			return
		job.export_status = "Failed"
		job.error_message = _message(exc)
	persist(job)


def statistics() -> dict:
	"""Count approved and edited fields without treating user edits as accuracy measurements."""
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
