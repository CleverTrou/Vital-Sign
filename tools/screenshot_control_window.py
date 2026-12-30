#!/usr/bin/env python3
"""Retake docs/control-window.png with staged content (macOS only).

Opens the real control window, but with demo readings, sources "demo" and
"hds", a placeholder IP address and a placeholder overlay path, so the
screenshot never shows your network or your home folder. Nothing is
started: no bridge, no Bluetooth, and your config.sh and overlay.json are not
read or written.

    .venv/bin/python tools/screenshot_control_window.py [output.png]

The window draws itself into the file, always in Dark Mode, so this needs no
Screen Recording permission.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import math
import os
import sys
import tempfile
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gui  # noqa: E402
from vitalsign import brand, display, zones  # noqa: E402

try:
    import AppKit  # pyobjc, which Bleak brings on macOS
except ImportError:
    AppKit = None

PLACEHOLDER_IP = "192.0.2.10"  # a documentation address (RFC 5737), never a real network
PLACEHOLDER_OVERLAY = Path("/Users/you/Vital-Sign/overlay.html")
HR = 118  # in a zone worth showing
SETTLE_S = 2.5  # long enough for the layout, the fonts and a few readings


def draw_window(title: str, out: Path) -> None:
    """Have the window with this title draw itself, title bar included, into a PNG.

    Unlike a screen capture this needs no permission, works while the screen
    is locked, and keeps the exact colors instead of the display's version.
    """
    window = next(w for w in AppKit.NSApp.windows() if w.title() == title)
    frame = window.contentView().superview()
    bitmap = frame.bitmapImageRepForCachingDisplayInRect_(frame.bounds())
    frame.cacheDisplayInRect_toBitmapImageRep_(frame.bounds(), bitmap)
    if bitmap.pixelsWide() < 2 * frame.bounds().size.width:
        print("No 2x display found; the picture is 1x.", file=sys.stderr)
    srgb = AppKit.NSColorSpace.sRGBColorSpace()
    bitmap = bitmap.bitmapImageRepByConvertingToColorSpace_renderingIntent_(srgb, AppKit.NSColorRenderingIntentDefault)
    png = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
    out.write_bytes(bytes(png))


def retina_origin() -> tuple[int, int] | None:
    """Top-left of a display drawn at 2x, in Tk's coordinates, if one is connected.

    The window draws at the display's own scale, so a window on a 1x
    display comes out half the size and blurry next to the README's 2x one.
    """
    cg = ctypes.CDLL(ctypes.util.find_library("CoreGraphics"))

    class Rect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("w", ctypes.c_double), ("h", ctypes.c_double)]

    cg.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
    cg.CGDisplayBounds.restype, cg.CGDisplayBounds.argtypes = Rect, [ctypes.c_uint32]
    cg.CGDisplayCopyDisplayMode.restype, cg.CGDisplayCopyDisplayMode.argtypes = ctypes.c_void_p, [ctypes.c_uint32]
    for f in ("CGDisplayModeGetPixelWidth", "CGDisplayModeGetWidth"):
        getattr(cg, f).restype, getattr(cg, f).argtypes = ctypes.c_size_t, [ctypes.c_void_p]
    cg.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]
    ids, count = (ctypes.c_uint32 * 16)(), ctypes.c_uint32()
    if cg.CGGetActiveDisplayList(16, ids, ctypes.byref(count)):
        return None
    for display in ids[: count.value]:
        mode = cg.CGDisplayCopyDisplayMode(display)
        if not mode:
            continue
        scale = cg.CGDisplayModeGetPixelWidth(mode) / max(cg.CGDisplayModeGetWidth(mode), 1)
        cg.CGDisplayModeRelease(mode)
        if scale >= 2:
            b = cg.CGDisplayBounds(display)  # global coordinates, top-left origin, like Tk's
            return int(b.x) + 80, int(b.y) + 80
    return None


def staged_history(now: float) -> list[tuple[float, int]]:
    """Five minutes of plausible heart rate, ending at HR."""
    points = []
    for s in range(0, gui.TREND_WINDOW_S, 5):
        t = now - gui.TREND_WINDOW_S + s
        x = s / gui.TREND_WINDOW_S
        hr = HR - 26 * (1 - x) + 4 * math.sin(x * 9) + 1.5 * math.sin(x * 31)
        points.append((t, round(hr)))
    points.append((now, HR))
    return points


def main() -> None:
    if AppKit is None:
        sys.exit("Needs macOS and pyobjc (installed with requirements.txt).")
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "docs" / "control-window.png").resolve()
    if not gui.skip_window_restoration():
        sys.exit("Couldn't suppress macOS's window-restore prompt; see gui.skip_window_restoration.")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "config.sh").write_text('SOURCES="demo hds"\n', encoding="utf-8")
        (tmp / ".bridge.pid").write_text(str(os.getpid()), encoding="utf-8")
        (tmp / "bridge.log").write_text(
            time.strftime("%Y-%m-%d %H:%M:%S") + ",000 INFO Overlay connected (2 total)\n", encoding="utf-8"
        )
        shown = display.Display()
        shown.show["zone"] = True
        display.save(tmp / display.FILENAME, shown)
        patches = [
            mock.patch.object(gui, "CONFIG", tmp / "config.sh"),
            mock.patch.object(gui, "NAMES_FILE", tmp / "names.json"),
            mock.patch.object(gui, "PIDFILE", tmp / ".bridge.pid"),
            mock.patch.object(gui, "LOGFILE", tmp / "bridge.log"),
            mock.patch.object(gui, "DISPLAY_FILE", tmp / display.FILENAME),
            mock.patch.object(gui, "OVERLAY", PLACEHOLDER_OVERLAY),
            mock.patch.object(gui, "lan_ip", lambda: PLACEHOLDER_IP),
            mock.patch.object(gui.LiveFeed, "start", lambda self: None),  # no real bridge connection
            # The buttons stay visible but inert: a stray click must not run the real
            # start/stop scripts (which read your config.sh) or a Bluetooth scan.
            mock.patch.object(gui.App, "toggle", lambda self: None),
            mock.patch.object(gui.App, "restart", lambda self: None),
            mock.patch.object(gui.App, "scan", lambda self: None),
        ]
        for p in patches:
            p.start()
        brand_font = brand.register_brand_font()
        root = tk.Tk()
        AppKit.NSApp.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        app = gui.App(root, brand_font=brand_font and brand.BRAND_FAMILY in tkfont.families(root))
        origin = retina_origin()
        if origin:
            root.geometry(f"+{origin[0]}+{origin[1]}")
        app.events.put(("bridge", True))
        app.events.put(("message", {"type": "state", "state": "connected"}))
        app.readout.history = staged_history(time.monotonic())
        zone = zones.zone_for(HR, shown.max_hr)
        reading = {"type": "reading", "worn": True, "hr": HR, "spo2": 98, "zone": zone, "hr_source": "Demo", "spo2_source": "Demo"}

        def feed() -> None:
            app.events.put(("message", reading))  # keeps the panel from dimming as stale
            root.after(1000, feed)

        errors: list[Exception] = []

        def capture() -> None:
            root.update()
            try:
                draw_window("Vital Sign", out)
            except Exception as e:  # noqa: BLE001 -- Tk would only print it; raised again below
                errors.append(e)
            root.destroy()

        feed()
        root.after(int(SETTLE_S * 1000), capture)
        root.mainloop()
        for p in patches:
            p.stop()
    if errors:
        raise errors[0]
    print(out)


if __name__ == "__main__":
    main()
