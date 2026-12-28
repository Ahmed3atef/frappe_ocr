"""Align scanned images and produce searchable single-column PDFs.

correct applies the requested deskew and perspective corrections. _flatten
rectifies a detected paper outline. searchable_pdf pairs each page with its
reviewed transcript. _draw_page aligns invisible text with Nuqta line boxes.
"""

from collections.abc import Iterable
from io import BytesIO

import cv2
import frappe
import numpy as np
from bidi import get_display
from frappe import _
from nuqta.layout import PDF_DPI, segment_lines, segment_page
from PIL import Image, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONT = "OCRDejaVuSans"


def correct(image: Image.Image, deskew: bool, perspective: bool) -> Image.Image:
	if perspective:
		image = _flatten(image)
	if deskew:
		layout = segment_page(image)
		if layout.angle:
			image = Image.fromarray(
				cv2.warpAffine(
					np.asarray(image.convert("RGB")), layout.matrix, image.size, borderValue=(255, 255, 255)
				)
			)
	return image


def _flatten(image):
	# Only rectify a large convex sheet against a darker background.
	gray = np.asarray(image.convert("L"))
	_, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
	contours, _hierarchy = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
	if not contours:
		return image
	contour = max(contours, key=cv2.contourArea)
	quad = cv2.approxPolyDP(contour, cv2.arcLength(contour, True) * 0.02, True)
	fraction = cv2.contourArea(quad) / gray.size
	if len(quad) != 4 or not cv2.isContourConvex(quad) or not 0.35 <= fraction < 0.99:
		return image
	points = quad.reshape(4, 2).astype(np.float32)
	if cv2.contourArea(points, oriented=True) < 0:
		points = points[::-1]
	points = np.roll(points, -points.sum(axis=1).argmin(), axis=0)
	lengths = np.linalg.norm(points - np.roll(points, -1, axis=0), axis=1)
	width, height = int(max(lengths[::2])), int(max(lengths[1::2]))
	# Keep the corrected page within the input pixel budget.
	scale = min(1.0, (gray.size / (width * height)) ** 0.5)
	width, height = round(width * scale), round(height * scale)
	corners = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
	matrix = cv2.getPerspectiveTransform(points, corners)
	return Image.fromarray(cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, (width, height)))


def searchable_pdf(images: Iterable[Image.Image], texts: Iterable[str], dpi: int = PDF_DPI) -> bytes:
	try:
		font = ImageFont.truetype("DejaVuSans.ttf", 12)
	except OSError as exc:
		raise frappe.ValidationError(_("Install the DejaVu Sans font to export searchable PDFs.")) from exc
	pdfmetrics.registerFont(TTFont(FONT, font.path))
	output = BytesIO()
	pdf = Canvas(output)
	for index, (image, text) in enumerate(zip(images, texts, strict=True), start=1):
		_draw_page(pdf, index, image, text, 72 / dpi)
	pdf.save()
	return output.getvalue()


def _draw_page(pdf, index, image, text, scale):
	boxes = segment_lines(image)
	lines = [line.strip() for line in text.splitlines() if line.strip()]
	if len(boxes) != len(lines) or not lines:
		frappe.throw(
			_(
				"Page {0} needs one reviewed line per detected text line ({1}). Use a single-column scan."
			).format(index, len(boxes))
		)

	width, height = image.width * scale, image.height * scale
	pdf.setPageSize((width, height))
	pdf.drawImage(ImageReader(image), 0, 0, width, height)
	for line, box in zip(lines, boxes, strict=True):
		x0, y0, x1, y1 = box.bbox
		size = (y1 - y0) * scale
		# PDF readers reconstruct RTL runs from visual glyph positions.
		visual = get_display(line)
		layer = pdf.beginText(x0 * scale, height - y1 * scale + 0.2 * size)
		layer.setFont(FONT, size)
		layer.setTextRenderMode(3)
		layer.setHorizScale(100 * (x1 - x0) * scale / pdfmetrics.stringWidth(visual, FONT, size))
		layer.textOut(visual)
		pdf.drawText(layer)
	pdf.showPage()
