"""Manage a single local llama.cpp instance per Bench.

ensure_server serializes startup and reuses a healthy process. client connects
to its private socket. _ready probes the service and _start waits for the model.
"""

import os
import subprocess
import time

import frappe
import httpx
from frappe import _
from frappe.utils.synchronization import filelock

from frappe_ocr.setup.runtime import BUILD, ROOT, SERVER, model_paths

MODEL = "nuqta-0.8b"
SOCKET = ROOT / f"{BUILD}.sock"
THREADS = min(8, os.cpu_count() or 1)


def client(timeout: float = 600) -> httpx.Client:
	return httpx.Client(
		base_url="http://localhost",
		transport=httpx.HTTPTransport(uds=str(SOCKET)),
		timeout=timeout,
		trust_env=False,
	)


def ensure_server() -> None:
	with filelock("frappe_ocr_start", timeout=90, is_global=True):
		if not _ready():
			_start()


def _ready():
	try:
		with client(timeout=3) as connection:
			return connection.get("/health").status_code == 200
	except httpx.ConnectError:
		return False


def _start():
	model, projector = model_paths()
	SOCKET.unlink(missing_ok=True)
	# Strip inherited server settings so they cannot expose a TCP listener or enable tools.
	command = [
		str(SERVER),
		"-m",
		str(model),
		"--mmproj",
		str(projector),
		"-ngl",
		"0",
		"--no-mmproj-offload",
		"-t",
		str(THREADS),
		"-tb",
		str(THREADS),
		"-c",
		"16384",
		"-np",
		"1",
		"--host",
		str(SOCKET),
		"--alias",
		MODEL,
		"--jinja",
		"--offline",
		"--verbosity",
		"1",
		"--no-ui",
		"--no-slots",
		"--no-cache-prompt",
		"--cache-ram",
		"0",
	]
	with (ROOT / "startup.log").open("wb") as log:
		process = subprocess.Popen(
			command,
			env={"PATH": os.defpath},
			cwd=ROOT,
			stdin=subprocess.DEVNULL,
			stdout=log,
			stderr=subprocess.STDOUT,
			start_new_session=True,
		)
	deadline = time.monotonic() + 60
	while time.monotonic() < deadline and process.poll() is None:
		if _ready():
			return
		time.sleep(0.25)
	if process.poll() is None:
		process.kill()
		process.wait()
	frappe.throw(_("Could not start Nuqta. Check {0}.").format(ROOT / "startup.log"))
