#!/usr/bin/python3
"""Path of Assistant — TRIAL of the in-game overlay on Linux (Wayland layer-shell).

This only answers "can it work?". It is not a finished feature; the Windows overlay is overlay_app.py.

It uses a normal window on top, a desktop shortcut the user approves, and the clipboard. It never
reads game memory, injects anything or sends input to the game.

Needs the system Python (not the venv) with: gtk3, gtk-layer-shell, webkit2gtk-4.1 (2.40 or newer),
python-gobject, python-cairo, wl-clipboard, xorg-xprop. The Path of Assistant server must already be running.

    /usr/bin/python3 backend/overlay_linux.py
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any, Callable

os.environ["GDK_BACKEND"] = "wayland"  # layer-shell only exists on Wayland

try:
    import cairo
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    gi.require_version("JavaScriptCore", "4.1")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell, JavaScriptCore, WebKit2
except (ImportError, ValueError) as exc:
    sys.exit(f"Missing a system package ({exc}). Start this with /usr/bin/python3, not the venv.")

from app.item_parser import is_poe_item_text
from overlay_app import (
    MODE_GEOMETRY,
    POSITIONS_PATH,
    _anchor_from_rect,
    _http_get_json,
    _http_post_json,
    _is_new_clip,
    _load_anchor,
    _origin_from_anchor,
    _resolve_position,
    _save_anchor,
)

GAME_CLASS = "steam_app_2694490"  # window class Steam gives PoE 2
DEFAULT_KEY = "CTRL+ALT+o"

# The overlay page talks to its window through window.pywebview.api, as on Windows. Every call gets an answer.
# The desktop does not move this kind of window, so the page also reports how far the pointer dragged its handle.
BRIDGE_JS = """
(() => {
  const call = (name) => async (...args) =>
    JSON.parse(await window.webkit.messageHandlers.poa.postMessage(JSON.stringify([name, ...args])));
  const api = Object.fromEntries(%s.map((name) => [name, call(name)]));
  window.pywebview = {api};

  let grab = null, moving = false, moved = false;
  const frame = () => new Promise(requestAnimationFrame);
  const move = async (e) => {
    if (!grab || moving || (e.clientX === grab[0] && e.clientY === grab[1])) return;
    moving = moved = true;  // until the window has moved, the pointer is still measured from the old place
    await api.drag_by(e.clientX - grab[0], e.clientY - grab[1]);
    await frame(); await frame();
    moving = false;
  };
  document.addEventListener("pointerdown", (e) => {
    const handle = e.button === 0 && e.target.closest(".pywebview-drag-region");
    if (!handle) return;
    handle.setPointerCapture(e.pointerId);
    grab = [e.clientX, e.clientY];
    moved = false;
  }, true);
  document.addEventListener("pointermove", move, true);
  for (const end of ["pointerup", "pointercancel"])
    document.addEventListener(end, () => {  // its position can still be from before the last move: not used
      if (grab && moved) api.drag_end();
      grab = null;
    }, true);
})();
"""


def log(area: str, text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} [{area}] {text}", flush=True)


def open_in_browser(uri: str) -> None:
    if uri.startswith(("http://", "https://")):
        webbrowser.open(uri)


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

    # What the page may call, by the same names as OverlayBridge in overlay_app.py
    PAGE_CALLS = ("set_mode", "set_opacity", "set_click_through", "set_auto_compare", "set_auto_hide",
                  "compare_clipboard_now", "get_hotkey", "set_hotkey", "change_hotkey", "close_overlay",
                  "drag_by", "drag_end")

    def __init__(self, base_url: str, monitor: Any, preferences: dict[str, Any]) -> None:
        self.base_url = base_url
        self.mode = "mini"
        self.hotkey_label = DEFAULT_KEY.upper()
        self.shortcut: PortalShortcut | None = None
        self.click_through = False
        self.auto_hide = False
        self.clipboard = ClipboardWatcher(base_url, self)
        self.front = FrontWatcher(self.update_visibility)

        area = monitor.get_geometry()
        self.screen = (0, 0, area.width, area.height)
        name = re.sub(r"[^A-Za-z0-9]+", "-", f"{monitor.get_model() or 'screen'}-{area.width}x{area.height}")
        self.position_file = POSITIONS_PATH.with_name(f"overlay_positions_{name}.json")
        self.anchor = _load_anchor(self.position_file)
        self.x = self.y = 0

        self.window = Gtk.Window()
        self.window.set_app_paintable(True)
        visual = self.window.get_screen().get_rgba_visual()
        if visual:
            self.window.set_visual(visual)

        GtkLayerShell.init_for_window(self.window)
        GtkLayerShell.set_namespace(self.window, "path-of-assistant")
        GtkLayerShell.set_layer(self.window, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_monitor(self.window, monitor)
        GtkLayerShell.set_exclusive_zone(self.window, -1)  # measured from the screen's edge, not from a panel
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.LEFT):
            GtkLayerShell.set_anchor(self.window, edge, True)

        content = WebKit2.UserContentManager()
        content.connect("script-message-with-reply-received::poa", self._on_page_call)
        content.register_script_message_handler_with_reply("poa", None)
        content.add_script(WebKit2.UserScript.new(
            BRIDGE_JS % json.dumps(self.PAGE_CALLS),
            WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None))
        # GTK would draw drop-down lists in the desktop's colours: light text on white
        content.add_style_sheet(WebKit2.UserStyleSheet.new(
            "select { appearance: none; }", WebKit2.UserContentInjectedFrames.TOP_FRAME,
            WebKit2.UserStyleLevel.USER, None, None))
        self.view = WebKit2.WebView.new_with_user_content_manager(content)
        # Without this an updated app could still show its old page here
        self.view.get_context().set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        self.view.set_background_color(Gdk.RGBA(0, 0, 0, 0))
        self.view.connect("decide-policy", self._on_link)
        self.view.connect("create", lambda _view, action: open_in_browser(action.get_request().get_uri()))
        self.view.load_uri(f"{base_url}/overlay?native=1")
        self.window.add(self.view)
        self.window.connect("destroy", Gtk.main_quit)
        self.window.connect("notify::is-active", lambda *_: self.update_visibility())
        self.set_mode("mini")
        self.view.show()
        self.window.show()

        self.set_opacity(preferences.get("opacity", 0.94))
        self.set_auto_compare(preferences.get("auto_compare_clipboard", True))
        self.set_auto_hide(preferences.get("auto_hide_outside_poe2", False))
        if preferences.get("click_through"):
            self._publish_unlocked()  # a new overlay always starts clickable

    # --- called by the page -------------------------------------------------------------------------------

    def set_mode(self, mode: str) -> None:
        had_keyboard = self.mode == "drawer" and self.window.get_visible()
        self.mode = mode if mode in MODE_GEOMETRY else "mini"
        if self.mode != "mini" and self.click_through:
            self.set_click_through(False)
            self._publish_unlocked()
        width, height = MODE_GEOMETRY[self.mode]
        self.view.set_size_request(width, height)
        self.window.resize(width, height)
        saved = _origin_from_anchor(self.anchor, (width, height)) if self.anchor else None
        self._place(saved)
        # Mini and compare never take the keyboard. The drawer has a chat box, so it takes the keyboard
        # when it opens (as on Windows); a click on the game, or closing it, gives the keyboard back.
        keyboard = GtkLayerShell.KeyboardMode.ON_DEMAND if self.mode == "drawer" else GtkLayerShell.KeyboardMode.NONE
        GtkLayerShell.set_keyboard_mode(self.window, keyboard)
        if had_keyboard and self.mode != "drawer":
            # KWin returns the keyboard to the game only when the window goes away, not when its mode changes
            self.window.hide()
            self.window.show()
        log("window", f"mode {self.mode} ({width}x{height})")

    def set_opacity(self, opacity: float) -> None:
        self.view.set_opacity(max(0.35, min(1.0, float(opacity))))

    def set_click_through(self, enabled: bool) -> None:
        """Locked: the window takes no clicks at all, they reach the game. Only the hotkey can unlock it."""
        self.click_through = bool(enabled)
        if self.click_through and self.mode != "mini":
            self.set_mode("mini")
        self.window.input_shape_combine_region(cairo.Region() if self.click_through else None)
        log("window", "locked: clicks go through" if self.click_through else "unlocked")

    def set_auto_compare(self, enabled: bool) -> None:
        self.clipboard.start() if enabled else self.clipboard.stop()

    def set_auto_hide(self, enabled: bool) -> None:
        self.auto_hide = bool(enabled)
        self.front.start() if enabled else self.front.stop()
        self.update_visibility()

    def compare_clipboard_now(self) -> dict[str, Any]:
        """The page's own button, so it also reads a copy that was made outside the game."""
        text = read_clipboard()
        if not is_poe_item_text(text):
            return {"ok": False, "reason": "Clipboard does not contain a PoE 2 Ctrl+C item."}
        return {"ok": True} if self.clipboard.compare(text, "hotkey") \
            else {"ok": False, "reason": "Backend comparison request failed."}

    def get_hotkey(self) -> dict[str, Any]:
        return {"ok": True, "hotkey": {"vk": 0, "mods": 0, "label": self.hotkey_label}}

    def change_hotkey(self) -> None:
        """KDE owns the key, so its own window opens. A new key arrives through set_hotkey_label."""
        if self.shortcut:
            self.shortcut.configure()

    def set_hotkey(self, *_key: Any) -> dict[str, Any]:
        self.change_hotkey()
        return {**self.get_hotkey(), "ok": False, "reason": "Set this key in the desktop's own shortcut window."}

    def close_overlay(self) -> None:
        GLib.idle_add(Gtk.main_quit)

    def drag_by(self, dx: float, dy: float) -> None:
        self._place((self.x + round(dx), self.y + round(dy)))

    def drag_end(self) -> None:
        width, height = MODE_GEOMETRY[self.mode]
        self.anchor = _anchor_from_rect((self.x, self.y, self.x + width, self.y + height), self.screen)
        _save_anchor(self.position_file, self.anchor)
        log("window", f"moved to {self.x},{self.y}")

    # --- the rest -----------------------------------------------------------------------------------------

    def on_hotkey(self) -> None:
        """Switches between mini bar and drawer, as on Windows only while the game or the overlay is in front."""
        if not self.window.is_active() and not game_is_in_front():
            log("hotkey", "ignored: another program is in front")
            return
        self.set_mode("mini" if self.mode == "drawer" else "drawer")
        self._run_js(f'window.__poaOverlayCommand?.("toggle_drawer", {json.dumps({"mode": self.mode})})')

    def set_hotkey_label(self, label: str) -> None:
        self.hotkey_label = label
        self._run_js('window.dispatchEvent(new Event("pywebviewready"))')  # the page then asks for the key again

    def update_visibility(self) -> None:
        # is_active: the drawer has the keyboard, so the game is not in front but the player is still here
        visible = not self.auto_hide or self.window.is_active() or game_is_in_front()
        if visible != self.window.get_visible():
            self.window.set_visible(visible)
            log("window", "shown" if visible else "hidden: another program is in front")

    def _place(self, point: tuple[int, int] | None) -> None:
        size = MODE_GEOMETRY[self.mode]
        top_centre = ((self.screen[2] - size[0]) // 2, 8)  # keeps the game's minimap free
        self.x, self.y = _resolve_position(point, size, self.screen, top_centre)
        GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.LEFT, self.x)
        GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.TOP, self.y)

    def _publish_unlocked(self) -> None:
        threading.Thread(target=_http_post_json, daemon=True,
                         args=(f"{self.base_url}/api/overlay/config", {"click_through": False})).start()

    def _run_js(self, script: str) -> None:
        self.view.evaluate_javascript(script, -1, None, None, None, None)

    def _on_page_call(self, _content: Any, message: Any, reply: Any) -> bool:
        name, *args = json.loads(message.to_string())

        def answer(result: dict[str, Any] | None) -> None:
            text = json.dumps(result or {"ok": True})
            reply.return_value(JavaScriptCore.Value.new_string(message.get_context(), text))

        if name == "compare_clipboard_now":  # waits for the clipboard and the server, so not on this thread
            threading.Thread(target=lambda: GLib.idle_add(answer, self.compare_clipboard_now()), daemon=True).start()
        elif name in self.PAGE_CALLS:
            answer(getattr(self, name)(*args))
        return True

    def _on_link(self, _view: Any, decision: Any, kind: Any) -> bool:
        """Links to other sites open in the normal browser."""
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        uri = decision.get_navigation_action().get_request().get_uri()
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION and uri.startswith(f"{self.base_url}/"):
            return False
        decision.ignore()
        open_in_browser(uri)
        return True


