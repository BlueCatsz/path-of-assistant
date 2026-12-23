"""game.py <item file>: stands in for the game, a fullscreen X11 window with its window class.

It writes down its focus, keys and clicks. Ctrl+C copies the item, as in the game.
"""

import os
import sys
import time
from pathlib import Path

os.environ["GDK_BACKEND"] = "x11"
import gi  # noqa: E402

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

WINDOW_CLASS = "steam_app_2694490"
STYLE = b"window { background: linear-gradient(45deg, #1d4d2b, #c98b2b, #274b8f); } label { color: white; font-size: 40px; }"


def log(*words) -> None:
    print(time.strftime("%H:%M:%S"), "[game]", *words, flush=True)


def on_key(_window, event) -> None:
    name = Gdk.keyval_name(event.keyval)
    log("key", name)
    if name.lower() == "c" and event.state & Gdk.ModifierType.CONTROL_MASK:
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(Path(sys.argv[1]).read_text(), -1)


GLib.set_prgname(WINDOW_CLASS)
Gdk.set_program_class(WINDOW_CLASS)
style = Gtk.CssProvider()
style.load_from_data(STYLE)
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_USER)
window = Gtk.Window(title="Path of Exile 2", decorated=False)
window.add(Gtk.Label(label="STAND-IN GAME (X11, fullscreen)"))
window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
window.connect("map-event", lambda *_: window.fullscreen())
window.connect("focus-in-event", lambda *_: log("focus in"))
window.connect("focus-out-event", lambda *_: log("focus out"))
window.connect("key-press-event", on_key)
window.connect("button-press-event", lambda _window, event: log("click", int(event.x), int(event.y)))
window.show_all()
Gtk.main()
