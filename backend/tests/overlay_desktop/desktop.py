"""An invisible KDE desktop with its own D-Bus, settings, clipboard and screens. Nothing in it reaches the real one.

    /usr/bin/python3 desktop.py <folder> run <command ...>    run something in a desktop that is still running
    /usr/bin/python3 desktop.py <folder> stop                 end it and everything in it
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "poa-overlay-check"
FAKE_INPUT = CACHE / "fake_input" / "fake_input"
SYSTEM_PYTHON = "/usr/bin/python3"  # GTK belongs to the system, the app's own Python does not have it
REAL_DESKTOP = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")
# The names in brackets are the packages on Arch Linux
TOOLS = {
    "kwin_wayland": "kwin", "dbus-run-session": "dbus", "cmake": "cmake", "Xwayland": "xorg-xwayland",
    "wl-paste": "wl-clipboard", "xprop": "xorg-xprop",
}

# KDE offers a hotkey only to a program it has a menu entry for, and asks once whether the program may have it
MENU_ENTRY = """[Desktop Entry]
Type=Application
Name=Path of Assistant
Exec=true
"""
APPROVED_KEY = """[path-of-assistant]
_k_friendly_name=Path of Assistant
toggle-overlay=Ctrl+Alt+O,Ctrl+Alt+O,Open or close the overlay drawer
"""


def build_fake_input() -> None:
    """The small program that presses keys and clicks. It is only built again when its source changed."""
    missing = [f"{tool} ({package})" for tool, package in TOOLS.items() if not shutil.which(tool)]
    if missing:
        sys.exit(f"Not installed: {', '.join(missing)}")
    source = HERE / "fake_input"
    if FAKE_INPUT.exists() and FAKE_INPUT.stat().st_mtime > (source / "fake_input.cpp").stat().st_mtime:
        return
    for command in (["cmake", "-S", source, "-B", FAKE_INPUT.parent], ["cmake", "--build", FAKE_INPUT.parent]):
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"Building fake_input failed. It needs qt6-base and kwayland.\n{(done.stdout + done.stderr)[-3000:]}")


class Desktop:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.runtime, self.logs = folder / "runtime", folder / "log"
        self.links = self.logs / "links.txt"  # web links that were opened
        self.session = folder / "session"  # how to reach the desktop, written by the desktop itself
        self.socket = f"wl-poa-{zlib.crc32(str(folder).encode())}"
        self.env = {
            **{name: value for name, value in os.environ.items() if name not in REAL_DESKTOP},
            **{f"XDG_{name.upper()}_HOME": str(folder / name) for name in ("config", "cache", "state", "data")},
            "XDG_RUNTIME_DIR": str(self.runtime), "XDG_CURRENT_DESKTOP": "KDE", "XDG_SESSION_TYPE": "wayland",
            "KDE_FULL_SESSION": "true", "KDE_SESSION_VERSION": "6", "QT_QPA_PLATFORM": "wayland",
            "KWIN_WAYLAND_NO_PERMISSION_CHECKS": "1", "KWIN_SCREENSHOT_NO_PERMISSION_CHECKS": "1",
            "BROWSER": str(folder / "browser"), "WAYLAND_DISPLAY": self.socket,
        }
        self._join()

    def start(self, screens: int = 1) -> None:
        if self.pids():
            sys.exit(f"Still running from last time. End it with: {SYSTEM_PYTHON} {__file__} {self.folder} stop")
        for old in (self.folder / name for name in ("config", "state", "data", "log")):
            shutil.rmtree(old, ignore_errors=True)
        self.session.unlink(missing_ok=True)
        self.runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._write("data/applications/path-of-assistant.desktop", MENU_ENTRY)
        self._write("config/kglobalshortcutsrc", APPROVED_KEY)
        self._write("browser", f'#!/bin/sh\necho "$1" >> "{self.links}"\n').chmod(0o755)
        self.spawn(
            # Helpers that D-Bus starts need the screen's name; KWin itself must not see it, or it opens a window there
            "dbus-run-session", "--", "env", "-u", "WAYLAND_DISPLAY", "kwin_wayland", "--virtual", "--width", "1920", "--height", "1080",
            "--output-count", screens, "--socket", self.socket, "--xwayland", "--no-lockscreen",
            'sh -c "env -0 > session.new && mv session.new session"', log="kwin", cwd=self.folder,
        )
        for _ in range(75):
            if self.session.exists():
                return self._join()
            time.sleep(0.2)
        self.stop()
        sys.exit(f"The test desktop did not start: {self.logs / 'kwin.log'}")

    def _write(self, name: str, text: str) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def _join(self) -> None:
        if self.session.exists():
            told = dict(entry.split("=", 1) for entry in self.session.read_text().split("\0") if "=" in entry)
            self.env |= {name: told[name] for name in ("DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS")}

    def spawn(self, *command, log: str, cwd: Path | None = None) -> subprocess.Popen:
        """Start a program in the desktop. What it says goes to log/<log>.log."""
        self.logs.mkdir(parents=True, exist_ok=True)
        with (self.logs / f"{log}.log").open("w") as out:
            return subprocess.Popen(list(map(str, command)), env=self.env, cwd=cwd, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=out, start_new_session=True)

    def run(self, *command) -> str:
        words = list(map(str, command))
        return subprocess.run(words, env=self.env, capture_output=True, text=True, timeout=20, check=True).stdout

    def input(self, actions: str) -> None:
        """Keys and clicks as fake_input.cpp reads them, for example "move 300 800 click key 29 46"."""
        self.run(FAKE_INPUT, *actions.split())

    def screenshot(self, name: str) -> Path:
        path = self.folder / f"{name}.png"
        self.run(SYSTEM_PYTHON, HERE / "screenshot.py", path)
        return path

    def brightness(self, x: int, y: int) -> int:
        return int(self.run(SYSTEM_PYTHON, HERE / "screenshot.py", self.folder / "pixel.png", x, y))

    def pids(self, words: str = "") -> list[int]:
        """The desktop's programs, those with these words in their command line."""
        found = []
        for process in Path("/proc").glob("[0-9]*"):
            try:
                command = (process / "cmdline").read_bytes().split(b"\0")
                # KWin has extra rights, so Linux hides its environment: it is known by its socket
                ours = (self.socket.encode() in command and b"kwin_wayland" in command[0]) or (
                    f"XDG_RUNTIME_DIR={self.runtime}".encode() in (process / "environ").read_bytes().split(b"\0"))
            except OSError:  # it just ended, or it belongs to someone else
                continue
            if ours and words in b" ".join(command).decode(errors="replace"):
                found.append(int(process.name))
        return found

    def end(self, pids: list[int], seconds: float = 5) -> None:
        """Ask the programs to end, and make them after some seconds."""
        self._signal(pids, signal.SIGTERM)
        deadline = time.monotonic() + seconds
        while (left := list(filter(_runs, pids))) and time.monotonic() < deadline:
            time.sleep(0.1)
        self._signal(left, signal.SIGKILL)

    @staticmethod
    def _signal(pids: list[int], number: int) -> None:
        for pid in pids:
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                pass

    def stop(self) -> list[str]:
        """End everything in the desktop. Returns what is left, which should be nothing."""
        for _ in range(3):  # D-Bus may start a helper again while the others end
            if pids := self.pids():
                self.end(pids)
        self.session.unlink(missing_ok=True)
        mounts = [line.split()[1] for line in Path("/proc/mounts").read_text().splitlines() if str(self.folder) in line]
        return [f"process {pid}" for pid in self.pids()] + [f"mount {mount}" for mount in mounts]


def _runs(pid: int) -> bool:
    """False for a program that ended and only waits for its parent to notice."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[2] not in ("run", "stop"):
        sys.exit(__doc__)
    this = Desktop(Path(sys.argv[1]).resolve())
    print("\n".join(this.stop()) or "ended" if sys.argv[2] == "stop" else this.run(*sys.argv[3:]))
