"""Tests for opt-in JSONL debug trace logging."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app import agent, debug_trace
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


@pytest.mark.anyio
@pytest.mark.parametrize("fails", [False, True])
async def test_a_chat_turn_is_logged_once_with_its_sizes_and_outcome(monkeypatch, fails):
    """The log file is the one of the test (see conftest)."""
    settings = Settings(_env_file=None, cli_provider="agy", debug_trace_log=True)

    async def cli_turn(**_kwargs):
        if fails:
            yield {"type": "_turn_error", "message": "no luck", "streamed_any_delta": False}
        else:
            yield {"type": "_turn_result", "conversation_id": "", "response": "Use Arc.", "streamed_any_delta": False}

    monkeypatch.setattr(debug_trace, "get_settings", lambda: settings)
    build = {"title": "Test", "level": 80, "pob_stats": {"resistances": {"fire": 20, "cold": 75, "lightning": 75}}}
    with (
        patch("app.agent.get_settings", return_value=settings),
        patch("app.agent.shutil.which", return_value="/bin/agy"),
        patch("app.agent._run_cli_turn", side_effect=cli_turn),
    ):
        async for _ in agent.stream_poe2_chat(history=[{"role": "user", "content": "Which skill?"}], loaded_build=build):
            pass
    [entry] = [json.loads(line) for line in debug_trace.TRACE_LOG_PATH.read_text(encoding="utf-8").splitlines()]
    assert entry["user_message"] == "Which skill?" and entry["provider"] == "agy" and entry["used_fallback"] is False
    assert entry["prompt_chars"] > entry["build_context_chars"] > 0
    assert entry["est_tokens_chars_div_4"] == round(entry["prompt_chars"] / 4) and entry["duration_ms"] >= 0
    assert any("Fire" in w["message"] for w in entry["guardrails"])
    assert (entry.get("error"), entry["response"]) == (("no luck", "") if fails else (None, "Use Arc."))


def test_debug_trace_clip_tolerates_non_json_values():
    rec = debug_trace.make_tool_record("x", {}, {"path": Path("/tmp/a.xml")})
    assert "/tmp/a.xml" in rec["output_preview"]
