"""Opt-in JSONL debug trace logger for fact-checking AI turns, inputs, tool calls, and outputs.

Off by default (set ``DEBUG_TRACE_LOG=true`` in ``backend/.env``). When enabled, appends one
JSON object per completed (or failed) turn to ``backend/data/debug_turns.jsonl`` (gitignored),
rotating automatically when the file exceeds ``MAX_TRACE_BYTES``.

Failures while writing traces are logged at debug level and never interrupt chat execution.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

TRACE_LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "debug_turns.jsonl"
MAX_TRACE_BYTES = 10 * 1024 * 1024
MAX_SNIPPET_CHARS = 2500
_write_lock = threading.Lock()


def is_enabled() -> bool:
    try:
        return bool(get_settings().debug_trace_log)
    except Exception:  # noqa: BLE001
        return False


def _clip(value: Any, limit: int = MAX_SNIPPET_CHARS) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(text) <= limit:
        return text
    return text[:limit] + f"... [+{len(text) - limit} chars]"


def _rotate_if_needed(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > MAX_TRACE_BYTES:
            backup = path.with_suffix(path.suffix + ".1")
            if backup.exists():
                backup.unlink()
            path.rename(backup)
    except OSError:
        pass


def record_turn(entry: dict[str, Any], *, path: Path | None = None) -> bool:
    """Append one trace entry if ``DEBUG_TRACE_LOG`` is enabled. Returns True when written."""
    if not is_enabled():
        return False
    target = path or TRACE_LOG_PATH
    payload = {
        "ts": datetime.now(timezone.utc).isoformat(),
        **entry,
    }
    try:
        line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
        with _write_lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed(target)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(line)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not write debug trace entry: %s", exc)
        return False


def make_tool_record(name: str, arguments: Any, result: Any) -> dict[str, Any]:
    """Build a compact, fact-checkable record for one deterministic tool invocation."""
    return {
        "tool": name,
        "args": arguments,
        "output_preview": _clip(result, MAX_SNIPPET_CHARS),
    }


class TurnTrace:
    """What one chat turn sent and got back. Collects nothing while the log is off (``on``)."""

    def __init__(self, **facts: Any) -> None:
        self.on = is_enabled()
        self._entry = facts
        self._started = time.monotonic()

    def note(self, **facts: Any) -> None:
        self._entry.update(facts)

    def write(self, **facts: Any) -> None:
        """Append the turn to the log."""
        if not self.on:
            return
        entry = {**self._entry, **facts}
        entry["est_tokens_chars_div_4"] = round(entry.get("prompt_chars", 0) / 4)
        entry["duration_ms"] = int((time.monotonic() - self._started) * 1000)
        record_turn(entry)
