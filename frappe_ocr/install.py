"""Manage shared OCR resources across site installation and migrations.

before_install prepares the runtime before site changes and checks
that the server can load the model. after_migrate provisions updated assets.
"""

from frappe_ocr.setup.runtime import prepare_runtime
from frappe_ocr.setup.service import ensure_server


def before_install() -> None:
	prepare_runtime()
	ensure_server()


def after_migrate() -> None:
	prepare_runtime()
