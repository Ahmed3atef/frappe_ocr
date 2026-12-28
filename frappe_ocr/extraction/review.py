"""Prepare review rows and mark ambiguous or invalid evidence before matching links.

The header parser collects variants across pages. The table parser assigns
document-wide row numbers. Value preparation never edits the source text.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ocr.extraction.fields import headers, parse_page, table_rows
from frappe_ocr.extraction.normalization import normalize
from frappe_ocr.integrations.matching import match_links


def extract(job: Document, profile: Document) -> list[dict]:
	if not profile or not profile.target_doctype:
		return []
	pages = [parse_page(page) for page in job.pages]
	groups = defaultdict(list)
	for mapping in profile.mappings:
		groups[mapping.table_field or ""].append(mapping)
	fields = groups.pop("", [])
	receipt_fields = groups.get("expenses", []) if profile.extract_tables else []
	labels = [*fields, *receipt_fields]
	rows = _labeled_rows(fields, headers(pages, labels))
	if profile.extract_tables:
		for table, mappings in groups.items():
			rows.extend(_table_rows(pages, table, mappings, labels))
	match_links(profile, rows, job.reference_name)
	return rows


def _table_rows(pages, table, mappings, labels):
	rows = []
	index = 0
	for page in pages:
		data = table_rows([page], mappings)
		if table == "expenses" and not data:
			found = headers([page], labels)
			if any(found[m.target_field] for m in mappings):
				index += 1
				rows.extend(_labeled_rows(mappings, found, index, page[0]))
		for number, source, values in data:
			index += 1
			for mapping in mappings:
				rows.append(_review_row(mapping, values.get(mapping.target_field, ""), number, source, index))
	if table == "expenses" and not rows and pages:
		return _labeled_rows(mappings, headers([], mappings), 1, pages[0][0])
	return rows


def _labeled_rows(fields, found, index=0, page=0):
	rows = []
	for mapping in fields:
		choices = found[mapping.target_field]
		value, (number, source) = next(iter(choices.items()), ("", (page, "")))
		row = _review_row(mapping, value, number, source, index)
		if len(choices) > 1:
			row.update(
				validation_status="Ambiguous",
				extracted_value="",
				source_text="\n".join(f"{p}: {line}" for p, line in choices.values()),
				warning=_("Enter the correct value from the page."),
			)
		rows.append(row)
	return rows


def _review_row(mapping, value, number, source, index=0):
	status, warning = "Review", ""
	if not value:
		status = "Missing"
		if mapping.required:
			warning = _("Required value missing.")
	elif mapping.conversion == "Compare":
		status = "Check total"
	try:
		normalized = normalize(value, mapping.conversion) if value else ""
	except ValueError:
		status, warning, normalized = (
			"Invalid",
			_("Check the value or enter a date in YYYY-MM-DD format."),
			value,
		)
	return dict(
		page_number=number,
		source_text=source,
		target_field=mapping.target_field,
		table_field=mapping.table_field or "",
		row_number=index,
		extracted_value=normalized,
		approved=0,
		validation_status=status,
		warning=warning,
	)
