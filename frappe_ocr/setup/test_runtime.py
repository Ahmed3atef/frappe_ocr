"""Test offline assets, safe installation, shared startup and local OCR responses.

The runtime tests simulate missing and corrupt files without downloading models.
The client tests check the Nuqta flags, failed responses and socket routing.
"""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe
import httpx
from frappe.tests.utils import FrappeTestCase
from PIL import Image

from frappe_ocr.engine import nuqta
from frappe_ocr.setup import runtime, service


class TestRuntime(FrappeTestCase):
	def test_unsupported_platform(self) -> None:
		with patch.object(runtime.platform, "machine", return_value="unsupported"):
			self.assertRaises(frappe.ValidationError, runtime.prepare_runtime)

	def test_offline_install_reuses_verified_assets_and_detects_corruption(self) -> None:
		with TemporaryDirectory() as folder:
			root = Path(folder)
			server = root / "llama-server"
			server.touch()
			packaged = root / "models"
			packaged.mkdir()
			files = {
				"main": hashlib.sha256(b"main").hexdigest(),
				"vision": hashlib.sha256(b"vision").hexdigest(),
			}
			(packaged / "main").write_bytes(b"main")
			(root / "vision").write_bytes(b"vision")
			with (
				patch.multiple(runtime, ROOT=root, SERVER=server, BUNDLED=packaged, WEIGHTS=files),
				patch.object(runtime, "_download") as download,
			):
				runtime.prepare_runtime()
				runtime.prepare_runtime()
				download.assert_not_called()
				self.assertEqual(root.stat().st_mode & 0o777, 0o700)
				(root / "vision").write_bytes(b"bad")
				self.assertRaises(frappe.ValidationError, runtime.prepare_runtime)

	def test_rejected_download_is_never_published(self) -> None:
		with TemporaryDirectory() as folder, patch.object(runtime.httpx, "stream") as stream:
			destination = Path(folder) / "bad.gguf"
			stream.return_value.__enter__.return_value.iter_bytes.return_value = [b"damaged"]
			with patch.object(runtime, "ROOT", destination.parent):
				self.assertRaises(
					frappe.ValidationError,
					runtime._download,
					"https://example.invalid",
					destination,
					"invalid",
				)
			self.assertFalse(destination.exists())

	def test_share_server_and_restart_after_exit(self) -> None:
		with (
			patch.object(service, "_ready", side_effect=[True, False]),
			patch.object(service, "_start") as start,
		):
			service.ensure_server()
			start.assert_not_called()
			service.ensure_server()
			start.assert_called_once_with()

	def test_local_page_and_review_flags(self) -> None:
		with patch.object(nuqta, "ensure_server"), patch.object(nuqta, "client") as client:
			post = client.return_value.__enter__.return_value.post
			post.return_value.json.return_value = {
				"choices": [{"message": {"content": "Invoice 00123"}, "finish_reason": "stop"}]
			}
			result = nuqta.read_page(Image.new("RGB", (160, 60), "white"))
			self.assertEqual(post.call_args.args[0], "/v1/chat/completions")
			self.assertEqual(result["text"], "Invoice 00123")
			self.assertFalse(result["failed"])
			post.return_value.json.return_value = {"choices": [{"finish_reason": "length"}]}
			self.assertRaises(frappe.ValidationError, nuqta.read_page, Image.new("RGB", (160, 60), "white"))

	def test_unavailable_health(self) -> None:
		with patch.object(nuqta, "ensure_server", side_effect=httpx.ConnectError("offline")):
			self.assertEqual(nuqta.health()["status"], "unavailable")
