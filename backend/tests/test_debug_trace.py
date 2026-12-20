"""Tests for opt-in JSONL debug trace logging."""

from __future__ import annotations

import json
from pathlib import Path

from app import debug_trace
from app.config import Settings


def test_trace_disabled_by_default(monkeypatch, tmp_path: Path):
    target = tmp_path / "debug_turns.jsonl"
    monkeypatch.setattr(debug_trace, "get_settings", lambda: Settings(_env_file=None))
    assert debug_trace.is_enabled() is False
    assert debug_trace.record_turn({"user_message": "hi"}, path=target) is False
    assert not target.exists()


def test_trace_writes_valid_jsonl_and_clips_tool_output(monkeypatch, tmp_path: Path):
    target = tmp_path / "debug_turns.jsonl"
    monkeypatch.setattr(debug_trace, "get_settings", lambda: Settings(_env_file=None, debug_trace_log=True))

    rec = debug_trace.make_tool_record("poe2_tree_search", {"query": "Acrobatics"}, "X" * 5000)
    assert len(rec["output_preview"]) < 2600
    assert "chars]" in rec["output_preview"]

    written = debug_trace.record_turn(
        {
            "provider": "ollama",
            "model": "qwen2.5-coder:14b",
            "user_message": "Check Acrobatics",
            "tool_calls": [rec],
            "response": "Found Acrobatics.",
        },
        path=target,
    )
    assert written is True
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["provider"] == "ollama"
    assert entry["tool_calls"][0]["tool"] == "poe2_tree_search"
    assert "ts" in entry


def test_trace_rotates_when_over_max_bytes(monkeypatch, tmp_path: Path):
    target = tmp_path / "debug_turns.jsonl"
    target.write_text("old" * 100, encoding="utf-8")
    monkeypatch.setattr(debug_trace, "MAX_TRACE_BYTES", 50)
    monkeypatch.setattr(debug_trace, "get_settings", lambda: Settings(_env_file=None, debug_trace_log=True))

    assert debug_trace.record_turn({"user_message": "new"}, path=target) is True
    assert target.with_suffix(".jsonl.1").is_file()
    assert json.loads(target.read_text(encoding="utf-8"))["user_message"] == "new"