class PortalShortcut:
    """One global shortcut through the desktop portal. KDE asks the user to approve or change the key."""

    BUS, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
    IFACE = "org.freedesktop.portal.GlobalShortcuts"

    def __init__(self, on_press: Callable[[], None], on_key: Callable[[str], None]) -> None:
        self.on_press, self.on_key = on_press, on_key
        self.session = ""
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
        session = self.session = result["session_handle"]
        self.bus.signal_subscribe(self.BUS, self.IFACE, "Activated", self.PATH, None, Gio.DBusSignalFlags.NONE,
                                  lambda *signal: self.on_press())
        self.bus.signal_subscribe(self.BUS, self.IFACE, "ShortcutsChanged", self.PATH, None, Gio.DBusSignalFlags.NONE,
                                  lambda *signal: self._report_key(signal[-1].unpack()[1]))
        shortcut = ("toggle-overlay", {"description": GLib.Variant("s", "Open or close the overlay drawer"),
                                       "preferred_trigger": GLib.Variant("s", DEFAULT_KEY)})
        log("hotkey", "asking KDE for the shortcut; if a KDE window opens, approve it there")
        self._request("BindShortcuts",
                      lambda options: GLib.Variant("(oa(sa{sv})sa{sv})", (session, [shortcut], "", options)),
                      self._on_bound)

    def _on_bound(self, code: int, result: dict) -> None:
        if code != 0:
            log("hotkey", f"not approved (code {code})")
        self._report_key(result.get("shortcuts", []) if code == 0 else [])

    def _report_key(self, shortcuts: list[tuple[str, dict]]) -> None:
        keys = next((props.get("trigger_description") for _id, props in shortcuts), "") or "—"
        log("hotkey", f"key: {keys}")
        self.on_key(keys.split(", ")[-1])  # KDE lists its default first, then the user's own; the bar has room for one

    def configure(self) -> None:
        try:
            self._call(self.IFACE, "ConfigureShortcuts", GLib.Variant("(osa{sv})", (self.session, "", {})))
        except GLib.Error as exc:
            log("hotkey", f"the desktop's shortcut window did not open: {exc.message}")


