"""Resolve OCR link candidates against records the reviewer can read.

The matcher uses tax IDs, item references, record names and approved aliases.
Item references are loaded in batches. Duplicate invoice checks are advisory
during review. ERPNext enforces Accounts Settings when the draft is saved.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ocr.integrations.profiles import REFERENCES, resolve_field


def match_links(profile: Document, rows: list[dict], reference: str | None) -> None:
	meta = frappe.get_meta(profile.target_doctype)
	mappings = {(m.table_field or "", m.target_field): m for m in profile.mappings}
	header = {r["target_field"]: r for r in rows if not r["table_field"]}
	items = []
	for row in rows:
		field = row["target_field"]
		mapping = mappings[row["table_field"], field]
		df = resolve_field(meta, mapping)
		if df and df.fieldtype != "Link":
			continue
		doctype = df.options if df else REFERENCES.get(field)
		if not doctype or row["validation_status"] in ("Invalid", "Ambiguous"):
			continue
		tax = header.get("supplier_tax_id") if doctype == "Supplier" else None
		value = row["extracted_value"]
		if not value and not (tax and tax["extracted_value"]):
			continue
		if not frappe.has_permission(doctype, "read"):
			row.update(validation_status="Review", warning=_("Link requires review."))
			continue
		if doctype == "Item":
			items.append(row)
			continue
		if tax and tax["extracted_value"]:
			names = _matches(doctype, {"tax_id": tax["extracted_value"]})
			if not value:
				row.update(page_number=tax["page_number"], source_text=tax["source_text"])
		else:
			names = _resolve(profile.name, doctype, value)
		_mark(row, names)
	supplier = header.get("supplier")
	name = supplier["extracted_value"] if supplier and supplier["validation_status"] == "Matched" else None
	if items:
		_match_items(profile.name, items, name)
	if profile.target_doctype == "Purchase Invoice" and name and header.get("bill_no"):
		_check_duplicate(header["bill_no"], name, reference)


def _mark(row, names):
	if len(names) == 1:
		row.update(extracted_value=next(iter(names)), validation_status="Matched", warning="")
	elif names:
		row.update(validation_status="Ambiguous", warning=_("More than one accessible record matches."))
	else:
		row.update(validation_status="Invalid", warning=_("No unique match. Enter an existing record name."))


def _check_duplicate(row, supplier, reference):
	if not row["extracted_value"] or not frappe.has_permission("Purchase Invoice", "read"):
		return
	filters = {"supplier": supplier, "bill_no": row["extracted_value"], "docstatus": ["!=", 2]}
	if reference:
		filters["name"] = ["!=", reference]
	if _matches("Purchase Invoice", filters):
		row.update(
			validation_status="Review", warning=_("Another invoice has this supplier and invoice number.")
		)


def _match_items(profile, rows, supplier):
	values = list({row["extracted_value"] for row in rows})
	codes, names, parts, barcodes, aliases = (defaultdict(set) for _ in range(5))
	if supplier:
		for item in frappe.get_list(
			"Item",
			fields=["name", "`tabItem Supplier`.supplier_part_no as part"],
			filters=[
				["Item Supplier", "supplier", "=", supplier],
				["Item Supplier", "supplier_part_no", "in", values],
			],
			limit_page_length=0,
		):
			parts[item.part.casefold()].add(item.name)
	for item in frappe.get_list(
		"Item",
		fields=["name", "item_name"],
		or_filters={"name": ["in", values], "item_name": ["in", values]},
		limit_page_length=0,
	):
		codes[item.name.casefold()].add(item.name)
		if item.get("item_name"):
			names[item.item_name.casefold()].add(item.name)
	for item in frappe.get_list(
		"Item",
		fields=["name", "`tabItem Barcode`.barcode as barcode"],
		filters=[["Item Barcode", "barcode", "in", values]],
		limit_page_length=0,
	):
		barcodes[item.barcode.casefold()].add(item.name)
	candidates = frappe.get_all(
		"OCR Alias",
		filters={"profile": profile, "link_doctype": "Item", "source_value": ["in", values]},
		fields=["source_value", "link_name"],
	)
	if candidates:
		allowed = set(
			frappe.get_list(
				"Item",
				filters={"name": ["in", [c.link_name for c in candidates]]},
				pluck="name",
				limit_page_length=0,
			)
		)
		for candidate in candidates:
			if candidate.link_name in allowed:
				aliases[candidate.source_value.casefold()].add(candidate.link_name)
	for row in rows:
		key = row["extracted_value"].casefold()
		_mark(row, parts[key] or codes[key] or barcodes[key] or names[key] or aliases[key])


def _resolve(profile, doctype, value):
	names = _matches(doctype, {"name": value})
	if names:
		return names
	title = frappe.get_meta(doctype).title_field
	if title and title != "name":
		names = _matches(doctype, {title: value})
		if names:
			return names
	aliases = frappe.get_all(
		"OCR Alias",
		filters={"profile": profile, "link_doctype": doctype, "source_value": value},
		pluck="link_name",
	)
	return _matches(doctype, {"name": ["in", aliases]}) if aliases else []


def _matches(doctype, filters):
	return frappe.get_list(
		doctype, filters=filters, pluck="name", distinct=True, limit_page_length=2, order_by="name"
	)
