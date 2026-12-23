"""screenshot.py <file.png> [x y]: a picture of the whole test desktop, and how bright one point of it is (0 to 765)."""

import os
import sys
import threading

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib  # noqa: E402

BLUE_FIRST = (4, 5, 6)  # QImage's RGB32 and ARGB32 formats; the others KWin sends have red first, as PNG needs it

read_end, write_end = os.pipe()
pixels = bytearray()


def collect() -> None:
    while part := os.read(read_end, 1 << 20):
        pixels.extend(part)


reader = threading.Thread(target=collect, daemon=True)
reader.start()
files = Gio.UnixFDList.new()
handle = files.append(write_end)
answer, _ = Gio.bus_get_sync(Gio.BusType.SESSION).call_with_unix_fd_list_sync(
    "org.kde.KWin", "/org/kde/KWin/ScreenShot2", "org.kde.KWin.ScreenShot2", "CaptureWorkspace",
    GLib.Variant("(a{sv}h)", ({"include-cursor": GLib.Variant("b", True)}, handle)), None, 0, 10000, files, None)
os.close(write_end)
for descriptor in files.steal_fds():
    os.close(descriptor)
reader.join(10)

size = answer.unpack()[0]
width, height, stride = size["width"], size["height"], size["stride"]
if size["format"] in BLUE_FIRST:
    pixels[0::4], pixels[2::4] = pixels[2::4], pixels[0::4]
pixels[3::4] = b"\xff" * (len(pixels) // 4)
GdkPixbuf.Pixbuf.new_from_bytes(
    GLib.Bytes.new(bytes(pixels)), GdkPixbuf.Colorspace.RGB, True, 8, width, height, stride).savev(sys.argv[1], "png", [], [])
if len(sys.argv) > 2:
    start = int(sys.argv[3]) * stride + int(sys.argv[2]) * 4
    print(sum(pixels[start:start + 3]))
