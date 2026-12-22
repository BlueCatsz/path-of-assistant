"""Starts the Linux overlay (backend/overlay_linux.py) from the app and tells whether it runs.

It is a program of its own, because it needs the system's Python: GTK is not in the app's venv. While it
runs it holds a lock on a small file, which also contains the key the desktop gave it. A crash frees the lock.
"""

from __future__ import annotations

import fcntl
import os
import subprocess
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPT = BACKEND_DIR / "overlay_linux.py"
LOG_PATH = BACKEND_DIR / "data" / "overlay.log"
SYSTEM_PYTHON = "/usr/bin/python3"
DEFAULT_KEY = "Ctrl+Alt+O"
START_TIMEOUT_S = 15.0

_started: subprocess.Popen | None = None


def lock_path(port: int) -> Path:
    """One overlay for each running app, so a test copy on another port has its own."""
    folder = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/path-of-assistant-{os.getuid()}"
    return Path(folder) / f"path-of-assistant-overlay-{port}.lock"


def running_key(port: int) -> str:
    """The drawer key of the running overlay, or "" while none runs."""
    try:
        with lock_path(port).open("r", encoding="utf-8") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return lock.read().strip() or DEFAULT_KEY
    except OSError:
        pass
    return ""


def problem() -> str:
    """Why the overlay cannot run on this desktop, in plain words, or "" when it can."""
    try:
        check = subprocess.run([SYSTEM_PYTHON, str(SCRIPT), "--check"], cwd=BACKEND_DIR,
                               capture_output=True, text=True, timeout=START_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"The overlay could not be checked: {exc}"
    return "" if check.returncode == 0 else _last_line(check.stderr)


def start(port: int) -> str:
    """Start the overlay and wait until it runs. Returns "" or what went wrong."""
    global _started
    if _started is None or _started.poll() is not None:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        try:
            with LOG_PATH.open("w", encoding="utf-8") as log:
                _started = subprocess.Popen([SYSTEM_PYTHON, str(SCRIPT), "--port", str(port)], cwd=BACKEND_DIR,
                                            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        except OSError as exc:
            return f"Failed to launch overlay: {exc}"
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        if running_key(port):
            return ""
        if _started.poll() is not None:
            return _last_line(LOG_PATH.read_text(encoding="utf-8", errors="replace"))
        time.sleep(0.1)
    return "The overlay did not start in time."


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else "The overlay stopped without a message."
