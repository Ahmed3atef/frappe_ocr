"""Benchmark the local Nuqta CPU server with synthetic documents.

The test checks the text, table cells and PDF page order. The fixture helpers
draw the invoice excerpts and table. The reader records elapsed time per file.
"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest import skipUnless

import frappe
from bs4 import BeautifulSoup
from frappe.tests.utils import FrappeTestCase
from PIL import Image, ImageDraw, ImageFont

from frappe_ocr.engine.nuqta import local_reader

ARABIC = ("شركة النور للتجارة", "رقم الفاتورة ٠٠١٢٣", "الإجمالي ١١٥٠ جنيه")  # noqa: RUF001 - Verify Arabic-Indic digits.
MIXED = ("Invoice INV-2026-0125", "تاريخ الفاتورة 2026/05/10", "Total 1,150.00 EGP")
ROWS = [
	["Item", "Qty", "Rate", "Total"],
	["Paper", "5", "100", "500"],
	["Books", "2", "250", "500"],
	["VAT", "", "", "150"],
	["Total", "", "", "1150"],
]


@skipUnless(os.getenv("FRAPPE_OCR_BENCHMARK") == "1", "Requires a local Nuqta server")
class TestNuqtaCPU(FrappeTestCase):
	def test_invoice_samples(self) -> None:
		self.log = frappe.logger("frappe_ocr_benchmark")
		self.addCleanup(self.log.setLevel, self.log.level)
		self.log.setLevel("INFO")
		self.reader = local_reader()
		self.font = ImageFont.truetype("DejaVuSans.ttf", 32)
		with TemporaryDirectory() as directory:
			folder = Path(directory)
			arabic = self._excerpt(ARABIC)
			mixed = self._excerpt(MIXED)
			arabic.save(folder / "arabic.png")
			mixed.save(folder / "mixed.jpg", quality=90)
			self._table().save(folder / "table.png")
			arabic.save(folder / "invoice.pdf", save_all=True, append_images=[mixed], resolution=144)

			with self.subTest(name="arabic.png"):
				self._check_text(folder / "arabic.png", [ARABIC])
			with self.subTest(name="mixed.jpg"):
				self._check_text(folder / "mixed.jpg", [MIXED])
			with self.subTest(name="table.png"):
				(html,) = self._read(folder / "table.png", "markdown")
				table = BeautifulSoup(html, "html.parser")
				rows = [
					[cell.get_text(strip=True) for cell in row.find_all(["td", "th"])]
					for row in table.find_all("tr")
				]
				self.assertEqual(rows, ROWS)
			with self.subTest(name="invoice.pdf"):
				self._check_text(folder / "invoice.pdf", [ARABIC, MIXED])

	def _check_text(self, path, expected):
		texts = self._read(path, "as-written")
		self.assertEqual(
			[" ".join(text.split()) for text in texts],
			[" ".join(lines) for lines in expected],
		)

	def _read(self, path, mode):
		start = perf_counter()
		result = self.reader.read(path, mode=mode, max_new_tokens=512)
		self.log.info("%s took %.3f seconds", path.name, perf_counter() - start)
		return [page.text for page in result.pages]

	def _excerpt(self, lines):
		image = Image.new("RGB", (800, 260), "white")
		draw = ImageDraw.Draw(image)
		for index, line in enumerate(lines):
			draw.text((768, 35 + index * 60), line, font=self.font, fill="black", anchor="rt")
		return image

	def _table(self):
		image = Image.new("RGB", (800, 400), "white")
		draw = ImageDraw.Draw(image)
		for i, row in enumerate(ROWS):
			for j, value in enumerate(row):
				x, y = 20 + j * 190, 25 + i * 70
				draw.rectangle((x, y, x + 190, y + 70), outline="black", width=2)
				draw.text((x + 12, y + 12), value, font=self.font, fill="black")
		return image
