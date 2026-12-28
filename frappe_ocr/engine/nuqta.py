"""Provide CPU OCR for individual pages.

local_reader configures the client. read_page returns the text and review flags.
health checks the server without sending documents. _LocalBackend sends
inference requests over the Bench socket and rejects truncated responses.
"""

import frappe
import httpx
from frappe import _
from nuqta import OCR
from nuqta.backends import OpenAIBackend
from PIL import Image

from frappe_ocr.setup.service import MODEL, THREADS, client, ensure_server


def local_reader() -> OCR:
	ensure_server()
	reader = OCR(MODEL, backend="openai", base_url="http://localhost/v1")
	reader.backend = _LocalBackend(MODEL, base_url="http://localhost/v1")
	return reader


def read_page(image: Image.Image, mode: str = "as-written") -> dict:
	page = local_reader().read(image, mode=mode).pages[0]
	return {
		"text": page.text,
		"failed": page.failed,
		"empty": page.empty,
		"fallback": page.fallback,
		"looped": page.looped,
	}


def health() -> dict:
	try:
		ensure_server()
	except (OSError, httpx.HTTPError, frappe.ValidationError):
		return {"status": "unavailable", "model": MODEL, "threads": THREADS}
	return {"status": "ok", "model": MODEL, "threads": THREADS}


class _LocalBackend(OpenAIBackend):
	def _post(self, path, body):
		with client() as connection:
			response = connection.post(f"/v1{path}", json=body)
			response.raise_for_status()
			result = response.json()
		if result["choices"][0]["finish_reason"] == "length":
			frappe.throw(_("The OCR response exceeded the token limit. Split the page and retry."))
		return result
