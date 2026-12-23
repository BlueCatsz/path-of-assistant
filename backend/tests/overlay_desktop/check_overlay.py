"""Checks the Linux overlay in an invisible desktop with a stand-in game: keys, clicks, copies, focus and screens.

    cd backend && .venv/bin/python tests/overlay_desktop/check_overlay.py

The parts run at the same time, each in a desktop of its own. The real desktop, app and data are not touched.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from desktop import CACHE, HERE, SYSTEM_PYTHON, Desktop, build_fake_input

ITEM = HERE / "item.txt"
KEY_A, COPY, HOTKEY = "key 30", "key 29 46", "key 29 56 24"  # A, Ctrl+C, Ctrl+Alt+O
CLICK_GAME = "move 300 800 click"

# Where things are on a screen of 1920x1080. After a change of the overlay's page, look at the pictures in the folder
# that is printed at the end and correct these.
BAR, GRIP, LOCK, COMPARE = "870 27", "805 27", "1113 27", "997 27"
MINIMISE_CARD = "1152 25"
TAB_AI, TAB_BUILD = "960 100", "1110 100"
CHAT_BOX, SUPPORT_LINK = "925 597", "1130 646"
CHANGE_KEY, QUIT = "1110 530", "1100 584"


class Log:
    """What a program wrote since the last ``forget``."""

    def __init__(self, path: Path) -> None:
        self.path, self.start = path, 0

    def _all(self) -> str:
        return self.path.read_text(errors="replace") if self.path.exists() else ""

    def forget(self) -> None:
        self.start = len(self._all())

    @property
    def new(self) -> str:
        return self._all()[self.start:]

    def wait(self, words: str, seconds: float = 8) -> bool:
        return wait_until(lambda: words in self.new, seconds)


def wait_until(true, seconds: float = 8) -> bool:
    deadline = time.monotonic() + seconds
    while not true():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Checks:
    def __init__(self, part: str) -> None:
        self.desktop = Desktop(CACHE / part)
        self.app_folder = self.desktop.folder / "app"
        self.port = free_port()
        self.overlay = Log(self.desktop.logs / "overlay.log")
        self.game = Log(self.desktop.logs / "game.log")
        self.failed: list[str] = []

    # -- helpers ------------------------------------------------------------------------------------------------
    def check(self, name: str, ok: object, detail: object = "") -> None:
        print(f"  ok   {name}" if ok else f"  BAD  {name}   [{detail or self.overlay.new.strip()}]", flush=True)
        if not ok:
            self.failed.append(name)

    def forget(self) -> None:
        self.overlay.forget()
        self.game.forget()

    def do(self, actions: str, settle: float = 0.6) -> None:
        self.desktop.input(actions)
        time.sleep(settle)

    def click(self, place: str, settle: float = 0.8) -> None:
        self.do(f"move {place} click", settle)

    def api(self, path: str, body: dict | None = None) -> dict:
        url = f"http://127.0.0.1:{self.port}/api/overlay/{path}"
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data, {"content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.load(answer)

    def set(self, **settings) -> None:
        self.api("config", settings)
        time.sleep(1.2)

    def copy_in_game(self) -> None:
        self.do(CLICK_GAME)
        self.forget()
        self.do(COPY, 0)

    def game_has_keyboard(self) -> bool:
        self.game.forget()
        self.do(KEY_A, 0)
        return self.game.wait("key a", 3)

    def start_game(self) -> None:
        self.game.start = 0
        self.desktop.spawn(SYSTEM_PYTHON, HERE / "game.py", ITEM, log="game")
        if not self.game.wait("focus in"):
            sys.exit(f"The stand-in game did not start:\n{self.game.new}")

    def other_program(self, seconds: float, x: int = 100) -> None:
        """Another program in front, for some seconds."""
        log = Log(self.desktop.logs / "other.log")
        self.desktop.spawn(SYSTEM_PYTHON, HERE / "other_program.py", ITEM, seconds, x, log="other")
        if not log.wait("in front"):
            sys.exit(f"The other program did not start:\n{log.new}")

    def spawn_overlay(self) -> None:
        self.overlay.start = 0
        script = self.app_folder / "backend" / "overlay_linux.py"
        self.desktop.spawn(SYSTEM_PYTHON, script, "--port", self.port, log="overlay")

    def start_overlay(self) -> None:
        self.spawn_overlay()
        if not self.overlay.wait("[hotkey] key:", 20):
            sys.exit(f"The overlay did not start:\n{self.overlay.new}")
        time.sleep(3)  # its page loads
        self.do(CLICK_GAME)

    def overlays(self) -> list[int]:
        return self.desktop.pids("backend/overlay_linux.py")

    def clipboard_watchers(self) -> list[int]:
        return self.desktop.pids("wl-paste --type text --watch")

    def nothing_runs(self) -> bool:
        """Neither the overlay nor its helpers."""
        programs = "backend/overlay_linux.py", "wl-paste --type text --watch", "xprop -root -spy"
        return wait_until(lambda: not any(map(self.desktop.pids, programs)), 6)

    # -- the parts ----------------------------------------------------------------------------------------------
    def keyboard(self) -> None:
        self.check("the game keeps the keyboard with the bar open", self.game_has_keyboard())
        self.forget()
        self.do(HOTKEY)
        self.check("the hotkey opens the drawer", self.overlay.wait("mode drawer"))
        self.desktop.screenshot("drawer")
        self.do(HOTKEY)
        self.check("the hotkey closes it again", self.overlay.wait("mode mini"))
        self.check("the game has the keyboard back", self.game_has_keyboard())
        self.other_program(3)
        self.forget()
        self.do(HOTKEY)
        self.check("the hotkey does nothing in another program",
                   self.overlay.wait("ignored") and "mode" not in self.overlay.new)
        self.game.wait("focus in")

    def copies(self) -> None:
        self.copy_in_game()
        self.do(COPY, 0)
        self.check("an item copied in the game opens the card",
                   self.overlay.wait("mode compare", 20) and self.overlay.wait("compared", 20))
        time.sleep(1.5)
        self.check("one copy reported twice is compared once", self.overlay.new.count("item copied in the game") == 1)
        self.desktop.screenshot("card")
        self.click(MINIMISE_CARD)
        self.check("the card's minimise button goes to the bar", self.overlay.wait("mode mini"))
        recent = [entry["comparison"]["candidate"]["name"] for entry in self.api("recent-items")["items"]]
        self.check("the copied item is in the list of recent items", recent == ["Storm Song"], recent)
        self.forget()
        self.other_program(3)
        self.check("a copy in another program is not read",
                   self.overlay.wait("not read") and "item copied" not in self.overlay.new)
        self.game.wait("focus in")

        self.check("the clipboard is watched", self.clipboard_watchers())
        self.set(auto_compare_clipboard=False)
        self.check("auto-compare off: nothing watches the clipboard", not self.clipboard_watchers())
        self.copy_in_game()
        time.sleep(2)
        self.check("auto-compare off: a copy is ignored", "clipboard" not in self.overlay.new)
        self.forget()
        self.click(COMPARE)
        self.check("auto-compare off: the bar's compare button works",
                   self.overlay.wait("mode compare") and self.overlay.wait("compared"))
        self.click(MINIMISE_CARD)
        self.set(auto_compare_clipboard=True)
        self.copy_in_game()
        self.check("auto-compare on again: compared", self.overlay.wait("compared"))
        self.click(MINIMISE_CARD)

    def result_in_the_bar(self) -> None:
        self.set(compare_in_bar=True)
        self.copy_in_game()
        self.check("the result stays in the bar", self.overlay.wait("compared", 20) and "mode" not in self.overlay.new)
        time.sleep(0.5)
        self.desktop.screenshot("bar_result")
        self.check("the game keeps the keyboard with the result open", self.game_has_keyboard())
        self.click(BAR)
        self.check("a click on the result opens the card", self.overlay.wait("mode compare"))
        self.click(MINIMISE_CARD)
        self.set(compare_in_bar=False)
        self.copy_in_game()
        self.check("switched off again: the card opens", self.overlay.wait("mode compare"))
        self.click(MINIMISE_CARD)

    def lock(self) -> None:
        self.forget()
        self.click(BAR)
        self.check("unlocked: a click on the bar does not reach the game", "click" not in self.game.new, self.game.new)
        self.click(LOCK)
        self.check("the lock button locks", self.overlay.wait("locked: clicks go through"))
        self.game.forget()
        self.click(BAR)
        self.check("locked: a click on the bar reaches the game", self.game.wait(f"click {BAR}"), self.game.new)
        self.do(HOTKEY)
        self.check("the hotkey unlocks and opens the drawer",
                   self.overlay.wait("unlocked") and self.overlay.wait("mode drawer"))
        self.check("the app knows that it is unlocked", self.api("state")["preferences"]["click_through"] is False)
        self.game.forget()
        self.click("960 400")
        self.check("the drawer takes clicks", "click" not in self.game.new, self.game.new)
        self.do(HOTKEY, 1)
        self.do(CLICK_GAME)
        self.game.forget()
        self.click(BAR)
        self.check("the bar takes clicks again", "click" not in self.game.new, self.game.new)

    def drawer(self) -> None:
        self.do(CLICK_GAME)
        self.do(HOTKEY, 1.2)
        self.click(TAB_AI)
        self.game.forget()
        self.do(f"move {CHAT_BOX} click key 35 key 23")
        self.desktop.screenshot("typing")
        self.check("typing in the chat box does not reach the game", "key" not in self.game.new, self.game.new)
        self.do(CLICK_GAME)
        self.check("a click on the game gives the keyboard back, drawer open", self.game_has_keyboard())
        self.click(SUPPORT_LINK)
        links = Log(self.desktop.links)
        self.check("a link opens in the normal browser", links.wait("http"))
        self.click(TAB_BUILD)
        self.desktop.screenshot("tab_build")
        self.click(CHANGE_KEY)
        settings = "systemsettings"
        self.check("changing the key opens the desktop's own settings", wait_until(lambda: self.desktop.pids(settings)))
        time.sleep(1.5)
        self.desktop.screenshot("change_key")
        self.desktop.end(self.desktop.pids(settings))
        self.do("move 960 500 scroll 400")
        self.desktop.screenshot("quit")
        self.click(QUIT)
        self.check("Quit overlay quits", self.nothing_runs())

    def settings(self) -> None:
        point = 960, 44  # an empty place in the bar
        self.set(opacity=1.0)
        solid = self.desktop.brightness(*point)
        self.set(opacity=0.4)
        faint = self.desktop.brightness(*point)
        self.check("opacity changes at once", faint > solid + 60, f"{solid} {faint}")
        self.do(CLICK_GAME)
        self.forget()
        self.set(auto_hide_outside_poe2=True)
        self.check("auto-hide: stays while the game is in front", "hidden" not in self.overlay.new)
        self.other_program(3)
        self.check("auto-hide: hidden in another program", self.overlay.wait("hidden"))
        self.check("auto-hide: back with the game", self.overlay.wait("shown"))
        self.do(CLICK_GAME)
        self.forget()
        self.do(HOTKEY, 2)
        self.check("auto-hide: the drawer stays although it has the keyboard",
                   "mode drawer" in self.overlay.new and "hidden" not in self.overlay.new)
        self.do(HOTKEY, 1.2)
        self.forget()
        self.other_program(5)
        self.overlay.wait("hidden")
        self.game.forget()
        self.api("config", {"auto_hide_outside_poe2": False})
        self.check("auto-hide switched off while hidden: shown again", self.overlay.wait("shown", 2))
        self.game.wait("focus in")

    def moving(self) -> None:
        self.do(CLICK_GAME)
        x, y = map(int, GRIP.split())
        left, top = self.drag((x, y), (x - 400, y + 320))
        self.check("the bar follows the mouse", (left, top) == (390, 328), (left, top))
        self.desktop.screenshot("moved")
        left, top = self.drag((left + 15, top + 19), (0, top + 19))
        self.check("it stops at the edge of the screen", (left, top) == (0, 328), (left, top))
        self.desktop.end(self.overlays())
        self.check("it ends cleanly", self.nothing_runs())
        self.start_overlay()
        left, top = self.drag((15, 347), (25, 347))
        self.check("after a restart it is at the same place", (left, top) == (10, 328), (left, top))
        self.check("after a restart the settings are kept", self.api("state")["preferences"]["opacity"] == 0.4)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> tuple[int, int]:
        """Drag the bar with small steps, as a hand does. Returns its new place."""
        self.forget()
        (x, y), (to_x, to_y) = start, end
        steps = " ".join(f"move {x + (to_x - x) * i // 40} {y + (to_y - y) * i // 40} wait 20" for i in range(1, 41))
        # The bar moves under the pointer, and only a moving pointer is told where it is now: so it first goes to the side
        self.do(f"move {x + 3} {y} move {x} {y} down {steps} wait 200 up", 0)
        self.overlay.wait("moved to", 3)
        place = re.search(r"moved to (-?\d+),(-?\d+)", self.overlay.new)
        return (int(place[1]), int(place[2])) if place else (-1, -1)

    def two_screens(self) -> None:
        self.desktop.end(self.desktop.pids("game.py"))
        self.desktop.end(self.overlays())
        log = Log(self.app_folder / "backend" / "data" / "overlay.log")
        for left in (1920, 0):
            self.other_program(6, left + 100)
            time.sleep(1.5)
            self.click(f"{left + 250} 750")  # as a click on the app's Overlay button: the user is on this screen
            self.api("launch", {})
            log.wait("on screen")
            place = re.findall(r"on screen .* at (\d+),0", log.new)
            side = "right" if left else "left"
            self.check(f"without the game it opens where the user is, {side} screen", place == [str(left)], place)
            self.desktop.end(self.overlays())
            wait_until(lambda: not self.desktop.pids("other_program.py"))
        self.start_game()

    def button_in_the_app(self) -> None:
        self.nothing_runs()
        self.check("the app sees that no overlay runs", self.api("state")["overlay_running"] is False)
        answer = self.api("launch", {})
        wait_until(lambda: self.api("state")["drawer_key"], 10)
        state, running = self.api("state"), self.overlays()
        self.check("the button starts the overlay",
                   answer["launched"] and state["overlay_running"] and len(running) == 1, answer)
        self.check("the app names the key of the desktop", state["drawer_key"] == "Ctrl+Alt+O", state["drawer_key"])
        self.check("a second press starts no second one",
                   self.api("launch", {})["already_running"] and self.overlays() == running)
        self.spawn_overlay()
        self.check("starting it by hand as well is refused",
                   self.overlay.wait("already running") and self.overlays() == running)
        self.api("command", {"command": "quit"})
        self.check("the quit command ends it",
                   self.nothing_runs() and self.api("state")["overlay_running"] is False)
        self.api("launch", {})
        self.api("close", {})
        self.check("pressing the button again closes it", self.nothing_runs())
        self.api("launch", {})
        for pid in self.overlays():
            os.kill(pid, signal.SIGSTOP)  # as when it hangs
        self.api("close", {})
        self.check("the button also closes an overlay that hangs", self.nothing_runs())
        self.api("launch", {})
        self.desktop.end(self.desktop.pids("app_copy.py"))
        self.check("the overlay ends after the app was closed", wait_until(lambda: not self.overlays(), 50))


PARTS = {
    "copies": (Checks.copies, Checks.result_in_the_bar),
    "drawer": (Checks.keyboard, Checks.lock, Checks.drawer),
    "settings": (Checks.settings, Checks.moving),
    "button": (Checks.two_screens, Checks.button_in_the_app),
}


def run_part(part: str, keep: bool) -> int:
    checks = Checks(part)
    folder = checks.desktop.folder
    try:
        checks.desktop.start(screens=2 if part == "button" else 1)
        checks.desktop.spawn(sys.executable, HERE / "app_copy.py", checks.app_folder, "--port", checks.port, log="app")
        app = Log(checks.desktop.logs / "app.log")
        if not app.wait("\nready", 60):
            sys.exit(f"The copy of the app did not start:\n{app.new[-2000:]}")
        checks.start_game()
        checks.start_overlay()
        for step in PARTS[part]:
            print(step.__name__.replace("_", " ").capitalize(), flush=True)
            step(checks)
    finally:
        if keep:
            print(f"Still running, app on http://127.0.0.1:{checks.port}. End it with:\n"
                  f"{SYSTEM_PYTHON} {HERE / 'desktop.py'} {folder} stop")
        elif left := checks.desktop.stop():
            checks.check("everything ended", False, left)
    return len(checks.failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", choices=PARTS, help="only this part")
    parser.add_argument("--keep", action="store_true", help="with --part: leave its desktop running for a look")
    args = parser.parse_args()
    if args.part:
        build_fake_input()
        return run_part(args.part, args.keep)
    if args.keep:
        parser.error("--keep needs --part")
    build_fake_input()
    started = time.monotonic()
    running = [subprocess.Popen([sys.executable, __file__, "--part", part], text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for part in PARTS]
    results = [(process.communicate()[0], process.returncode) for process in running]
    print("".join(output for output, _ in results))
    bad = [part for part, (_, code) in zip(PARTS, results) if code]
    verdict = f"Failed: {', '.join(bad)}" if bad else "All checks passed"
    print(f"{verdict} ({time.monotonic() - started:.0f} s). Pictures and logs: {CACHE}")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
