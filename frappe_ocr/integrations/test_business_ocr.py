"""Compare CPU engines on synthetic business forms without site records.

The renderer draws the source lines and item grid. The scorer checks normalized
review fields by table, row and field before any site-specific link matching.
The fixture test checks the expected values without loading either model.
"""

import os
from time import perf_counter
from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from PIL import Image, ImageDraw, ImageFont, features

from frappe_ocr.engine import nuqta, waraqa
from frappe_ocr.extraction.review import extract
from frappe_ocr.integrations.profiles import DEFAULTS, EXPENSES, LINES, _add_fields

CASES = {
	"english_invoice": (
		"Purchase Invoice",
		"Purchase Invoice",
		("Supplier: Cedar Stationery", "Invoice No: 000492", "Invoice Date: 2026/04/15", "Currency: EGP"),
		(
			("Item", "Qty", "Rate", "Total"),
			("INK-10", "2", "125.25", "250.50"),
			("A4-80", "5", "70.00", "350.00"),
		),
		("Subtotal: 600.50", "VAT: 90.08", "Grand Total: 690.58"),
		{
			"supplier": "Cedar Stationery",
			"bill_no": "000492",
			"bill_date": "2026-04-15",
			"currency": "EGP",
			"items.1.item_code": "INK-10",
			"items.1.qty": "2",
			"items.1.rate": "125.25",
			"items.1.amount": "250.50",
			"items.2.item_code": "A4-80",
			"items.2.qty": "5",
			"items.2.rate": "70.00",
			"items.2.amount": "350.00",
			"net_total": "600.50",
			"total_taxes_and_charges": "90.08",
			"grand_total": "690.58",
		},
	),
	"arabic_invoice": (
		"Purchase Invoice",
		"فاتورة شراء",
		("المورد: شركة النور", "رقم الفاتورة: ٠٠١٢٣٤", "تاريخ الفاتورة: ٢٠٢٦/٠٥/١٢", "العملة: جنيه مصري"),  # noqa: RUF001
		(("المبلغ", "السعر", "الكمية", "الصنف"), ("٣٨٢٫٧٨", "١٩١٫٣٩", "٢", "ورق"), ("٦٠", "٢٠", "٣", "قلم")),  # noqa: RUF001
		("الإجمالي قبل الضريبة: ٤٤٢٫٧٨", "الضريبة: ٦٦٫٤٢", "الإجمالي النهائي: ٥٠٩٫٢٠"),  # noqa: RUF001
		{
			"supplier": "شركة النور",
			"bill_no": "001234",
			"bill_date": "2026-05-12",
			"currency": "EGP",
			"items.1.item_code": "ورق",
			"items.1.qty": "2",
			"items.1.rate": "191.39",
			"items.1.amount": "382.78",
			"items.2.item_code": "قلم",
			"items.2.qty": "3",
			"items.2.rate": "20",
			"items.2.amount": "60",
			"net_total": "442.78",
			"total_taxes_and_charges": "66.42",
			"grand_total": "509.20",
		},
	),
	"expense_receipt": (
		"Expense Claim",
		"إيصال مصروف",
		("التاريخ: ٢٠٢٦/٠٣/١٤", "نوع المصروف: نقل", "الوصف: سيارة أجرة", "المبلغ: ١٢٥٫٥٠"),  # noqa: RUF001
		(),
		(),
		{
			"expenses.1.expense_date": "2026-03-14",
			"expenses.1.expense_type": "نقل",
			"expenses.1.description": "سيارة أجرة",
			"expenses.1.amount": "125.50",
		},
	),
	"bank_transfer": (
		"Bank Transaction",
		"Bank Statement",
		(
			"Date: 2026/06/21",
			"المرجع: 000781",
			"Description: Office rent",
			"إيداع: 1,275.40",
			"Currency: EGP",
		),
		(),
		(),
		{
			"date": "2026-06-21",
			"reference_number": "000781",
			"description": "Office rent",
			"deposit": "1275.40",
			"currency": "EGP",
		},
	),
}


