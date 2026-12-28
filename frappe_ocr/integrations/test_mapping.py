"""Check the OCR profile lifecycle, numeric parsing, evidence, mapping and permission rules.

Tests use synthetic documents and transaction-local records.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from frappe_ocr.extraction.normalization import normalize
from frappe_ocr.integrations.mapping import apply, extract, seed_profiles, validate_profile
from frappe_ocr.integrations.profiles import DEFAULTS
from frappe_ocr.integrations.purchasing import reconcile_items


class TestMapping(FrappeTestCase):
	def test_default_profiles(self):
		seed_profiles()
		seed_profiles()
		for name in DEFAULTS:
			if frappe.db.exists("DocType", name):
				profile = frappe.get_doc("OCR Profile", name)
				validate_profile(profile)
				self.assertEqual(profile.target_doctype, name)

	def test_arabic_values(self):
		self.assertEqual(normalize("٠٠١٢٣", "Digits"), "00123")
		self.assertEqual(normalize("١٬٢٥٠\u066b٥٠", "Number"), "1250.50")  # noqa: RUF001
		self.assertEqual(normalize("٢٠٢٦/٠٥/١٢", "Date"), "2026-05-12")  # noqa: RUF001
		self.assertEqual(normalize("ج.م", "Currency"), "EGP")
		for text, mode in [
			("10/12/2026", "Date"),
			("1,23", "Number"),
			("1O", "Number"),
			("2026-02-29", "Date"),
		]:
			self.assertRaises(ValueError, normalize, text, mode)

	def test_invoice_evidence(self):
		if "erpnext" not in frappe.get_installed_apps():
			self.skipTest("Requires ERPNext")
		profile = frappe.get_doc("OCR Profile", "Purchase Invoice")
		page = frappe._dict(
			page_number=1,
			raw_text="""رقم الفاتورة ٠٠١٢٣ تاريخ الفاتورة 2026/05/10 الإجمالي 1150
<table><tr><th>Total</th><th>Rate</th><th>Qty</th><th>Item</th></tr>
<tr><td>500</td><td>100</td><td>5</td><td>Paper</td></tr>
<tr><td>1150</td><td></td><td></td><td>Total</td></tr></table>""",
		)
		job = frappe._dict(pages=[page])
		rows = extract(job, profile)
		by_field = {row["target_field"]: row for row in rows}
		for key, value in (
			("bill_no", "00123"),
			("bill_date", "2026-05-10"),
			("grand_total", "1150"),
			("qty", "5"),
			("rate", "100"),
			("amount", "500"),
		):
			self.assertEqual(by_field[key]["extracted_value"], value)
		self.assertEqual(by_field["amount"]["row_number"], 1)
		self.assertFalse(any(row["approved"] for row in rows))
		job.pages.append(frappe._dict(page_number=2, raw_text="رقم الفاتورة 1234"))
		self.assertEqual(
			next(r for r in extract(job, profile) if r["target_field"] == "bill_no")["validation_status"],
			"Ambiguous",
		)

	def test_markdown_decimal_cells(self) -> None:
		if "erpnext" not in frappe.get_installed_apps():
			self.skipTest("Requires ERPNext")
		profile = frappe.get_doc("OCR Profile", "Purchase Invoice")
		text = r"""| Total | Rate | Qty | Item |
