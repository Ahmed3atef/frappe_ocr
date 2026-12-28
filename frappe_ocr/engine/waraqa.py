"""Read printed Arabic pages with Waraqa's optional CPU layout models.

health checks the local cache without downloads. prepare loads the selected
engine. _models verifies or downloads each model once per worker. read_page
analyzes the page and exports plain text, bare Arabic or Markdown.
"""

import os
from functools import lru_cache
from importlib.util import find_spec

import frappe
from frappe import _
from frappe.utils.synchronization import filelock
from PIL import Image

from frappe_ocr.setup.runtime import ROOT, _download, _verify

MODEL = "waraqa-v1"
THREADS = min(4, os.cpu_count() or 1)
CACHE = ROOT / MODEL
URL = "https://huggingface.co/ieasybooks-org/waraqa/resolve/e4832897906b6de6fdbe4245653031ddc70ede33"
WEIGHTS = {
	"models/v1.onnx": "4b365feb518204c465543c94174d839234c07d3f00444d1ed9b7d963ee3b65d5",
	"book/lines.onnx": "6e58ad7b36ebe196f8dfabc26bb5a47e2dde247d8aba0c084149a00ef67af85e",
	"book/layout.onnx": "5ce841cb310364d095f77e3093f5c105f87ee31292b3699cc8827713740b399e",
	"book/couplets.onnx": "dde9a28ca81d40702cce02293f76321425727a976eb74cddb74b15693f649139",
	"book/english.onnx": "4fe33db7096d5f684c4432f857f395c82a6cdfae783bee493aff207ee1e888fb",
	"book/tables.onnx": "d57a942af6a2f57d6a4a0372573c696a2379bf5857c45e2ac69993f3b334514b",
}


def health() -> dict:
	available = find_spec("waraqa") and all((CACHE / name.split("/")[-1]).is_file() for name in WEIGHTS)
	return {"status": "ok" if available else "not installed", "model": MODEL, "threads": THREADS}


def prepare() -> dict:
	_models()
	return health()


@lru_cache(maxsize=1)
def _models():
	from waraqa.book.convert import ModelPaths, load_models_from_paths

	paths = {}
	with filelock("frappe_ocr_waraqa", is_global=True, timeout=900):
		CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
		for name, checksum in WEIGHTS.items():
			path = CACHE / name.split("/")[-1]
			if path.exists():
				_verify(path, checksum)
			else:
				_download(f"{URL}/{name}", path, checksum)
			paths["reader" if name.startswith("models/") else path.stem] = str(path)
	return load_models_from_paths(ModelPaths(**paths), threads=THREADS)


def read_page(image: Image.Image, mode: str = "as-written") -> dict:
	if mode not in ("as-written", "bare", "markdown"):
		frappe.throw(_("Waraqa supports as-written, bare and markdown modes only."))

	from waraqa.alphabet import strip_diacritics
	from waraqa.book.analyze import analyze_page
	from waraqa.book.export import blocks, markdown
	from waraqa.book.render import BookRenderer

	page = analyze_page(_models(), "page", image).page
	if mode == "markdown":
		text = markdown(blocks(BookRenderer().render([page]))).strip()
	else:
		text = page.plain_text(include_headers=True).strip()
		if mode == "bare":
			text = strip_diacritics(text)
	return {"text": text, "failed": not text, "empty": not text, "fallback": False, "looped": False}
