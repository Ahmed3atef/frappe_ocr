"""Extend the original Customer mappings once, preserving site-specific mappings."""

import frappe

from frappe_ocr.integrations.profiles import DEFAULTS, _add_fields


def execute() -> None:
	if not frappe.db.exists("OCR Profile", "Customer"):
		return
	profile = frappe.get_doc("OCR Profile", "Customer")
	if profile.target_doctype != "Customer" or any(m.table_field or m.required for m in profile.mappings):
		return
	fields = DEFAULTS["Customer"][1]
	current = tuple((m.target_field, m.source_labels, m.conversion) for m in profile.mappings)
	if current == fields[:2]:
		_add_fields(profile, fields[2:])
		profile.save()
