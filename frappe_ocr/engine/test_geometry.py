"""Check image correction, reviewed Arabic text placement and layout mismatches.

The page helper renders synthetic lines. The tests measure skew and perspective,
then read the resulting search layer through PDFium.
"""

import frappe
import pypdfium2 as pdfium
from frappe.tests.utils import FrappeTestCase
from nuqta.layout import segment_page
from PIL import Image, ImageDraw, ImageFont

from frappe_ocr.engine.geometry import correct, searchable_pdf


class TestGeometry(FrappeTestCase):
	def _page(self, lines):
		image = Image.new("RGB", (600, 440), "white")
		draw = ImageDraw.Draw(image)
		font = ImageFont.truetype("DejaVuSans.ttf", 28)
		for index, line in enumerate(lines):
			draw.text((50, 40 + index * 72), line, font=font, fill="black")
		return image

	def test_deskew(self) -> None:
		original = self._page(["Sample invoice 001234"] * 4).rotate(3, fillcolor="white")
		self.assertIs(correct(original, False, False), original)
		aligned = correct(original, True, False)
		self.assertLess(abs(segment_page(aligned).angle), 0.5)

	def test_perspective(self) -> None:
		image = Image.new("RGB", (600, 440), "black")
		ImageDraw.Draw(image).polygon([(50, 40), (520, 80), (580, 400), (20, 400)], fill="white")
		flattened = correct(image, False, True)
		self.assertLess(flattened.width, image.width)
		self.assertGreater(flattened.getpixel((10, 10))[0], 245)

	def test_search_layer_uses_reviewed_lines(self) -> None:
		page = self._page(["Invoice 123", "شركة النور للتجارة"])
		text = "Invoice 234\nشركة النور للتجارة"
		pdf = searchable_pdf([page], [text], dpi=180)
		with pdfium.PdfDocument(pdf) as document:
			self.assertAlmostEqual(document[0].get_width(), 240)
			result = document[0].get_textpage().get_text_bounded()
			self.assertEqual(result.splitlines(), text.splitlines())

	def test_misaligned_lines(self) -> None:
		page = self._page(["Invoice 123", "Total 12"])
		self.assertRaises(frappe.ValidationError, searchable_pdf, [page], ["Invoice 123 Total 12"])
