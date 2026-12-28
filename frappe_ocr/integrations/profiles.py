"""Create missing starter profiles and validate each field against current DocType metadata.

The profile builder selects installed targets. Field resolution recognizes the
Purchase Invoice references used to construct a linked draft.
"""

import frappe
from frappe import _
from frappe.model.document import Document

SUPPLIER = ("supplier", "Supplier|Vendor|المورد|اسم المورد", "Link")
CURRENCY = ("currency", "Currency|العملة", "Currency")
TAX_ID = "Tax ID|VAT No|الرقم الضريبي"
LINES = (
	("item_code", "Item code|Item|SKU|Product|Description|الصنف|كود الصنف|الوصف", "Link"),
	("qty", "Qty|Quantity|الكمية", "Number"),
	("uom", "UOM|Unit|الوحدة", "Link"),
	("rate", "Rate|Price|Unit price|السعر|سعر الوحدة", "Number"),
	("amount", "Total|Amount|الإجمالي|المبلغ", "Compare"),
)
TOTALS = (
	("net_total", "Subtotal|Net total|الإجمالي قبل الضريبة", "Compare"),
	("total_taxes_and_charges", "VAT|Tax|الضريبة", "Compare"),
	("grand_total", "Grand total|Total|الإجمالي النهائي|الإجمالي|المجموع", "Compare"),
)
PARTY = (("party_type", "Party type|نوع الطرف", "Link"), ("party_name", "Party|الطرف", "Link"))
DEFAULTS = {
	"Purchase Invoice": (
		"Supplier Invoice|Invoice No|رقم الفاتورة|فاتورة شراء",
		(
			SUPPLIER,
			("supplier_tax_id", TAX_ID, "Digits"),
			("bill_no", "Invoice No|Invoice Number|Invoice #|Bill No|رقم الفاتورة", "Digits"),
			("bill_date", "Invoice Date|Bill Date|تاريخ الفاتورة", "Date"),
			("purchase_order", "PO No|Purchase Order|أمر الشراء", "Link"),
			("purchase_receipt", "Purchase Receipt|إيصال الشراء", "Link"),
			CURRENCY,
			*TOTALS,
		),
	),
	"Purchase Receipt": (
		"Delivery Note|إذن تسليم",
		(SUPPLIER, ("supplier_delivery_note", "Delivery Note|رقم إذن التسليم", "Text")),
	),
	"Supplier Quotation": (
		"Supplier Quotation|عرض سعر المورد",
		(SUPPLIER, ("valid_till", "Valid till|صالح حتى", "Date"), CURRENCY, *TOTALS),
	),
	"Sales Order": (
		"Customer Order|أمر بيع",
		(
			("customer", "Customer|العميل", "Link"),
			("po_no", "PO No|Purchase Order|رقم الطلب", "Text"),
			("po_date", "PO Date|تاريخ الطلب", "Date"),
			("delivery_date", "Delivery Date|تاريخ التسليم", "Date"),
			CURRENCY,
			*TOTALS,
		),
	),
	"Quotation": (
		"Request for Quotation|طلب عرض سعر",
		(
			("quotation_to", "Quotation to|نوع العميل", "Link"),
			("party_name", "Customer|العميل", "Link"),
			CURRENCY,
			*TOTALS,
		),
	),
	"Supplier": (
		"Supplier Registration|تسجيل مورد",
		(("supplier_name", "Supplier|Company Name|اسم المورد", "Text"), ("tax_id", TAX_ID, "Digits")),
	),
	"Customer": (
		"Customer Registration|تسجيل عميل",
		(
			("customer_name", "Customer|Company Name|اسم العميل", "Text"),
			("tax_id", TAX_ID, "Digits"),
			("customer_group", "Customer Group|مجموعة العملاء", "Link"),
			("territory", "Territory|المنطقة", "Link"),
		),
	),
	"Employee": (
		"Passport|جواز السفر",
		(
			("first_name", "First name|الاسم الأول", "Text"),
			("last_name", "Last name|اسم العائلة", "Text"),
			("date_of_birth", "Date of birth|تاريخ الميلاد", "Date"),
			("passport_number", "Passport No|رقم الجواز", "Text"),
			("gender", "Gender|الجنس", "Link"),
			("date_of_joining", "Joining date|تاريخ التعيين", "Date"),
		),
	),
	"Expense Claim": ("Expense Receipt|إيصال مصروف", (("employee", "Employee|الموظف", "Link"),)),
	"Payment Entry": (
		"Payment Receipt|إيصال دفع",
		(
			("reference_no", "Reference No|رقم المرجع", "Text"),
			("reference_date", "Reference Date|تاريخ المرجع", "Date"),
			("paid_amount", "Amount|المبلغ", "Number"),
		),
	),
	"Bank Transaction": (
		"Bank Statement|كشف حساب",
		(
			("date", "Date|التاريخ", "Date"),
			("description", "Description|الوصف", "Text"),
			("reference_number", "Reference|المرجع", "Text"),
			("deposit", "Deposit|إيداع", "Number"),
			("withdrawal", "Withdrawal|سحب", "Number"),
			CURRENCY,
		),
	),
	"Contract": (
		"Contract|عقد",
		(
			*PARTY,
			("start_date", "Start date|تاريخ البداية", "Date"),
			("end_date", "End date|تاريخ النهاية", "Date"),
			("contract_terms", "Terms|الشروط", "Text"),
		),
	),
}
EXPENSES = (
	("expense_date", "Date|التاريخ", "Date"),
	("expense_type", "Expense type|نوع المصروف", "Link"),
	("description", "Description|الوصف", "Text"),
	("amount", "Amount|المبلغ", "Number"),
)
REFERENCES = {
	"purchase_order": "Purchase Order",
	"purchase_receipt": "Purchase Receipt",
	"supplier_tax_id": None,
}
WRITABLE = {
	"Data",
	"Small Text",
	"Text",
	"Long Text",
	"Text Editor",
	"Int",
	"Float",
	"Currency",
	"Percent",
	"Date",
	"Link",
	"Dynamic Link",
	"Select",
	"Phone",
}


