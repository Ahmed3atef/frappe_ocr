"""Check role, private file and target access for job creation, review and background processing."""

import frappe
from frappe import _
from frappe.model.document import Document

ROLES = {"System Manager", "OCR User", "OCR Reviewer", "OCR Manager"}


def authorize() -> None:
	if not ROLES.intersection(frappe.get_roles()):
		frappe.throw(_("You need an OCR role."), frappe.PermissionError)


def settings() -> Document:
	if not frappe.db.get_single_value("OCR Settings", "enabled"):
		frappe.throw(_("OCR is disabled."))
	return frappe.get_single("OCR Settings")


def get_profile(name: str | None) -> Document | None:
	if not name:
		return None
	profile = frappe.get_doc("OCR Profile", name)
	profile.check_permission("read")
	if not profile.enabled:
		frappe.throw(_("This OCR profile is disabled."))
	return profile


def has_job_permission(doc: Document, ptype: str, user: str) -> bool:
	if not doc.source_file or not ROLES.intersection(frappe.get_roles(user)):
		return False
	file = frappe.db.get_value(
		"File", doc.source_file, ["file_url", "content_hash", "is_private"], as_dict=True
	)
	if (
		not file
		or not file.is_private
		or file.file_url != doc.file_url
		or file.content_hash != doc.source_hash
	):
		return False
	return frappe.has_permission("File", "read", doc.source_file, user=user) and (
		not doc.reference_name
		or frappe.has_permission(doc.reference_doctype, "read", doc.reference_name, user=user)
	)


def source(file_name: str) -> Document:
	if file_name.startswith("/private/files/"):
		names = frappe.get_all("File", filters={"file_url": file_name, "is_private": 1}, pluck="name")
		file_name = next((n for n in names if frappe.has_permission("File", "read", n)), "")
	if not file_name:
		frappe.throw(_("Select an accessible private file."), frappe.PermissionError)
	file = frappe.get_doc("File", file_name)
	file.check_permission("read")
	if not file.is_private or file.is_folder or not file.file_url.startswith("/private/files/"):
		frappe.throw(_("Choose a private local file."))
	return file


def get_job(name: str, *, lock: bool = False) -> Document:
	authorize()
	if not name:
		frappe.throw(_("Select an OCR job."))
	job = frappe.get_doc("OCR Job", name, for_update=lock)
	job.check_permission("read")
	file = source(job.source_file)
	if file.file_url != job.file_url or file.content_hash != job.source_hash:
		frappe.throw(_("The source file changed. Start a new OCR job."))
	if job.reference_name:
		frappe.get_doc(job.reference_doctype, job.reference_name).check_permission("read")
	return job
