"""Exercise the Customer, Supplier, Employee and Expense Claim OCR profiles.

The helper applies reviewed synthetic text to a new or existing record. The employee fixture
also provides the active employee for the receipt test. FrappeTestCase rolls
back all records after the tests.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import getdate, today

from frappe_ocr.integrations.mapping import apply, extract
from frappe_ocr.patches import customer_links


class TestPartyAndHRProfiles(FrappeTestCase):
	def setUp(self) -> None:
		super().setUp()
		if "erpnext" not in frappe.get_installed_apps():
			self.skipTest("Requires ERPNext")

	def _apply(self, doctype, text, company=None, reference=None):
		profile = frappe.get_doc("OCR Profile", doctype)
		job = frappe.new_doc("OCR Job")
		job.profile = profile.name
		job.company = company
		if reference:
			job.reference_doctype = reference.doctype
			job.reference_name = reference.name
			job.reference_modified = reference.modified
		job.append("pages", dict(page_number=1, raw_text=text))
		job.set("review_values", extract(job, profile))
		for row in job.review_values:
			if row.extracted_value:
				row.approved = 1
		document = apply(job, profile)
		document.reload()
		self.assertEqual(document.docstatus, 0)
		return document

	def test_customer(self) -> None:
		name = f"OCR Client {frappe.generate_hash(length=8)}"
		existing = frappe.get_doc(
			dict(
				doctype="Customer",
				customer_name=name,
				customer_type="Company",
				customer_group=frappe.db.get_value("Customer Group", {"is_group": 0}),
				territory=frappe.db.get_value("Territory", {"is_group": 0}),
			)
		).insert()
		customer = self._apply(
			"Customer",
			f"اسم العميل: {name}\nالرقم الضريبي: ٠٠١٢٣٤٥٦٧",  # noqa: RUF001
			reference=existing,
		)
		self.assertEqual(customer.name, existing.name)
		self.assertEqual(customer.customer_group, existing.customer_group)
		self.assertEqual(customer.customer_name, name)
		self.assertEqual(customer.tax_id, "001234567")

	def test_supplier(self) -> None:
		name = f"OCR Vendor {frappe.generate_hash(length=8)}"
		supplier = self._apply("Supplier", f"Supplier: {name}\nTax ID: 001234568")
		self.assertEqual(supplier.supplier_name, name)
		self.assertEqual(supplier.tax_id, "001234568")

	def _employee(self):
		company = frappe.db.get_value("Company", {"is_group": 0}, "name")
		if not company:
			self.skipTest("Requires a configured company")
		return self._apply(
			"Employee",
			"الاسم الأول: نور\nاسم العائلة: علي\nتاريخ الميلاد: 1990/01/15\nالجنس: Female\nتاريخ التعيين: 2021/02/18",  # noqa: RUF001
			company,
		)

	def test_employee(self) -> None:
		employee = self._employee()
		self.assertEqual(employee.first_name, "نور")
		self.assertEqual(employee.last_name, "علي")
		self.assertEqual(employee.date_of_birth, getdate("1990-01-15"))
		self.assertEqual(employee.date_of_joining, getdate("2021-02-18"))
		self.assertEqual(employee.gender, "Female")

	def test_expense_claim(self) -> None:
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("Requires HRMS")
		employee = self._employee()
		account = frappe.db.get_value("Company", employee.company, "default_expense_account")
		if not account:
			self.skipTest("Requires a default company expense account")
		expense_type = frappe.get_doc(
			dict(
				doctype="Expense Claim Type",
				expense_type=frappe.generate_hash(),
				accounts=[dict(company=employee.company, default_account=account)],
			)
		).insert()
		claim = self._apply(
			"Expense Claim",
			f"Employee: {employee.name}\nDate: {today()}\nExpense type: {expense_type.name}\nDescription: Taxi\nAmount: 125.50",
			employee.company,
		)
		self.assertEqual(claim.employee, employee.name)
		self.assertEqual(len(claim.expenses), 1)
		self.assertEqual(claim.expenses[0].expense_type, expense_type.name)
		self.assertEqual(claim.expenses[0].description, "Taxi")
		self.assertEqual(claim.expenses[0].expense_date, getdate(today()))
		self.assertEqual(claim.total_claimed_amount, 125.50)

	def test_receipts_keep_selected_pages(self) -> None:
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("Requires HRMS")
		profile = frappe.get_doc("OCR Profile", "Expense Claim")
		job = frappe.new_doc("OCR Job")
		job.append("pages", dict(page_number=3, raw_text="Employee: TEST Date: 2026-01-01 Amount: 25"))
		job.append("pages", dict(page_number=4, raw_text="Amount: 45"))
		rows = extract(job, profile)
		amounts = [r for r in rows if r["target_field"] == "amount"]
		self.assertEqual(
			[(r["row_number"], r["page_number"], r["extracted_value"], r["source_text"]) for r in amounts],
			[(1, 3, "25", "Amount: 25"), (2, 4, "45", "Amount: 45")],
		)
		self.assertEqual(rows[0]["source_text"], "Employee: TEST")

	def test_new_customer_with_leaf_group(self) -> None:
		profile = self._legacy_customer_profile()
		profile.save()
		customer_links.execute()
		customer_links.execute()
		profile.reload()
		self.assertEqual(len(profile.mappings), 4)
		name = f"OCR Client {frappe.generate_hash(length=8)}"
		group = frappe.db.get_value("Customer Group", {"is_group": 0})
		territory = frappe.db.get_value("Territory", {"is_group": 0})
		customer = self._apply(
			"Customer", f"Customer: {name}\nCustomer Group: {group}\nTerritory: {territory}"
		)
		self.assertEqual(customer.customer_name, name)
		self.assertEqual(customer.customer_group, group)
		self.assertEqual(customer.territory, territory)

	def test_vertical_receipt(self) -> None:
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("Requires HRMS")
		profile = frappe.get_doc("OCR Profile", "Expense Claim")
		job = frappe.new_doc("OCR Job")
		text = "| Date | 2026-01-01 |\n| --- | --- |\n| Expense type | Taxi |\n| Amount | 50 |"
		job.append("pages", dict(page_number=7, raw_text=text))
		rows = [r for r in extract(job, profile) if r["table_field"] == "expenses"]
		self.assertEqual({r["row_number"] for r in rows}, {1})
		values = {r["target_field"]: r["extracted_value"] for r in rows}
		self.assertEqual(values["expense_date"], "2026-01-01")
		self.assertEqual(values["amount"], "50")

	def test_custom_customer_mappings_preserved(self) -> None:
		profile = self._legacy_customer_profile()
		profile.mappings[0].source_labels = "Registered customer"
		profile.save()
		customer_links.execute()
		profile.reload()
		self.assertEqual(len(profile.mappings), 2)
		self.assertEqual(profile.mappings[0].source_labels, "Registered customer")

	def _legacy_customer_profile(self):
		frappe.db.savepoint("customer_profile")
		self.addCleanup(frappe.db.rollback, save_point="customer_profile")
		profile = frappe.get_doc("OCR Profile", "Customer")
		profile.set("mappings", profile.mappings[:2])
		return profile