def read_clipboard() -> str:
    try:
        paste = subprocess.run(["wl-paste", "--no-newline", "--type", "text"], capture_output=True, timeout=3)
    except subprocess.TimeoutExpired:
        log("clipboard", "the clipboard did not answer; that copy is skipped")
        return ""
    return paste.stdout.decode("utf-8", "replace").strip()


class LineWatcher:
    """Runs a program that prints one line per change, only while it is wanted."""

    COMMAND: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.proc: subprocess.Popen[str] | None = None

    def start(self) -> None:
        if self.proc is None:
            self.proc = subprocess.Popen(self.COMMAND, stdout=subprocess.PIPE, text=True)
            threading.Thread(target=self._loop, args=(self.proc,), daemon=True).start()

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            self.proc = None

    def _loop(self, proc: subprocess.Popen[str]) -> None:
        for _line in proc.stdout:
            if proc is self.proc:  # not a leftover line of a watcher that was just stopped
                self.on_change()

    def on_change(self) -> None:
        raise NotImplementedError


class FrontWatcher(LineWatcher):
    """Notices when another window comes to the front (needed for "hide outside the game")."""

    COMMAND = ("xprop", "-root", "-spy", "_NET_ACTIVE_WINDOW")

    def __init__(self, update: Callable[[], None]) -> None:
        super().__init__()
        self.update = update

    def on_change(self) -> None:
        # Going from the game to the drawer, there is a short moment in which neither is in front
        GLib.timeout_add(200, self.update)