class TestBusinessOCR(FrappeTestCase):
	def test_reference_fields(self) -> None:
		for name, (target, title, lines, grid, totals, expected) in CASES.items():
			with self.subTest(sample=name):
				table = ["| " + " | ".join(row) + " |" for row in grid]
				text = "\n".join((title, *lines, *table, *totals))
				self.assertEqual(_values(target, text), expected)

	@skipUnless(os.getenv("FRAPPE_OCR_COMPARE") == "1", "Requires the two local CPU engines")
	def test_compare_engines(self) -> None:
		log = frappe.logger("frappe_ocr_benchmark")
		self.addCleanup(log.setLevel, log.level)
		log.setLevel("INFO")
		self.assertTrue(features.check("raqm"), "Install Pillow with RAQM to render Arabic text.")
		self.assertEqual(waraqa.health()["status"], "ok", "Cache Waraqa models before comparison.")
		for name, (target, title, lines, grid, totals, expected) in CASES.items():
			image = _render(title, lines, grid, totals)
			mode = "as-written" if target == "Bank Transaction" else "markdown"
			for engine in (nuqta, waraqa):
				with self.subTest(sample=name, engine=engine.MODEL):
					start = perf_counter()
					result = engine.read_page(image.copy(), mode)
					elapsed = perf_counter() - start
					actual = _values(target, result["text"])
					missed = [k for k, v in expected.items() if actual.get(k) != v]
					log.info(
						"%s %s %.2fs exact %d/%d missed=%s extra=%s text=%r",
						engine.MODEL,
						name,
						elapsed,
						len(expected) - len(missed),
						len(expected),
						missed,
						sorted(actual.keys() - expected.keys()),
						result["text"],
					)
					self.assertFalse(result["failed"])
					self.assertTrue(result["text"].strip())


def _values(target, text):
	profile = frappe.new_doc("OCR Profile")
	profile.target_doctype = target
	profile.extract_tables = target != "Bank Transaction"
	_add_fields(profile, DEFAULTS[target][1])
	if target == "Expense Claim":
		_add_fields(profile, EXPENSES, "expenses")
	elif target == "Purchase Invoice":
		_add_fields(profile, LINES, "items")
	job = frappe._dict(pages=[frappe._dict(page_number=1, raw_text=text)])
	with patch("frappe_ocr.extraction.review.match_links"):
		rows = extract(job, profile)
	values = {}
	for row in rows:
		if row["extracted_value"]:
			prefix = f"{row['table_field']}.{row['row_number']}." if row["table_field"] else ""
			values[prefix + row["target_field"]] = row["extracted_value"]
	return values


def _render(title, lines, grid, totals):
	image = Image.new("RGB", (1040, 980 if grid else 580), "white")
	draw = ImageDraw.Draw(image)
	font = ImageFont.truetype("DejaVuSans.ttf", 32)
	draw.rectangle((28, 28, 1012, image.height - 28), outline="#526477", width=2)
	draw.rectangle((28, 28, 1012, 120), fill="#e9eef5")
	draw.text((520, 72), title, font=ImageFont.truetype("DejaVuSans-Bold.ttf", 40), anchor="mm", fill="black")
	y = 175
	for group in (lines, grid, totals):
		for line in group:
			if isinstance(line, str):
				rtl = not line[0].isascii()
				draw.text(
					(965 if rtl else 75, y), line, anchor="rm" if rtl else "lm", font=font, fill="black"
				)
			else:
				for i, cell in enumerate(line):
					x = 60 + 230 * i
					draw.rectangle((x, y - 33, x + 230, y + 33), outline="black", width=2)
					draw.text((x + 115, y), cell, anchor="mm", font=font, fill="black")
			y += 66
		y += 30
	return image
