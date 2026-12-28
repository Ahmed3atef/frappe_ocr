"""Initialize site settings and default profiles, validate processing limits and stop pending work on removal."""

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ocr.integrations.mapping import seed_profiles


def configure() -> None:
	current = frappe.db.get_singles_dict("OCR Settings")
	if not current.get("modified"):
		frappe.new_doc("OCR Settings").save()
	elif not current.get("default_engine"):
		frappe.db.set_single_value("OCR Settings", "default_engine", "Nuqta")
	seed_profiles()


def validate_settings(settings: Document) -> None:
	if settings.default_engine == "Waraqa" and not settings.enable_waraqa:
		frappe.throw(_("Enable Waraqa before selecting it as the default engine."))
	if bool(settings.email_account) != bool(settings.email_profile):
		frappe.throw(_("Select both an incoming email account and an OCR profile."))
	for field, minimum, maximum in (
		("maximum_file_size", 1, 100),
		("maximum_pages", 1, 500),
		("maximum_megapixels", 1, 50),
		("image_resolution", 72, 600),
		("maximum_retries", 0, 5),
		("retention_days", 0, 36500),
	):
		if not minimum <= (settings.get(field) or 0) <= maximum:
			frappe.throw(
				_("{0} must be between {1} and {2}.").format(settings.meta.get_label(field), minimum, maximum)
			)


def before_uninstall() -> None:
	if frappe.db.exists("OCR Job", {"status": ("in", ["Queued", "Processing"])}) or frappe.db.exists(
		"OCR Job", {"export_status": "Queued"}
	):
		frappe.throw(_("Wait for running OCR jobs and exports to finish or cancel queued jobs first."))
