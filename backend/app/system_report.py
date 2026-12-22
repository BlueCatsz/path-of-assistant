"""The text behind "Show system report": what a bug report needs, and nothing personal.

No chats, keys, character or account names, builds or folder paths. Each line is a value picked here, never a
copied file or setting. Errors are shown as the code writes them ("Failed to read %s quota") without the values.

When the app does not start: `python -m app.system_report` in the backend folder.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import sys
import time
import traceback
from collections import deque
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BACKEND_DIR / "app"


class RecentErrors(logging.Handler):
    """The last warnings and errors since the start of the app, kept in memory."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.found: deque[tuple[str, str, int]] = deque(maxlen=15)
        self.last: logging.LogRecord | None = None

    def emit(self, record: logging.LogRecord) -> None:
        if record is self.last:  # one message can arrive through two loggers
            return
        self.last = record
        error = record.exc_info[1] if record.exc_info else None
        args = record.args if isinstance(record.args, tuple) else ()
        error = error or next((arg for arg in args if isinstance(arg, BaseException)), None)
        # Other programs' messages may already contain values, so only their name is used
        ours = record.name.split(".")[0] == "app" and isinstance(record.msg, str)
        text = f"{record.levelname} {record.name}:{record.lineno}" + (f" {record.msg}" if ours else "")
        if error is not None:
            text += f" [{_error_place(error)}]"
        same = bool(self.found) and self.found[-1][1] == text
        count = self.found.pop()[2] + 1 if same else 1
        self.found.append((time.strftime("%H:%M:%S"), text, count))

    def lines(self) -> list[str]:
        return [f"{at} {text}" + (f" ({count} times)" if count > 1 else "") for at, text, count in list(self.found)]


recent_errors = RecentErrors()


def watch_errors() -> None:
    for name in (None, "uvicorn"):  # uvicorn does not pass its messages on
        logger = logging.getLogger(name)
        if recent_errors not in logger.handlers:
            logger.addHandler(recent_errors)


def _error_place(error: BaseException) -> str:
    """The kind of error and the last line of this app it went through, without its message."""
    frames = [frame for frame in traceback.extract_tb(error.__traceback__) if Path(frame.filename).is_relative_to(APP_DIR)]
    place = f" in {Path(frames[-1].filename).relative_to(BACKEND_DIR).as_posix()}:{frames[-1].lineno}" if frames else ""
    return type(error).__name__ + place


def _system() -> str:
    name = platform.platform(terse=True)
    if sys.platform == "linux":
        try:
            name = f"{platform.freedesktop_os_release()['PRETTY_NAME']}, kernel {platform.release()}"
        except (OSError, KeyError):
            pass
    return f"{name}, {platform.machine()}, Python {platform.python_version()}"


def _desktop() -> str:
    desktop = os.environ.get("XDG_CURRENT_DESKTOP") or "unknown"
    version = os.environ.get("KDE_SESSION_VERSION", "")
    return f"{desktop} {version}".strip() + f", {os.environ.get('XDG_SESSION_TYPE') or 'unknown session type'}"


def _graphics(cards: Path = Path("/sys/class/drm")) -> str:
    found = []
    for card in sorted(cards.glob("card*")):
        if not re.fullmatch(r"card\d+", card.name):
            continue
        try:
            driver = (card / "device" / "driver").resolve(strict=True).name
            text = driver
            version = Path("/sys/module") / driver / "version"  # only drivers from outside the kernel have one
            if version.is_file():
                text += f" {version.read_text().strip()}"
            ids = [(card / "device" / part).read_text().strip().removeprefix("0x") for part in ("vendor", "device")]
            found.append(f"{text} ({':'.join(ids)})")
        except OSError:
            continue
    return ", ".join(found) or "unknown"


def _pob2() -> str:
    from app.pob_engine import find_pob2_install, has_luajit_runtime, pob_engine

    install = find_pob2_install()
    if install is None:
        return "not found"
    try:
        manifest = (install / "manifest.xml").read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        manifest = ""
    version = re.search(r'<Version[^>]*\bnumber="([\d.]+)"', manifest)
    luajit = "found" if has_luajit_runtime(install) else "not found"
    paused = ", paused after errors" if pob_engine.paused_for_s() else ""
    return f"{version[1] if version else 'unknown version'}, LuaJIT {luajit}{paused}"


def _overlay(port: int) -> str:
    if sys.platform != "linux":
        return "supported" if sys.platform == "win32" else "not supported on this system"
    from app import overlay_linux_start

    key = overlay_linux_start.running_key(port)
    return f"running, key {key}" if key else overlay_linux_start.problem() or "can run here, not running"


def _ai() -> str:
    from app.config import get_settings

    settings = get_settings()
    found = "found" if shutil.which(settings.active_cli_bin()) else "not found"
    return f"{settings.cli_provider} ({found}), fallback {settings.cli_fallback_provider or 'none'}"


def build_report(version: str, port: int = 0) -> str:
    from app.overlay_state import overlay_hub
    from app.updater import PROJECT_ROOT, _install_mode

    facts: list[tuple[str, Any]] = [
        ("Path of Assistant", lambda: f"{version} ({_install_mode(PROJECT_ROOT)})"),
        ("System", _system),
        *([("Desktop", _desktop), ("Graphics driver", _graphics)] if sys.platform == "linux" else []),
        ("Path of Building 2", _pob2),
        ("Game log", lambda: "found" if (overlay_hub.poll_client_log() or {}).get("found") else "not found"),
        ("AI program", _ai),
        ("Overlay", lambda: _overlay(port)),
    ]
    lines = []
    for name, fact in facts:
        try:
            lines.append(f"{name}: {fact()}")
        except Exception as exc:  # a report with a gap still helps
            lines.append(f"{name}: could not be read ({type(exc).__name__})")
    errors = recent_errors.lines()
    lines += ["", "Last warnings and errors since the app started:", *errors] if errors else ["", "No warnings or errors since the app started."]
    # Nothing above names the home folder on purpose; a system message could
    return "\n".join(lines).replace(str(Path.home()), "~")


if __name__ == "__main__":
    from app.app_settings import apply_saved_cli_choices
    from app.updater import version_on_disk

    apply_saved_cli_choices()
    print(build_report(version_on_disk() or "unknown version"))
