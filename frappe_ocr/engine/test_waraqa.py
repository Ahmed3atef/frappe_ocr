"""Test opt-in Waraqa setup and page modes without network access.

The cache test checks lazy installation and reuse. The reader tests verify
layout, vowel mark removal, Markdown, blank pages and unsupported ID mode.
"""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from PIL import Image

from frappe_ocr.engine import waraqa


class TestWaraqa(FrappeTestCase):
	def test_lazy_cache(self) -> None:
		waraqa._models.cache_clear()
		self.addCleanup(waraqa._models.cache_clear)
		with (
			TemporaryDirectory() as folder,
			patch.object(waraqa, "CACHE", Path(folder)),
			patch.object(waraqa, "_download") as download,
			patch("waraqa.book.convert.load_models_from_paths") as load,
		):
			self.assertEqual(waraqa.health()["status"], "not installed")
			download.assert_not_called()
			download.side_effect = lambda url, path, checksum: path.write_bytes(b"test")
			with patch.object(
				waraqa, "WEIGHTS", dict.fromkeys(waraqa.WEIGHTS, hashlib.sha256(b"test").hexdigest())
			):
				self.assertEqual(waraqa.prepare()["status"], "ok")
				waraqa.prepare()
				load.assert_called_once()
				waraqa._models.cache_clear()
				waraqa.prepare()
				self.assertEqual(download.call_count, len(waraqa.WEIGHTS))

	def test_plain_and_bare(self) -> None:
		image = Image.new("RGB", (600, 480), "white")
		with patch.object(waraqa, "_models"), patch("waraqa.book.analyze.analyze_page") as analyze:
			page = analyze.return_value.page
			page.plain_text.return_value = "كِتاب"
			self.assertEqual(waraqa.read_page(image)["text"], "كِتاب")
			self.assertEqual(waraqa.read_page(image, "bare")["text"], "كتاب")
			page.plain_text.assert_called_with(include_headers=True)
			page.plain_text.return_value = ""
			self.assertTrue(waraqa.read_page(image)["failed"])

	def test_markdown(self) -> None:
		with (
			patch.object(waraqa, "_models"),
			patch("waraqa.book.analyze.analyze_page"),
			patch("waraqa.book.render.BookRenderer.render", return_value=["<p>Invoice 123</p>"]),
		):
			result = waraqa.read_page(Image.new("RGB", (100, 100)), "markdown")
			self.assertIn("Invoice 123", result["text"])

	def test_reject_id_before_loading_models(self) -> None:
		with patch.object(waraqa, "_models") as load:
			self.assertRaises(frappe.ValidationError, waraqa.read_page, Image.new("RGB", (80, 80)), "id")
			load.assert_not_called()