class ClipboardWatcher(LineWatcher):
    """Reacts to a copy made while the game is in front; any other program's copy is never read."""

    # wl-paste only reports "something changed" here (one empty line per copy), not the text
    COMMAND = ("wl-paste", "--type", "text", "--watch", "echo")

    def __init__(self, base_url: str, overlay: Overlay) -> None:
        super().__init__()
        self.base_url, self.overlay = base_url, overlay
        self.last_text, self.last_at = "", 0.0
        self.started = 0.0

    def start(self) -> None:
        self.started = time.monotonic()
        super().start()
        log("clipboard", "watching for items copied in the game")

    def stop(self) -> None:
        super().stop()
        log("clipboard", "not watching")

    def on_change(self) -> None:
        if time.monotonic() - self.started < 0.5:
            return  # wl-paste reports the existing clipboard once at start
        if not game_is_in_front():
            log("clipboard", "a copy in another program: not read")
            return
        text = read_clipboard()
        now = time.monotonic()
        if not is_poe_item_text(text) or not _is_new_clip(text, now, self.last_text, self.last_at):
            return
        self.last_text = text
        log("clipboard", f"item copied in the game ({len(text)} characters)")
        self.compare(text, "clipboard")
        # The game can report one copy twice; the second report waits here while a slow compare runs
        self.last_at = time.monotonic()

    def compare(self, text: str, source: str) -> bool:
        reply = _http_post_json(f"{self.base_url}/api/overlay/compare-item", {"raw_text": text, "source": source},
                                timeout=10)
        log("clipboard", "compared" if reply else "the server did not answer the compare request")
        if reply and self.overlay.mode == "mini":
            GLib.idle_add(self.overlay.set_mode, "compare")
        return bool(reply)


