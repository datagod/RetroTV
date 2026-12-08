"""Send readiness notifications to the channel listener."""

import os
from pathlib import Path
import socket

INPUT_SOCKET = Path("/tmp/retrotv-input.sock")
_worker_serial = os.environ.get("RETROTV_TUNE_SERIAL")
_art_finishes_load = os.environ.get("RETROTV_TUNE_KIND") in (
    "news", "slideshow", "screenshots", "testcards", "test-card", "telnet",
)
_last_worker_state = None


def report(state, serial=None):
    global _last_worker_state
    token = _worker_serial if serial is None else serial
    if token is None or (serial is None and _last_worker_state == state):
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as port:
            port.setblocking(False)
            port.sendto(f"status {token} {state}".encode("ascii"), os.fspath(INPUT_SOCKET))
    except OSError:
        return
    if serial is None:
        _last_worker_state = state


def artwork_ready():
    if _art_finishes_load:
        report("ready")
