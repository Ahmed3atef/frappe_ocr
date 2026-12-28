"""Validate site limits and queue optional model downloads after enabling Waraqa."""

import frappe
from frappe.model.document import Document
from frappe.utils.background_jobs import get_queues_timeout

from frappe_ocr.configuration import validate_settings


class OCRSettings(Document):
	def validate(self) -> None:
		validate_settings(self)

	def on_update(self) -> None:
		if (
			self.enabled
			and self.enable_waraqa
			and (self.has_value_changed("enable_waraqa") or self.has_value_changed("enabled"))
		):
			frappe.enqueue(
				"frappe_ocr.engine.prepare_waraqa",
				queue="ocr" if "ocr" in get_queues_timeout() else "long",
				timeout=1800,
				enqueue_after_commit=True,
			)
