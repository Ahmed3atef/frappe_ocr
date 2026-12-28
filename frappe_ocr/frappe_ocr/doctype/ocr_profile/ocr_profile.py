"""Validate OCR field mappings against the selected target schema."""

from frappe.model.document import Document

from frappe_ocr.integrations.mapping import validate_profile


class OCRProfile(Document):
	def validate(self) -> None:
		validate_profile(self)