| --- | --- | --- | --- |
| 250\.50 | 125\.25 | 2 | INK-10 |
| 350\.00 | 70050 | 5 | A4-80 |"""
		page = frappe._dict(page_number=1, raw_text=text)
		rows = extract(frappe._dict(pages=[page]), profile)
		values = {(r["row_number"], r["target_field"]): r["extracted_value"] for r in rows}
		self.assertEqual(values[1, "rate"], "125.25")
		self.assertEqual(values[1, "amount"], "250.50")
		self.assertEqual(values[2, "amount"], "350.00")
		self.assertEqual(values[2, "rate"], "70050")
		self.assertEqual(page.raw_text, text)

	def test_apply_and_update(self):
		profile, job = self._todo()
		with self.assertRaises(frappe.ValidationError):
			apply(job, profile)
		job.review_values[0].approved = 1
		doc = apply(job, profile)
		self.assertEqual(doc.description, "Check invoice")
		self.assertEqual(doc.docstatus, 0)
		job.reference_doctype = doc.doctype
		job.reference_name = doc.name
		job.reference_modified = add_days(doc.modified, -1)
		with self.assertRaises(frappe.TimestampMismatchError):
			apply(job, profile)
		job.reference_modified = doc.modified
		job.review_values[0].corrected_value = "Reviewed"
		self.assertEqual(apply(job, profile).description, "Reviewed")

	def test_profile_permissions(self):
		profile, job = self._todo()
		job.review_values[0].approved = 1
		profile.allow_create = 0
		self.assertRaises(frappe.PermissionError, apply, job, profile)
		profile.allow_create = 1
		doc = apply(job, profile)
		job.reference_doctype = doc.doctype
		job.reference_name = doc.name
		profile.allow_update = 0
		self.assertRaises(frappe.PermissionError, apply, job, profile)
		self.addCleanup(frappe.set_user, frappe.session.user)
		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, apply, job, profile)

	def test_alias(self):
		profile, job = self._todo()
		profile.append(
			"mappings", dict(source_labels="Assignee", target_field="allocated_to", conversion="Link")
		)
		profile.save()
		frappe.get_doc(
			dict(
				doctype="OCR Alias",
				profile=profile.name,
				link_doctype="User",
				source_value="OCR agent",
				link_name=frappe.session.user,
			)
		).insert()
		job.pages[0].corrected_text = "Task: test\nAssignee: OCR agent"
		value = extract(job, profile)[1]
		self.assertEqual(value["validation_status"], "Matched")
		self.assertEqual(value["extracted_value"], frappe.session.user)

	def test_reject_unmapped_target(self):
		profile, job = self._todo()
		job.review_values[0].target_field = "owner"
		job.review_values[0].approved = 1
		self.assertRaises(frappe.ValidationError, apply, job, profile)
		profile.mappings[0].target_field = "docstatus"
		self.assertRaises(frappe.ValidationError, validate_profile, profile)

	def test_partial_purchase(self):
		if "erpnext" not in frappe.get_installed_apps():
			self.skipTest("Requires ERPNext")
		doc = frappe.new_doc("Purchase Invoice")
		doc.append("items", dict(item_code="A", qty=3, po_detail="reference"))
		doc.append("items", dict(item_code="B", qty=3))
		with self.assertRaises(frappe.ValidationError):
			reconcile_items(doc, [dict(item_code="A", qty=4)], True)
		selected = reconcile_items(doc, [dict(item_code="A", qty=2)], True)
		self.assertEqual(len(doc.items), 1)
		self.assertEqual(selected[0].po_detail, "reference")

	def _purchase_data(self):
		if "erpnext" not in frappe.get_installed_apps():
			self.skipTest("Requires ERPNext")
		company = frappe.db.get_value("Company", {"is_group": 0}, ["name", "default_currency"], as_dict=True)
		if not company:
			self.skipTest("Requires a configured test company")
		supplier = frappe.get_doc(
			dict(
				doctype="Supplier",
				supplier_name=frappe.generate_hash(),
				supplier_type="Company",
				supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
				tax_id=frappe.generate_hash(length=10),
			)
		).insert()
		item = frappe.get_doc(
			dict(
				doctype="Item",
				item_code=frappe.generate_hash(),
				item_name="OCR paper",
				is_stock_item=0,
				item_group=frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
				stock_uom="Nos",
				supplier_items=[dict(supplier=supplier.name, supplier_part_no="OCR-001")],
			)
		).insert()
		return company, supplier, item

	def test_mapped_invoices(self):
		company, supplier, item = self._purchase_data()
		from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt

		order = frappe.new_doc("Purchase Order")
		order.update(
			dict(
				company=company.name,
				supplier=supplier.name,
				currency=company.default_currency,
				schedule_date=add_days(today(), 1),
			)
		)
		order.append("items", dict(item_code=item.name, qty=5, rate=50, schedule_date=order.schedule_date))
		order.insert()
		order.submit()
		profile = frappe.get_doc("OCR Profile", "Purchase Invoice")
		for label in ("Purchase Order", "Purchase Receipt"):
			if label == "Purchase Receipt":
				receipt = make_purchase_receipt(order.name)
				receipt.insert()
				receipt.submit()
				source = receipt
			else:
				source = order
			job = frappe.new_doc("OCR Job")
			job.profile = profile.name
			job.company = company.name
			job.append(
				"pages",
				dict(
					page_number=1,
					raw_text=f"""{label}: {source.name}
Invoice No: {frappe.generate_hash()}
| Item | Qty | Rate | Total |
| --- | --- | --- | --- |
| {item.name} | 2 | 50 | 100 |
Grand total: 100""",
				),
			)
			job.set("review_values", extract(job, profile))
			for row in job.review_values:
				row.approved = 1
			invoice = apply(job, profile)
			self.assertEqual(invoice.docstatus, 0)
			self.assertEqual(invoice.items[0].qty, 2)
			self.assertEqual(invoice.items[0].get(frappe.scrub(label)), source.name)

	def test_purchase_invoice_draft(self):
		company, supplier, item = self._purchase_data()
		profile = frappe.get_doc("OCR Profile", "Purchase Invoice")
		job = frappe.new_doc("OCR Job")
		job.company = company.name
		job.profile = profile.name
		job.append(
			"pages",
			dict(
				page_number=1,
				raw_text=f"""Tax ID: {supplier.tax_id}
Invoice No: {frappe.generate_hash()}
Currency: {company.default_currency}
| Item | Qty | Rate | Total |
| --- | --- | --- | --- |
| OCR-001 | 2 | 50 | 100 |
Grand total: 100""",
			),
		)
		job.set("review_values", extract(job, profile))
		fields = {r.target_field: r for r in job.review_values}
		self.assertEqual(fields["supplier"].extracted_value, supplier.name)
		self.assertEqual(fields["item_code"].extracted_value, item.name)
		for row in job.review_values:
			row.approved = 1
		invoice = apply(job, profile)
		self.assertEqual(invoice.docstatus, 0)
		self.assertEqual(invoice.items[0].item_code, item.name)
		self.assertEqual(invoice.grand_total, 100)
		duplicate = next(r for r in extract(job, profile) if r["target_field"] == "bill_no")
		self.assertIn("Another invoice", duplicate["warning"])
		job.reference_doctype = invoice.doctype
		job.reference_name = invoice.name
		job.reference_modified = invoice.modified
		job.set("review_values", [r for r in job.review_values if not r.table_field])
		fields["grand_total"].corrected_value = "99"
		with self.assertRaisesRegex(frappe.ValidationError, "differs"):
			apply(job, profile)

	def _todo(self):
		profile = frappe.get_doc(
			dict(
				doctype="OCR Profile",
				profile_name=frappe.generate_hash(),
				target_doctype="ToDo",
				enabled=1,
				allow_create=1,
				allow_update=1,
				mappings=[
					dict(source_labels="Task", target_field="description", conversion="Text", required=1)
				],
			)
		).insert()
		job = frappe.new_doc("OCR Job")
		job.profile = profile.name
		job.append("pages", dict(page_number=1, raw_text="Task: Check invoice"))
		job.set("review_values", extract(job, profile))
		return profile, job
