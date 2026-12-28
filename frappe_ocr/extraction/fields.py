"""Find labeled fields and align HTML and Markdown table cells using profile labels.

Page parsing retains the original source text and page number. Header selection
collects competing values for review. Row extraction keeps each table row separate.
"""

import re

from bs4 import BeautifulSoup


def parse_page(page: object) -> tuple:
	text = page.corrected_text or page.raw_text or ""
	tables = []
	if "<table" in text.lower():
		soup = BeautifulSoup(text, "html.parser")
		for table in soup.find_all("table"):
			tables.append(
				[
					[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
					for tr in table.find_all("tr")
				]
			)
			table.decompose()
		text = soup.get_text()
	lines, rows = [], []
	for line in [*text.splitlines(), ""]:
		line = line.strip()
		if line.count("|") >= 2:
			# Waraqa escapes a leading decimal as Markdown list punctuation.
			cells = [
				re.sub(r"^([0-9]+)\\\.([0-9]+)$", r"\1.\2", cell.strip())
				for cell in line.strip("|").split("|")
			]
			if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
				rows.append(cells)
			continue
		if rows:
			tables.append(rows)
			rows = []
		if line:
			lines.append(line.replace("**", "").lstrip("# "))
	for table in tables:
		for row in table:
			if len(row) >= 2 and not any(row[1:-1]):
				lines.extend((f"{row[0]}: {row[-1]}", f"{row[-1]}: {row[0]}"))
	return page.page_number, lines, tables


def headers(pages: list, mappings: list) -> dict:
	"""Nuqta can flatten several labeled fields onto one line."""
	labels = {label: m.target_field for m in mappings for label in _labels(m)}
	values = {m.target_field: {} for m in mappings}
	if not labels:
		return values
	names = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
	pattern = re.compile(rf"(?<!\S)({names})(?=\s|[:\uff1a=]|$)", re.I)
	for number, lines, _ in pages:
		for line in lines:
			# A trailing label can be part of a name such as "Demo Customer Group".
			matches = [match for match in pattern.finditer(line) if match.end() < len(line)]
			for i, match in enumerate(matches):
				end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
				value = line[match.end() : end].lstrip(" :=\uff1a").strip()
				if value:
					field = labels[match[1].casefold()]
					values[field].setdefault(value, (number, line[match.start() : end].strip()))
	return values


def table_rows(pages: list, mappings: list) -> list:
	rows = []
	labels = {label: m.target_field for m in mappings for label in _labels(m)}
	for number, _, tables in pages:
		for table in tables:
			if not table:
				continue
			keys = [labels.get(col.strip().casefold()) for col in table[0]]
			# Vertical label/value receipts are already available as labeled lines.
			if len(keys) == 2 and keys.count(None) == 1:
				column = 0 if keys[0] else 1
				if any(len(row) == 2 and row[column].strip().casefold() in labels for row in table[1:]):
					continue
			if not any(keys) or ("item_code" in labels.values() and "item_code" not in keys):
				continue
			for cells in table[1:]:
				if not any(cells):
					continue
				values = {}
				for key, cell in zip(keys, cells, strict=False):
					if key and cell and key not in values:
						values[key] = cell
				if _is_summary(cells, values):
					continue
				rows.append((number, " | ".join(cells), values))
	return rows


def _labels(mapping):
	return [s.strip().casefold() for s in mapping.source_labels.split("|") if s.strip()]


def _is_summary(cells, values):
	summary = {"vat", "tax", "total", "subtotal", "grand total", "الإجمالي", "الضريبة", "المجموع"}
	return "item_code" in values and not values.get("qty") and any(c.casefold() in summary for c in cells)
