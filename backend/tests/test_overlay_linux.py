"""Linux overlay: which clipboard reports lead to a compare. GTK is replaced by a stand-in, so this runs anywhere."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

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

        def read_clipboard(cmd, **_kwargs):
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
            run=read_clipboard, Popen=lambda *_args, **_kwargs: SimpleNamespace(stdout=lines()),
            PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired))
        monkeypatch.setattr(overlay_linux, "threading", MagicMock())  # no thread: the loop runs below
        watcher = overlay_linux.ClipboardWatcher("http://app", SimpleNamespace(mode="compare", set_mode=None))
        watcher._loop()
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
