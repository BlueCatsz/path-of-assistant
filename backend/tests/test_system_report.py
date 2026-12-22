"""The system report helps with a bug report and never holds anything personal."""

from __future__ import annotations

import ast
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app import system_report

APP = Path(__file__).resolve().parent.parent / "app"
SECRETS = ["StormCaller", "account#1234", "sk-live-abc", "What should I craft", "3f2a9c1e-session", "/home/someone", "someone"]


@pytest.fixture
def report(monkeypatch, tmp_path):
    """The report of a person whose data is full of things that must not be in it."""
    home = tmp_path / "home" / "someone"
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(system_report.recent_errors, "found", type(system_report.recent_errors.found)(maxlen=15))
    monkeypatch.setattr(main_mod.overlay_hub, "poll_client_log", lambda: {
        "found": True, "path": f"{home}/Client.txt", "character_name": "StormCaller", "zone": "Hideout"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-live-abc")
    client = TestClient(main_mod.app)
    return lambda: client.get("/api/system-report").json()["text"]


def test_the_report_names_what_a_bug_report_needs(report):
    text = report()
    for part in (f"Path of Assistant: {main_mod.app.version}", "System: ", "Path of Building 2: ", "Game log: found", "AI program: ",
                 "Overlay: ", "No warnings or errors since the app started."):
        assert part in text
    assert "could not be read" not in text


def test_errors_are_shown_by_kind_and_place_without_their_values(report):
    log = logging.getLogger("app.pob_parser")
    try:
        json.loads("What should I craft for StormCaller")
    except ValueError as exc:
        log.warning("Failed to read %s: %s", "/home/someone/StormCaller.xml", exc)
    try:
        main_mod._guide_session("3f2a9c1e-session")
    except Exception:
        log.exception("Session %s failed", "3f2a9c1e-session")
    logging.getLogger("uvicorn.error").error("Request of account#1234 with sk-live-abc failed")
    text = report()
    assert "app.pob_parser:" in text and "Failed to read %s: %s [JSONDecodeError]" in text
    assert "Session %s failed [HTTPException in app/main.py:" in text
    assert "ERROR uvicorn.error:" in text and "times)" not in text
    assert [secret for secret in SECRETS if secret in text] == []


def test_the_same_error_again_is_counted_and_old_ones_drop_out(report):
    log = logging.getLogger("app.x")
    for _ in range(3):
        log.error("Again")
    log.info("Not a problem")
    assert " Again (3 times)" in report() and "Not a problem" not in report()
    for n in range(20):
        (log.warning if n % 2 else log.error)("Alternating")
    assert "Again" not in report() and report().count("Alternating") == 15


def test_a_fact_that_cannot_be_read_does_not_break_the_report(report, monkeypatch):
    def broken():
        raise PermissionError("/home/someone/secret")

    monkeypatch.setattr(system_report, "_pob2", broken)
    text = report()
    assert "Path of Building 2: could not be read (PermissionError)" in text and "someone" not in text


def test_the_graphics_driver_is_read_without_the_screens(tmp_path):
    for card, driver in (("card1", "amdgpu"), ("card1-DP-1", "amdgpu")):
        device = tmp_path / card / "device"
        device.mkdir(parents=True)
        (tmp_path / "drivers" / driver).mkdir(parents=True, exist_ok=True)
        (device / "driver").symlink_to(tmp_path / "drivers" / driver)
        (device / "vendor").write_text("0x1002\n")
        (device / "device").write_text("0x7550\n")
    assert system_report._graphics(tmp_path) == "amdgpu (1002:7550)"
    assert system_report._graphics(tmp_path / "nothing") == "unknown"


def test_log_messages_of_the_app_keep_values_out_of_their_text():
    """The report shows the text as written in the code, so a value must be an argument, not part of the text."""
    wrong = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("warning", "error", "exception", "critical")
                    and ast.unparse(node.func.value) in ("logger", "log", "logging")
                    and not (node.args and isinstance(node.args[0], ast.Constant))):
                wrong.append(f"{path.name}:{node.lineno}")
    assert wrong == []
