#!/usr/bin/python3
"""Path of Assistant — TRIAL of the in-game overlay on Linux (Wayland layer-shell).

This only answers "can it work?". It is not a finished feature; the Windows overlay is overlay_app.py.

It uses a normal window on top, a desktop shortcut the user approves, and the clipboard. It never
reads game memory, injects anything or sends input to the game.

Needs the system Python (not the venv) with: gtk3, gtk-layer-shell, webkit2gtk-4.1, python-gobject,
wl-clipboard, xorg-xprop. The Path of Assistant server must already be running.

    /usr/bin/python3 backend/overlay_linux.py
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable

os.environ["GDK_BACKEND"] = "wayland"  # layer-shell only exists on Wayland

try:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell, WebKit2
except (ImportError, ValueError) as exc:
    sys.exit(f"Missing a system package ({exc}). Start this with /usr/bin/python3, not the venv.")

from app.item_parser import is_poe_item_text
from overlay_app import MODE_GEOMETRY, _http_get_json, _http_post_json, _is_new_clip

GAME_CLASS = "steam_app_2694490"  # window class Steam gives PoE 2
DEFAULT_KEY = "CTRL+ALT+o"

# The overlay page talks to its window through window.pywebview.api; this is the small part the trial needs.
BRIDGE_JS = """
(() => {
  const send = (m) => { window.webkit.messageHandlers.poa.postMessage(m); return Promise.resolve({ok: true}); };
  window.pywebview = {api: {
    set_mode: (mode) => send("mode:" + mode),
    hide_overlay: () => send("hide"),
    close_overlay: () => send("quit"),
    get_hotkey: () => Promise.resolve({ok: true, hotkey: {vk: 0, mods: 0, label: %s}}),
  }};
})();
"""


def log(area: str, text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} [{area}] {text}", flush=True)


def game_is_in_front() -> bool:
    """PoE 2 runs through XWayland, so its window is visible to xprop like any other X11 window."""
    try:
        root = subprocess.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"], capture_output=True, text=True, timeout=2)
        window = root.stdout.split("#")[-1].strip()
        if not window.startswith("0x"):
            return False
        cls = subprocess.run(["xprop", "-id", window, "WM_CLASS"], capture_output=True, text=True, timeout=2)
        return f'"{GAME_CLASS}"' in cls.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


class Overlay:
    """The window: a layer-shell surface above everything, showing the normal overlay page."""

    def __init__(self, base_url: str, opacity: float, monitor: int | None) -> None:
        self.mode = "mini"
        self.window = Gtk.Window()
        self.window.set_app_paintable(True)
        visual = self.window.get_screen().get_rgba_visual()
        if visual:
            self.window.set_visual(visual)

        GtkLayerShell.init_for_window(self.window)
        GtkLayerShell.set_namespace(self.window, "path-of-assistant")
        GtkLayerShell.set_layer(self.window, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_anchor(self.window, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.TOP, 8)
        if monitor is not None:
            GtkLayerShell.set_monitor(self.window, Gdk.Display.get_default().get_monitor(monitor))

        content = WebKit2.UserContentManager()
        content.register_script_message_handler("poa")
        content.connect("script-message-received::poa", self._on_page_message)
        content.add_script(WebKit2.UserScript.new(
            BRIDGE_JS % json.dumps(DEFAULT_KEY.upper()),
            WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None))
        self.view = WebKit2.WebView.new_with_user_content_manager(content)
        self.view.set_background_color(Gdk.RGBA(0, 0, 0, 0))
        self.view.set_opacity(opacity)
        self.view.load_uri(f"{base_url}/overlay?native=1")
        self.window.add(self.view)
        self.window.connect("destroy", Gtk.main_quit)
        self.set_mode("mini")
        self.window.show_all()

    def set_mode(self, mode: str) -> None:
        had_keyboard = self.mode == "drawer" and self.window.get_visible()
        self.mode = mode if mode in MODE_GEOMETRY else "mini"
        width, height = MODE_GEOMETRY[self.mode]
        self.view.set_size_request(width, height)
        self.window.resize(width, height)
        # Mini and compare never take the keyboard. The drawer has a chat box, so it takes the keyboard
        # when it opens (as on Windows); a click on the game, or hiding it, gives the keyboard back.
        keyboard = GtkLayerShell.KeyboardMode.ON_DEMAND if self.mode == "drawer" else GtkLayerShell.KeyboardMode.NONE
        GtkLayerShell.set_keyboard_mode(self.window, keyboard)
        if had_keyboard and self.mode != "drawer":
            # KWin returns the keyboard to the game only when the window goes away, not when its mode changes
            self.window.hide()
            self.window.show()
        log("window", f"mode {self.mode} ({width}x{height})")

    def toggle(self) -> None:
        self.window.set_visible(not self.window.get_visible())
        log("window", "shown" if self.window.get_visible() else "hidden")

    def _on_page_message(self, _content: Any, result: Any) -> None:
        message = result.get_js_value().to_string()
        if message.startswith("mode:"):
            self.set_mode(message[5:])
        elif message == "hide":
            self.toggle()
        elif message == "quit":
            Gtk.main_quit()


class PortalShortcut:
    """One global shortcut through the desktop portal. KDE asks the user to approve or change the key."""

    BUS, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
    IFACE = "org.freedesktop.portal.GlobalShortcuts"

    def __init__(self, on_press: Callable[[], None]) -> None:
        self.on_press = on_press
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.count = 0
        try:
            # Tells the portal which app this is (~/.local/share/applications/path-of-assistant.desktop)
            self._call("org.freedesktop.host.portal.Registry", "Register",
                       GLib.Variant("(sa{sv})", ("path-of-assistant", {})))
        except GLib.Error as exc:
            log("hotkey", f"no app name registered: {exc.message}")
        self._request("CreateSession", lambda options: GLib.Variant("(a{sv})", (options,)), self._on_session,
                      {"session_handle_token": GLib.Variant("s", "poa")})

    def _call(self, iface: str, method: str, args: GLib.Variant) -> GLib.Variant:
        return self.bus.call_sync(self.BUS, self.PATH, iface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None)

    def _request(self, method: str, build: Callable[[dict], GLib.Variant], done: Callable[[int, dict], None],
                 extra: dict | None = None) -> None:
        self.count += 1
        token = f"poa{self.count}"
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        handle = f"{self.PATH}/request/{sender}/{token}"

        def on_response(_bus, _sender, _path, _iface, _signal, params) -> None:
            self.bus.signal_unsubscribe(sub)
            done(*params.unpack())

        sub = self.bus.signal_subscribe(self.BUS, "org.freedesktop.portal.Request", "Response", handle, None,
                                        Gio.DBusSignalFlags.NONE, on_response)
        try:
            self._call(self.IFACE, method, build({"handle_token": GLib.Variant("s", token), **(extra or {})}))
        except GLib.Error as exc:
            log("hotkey", f"{method} failed: {exc.message}")

    def _on_session(self, code: int, result: dict) -> None:
        if code != 0:
            log("hotkey", f"the portal refused a session (code {code})")
            return
        session = result["session_handle"]
        self.bus.signal_subscribe(self.BUS, self.IFACE, "Activated", self.PATH, None, Gio.DBusSignalFlags.NONE,
                                  lambda *signal: self.on_press())
        shortcut = ("toggle-overlay", {"description": GLib.Variant("s", "Show or hide the overlay"),
                                       "preferred_trigger": GLib.Variant("s", DEFAULT_KEY)})
        log("hotkey", "asking KDE for the shortcut; if a KDE window opens, approve it there")
        self._request("BindShortcuts",
                      lambda options: GLib.Variant("(oa(sa{sv})sa{sv})", (session, [shortcut], "", options)),
                      self._on_bound)

    def _on_bound(self, code: int, result: dict) -> None:
        keys = [props.get("trigger_description", "?") for _id, props in result.get("shortcuts", [])]
        log("hotkey", f"ready: {', '.join(keys) or 'no key set'}" if code == 0 else f"not approved (code {code})")


class ClipboardWatcher:
    """Reacts to a copy made while the game is in front; any other program's copy is never read."""

    def __init__(self, base_url: str, overlay: Overlay) -> None:
        self.base_url, self.overlay = base_url, overlay
        self.last_text, self.last_at = "", 0.0
        # wl-paste only reports "something changed" here (one empty line per copy), not the text
        self.proc = subprocess.Popen(["wl-paste", "--type", "text", "--watch", "echo"],
                                     stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        assert self.proc.stdout is not None
        started = time.monotonic()
        for _line in self.proc.stdout:
            if time.monotonic() - started < 0.5:
                continue  # wl-paste reports the existing clipboard once at start
            if not game_is_in_front():
                log("clipboard", "a copy in another program: not read")
                continue
            try:
                paste = subprocess.run(["wl-paste", "--no-newline", "--type", "text"], capture_output=True, timeout=3)
            except subprocess.TimeoutExpired:
                log("clipboard", "the clipboard did not answer; that copy is skipped")
                continue
            text = paste.stdout.decode("utf-8", "replace").strip()
            now = time.monotonic()
            if not is_poe_item_text(text) or not _is_new_clip(text, now, self.last_text, self.last_at):
                continue
            self.last_text, self.last_at = text, now
            log("clipboard", f"item copied in the game ({len(text)} characters)")
            reply = _http_post_json(f"{self.base_url}/api/overlay/compare-item",
                                    {"raw_text": text, "source": "clipboard"}, timeout=10)
            # The game can report one copy twice; the second report waits here while a slow compare runs
            self.last_at = time.monotonic()
            log("clipboard", "compared" if reply else "the server did not answer the compare request")
            if reply and self.overlay.mode == "mini":
                GLib.idle_add(self.overlay.set_mode, "compare")
        log("clipboard", "the clipboard watcher stopped")


def main() -> None:
    parser = argparse.ArgumentParser(description="Trial of the in-game overlay on Linux (Wayland)")
    parser.add_argument("--port", type=int, default=8765, help="port of the running Path of Assistant server")
    parser.add_argument("--opacity", type=float, default=0.85)
    parser.add_argument("--monitor", type=int, help="screen number from the list printed at start")
    args = parser.parse_args()

    base_url = f"http://127.0.0.1:{args.port}"
    if not _http_get_json(f"{base_url}/api/overlay/state", timeout=5):
        sys.exit(f"No Path of Assistant server on port {args.port}. Start the app first.")
    if not GtkLayerShell.is_supported():
        sys.exit("This desktop has no layer-shell support (needs a Wayland session such as KDE Plasma).")
    display = Gdk.Display.get_default()
    for number in range(display.get_n_monitors()):
        area = display.get_monitor(number).get_geometry()
        log("window", f"screen {number}: {display.get_monitor(number).get_model()} {area.width}x{area.height}")

    overlay = Overlay(base_url, args.opacity, args.monitor)
    PortalShortcut(overlay.toggle)
    clipboard = ClipboardWatcher(base_url, overlay)
    for number in (signal.SIGINT, signal.SIGTERM):  # Ctrl+C in the terminal, or a normal kill
        signal.signal(number, lambda *_: Gtk.main_quit())
    log("window", "running; press Ctrl+C here to stop")
    try:
        Gtk.main()
    finally:
        clipboard.proc.terminate()


if __name__ == "__main__":
    main()