def seed_profiles() -> None:
	"""Leave customized profiles and optional apps alone."""
	for target, (keywords, fields) in DEFAULTS.items():
		if not frappe.db.exists("DocType", target) or frappe.db.exists("OCR Profile", target):
			continue
		profile = frappe.new_doc("OCR Profile")
		table = (
			"items"
			if frappe.get_meta(target).get_field("items")
			else "expenses"
			if target == "Expense Claim"
			else ""
		)
		profile.update(
			dict(
				profile_name=target,
				enabled=1,
				target_doctype=target,
				keywords=keywords,
				mode="markdown" if table else "as-written",
				allow_create=1,
				allow_update=1,
				extract_tables=int(bool(table)),
			)
		)
		_add_fields(profile, fields)
		if table:
			_add_fields(profile, EXPENSES if table == "expenses" else LINES, table)
		profile.insert(ignore_permissions=True)


def _add_fields(profile, fields, table=""):
	for key, labels, conversion in fields:
		required = key in ("item_code", "qty", "expense_type") or (table == "expenses" and key == "amount")
		profile.append(
			"mappings",
			dict(
				source_labels=labels,
				target_field=key,
				conversion=conversion,
				table_field=table,
				required=int(required),
			),
		)


def validate_profile(doc: Document) -> None:
	if not doc.target_doctype:
		if doc.mappings:
			frappe.throw(_("Choose a target DocType for field mappings."))
		return
	meta = frappe.get_meta(doc.target_doctype)
	if meta.istable or meta.issingle or meta.is_virtual:
		frappe.throw(_("Select a stored document as the OCR target."))
	seen = set()
	for mapping in doc.mappings:
		key = (mapping.table_field or "", mapping.target_field)
		if key in seen or not any(label.strip() for label in mapping.source_labels.split("|")):
			frappe.throw(
				_("Use a unique field and at least one source label in row {0}.").format(mapping.idx)
			)
		seen.add(key)
		df = resolve_field(meta, mapping)
		if df is None:
			if mapping.conversion == "Compare":
				frappe.throw(_("Purchase references cannot be compared as numbers."))
			continue
		if mapping.conversion == "Compare":
			if df.fieldtype not in ("Int", "Float", "Currency", "Percent"):
				frappe.throw(_("Only numeric fields support comparison."))
		elif df.read_only or df.hidden or df.fieldtype not in WRITABLE or df.is_virtual:
			frappe.throw(_("Field {0} cannot receive OCR values.").format(df.fieldname))


def resolve_field(meta: Document, mapping: Document) -> Document | None:
	if mapping.table_field:
		table = meta.get_field(mapping.table_field)
		if not table or table.fieldtype != "Table" or table.hidden or table.read_only:
			frappe.throw(_("Select a writable child table."))
		meta = frappe.get_meta(table.options)
	elif meta.name == "Purchase Invoice" and mapping.target_field in REFERENCES:
		return None
	df = meta.get_field(mapping.target_field)
	if not df:
		frappe.throw(_("Unknown field {0} on {1}.").format(mapping.target_field, meta.name))
	return df
