"""Allow only the OCR workflow to persist generated jobs and review changes."""

import frappe
from frappe import _
from frappe.model.document import Document


class OCRJob(Document):
	def validate(self) -> None:
		if not self.flags.from_ocr:
			frappe.throw(_("Use the OCR actions to change this job."), frappe.PermissionError)
