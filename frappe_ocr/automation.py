"""Opt in to draft attachment processing and expire generated data without deleting source documents."""

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now_datetime

from frappe_ocr.access import ROLES
from frappe_ocr.api import create_job
from frappe_ocr.documents import FORMATS


def on_attachment(doc: Document, method: str | None = None) -> None:
	if (
		not doc.is_private
		or not doc.attached_to_name
		or not doc.attached_to_doctype
		or doc.attached_to_doctype.startswith("OCR ")
		or doc.flags.copy_from_existing_file
		or not doc.file_url
		or not doc.file_url.startswith("/private/files/")
		or doc.file_url.rsplit(".", 1)[-1].lower() not in FORMATS
		or not ROLES.intersection(frappe.get_roles())
		or frappe.flags.in_migrate
		or frappe.flags.in_install
	):
		return
	if doc.attached_to_doctype == "Communication":
		account = frappe.db.get_single_value("OCR Settings", "email_account")
		profile = frappe.db.get_single_value("OCR Settings", "email_profile")
		if account and profile and frappe.db.get_single_value("OCR Settings", "enabled"):
			frappe.enqueue("frappe_ocr.automation.queue_email", file_name=doc.name, enqueue_after_commit=True)
		return
	profiles = frappe.get_all(
		"OCR Profile",
		filters={
			"enabled": 1,
			"auto_process_attachments": 1,
			"allow_update": 1,
			"target_doctype": doc.attached_to_doctype,
		},
		pluck="name",
		limit=2,
	)
	if len(profiles) == 1 and frappe.db.get_single_value("OCR Settings", "enabled"):
		frappe.enqueue(
			"frappe_ocr.automation.queue_attachment",
			file_name=doc.name,
			profile=profiles[0],
			enqueue_after_commit=True,
		)


def queue_attachment(file_name: str, profile: str) -> None:
	file = frappe.get_doc("File", file_name)
	file.check_permission("read")
	target = frappe.get_doc(file.attached_to_doctype, file.attached_to_name)
	if target.docstatus == 0 and target.has_permission("write"):
		create_job(file_name, profile, target.doctype, target.name)


def queue_email(file_name: str) -> None:
	file = frappe.get_doc("File", file_name)
	file.check_permission("read")
	settings = frappe.get_single("OCR Settings")
	if (
		file.attached_to_doctype != "Communication"
		or not settings.email_account
		or not settings.email_profile
	):
		return
	communication = frappe.get_doc("Communication", file.attached_to_name)
	communication.check_permission("read")
	if (
		communication.sent_or_received == "Received"
		and communication.communication_medium == "Email"
		and communication.email_account == settings.email_account
	):
		create_job(file_name, settings.email_profile)


def cleanup() -> None:
	days = frappe.db.get_single_value("OCR Settings", "retention_days")
	if not days:
		return
	for name in frappe.get_all(
		"OCR Job",
		filters={
			"modified": ("<", add_days(now_datetime(), -days)),
			"status": ("in", ["Completed", "Applied", "Failed", "Cancelled"]),
			"export_status": ("!=", "Queued"),
		},
		pluck="name",
	):
		frappe.delete_doc("OCR Job", name, delete_permanently=True)
