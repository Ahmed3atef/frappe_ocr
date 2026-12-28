"""Exercise payment, statement and contract profiles with real ERPNext drafts.

The bank fixture supplies a company ledger. The review helper extracts and approves
synthetic text, then reloads the saved target for each test.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate, today

from frappe_ocr.integrations.mapping import apply, extract


class TestFinanceProfiles(FrappeTestCase):
	def setUp(self) -> None:
		super().setUp()
		if "erpnext" not in frappe.get_installed_apps():
			self.skipTest("Requires ERPNext")

	def test_payment_entry(self) -> None:
		company, bank = self._bank()
		draft = frappe.new_doc("Payment Entry")
		draft.update(
			dict(
				payment_type="Internal Transfer",
				company=company.name,
				paid_from=company.default_cash_account,
				paid_to=bank.account,
				paid_amount=125,
				received_amount=125,
				source_exchange_rate=1,
				target_exchange_rate=1,
				paid_from_account_currency=company.default_currency,
				paid_to_account_currency=company.default_currency,
				reference_no="initial",
				reference_date=add_days(today(), -1),
				posting_date=today(),
			)
		)
		draft.insert()
		entry = self._review(
			"Payment Entry", f"Reference No: 000123\nReference Date: {today()}\nAmount: 125", draft
		)
		self.assertEqual(entry.reference_no, "000123")
		self.assertEqual(entry.reference_date, getdate(today()))
		self.assertEqual(entry.paid_amount, 125)
		self.assertEqual(entry.paid_to, bank.account)

	def test_bank_transaction(self) -> None:
		company, bank = self._bank()
		draft = frappe.new_doc("Bank Transaction")
		draft.update(
			dict(
				bank_account=bank.name,
				company=company.name,
				date=today(),
				deposit=1,
				currency=company.default_currency,
			)
		)
		draft.insert()
		transaction = self._review(
			"Bank Transaction",
			f"Date: {today()}\nDescription: OCR transfer\nReference: 00125\n"
			f"Deposit: 150.25\nCurrency: {company.default_currency}",
			draft,
		)
		self.assertEqual(transaction.deposit, 150.25)
		self.assertEqual(transaction.reference_number, "00125")
		self.assertEqual(transaction.description, "OCR transfer")
		self.assertEqual(transaction.bank_account, bank.name)

	def test_contract(self) -> None:
		supplier = frappe.get_doc(
			dict(
				doctype="Supplier",
				supplier_name=frappe.generate_hash(),
				supplier_type="Company",
				supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}),
			)
		).insert()
		end = add_days(today(), 30)
		contract = self._review(
			"Contract",
			f"Party type: Supplier\nParty: {supplier.name}\nStart date: {today()}\n"
			f"End date: {end}\nTerms: Payment within thirty days",
		)
		self.assertEqual(contract.party_type, "Supplier")
		self.assertEqual(contract.party_name, supplier.name)
		self.assertEqual(contract.start_date, getdate(today()))
		self.assertEqual(contract.end_date, getdate(end))
		self.assertIn("Payment within thirty days", contract.contract_terms)

	def _bank(self):
		company = frappe.db.get_value(
			"Company",
			{"is_group": 0, "default_cash_account": ["is", "set"]},
			["name", "default_currency", "default_cash_account"],
			as_dict=True,
		)
		if not company:
			self.skipTest("Requires a company with a cash account")
		ledger = frappe.get_doc(
			dict(
				doctype="Account",
				company=company.name,
				account_name=frappe.generate_hash(),
				account_type="Bank",
				parent_account=frappe.db.get_value(
					"Account", {"company": company.name, "account_type": "Bank", "is_group": 1}
				),
			)
		).insert()
		bank = frappe.get_doc(dict(doctype="Bank", bank_name=frappe.generate_hash())).insert()
		account = frappe.get_doc(
			dict(
				doctype="Bank Account",
				account_name=frappe.generate_hash(),
				account=ledger.name,
				bank=bank.name,
				company=company.name,
				is_company_account=1,
			)
		).insert()
		return company, account

	def _review(self, doctype, text, draft=None):
		profile = frappe.get_doc("OCR Profile", doctype)
		job = frappe.new_doc("OCR Job")
		job.profile = profile.name
		if draft:
			job.reference_doctype = doctype
			job.reference_name = draft.name
			job.reference_modified = draft.modified
		job.append("pages", dict(page_number=1, raw_text=text))
		job.set("review_values", extract(job, profile))
		if doctype == "Payment Entry":
			self.assertIn("paid_amount", [row.target_field for row in job.review_values])
		for row in job.review_values:
			row.approved = 1
		doc = apply(job, profile)
		doc.reload()
		self.assertEqual(doc.docstatus, 0)
		if draft:
			self.assertEqual(doc.name, draft.name)
		return doc
