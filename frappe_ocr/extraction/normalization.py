"""Normalize digits, strict amounts, dates and currencies while keeping the original OCR text separate."""

import re
from datetime import date

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
CURRENCIES = {"ج.م": "EGP", "جنيه مصري": "EGP", "ر.س": "SAR", "د.إ": "AED", "€": "EUR"}


def normalize(value: str, conversion: str) -> str:
	value = value.strip()
	if conversion == "Currency":
		return CURRENCIES.get(value, value.upper())
	if conversion in ("Text", "Link"):
		return value
	value = value.translate(DIGITS)
	if conversion in ("Number", "Compare"):
		value = value.replace("٬", ",").replace("\u066b", ".")
		if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", value):
			raise ValueError
		return value.replace(",", "")
	if conversion == "Date":
		return _date(value)
	return value


def _date(value):
	parts = re.split(r"[-/.]", value)
	if len(parts) != 3 or not all(part.isdecimal() for part in parts):
		raise ValueError
	if len(parts[0]) == 4:
		year, month, day = map(int, parts)
	elif len(parts[2]) == 4:
		day, month, year = map(int, parts)
		if day <= 12 and month <= 12 and day != month:
			raise ValueError
		if month > 12:
			day, month = month, day
	else:
		raise ValueError
	return date(year, month, day).isoformat()
