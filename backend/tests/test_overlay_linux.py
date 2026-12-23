"""Linux overlay: its rules, without a window. GTK is replaced by a stand-in, so no desktop is needed."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fcntl")  # not on Windows

SCRIPT = Path(__file__).resolve().parent.parent / "overlay_linux.py"
BOW = "Item Class: Bows\nRarity: Rare\nStorm Song\nDualstring Bow\n--------\nItem Level: 81"
OTHER_BOW = BOW.replace("Storm Song", "Other Bow")
NO_ANSWER = None  # wl-paste hangs


@pytest.fixture
def overlay_linux(monkeypatch):
    gi = ModuleType("gi")
    gi.require_version = lambda *_args: None
    gi.repository = MagicMock()
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", gi.repository)
    monkeypatch.setitem(sys.modules, "cairo", MagicMock())
    monkeypatch.setenv("GDK_BACKEND", "")  # the script sets it on import; this restores it afterwards
    spec = importlib.util.spec_from_file_location("overlay_linux_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def compared(overlay_linux, monkeypatch):
    """Play clipboard reports as (seconds since the previous one, text) and return the items sent to the app."""

    def play(reports, *, compare_takes=0.1, in_game=True):
        clock = SimpleNamespace(now=100.0)
        clipboard = SimpleNamespace(text="", reads=0)
        sent = []

        def lines():
            due = clock.now + 1.0  # past the start, where the existing clipboard is reported once
            for wait, text in reports:
                due += wait
                clock.now = max(clock.now, due)  # a report made during a compare waits in the pipe
                clipboard.text = text
                yield "\n"

        def run(cmd, **_kwargs):
            clipboard.reads += 1
            if clipboard.text is NO_ANSWER:
                raise subprocess.TimeoutExpired(cmd, 3)
            return SimpleNamespace(stdout=clipboard.text.encode())

        def post(_url, payload, timeout):
            sent.append(payload["raw_text"])
            clock.now += compare_takes
            return {"ok": True}

        monkeypatch.setattr(overlay_linux, "time", SimpleNamespace(monotonic=lambda: clock.now))
        monkeypatch.setattr(overlay_linux, "log", lambda *_args: None)
        monkeypatch.setattr(overlay_linux, "game_is_in_front", lambda: in_game)
        monkeypatch.setattr(overlay_linux, "_http_post_json", post)
        monkeypatch.setattr(overlay_linux, "subprocess", SimpleNamespace(
            run=run, Popen=lambda *_args, **_kwargs: SimpleNamespace(stdout=lines()),
            PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired))
        monkeypatch.setattr(overlay_linux, "threading", MagicMock())  # no thread: the loop runs below
        watcher = overlay_linux.ClipboardWatcher("http://app", SimpleNamespace(mode="compare"))
        watcher.start()
        watcher._loop(watcher.proc)
        play.reads = clipboard.reads
        return sent

    return play


def test_one_copy_reported_twice_is_compared_once_even_when_the_compare_is_slow(compared):
    assert compared([(0, BOW), (0.1, BOW)], compare_takes=1.8) == [BOW]


def test_another_item_copied_during_a_slow_compare_is_still_compared(compared):
    assert compared([(0, BOW), (0.1, OTHER_BOW)], compare_takes=1.8) == [BOW, OTHER_BOW]


def test_the_same_item_can_be_compared_again_a_moment_later(compared):
    assert compared([(0, BOW), (3, BOW)]) == [BOW, BOW]


def test_a_clipboard_that_does_not_answer_skips_one_copy_only(compared):
    assert compared([(0, NO_ANSWER), (1, BOW)]) == [BOW]


def test_a_copy_in_another_program_is_never_read(compared):
    assert compared([(0, BOW)], in_game=False) == []
    assert compared.reads == 0


@pytest.fixture
def overlay(overlay_linux, monkeypatch, tmp_path):
    """The overlay window on a 1920x1080 screen; its GTK parts are stand-ins that only record calls."""
    front = SimpleNamespace(game=True)
    monkeypatch.setattr(overlay_linux, "log", lambda *_args: None)
    monkeypatch.setattr(overlay_linux, "game_is_in_front", lambda: front.game)
    monkeypatch.setattr(overlay_linux, "POSITIONS_PATH", tmp_path / "overlay_positions.json")
    monkeypatch.setattr(overlay_linux.LineWatcher, "start", lambda self: setattr(self, "proc", "running"))
    monkeypatch.setattr(overlay_linux.LineWatcher, "stop", lambda self: setattr(self, "proc", None))
    monkeypatch.setattr(overlay_linux, "threading", MagicMock())

    def make(**preferences):
        monitor = MagicMock()
        monitor.get_model.return_value = "DP-3"
        monitor.get_geometry.return_value = SimpleNamespace(x=0, y=0, width=1920, height=1080)
        window = overlay_linux.Overlay("http://app", preferences, monitor)
        window.window.is_active.return_value = False
        window.front_window = front
        return window

    return make


def told_the_page(overlay) -> str:
    return " ".join(call.args[0] for call in overlay.view.evaluate_javascript.call_args_list)


def test_the_hotkey_switches_between_bar_and_drawer_and_tells_the_page(overlay):
    window = overlay()
    window.on_hotkey()
    assert window.mode == "drawer"
    assert '"toggle_drawer", {"mode": "drawer"}' in told_the_page(window)
    window.on_hotkey()
    assert window.mode == "mini"


def test_the_hotkey_does_nothing_while_another_program_is_in_front(overlay):
    window = overlay()
    window.front_window.game = False
    window.on_hotkey()
    assert window.mode == "mini"
    window.window.is_active.return_value = True  # the drawer itself has the keyboard
    window.on_hotkey()
    assert window.mode == "drawer"


def test_the_page_shows_the_newest_key_from_the_desktop(overlay, overlay_linux):
    window = overlay()
    shortcut = overlay_linux.PortalShortcut.__new__(overlay_linux.PortalShortcut)
    shortcut.on_key = window.set_hotkey_label
    shortcut._report_key([("toggle-overlay", {"trigger_description": "Ctrl+Alt+O, Ctrl+Alt+P"})])
    assert window.get_hotkey()["hotkey"]["label"] == "Ctrl+Alt+P"
    assert "pywebviewready" in told_the_page(window)
    shortcut._report_key([])
    assert window.get_hotkey()["hotkey"]["label"] == "—"


def test_opening_the_drawer_unlocks_and_tells_the_app(overlay, overlay_linux):
    window = overlay()
    window.set_click_through(True)
    assert window.window.input_shape_combine_region.call_args.args[0] is not None
    overlay_linux.threading.Thread.reset_mock()
    window.on_hotkey()
    assert window.click_through is False
    assert window.window.input_shape_combine_region.call_args.args == (None,)
    assert overlay_linux.threading.Thread.call_args.kwargs["args"][1] == {"click_through": False}


def test_locking_goes_to_the_bar_first(overlay):
    window = overlay()
    window.set_mode("drawer")
    window.set_click_through(True)
    assert (window.mode, window.click_through) == ("mini", True)


def test_saved_settings_are_used_at_start_but_never_the_lock(overlay):
    window = overlay(opacity=0.5, auto_compare_clipboard=False, auto_hide_outside_poe2=True, click_through=True)
    assert window.view.set_opacity.call_args.args == (0.5,)
    assert (window.clipboard.proc, window.auto_hide) == (None, True)
    assert window.click_through is False


def test_auto_hide_follows_the_game_and_keeps_the_drawer_open(overlay):
    window = overlay(auto_hide_outside_poe2=True)
    window.window.get_visible.return_value = True
    window.front_window.game = False
    window.update_visibility()
    assert window.window.set_visible.call_args.args == (False,)
    window.window.set_visible.reset_mock()
    window.window.is_active.return_value = True
    window.update_visibility()
    window.window.set_visible.assert_not_called()


def test_a_moved_overlay_stays_on_the_screen_and_is_remembered_per_screen(overlay, tmp_path):
    window = overlay()
    assert (window.x, window.y) == (790, 8)
    window.drag_by(5000, 100)
    window.drag_end()
    assert (window.x, window.y) == (1580, 108)
    saved = json.loads((tmp_path / "overlay_positions_DP-3-1920x1080-at-0-0.json").read_text())
    assert saved == {"anchor": [1920, 108, "right"]}
    again = overlay()
    again.set_mode("drawer")
    assert (again.x, again.y) == (1470, 108)  # wider, so it grows to the left


@pytest.mark.parametrize("answer, mode", [({"ok": True}, "compare"), ({"open_card": False}, "mini"), (None, "mini")])
def test_the_card_opens_unless_the_result_goes_into_the_bar(overlay, overlay_linux, monkeypatch, answer, mode):
    window = overlay()
    monkeypatch.setattr(overlay_linux, "_http_post_json", lambda *_args, **_kwargs: answer)
    overlay_linux.GLib.idle_add = lambda call, *args: call(*args)
    assert window.clipboard.compare(BOW, "clipboard") is (answer is not None)
    assert window.mode == mode


def test_the_page_can_only_call_what_is_meant_for_it(overlay):
    window = overlay()
    message, reply = MagicMock(), MagicMock()
    message.to_string.return_value = json.dumps(["_run_js", "alert(1)"])
    window._on_page_call(None, message, reply)
    window.view.evaluate_javascript.assert_not_called()
    message.to_string.return_value = json.dumps(["set_mode", "drawer"])
    window._on_page_call(None, message, reply)
    assert window.mode == "drawer"
    reply.return_value.assert_called_once()


@pytest.mark.parametrize("uri, opened", [("https://poe2wiki.net/x", True), ("file:///etc/passwd", False)])
def test_only_web_links_open_in_the_browser(overlay_linux, monkeypatch, uri, opened):
    seen = []
    monkeypatch.setattr(overlay_linux.webbrowser, "open", seen.append)
    overlay_linux.open_in_browser(uri)
    assert bool(seen) is opened


@pytest.mark.parametrize("active, number", [("DP-3", 1), ("DP-2", 0), ("gone", 0), (None, 0)])
def test_without_the_game_it_opens_on_the_screen_the_user_is_on(overlay_linux, monkeypatch, active, number):
    monkeypatch.setattr(overlay_linux.GLib, "Error", OSError)
    call = overlay_linux.Gio.bus_get_sync.return_value.call_sync
    call.side_effect = None if active else OSError("no KWin")
    call.return_value.unpack.return_value = (active,)
    display = overlay_linux.Gdk.Display.get_default.return_value
    display.get_n_monitors.return_value = 2
    display.get_monitor.side_effect = lambda n: n
    overlay_linux.Gdk.Screen.get_default.return_value.get_monitor_plug_name.side_effect = ["DP-2", "DP-3"].__getitem__
    assert overlay_linux.users_screen() == number


def test_only_one_overlay_runs_for_each_app(overlay_linux, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    first = overlay_linux.RunningLock(8765)
    first.write_key("Ctrl+Alt+Shift+O")
    first.write_key("Meta+O")
    with pytest.raises(SystemExit, match="already running"):
        overlay_linux.RunningLock(8765)
    assert overlay_linux.lock_path(8765).read_text() == f"Meta+O\n{os.getpid()}"
    overlay_linux.RunningLock(8790)  # a test copy of the app has its own


def test_the_overlay_ends_when_the_app_was_closed_but_not_during_a_restart(overlay_linux, monkeypatch):
    answers = [{"status": "ok"}, None, None, {"status": "ok"}, None, None, None]
    monkeypatch.setattr(overlay_linux, "time", SimpleNamespace(sleep=lambda _s: None, strftime=lambda _f: ""))
    monkeypatch.setattr(overlay_linux, "_http_get_json", lambda *_args, **_kwargs: answers.pop(0))
    overlay_linux.quit_without_server("http://app")
    assert answers == []
    overlay_linux.GLib.idle_add.assert_called_with(overlay_linux.Gtk.main_quit)


@pytest.mark.parametrize(("window_class", "is_game"), [
    ('"steam_app_2694490", "steam_app_2694490"', True),
    ('"pathofexile.exe", "pathofexile.exe"', True),  # Wine without Steam
    ('"PathOfExileSteam.exe", "PathOfExileSteam.exe"', True),
    ('"steam_app_26944901", "steam_app_26944901"', False),
    ('"firefox", "firefox"', False),
    ('"path of building.exe", "path of building.exe"', False),
    ('"trade-pathofexile", "chromium"', False),
])
def test_the_game_is_recognised_with_and_without_steam(overlay_linux, monkeypatch, window_class, is_game):
    def run(cmd, **_kwargs):
        listed = "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x4600007" if "-root" in cmd else f"WM_CLASS(STRING) = {window_class}"
        return SimpleNamespace(stdout=listed)

    monkeypatch.setattr(overlay_linux.subprocess, "run", run)
    assert overlay_linux.game_is_in_front() is is_game