def main() -> None:
    parser = argparse.ArgumentParser(description="Trial of the in-game overlay on Linux (Wayland)")
    parser.add_argument("--port", type=int, default=8765, help="port of the running Path of Assistant server")
    parser.add_argument("--monitor", type=int, default=0, help="screen number from the list printed at start")
    args = parser.parse_args()

    base_url = f"http://127.0.0.1:{args.port}"
    state = _http_get_json(f"{base_url}/api/overlay/state", timeout=5)
    if not state:
        sys.exit(f"No Path of Assistant server on port {args.port}. Start the app first.")
    if not GtkLayerShell.is_supported():
        sys.exit("This desktop has no layer-shell support (needs a Wayland session such as KDE Plasma).")
    display = Gdk.Display.get_default()
    for number in range(display.get_n_monitors()):
        area = display.get_monitor(number).get_geometry()
        log("window", f"screen {number}: {display.get_monitor(number).get_model()} {area.width}x{area.height}")

    overlay = Overlay(base_url, display.get_monitor(args.monitor) or display.get_monitor(0),
                      state.get("preferences") or {})
    overlay.shortcut = PortalShortcut(overlay.on_hotkey, overlay.set_hotkey_label)
    for number in (signal.SIGINT, signal.SIGTERM):  # Ctrl+C in the terminal, or a normal kill
        signal.signal(number, lambda *_: Gtk.main_quit())
    log("window", "running; press Ctrl+C here to stop")
    try:
        Gtk.main()
    finally:
        overlay.clipboard.stop()
        overlay.front.stop()


if __name__ == "__main__":
    main()
