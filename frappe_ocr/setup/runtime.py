"""Prepare the private Bench runtime for Nuqta.

prepare_runtime checks compatibility and installs the verified server and weights.
model_paths resolves bundled or cached files. The archive and download helpers
stage files before publishing them, and _verify checks the pinned SHA-256 digests.
"""

import hashlib
import platform
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import frappe
import httpx
from frappe import _
from frappe.utils import get_bench_path
from frappe.utils.synchronization import filelock

ROOT = Path(get_bench_path()) / "config" / "frappe_ocr"
BUILD = "b13751"
ARCHIVE = f"llama-{BUILD}-bin-ubuntu-x64.tar.gz"
SERVER = ROOT / f"llama-{BUILD}" / "llama-server"
SERVER_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{ARCHIVE}"
SERVER_SHA = "f740b64cefd0de80e83fb9075fad7be447b48fa2e68417ea1158219d8cb97f2c"
MODEL_URL = "https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-0.8B-GGUF/resolve/main"
BUNDLED = Path(__file__).resolve().parents[1] / "models"
WEIGHTS = {
	"nuqta-ocr-0.8b-Q8_0.gguf": "9e668a31aaaa0262134737262298d53f8240f390004f5ff72270334acc90532c",
	"nuqta-ocr-0.8b-mmproj-f16.gguf": "ca24aaf3a572147676411ba661f754eeadb66aa1daf8d133dc001e556370ed41",
}


def prepare_runtime() -> None:
	if platform.system() != "Linux" or platform.machine() != "x86_64":
		frappe.throw(_("The Nuqta CPU runtime requires Linux x86-64."))

	with filelock("frappe_ocr_assets", is_global=True, timeout=900):
		ROOT.mkdir(mode=0o700, exist_ok=True)
		ROOT.chmod(0o700)
		if not SERVER.is_file():
			_install_server()
		for path in model_paths():
			if path.exists():
				_verify(path, WEIGHTS[path.name])
			else:
				_download(f"{MODEL_URL}/{path.name}", path, WEIGHTS[path.name])


def model_paths() -> tuple[Path, Path]:
	files = [BUNDLED / name if (BUNDLED / name).is_file() else ROOT / name for name in WEIGHTS]
	return files[0], files[1]


def _install_server():
	if not hasattr(tarfile, "data_filter"):
		frappe.throw(_("Update Python to a maintenance release with safe tar archive extraction."))
	archive = ROOT / ARCHIVE
	if archive.exists():
		_verify(archive, SERVER_SHA)
	else:
		_download(SERVER_URL, archive, SERVER_SHA)

	with TemporaryDirectory(dir=ROOT) as staging, tarfile.open(archive) as bundle:
		# The pinned release includes shared-library symlinks within its own directory.
		bundle.extractall(path=staging, filter="data")
		(Path(staging) / SERVER.parent.name).rename(SERVER.parent)


def _download(url, destination, checksum):
	with TemporaryDirectory(dir=ROOT) as staging:
		path = Path(staging) / destination.name
		try:
			with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
				response.raise_for_status()
				with path.open("wb") as target:
					for chunk in response.iter_bytes(chunk_size=1024 * 1024):
						target.write(chunk)
		except httpx.HTTPError as exc:
			raise frappe.ValidationError(
				_("Could not download {0}. For offline installation, put it in {1}.").format(
					destination.name, ROOT
				)
			) from exc
		_verify(path, checksum)
		path.replace(destination)


def _verify(path, expected):
	digest = hashlib.sha256()
	with path.open("rb") as source:
		for chunk in iter(lambda: source.read(1024 * 1024), b""):
			digest.update(chunk)
	if digest.hexdigest() != expected:
		frappe.throw(_("SHA-256 verification failed for {0}. Replace the file and retry.").format(path))
