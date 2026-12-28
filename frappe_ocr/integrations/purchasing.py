"""Create linked invoices with ERPNext and reconcile reviewed item lines.

The mapper locks the selected order or receipt. The row matcher preserves
source links, supports partial quantities and rejects ambiguous repeated items.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


def linked_invoice(job: Document, values: dict) -> Document | None:
	order = values.pop("purchase_order", None)
	receipt = values.pop("purchase_receipt", None)
	if not order and not receipt:
		return None
	if job.reference_name or (order and receipt):
		frappe.throw(_("Select one order or receipt when creating a new invoice."))
	if order:
		from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_invoice

		doctype = "Purchase Order"
	else:
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

		doctype = "Purchase Receipt"
	source = frappe.get_doc(doctype, order or receipt, for_update=True)
	source.check_permission("read")
	if source.docstatus != 1 or source.status in ("Closed", "On Hold"):
		frappe.throw(_("Select an open submitted order or receipt."))
	for key, value in (
		("supplier", values.get("supplier")),
		("company", job.company),
		("currency", values.get("currency")),
	):
		if value and source.get(key) != value:
			frappe.throw(_("The {0} differs from the source document.").format(key))
	return make_purchase_invoice(source.name)


def reconcile_items(doc: Document, items: list[dict], linked: bool) -> list[Document]:
	"""Never replace a source link or add a second line for an existing item."""
	available = list(doc.get("items"))
	matched = []
	for values in items:
		candidates = [row for row in available if row.item_code == values.get("item_code")]
		if len(candidates) > 1 or (linked and not candidates):
			frappe.throw(_("Each reviewed item must match one eligible line."))
		if candidates:
			row = candidates[0]
			if row in matched:
				frappe.throw(_("An item line cannot be matched twice."))
			if linked:
				if "qty" in values and not 0 < values["qty"] <= row.qty:
					frappe.throw(_("Invoice quantity exceeds the available quantity or is not positive."))
				if "uom" in values and values["uom"] != row.uom:
					frappe.throw(_("The invoice unit must match the source unit."))
				if "rate" in values and flt(values["rate"], row.precision("rate")) != flt(
					row.rate, row.precision("rate")
				):
					frappe.throw(_("Resolve the rate difference before applying OCR."))
		else:
			row = doc.append("items", {})
		matched.append(row)
	if linked:
		doc.set("items", matched)
	return matched


def check_supplier(doc: Document, tax_id: str | None) -> None:
	if tax_id:
		supplier = frappe.get_doc("Supplier", doc.supplier)
		supplier.check_permission("read")
		if not supplier.has_permlevel_access_to("tax_id") or supplier.tax_id != tax_id:
			frappe.throw(_("The supplier tax ID does not match."))
