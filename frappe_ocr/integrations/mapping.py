"""Apply only approved values from the current profile to a permitted draft.

The review reader converts and groups validated values. Target selection checks
permissions and versions. Field assignment checks links and permissions. Total
checks run after Frappe calculates the draft within the caller's savepoint.
"""

from collections import defaultdict
from math import isfinite

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_datetime

from frappe_ocr.extraction.normalization import normalize
from frappe_ocr.extraction.review import extract
from frappe_ocr.integrations.profiles import resolve_field, seed_profiles, validate_profile
from frappe_ocr.integrations.purchasing import check_supplier, linked_invoice, reconcile_items


def apply(job: Document, profile: Document) -> Document:
	if not profile or not profile.enabled or not profile.target_doctype or job.profile != profile.name:
		frappe.throw(_("Select an enabled OCR profile with a target."))
	profile.check_permission("read")
	validate_profile(profile)
	values, comparisons = _reviewed_values(job, profile)
	header = values.pop(("", 0), {})
	doc, linked = _target(job, profile, header)
	tax_id = header.pop("supplier_tax_id", None) if doc.doctype == "Purchase Invoice" else None
	company = doc.meta.get_field("company")
	if (
		doc.is_new()
		and job.company
		and company
		and company.fieldtype == "Link"
		and company.options == "Company"
	):
		if not company.hidden and not company.read_only:
			header["company"] = job.company
	if doc.doctype == "Purchase Invoice" and not (header.get("supplier") or doc.supplier):
		frappe.throw(_("Select a supplier or an eligible purchase document."))
	_assign(doc, header)
	if doc.doctype == "Purchase Invoice":
		check_supplier(doc, tax_id)
	targets = {("", 0): doc}
	tables = defaultdict(dict)
	for (table, index), row in values.items():
		tables[table][index] = row
	for table, rows in tables.items():
		_check_permission(doc, table, "write")
		if table == "items" and frappe.get_meta(doc.meta.get_field(table).options).has_field("item_code"):
			selected = reconcile_items(doc, list(rows.values()), linked)
		else:
			selected = [_child_row(doc, table, idx) for idx in rows]
		for (idx, fields), row in zip(rows.items(), selected, strict=True):
			_assign(row, fields)
			targets[table, idx] = row
	doc.save()
	doc.check_permission("read")
	for key, field, expected in comparisons:
		_compare(targets[key], field, expected)
	return doc


def _target(job, profile, header):
	doctype = profile.target_doctype
	if job.reference_name:
		if job.reference_doctype != doctype or not profile.allow_update:
			frappe.throw(_("This profile cannot update this document."), frappe.PermissionError)
		doc = frappe.get_doc(doctype, job.reference_name, for_update=True)
		doc.check_permission("read")
		doc.check_permission("write")
		if doc.docstatus != 0:
			frappe.throw(_("Only drafts can receive OCR values."))
		if not job.reference_modified or get_datetime(job.reference_modified) != get_datetime(doc.modified):
			frappe.throw(_("The draft has changed. Start a new scan."), frappe.TimestampMismatchError)
		if doctype == "Purchase Invoice" and (header.get("purchase_order") or header.get("purchase_receipt")):
			frappe.throw(_("Order and receipt mapping requires a new invoice."))
		return doc, False
	if not profile.allow_create:
		frappe.throw(_("This OCR profile cannot create documents."), frappe.PermissionError)
	frappe.has_permission(doctype, "create", throw=True)
	mapped = linked_invoice(job, header) if doctype == "Purchase Invoice" else None
	return mapped or frappe.new_doc(doctype), bool(mapped)


def _reviewed_values(job, profile):
	mappings = {(m.table_field or "", m.target_field): m for m in profile.mappings}
	values, comparisons = defaultdict(dict), []
	meta = frappe.get_meta(profile.target_doctype)
	for row in job.review_values:
		table, field = row.table_field or "", row.target_field
		key = (table, row.row_number or 0)
		mapping = mappings.get((table, field))
		if not mapping or bool(table) != bool(key[1]) or key[1] < 0:
			frappe.throw(_("The OCR mapping changed. Extract the values again."))
		value = (row.corrected_value or row.extracted_value or "").strip()
		if mapping.conversion == "Compare":
			if value:
				comparisons.append((key, field, _convert(mapping, value, meta)))
			elif row.validation_status == "Ambiguous":
				frappe.throw(_("Resolve the conflicting totals before applying OCR."))
		elif row.approved and value:
			values[key][field] = _convert(mapping, value, meta)
	if not values:
		frappe.throw(_("Approve at least one value."))
	for (table, field), mapping in mappings.items():
		if not mapping.required:
			continue
		candidates = {
			(row.table_field or "", row.row_number or 0)
			for row in job.review_values
			if (row.table_field or "") == table
		}
		if not table:
			candidates.add(("", 0))
		available = (
			{key for key, name, _value in comparisons if name == field}
			if mapping.conversion == "Compare"
			else {key for key, data in values.items() if field in data}
		)
		if candidates - available:
			frappe.throw(_("Approve a value for {0}.").format(field))
	for key, field, _value in comparisons:
		if key[0] and key not in values:
			frappe.throw(_("Review the item in row {0} before checking {1}.").format(key[1], field))
	return values, comparisons


def _convert(mapping, value, meta):
	df = resolve_field(meta, mapping)
	conversion = mapping.conversion
	if df and df.fieldtype in ("Currency", "Float", "Int", "Percent"):
		conversion = "Number"
	if df and df.fieldtype == "Date":
		conversion = "Date"
	try:
		value = normalize(value, conversion)
		if conversion in ("Compare", "Number"):
			if df and df.fieldtype == "Int":
				return int(value)
			number = float(value)
			if not isfinite(number):
				raise ValueError
			return number
	except ValueError:
		frappe.throw(_("Check the value of {0}.").format(mapping.target_field))
	return value


def _child_row(doc, table, idx):
	if idx <= len(doc.get(table)):
		return doc.get(table)[idx - 1]
	return doc.append(table, {})


def _assign(doc, fields):
	for field, value in fields.items():
		df = doc.meta.get_field(field)
		_check_permission(doc, field, "write")
		if df.fieldtype in ("Link", "Dynamic Link"):
			doctype = df.options if df.fieldtype == "Link" else fields.get(df.options) or doc.get(df.options)
			if not doctype or not frappe.has_permission(doctype, "read", doc=value):
				frappe.throw(_("Choose an accessible record for {0}.").format(field), frappe.PermissionError)
		doc.set(field, value)


def _check_permission(doc, field, action):
	if not doc.has_permlevel_access_to(field, permission_type=action):
		frappe.throw(_("You cannot access {0}.").format(field), frappe.PermissionError)


def _compare(doc, field, expected):
	_check_permission(doc, field, "read")
	precision = doc.precision(field)
	actual = doc.get(field)
	if actual is None or flt(expected, precision) != flt(actual, precision):
		frappe.throw(
			_("The scanned {0} ({1}) differs from the calculated value ({2}).").format(
				field, expected, actual
			)
		)
