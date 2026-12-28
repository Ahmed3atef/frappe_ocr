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
	found = headers(pages, fields)
	rows = []
	for mapping in fields:
		choices = found[mapping.target_field]
		value, (number, source) = next(iter(choices.items()), ("", (0, "")))
		row = _review_row(mapping, value, number, source)
		if len(choices) > 1:
			row.update(
				validation_status="Ambiguous",
				extracted_value="",
				source_text="\n".join(f"{p}: {line}" for p, line in choices.values()),
				warning=_("Enter the correct value from the page."),
			)
		rows.append(row)
	if profile.extract_tables:
		for table, mappings in groups.items():
			data = table_rows(pages, mappings)
			if not data and table == "expenses":
				values = headers(pages, mappings)
				data = [
					(
						1,
						"",
						{key: next(iter(matches)) for key, matches in values.items() if len(matches) == 1},
					)
				]
			for idx, (number, source, values) in enumerate(data, 1):
				for mapping in mappings:
					rows.append(
						_review_row(mapping, values.get(mapping.target_field, ""), number, source, idx)
					)
	match_links(profile, rows, job.reference_name)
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
