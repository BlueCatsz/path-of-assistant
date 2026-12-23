"""The app's Overlay button on Linux: starts the overlay once, closes it, and says in plain words why it cannot."""

from __future__ import annotations

import ast
import logging
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("fcntl")

import app.main as main_mod  # noqa: E402
from app import overlay_linux_start  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent
RUNS = """
import fcntl, signal, sys, time
sys.path.insert(0, {backend!r})
from app.overlay_linux_start import lock_path, lock_text
if "--check" in sys.argv: sys.exit()
time.sleep(0.3)
lock = lock_path(int(sys.argv[-1])).open("w")
fcntl.flock(lock, fcntl.LOCK_EX)
lock.write(lock_text("Meta+O")); lock.flush()
time.sleep(60)
"""
HANGS = RUNS.replace("time.sleep(0.3)", "signal.signal(signal.SIGTERM, signal.SIG_IGN)")
FAILS = "import sys; print('12:00 [window] something'); sys.exit('Not installed: xprop (xorg-xprop).')"


@pytest.fixture
def overlay(monkeypatch, tmp_path):
    """Ask the app to start a stand-in script; it stops with the test."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(main_mod.sys, "platform", "linux")
    monkeypatch.setattr(main_mod.pob_engine, "warm_up", lambda: None)
    monkeypatch.setattr(overlay_linux_start, "SYSTEM_PYTHON", sys.executable)
    monkeypatch.setattr(overlay_linux_start, "SCRIPT", tmp_path / "overlay.py")
    monkeypatch.setattr(overlay_linux_start, "LOG_PATH", tmp_path / "data" / "overlay.log")
    monkeypatch.setattr(overlay_linux_start, "_started", None)
    client = TestClient(main_mod.app)

    def launch(script: str):
        overlay_linux_start.SCRIPT.write_text(script.replace("{backend!r}", repr(str(BACKEND))))
        return client.post("/api/overlay/launch")

    launch.state = lambda: client.get("/api/overlay/state").json()
    launch.window = lambda: client.get("/api/overlay/window").json()
    launch.close = lambda: client.post("/api/overlay/close")
    yield launch
    if overlay_linux_start._started:
        overlay_linux_start._started.kill()
        overlay_linux_start._started.wait(5)


def test_the_button_starts_the_overlay_once_and_names_its_key(overlay):
    before = overlay.state()
    assert (before["overlay_running"], before["drawer_key"], before["desktop_owns_key"]) == (False, "Ctrl+Alt+O", True)
    first = overlay(RUNS).json()
    assert first["launched"] is True and "Press Meta+O" in first["message"]
    process = overlay_linux_start._started
    assert (overlay.state()["overlay_running"], overlay.state()["drawer_key"]) == (True, "Meta+O")
    again = overlay(RUNS).json()
    assert again["already_running"] is True and overlay_linux_start._started is process


@pytest.mark.parametrize("script", [RUNS, HANGS])
def test_the_button_closes_the_overlay_also_one_that_hangs(overlay, monkeypatch, script):
    monkeypatch.setattr(overlay_linux_start, "STOP_TIMEOUT_S", 0.5)
    overlay(script)
    assert overlay.window()["overlay_running"] is True
    assert overlay.close().status_code == 200
    assert overlay_linux_start._started.wait(5) == (-signal.SIGTERM if script is RUNS else -signal.SIGKILL)
    assert overlay.window()["overlay_running"] is False
    assert overlay(RUNS).json()["launched"] is True


def test_closing_without_an_overlay_does_nothing(overlay):
    assert overlay.close().status_code == 200


def test_an_overlay_that_names_no_process_is_left_alone(overlay, monkeypatch):
    """Process 0 would be the app itself and everything it started."""
    monkeypatch.setattr(overlay_linux_start, "STOP_TIMEOUT_S", 0.1)
    monkeypatch.setattr(overlay_linux_start, "_send", lambda *args: pytest.fail(f"killed {args}"))
    overlay(RUNS.replace('lock_text("Meta+O")', '"Meta+O"'))
    assert overlay.close().status_code == 500 and overlay.window()["drawer_key"] == "Meta+O"


def test_a_crashed_overlay_does_not_count_as_running(overlay):
    overlay(RUNS)
    overlay_linux_start._started.kill()
    overlay_linux_start._started.wait(5)
    assert overlay.state()["overlay_running"] is False
    assert overlay(RUNS).json()["launched"] is True


def test_the_reason_reaches_the_button(overlay):
    refused = overlay(FAILS)
    assert refused.status_code == 400 and refused.json()["detail"] == "Not installed: xprop (xorg-xprop)."
    assert overlay_linux_start.problem() == "Not installed: xprop (xorg-xprop)."


def test_an_overlay_that_never_comes_up_is_said(overlay, monkeypatch):
    monkeypatch.setattr(overlay_linux_start, "START_TIMEOUT_S", 0.3)
    assert overlay("import time; time.sleep(60)").json()["detail"] == "The overlay did not start in time."


def test_a_system_without_python_there_is_said(overlay, monkeypatch):
    monkeypatch.setattr(overlay_linux_start, "SYSTEM_PYTHON", "/nowhere/python3")
    assert "Failed to launch overlay" in overlay(RUNS).json()["detail"]
    assert "could not be checked" in overlay_linux_start.problem()


def test_the_script_says_what_is_missing_without_its_packages():
    """The venv has no GTK, like a system without the packages."""
    check = subprocess.run([sys.executable, "overlay_linux.py", "--check"], cwd=BACKEND, capture_output=True, text=True)
    if check.returncode == 0:
        pytest.skip("this Python has GTK")
    assert check.stderr.startswith("The overlay needs system packages that are missing (")


def test_the_app_can_translate_each_reason_of_the_script():
    """messages.ts must hold the same English text as the script, or the reason stays untranslated."""
    exits = [node.args[0] for node in ast.walk(ast.parse((BACKEND / "overlay_linux.py").read_text(encoding="utf-8")))
             if isinstance(node, ast.Call) and ast.unparse(node.func) == "sys.exit"]
    said = {"".join(str(part.value) if isinstance(part, ast.Constant) else "{}" for part in getattr(arg, "values", [arg]))
            for arg in exits}
    messages = (BACKEND.parent / "frontend" / "src" / "lib" / "messages.ts").read_text(encoding="utf-8")
    for key in ("overlay_missing_tools", "overlay_missing_library", "overlay_no_layer_shell"):
        english = re.search(rf'"srv\.{key}": \["([^"]+)"', messages)[1]
        shown = re.sub(r"\{\w+\}", "{}", english)
        assert shown in said or any(text.startswith(shown.removesuffix("{}")) for text in said), key


def test_the_question_of_the_overlay_button_is_not_logged(caplog):
    log = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, logger=log.name):
        for path in ("/api/overlay/window", "/api/overlay/state"):
            log.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", path, "1.1", 200)
    assert [record.args[2] for record in caplog.records] == ["/api/overlay/state"]
