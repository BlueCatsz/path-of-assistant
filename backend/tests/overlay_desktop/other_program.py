"""other_program.py <item file> <seconds> <x>: another program in front for some seconds, which also copies an item."""

import os
import sys
from pathlib import Path

os.environ["GDK_BACKEND"] = "x11"
import gi  # noqa: E402

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

item, seconds, x = Path(sys.argv[1]).read_text(), float(sys.argv[2]), int(sys.argv[3])
window = Gtk.Window(title="Another program", default_width=400, default_height=300)
window.move(x, 600)
window.connect("focus-in-event", lambda *_: print("in front", flush=True))
window.show_all()
window.present()
GLib.timeout_add(1000, lambda: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(item.replace("Storm", "Secret"), -1))
GLib.timeout_add(int(seconds * 1000), Gtk.main_quit)
Gtk.main()
