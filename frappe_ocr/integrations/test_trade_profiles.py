"""Verify starter trade profiles against transactional ERPNext drafts.

The fixture creates non-stock goods and both parties. Each test reads a
synthetic document, approves the extracted values and checks the saved draft.
"""

from unittest import SkipTest

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from frappe_ocr.integrations.mapping import apply, extract


class TestTradeProfiles(FrappeTestCase):
	@classmethod
	def setUpClass(cls) -> None:
		super().setUpClass()
		if "erpnext" not in frappe.get_installed_apps():
			raise SkipTest("Requires ERPNext")
		cls.company = frappe.db.get_value("Company", {"is_group": 0}, "name")
		if not cls.company:
			raise SkipTest("Requires a configured company")
		warehouse = frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 0, "disabled": 0})
		cls.item = frappe.get_doc(
			dict(
				doctype="Item",
				item_code=frappe.generate_hash(),
				item_name="OCR paper",
				is_stock_item=0,
				item_group=frappe.db.get_value("Item Group", {"is_group": 0}),
				stock_uom="Nos",
				item_defaults=[dict(company=cls.company, default_warehouse=warehouse)],
			)
		).insert()
		cls.supplier = frappe.get_doc(
			dict(
				doctype="Supplier",
				supplier_name=frappe.generate_hash(),
				supplier_type="Company",
				supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}),
			)
		).insert()
		cls.customer = frappe.get_doc(
			dict(
				doctype="Customer",
				customer_name=frappe.generate_hash(),
				customer_type="Company",
				customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
				territory=frappe.db.get_value("Territory", {"is_group": 0}),
			)
		).insert()

	def test_sales_order(self) -> None:
		delivery = add_days(today(), 5)
		order = self._draft(
			"Sales Order",
			f"Customer: {self.customer.name}\nPO No: OCR-00042\nDelivery Date: {delivery}",
		)
		self.assertEqual(order.customer, self.customer.name)
		self.assertEqual(order.po_no, "OCR-00042")
		self.assertEqual(str(order.delivery_date), str(delivery))

	def test_supplier_quotation(self) -> None:
		valid_until = add_days(today(), 14)
		quote = self._draft(
			"Supplier Quotation", f"Supplier: {self.supplier.name}\nValid till: {valid_until}"
		)
		self.assertEqual(quote.supplier, self.supplier.name)
		self.assertEqual(str(quote.valid_till), str(valid_until))

	def test_quotation(self) -> None:
		quote = self._draft("Quotation", f"Quotation to: Customer\nCustomer: {self.customer.name}")
		self.assertEqual(quote.quotation_to, "Customer")
		self.assertEqual(quote.party_name, self.customer.name)

	def test_purchase_receipt(self) -> None:
		receipt = self._draft("Purchase Receipt", f"Supplier: {self.supplier.name}\nDelivery Note: OCR-00027")
		self.assertEqual(receipt.supplier, self.supplier.name)
		self.assertEqual(receipt.supplier_delivery_note, "OCR-00027")

	def _draft(self, doctype, header):
		profile = frappe.get_doc("OCR Profile", doctype)
		job = frappe.new_doc("OCR Job")
		job.company = self.company
		job.profile = profile.name
		job.append(
			"pages",
			dict(
				page_number=1,
				raw_text=f"""{header}
| Item | Qty | Rate | Total |
| --- | --- | --- | --- |
| {self.item.name} | 2 | 50 | 100 |
Grand total: 100""",
			),
		)
		job.set("review_values", extract(job, profile))
		for row in job.review_values:
			row.approved = 1
		doc = apply(job, profile)
		doc.reload()
		self.assertEqual(doc.doctype, doctype)
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual(doc.company, self.company)
		self.assertEqual(len(doc.items), 1)
		self.assertEqual(doc.items[0].item_code, self.item.name)
		self.assertEqual(doc.items[0].qty, 2)
		self.assertEqual(doc.items[0].rate, 50)
		self.assertEqual(doc.grand_total, 100)
		return doc
