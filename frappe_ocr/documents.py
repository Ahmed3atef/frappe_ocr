"""Inspect private inputs, select pages, and render or transcribe one page at a time.

The range and region parsers validate user selections. The PDF reader can use
embedded text. Preprocessing operates on an in-memory copy of the source.
"""

import math
from pathlib import Path

import frappe
import pypdfium2 as pdfium
from frappe import _
from frappe.model.document import Document
from PIL import Image, ImageChops, ImageFilter, ImageOps

from frappe_ocr.engine import resolve
from frappe_ocr.engine.geometry import correct

FORMATS = {
	"png": "PNG",
	"jpg": "JPEG",
	"jpeg": "JPEG",
	"webp": "WEBP",
	"tiff": "TIFF",
	"tif": "TIFF",
	"pdf": "PDF",
}


def path_for(file: Document, config: Document) -> Path:
	path = Path(file.get_full_path()).resolve()
	root = Path(frappe.get_site_path("private", "files")).resolve()
	if not path.is_relative_to(root) or path.suffix[1:].lower() not in FORMATS:
		frappe.throw(_("Select a private PDF, PNG, JPEG, TIFF or WebP file."))
	if not 0 < path.stat().st_size <= config.maximum_file_size * 1024**2:
		frappe.throw(_("The file is empty or exceeds the OCR size limit."))
	return path


def select_pages(selection: str | None, count: int, limit: int) -> list[int]:
	if not 1 <= count <= limit:
		frappe.throw(_("The document must have between 1 and {0} pages.").format(limit))
	if not selection:
		return list(range(1, count + 1))
	pages = set()
	for part in selection.split(","):
		bounds = [x.strip() for x in part.split("-")]
		if len(bounds) > 2 or not all(x.isdecimal() and len(x) <= 5 for x in bounds):
			frappe.throw(_("Use page numbers or ranges such as 1,3-5."))
		start, end = int(bounds[0]), int(bounds[-1])
		if not 1 <= start <= end <= count:
			frappe.throw(_("The page range is outside this document."))
		pages.update(range(start, end + 1))
	return sorted(pages)


def validate_region(region: list | None) -> None:
	if region is None:
		return
	if (
		len(region) != 4
		or not all(type(x) in (float, int) for x in region)
		or not (0 <= region[0] < region[2] <= 1 and 0 <= region[1] < region[3] <= 1)
	):
		frappe.throw(_("Select a valid rectangular region."))


def _check_size(width, height, config):
	if width < 1 or height < 1 or width * height > config.maximum_megapixels * 1_000_000:
		frappe.throw(_("The page exceeds the image limit. Lower the resolution or resize the file."))


def inspect_file(path: Path, selection: str | None, config: Document) -> list[int]:
	if path.suffix.lower() == ".pdf":
		with pdfium.PdfDocument(path) as pdf:
			return select_pages(selection, len(pdf), config.maximum_pages)
	with Image.open(path, formats=[FORMATS[path.suffix[1:].lower()]]) as im:
		_check_size(*im.size, config)
		return select_pages(selection, getattr(im, "n_frames", 1), config.maximum_pages)


def _pdf_page(path, number, config, allow_text):
	with pdfium.PdfDocument(path) as pdf:
		page = pdf[number - 1]
		if allow_text:
			text = page.get_textpage().get_text_range().strip()
			if len(text) >= 12 and "\ufffd" not in text and any(c.isalpha() for c in text):
				return text
		scale = config.image_resolution / 72
		_check_size(*(math.ceil(s * scale) for s in page.get_size()), config)
		return page.render(scale=scale).to_pil().copy()


def _preprocess(image, config, region):
	if config.auto_rotate:
		image = ImageOps.exif_transpose(image)
	if image.mode in ("RGBA", "LA") or "transparency" in image.info:
		rgba = image.convert("RGBA")
		image = Image.new("RGB", rgba.size, "white")
		image.paste(rgba, mask=rgba.getchannel("A"))
	image = image.convert("RGB")
	if region:
		image = image.crop(tuple(round(f * s) for f, s in zip(region, image.size * 2, strict=True)))
		_check_size(*image.size, config)
	if config.deskew or config.correct_perspective:
		image = correct(image, deskew=bool(config.deskew), perspective=bool(config.correct_perspective))
	if config.reduce_noise:
		image = image.filter(ImageFilter.MedianFilter(3))
	if config.enhance_contrast:
		image = ImageOps.autocontrast(image)
	if config.trim_borders:
		box = ImageChops.invert(image.convert("L")).point(lambda x: 255 if x > 50 else 0).getbbox()
		if box:
			image = ImageOps.expand(image.crop(box), border=10, fill="white")
	return image


def load_page(
	path: Path, job: Document, config: Document, number: int, render: bool = False
) -> Image.Image | str:
	if path.suffix.lower() == ".pdf":
		allow_text = config.extract_pdf_text and not (
			job.force_ocr or job.region or render or job.mode != "as-written"
		)
		image = _pdf_page(path, number, config, allow_text)
		if isinstance(image, str):
			return image
	else:
		with Image.open(path, formats=[FORMATS[path.suffix[1:].lower()]]) as im:
			im.seek(number - 1)
			_check_size(*im.size, config)
			image = im.copy()
	return _preprocess(image, config, frappe.parse_json(job.region) if job.region else None)


def transcribe(path: Path, job: Document, config: Document, number: int) -> tuple[str, str]:
	reader = resolve(config, job.engine, job.mode)
	page = load_page(path, job, config, number)
	if isinstance(page, str):
		return page, "PDF"
	result = reader.read_page(page, mode=job.mode)
	if result["failed"]:
		frappe.throw(_("{0} could not read this page. Check the scan and retry.").format(job.engine))
	return result["text"], job.engine
