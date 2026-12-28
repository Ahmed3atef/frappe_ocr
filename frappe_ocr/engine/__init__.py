"""Select a site-enabled CPU engine, validate its reading mode and prepare optional assets."""

from types import ModuleType

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ocr.engine import nuqta


def available(config: Document) -> list[str]:
	return ["Nuqta", "Waraqa"] if config.enable_waraqa else ["Nuqta"]


def resolve(config: Document, name: str, mode: str | None = None) -> ModuleType:
	if name not in available(config):
		frappe.throw(_("Select an enabled OCR engine."))
	if name == "Nuqta":
		return nuqta
	if mode == "id":
		frappe.throw(_("Identity document mode requires Nuqta."))

	from frappe_ocr.engine import waraqa

	return waraqa


def prepare_waraqa() -> None:
	config = frappe.get_single("OCR Settings")
	if config.enabled and config.enable_waraqa:
		resolve(config, "Waraqa").prepare()
