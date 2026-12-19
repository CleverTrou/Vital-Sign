#!/usr/bin/env python3
"""Retake docs/control-window.png with staged content (macOS only).

Opens the real control window, but with demo readings, sources "demo" and
"hds", a placeholder IP address and a placeholder overlay path, so the
screenshot never shows your network or your home folder. Nothing is
started: no bridge, no Bluetooth, and your config.sh is not read or written.

    .venv/bin/python tools/screenshot_control_window.py [output.png]

The window follows the system appearance, so switch to Dark Mode first to
match the README. The terminal you run it from needs Screen Recording
permission (System Settings > Privacy & Security); without it, macOS
captures only the desktop behind the window.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import math
import os
import subprocess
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
from vitalsign import brand  # noqa: E402

PLACEHOLDER_IP = "192.0.2.10"  # a documentation address (RFC 5737), never a real network
PLACEHOLDER_OVERLAY = Path("/Users/you/Vital-Sign/overlay.html")
SETTLE_S = 2.5  # long enough for the layout, the fonts and a few readings


def window_number(pid: int, title: str) -> int | None:
    """The CGWindowID of this process's on-screen window with this title."""
    cg = ctypes.CDLL(ctypes.util.find_library("CoreGraphics"))
    cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    vp, i64 = ctypes.c_void_p, ctypes.c_int64
    cg.CGWindowListCopyWindowInfo.restype = vp
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cf.CFArrayGetCount.restype, cf.CFArrayGetCount.argtypes = i64, [vp]
    cf.CFArrayGetValueAtIndex.restype, cf.CFArrayGetValueAtIndex.argtypes = vp, [vp, i64]
    cf.CFDictionaryGetValue.restype, cf.CFDictionaryGetValue.argtypes = vp, [vp, vp]
    cf.CFStringCreateWithCString.restype = vp
    cf.CFStringCreateWithCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFStringGetCString.argtypes = [vp, ctypes.c_char_p, i64, ctypes.c_uint32]
    cf.CFNumberGetValue.restype = ctypes.c_bool
    cf.CFNumberGetValue.argtypes = [vp, ctypes.c_int, ctypes.c_void_p]
    cf.CFRelease.argtypes = [vp]
    utf8, number_sint64 = 0x08000100, 4

    def key(name: str) -> int:
        return cf.CFStringCreateWithCString(None, name.encode(), utf8)

    def number(d: int, k: int) -> int | None:
        ref = cf.CFDictionaryGetValue(d, k)
        out = ctypes.c_int64()
        return out.value if ref and cf.CFNumberGetValue(ref, number_sint64, ctypes.byref(out)) else None

    def string(d: int, k: int) -> str:
        ref = cf.CFDictionaryGetValue(d, k)
        buf = ctypes.create_string_buffer(512)
        return buf.value.decode() if ref and cf.CFStringGetCString(ref, buf, len(buf), utf8) else ""

    on_screen_only, no_relative_window = 1, 0
    windows = cg.CGWindowListCopyWindowInfo(on_screen_only, no_relative_window)
    k_pid, k_num, k_name = key("kCGWindowOwnerPID"), key("kCGWindowNumber"), key("kCGWindowName")
    try:
        for i in range(cf.CFArrayGetCount(windows)):
            d = cf.CFArrayGetValueAtIndex(windows, i)
            if number(d, k_pid) == pid and string(d, k_name) == title:
                return number(d, k_num)
        return None
    finally:
        for ref in (k_pid, k_num, k_name, windows):
            cf.CFRelease(ref)


def retina_origin() -> tuple[int, int] | None:
    """Top-left of a display drawn at 2x, in Tk's coordinates, if one is connected.

    Captures are taken at the display's own scale, so a window on a 1x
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
    """Five minutes of plausible heart rate, ending at 71 bpm."""
    points = []
    for s in range(0, gui.TREND_WINDOW_S, 5):
        t = now - gui.TREND_WINDOW_S + s
        x = s / gui.TREND_WINDOW_S
        hr = 64 + 7 * x + 2 * math.sin(x * 9) + 0.8 * math.sin(x * 31)  # drifts up to about 71
        points.append((t, round(hr)))
    points.append((now, 71))
    return points


def main() -> None:
    if sys.platform != "darwin":
        sys.exit("macOS only: it captures the window with screencapture.")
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
        patches = [
            mock.patch.object(gui, "CONFIG", tmp / "config.sh"),
            mock.patch.object(gui, "NAMES_FILE", tmp / "names.json"),
            mock.patch.object(gui, "PIDFILE", tmp / ".bridge.pid"),
            mock.patch.object(gui, "LOGFILE", tmp / "bridge.log"),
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
        app = gui.App(root, brand_font=brand_font and brand.BRAND_FAMILY in tkfont.families(root))
        origin = retina_origin()
        if origin:
            root.geometry(f"+{origin[0]}+{origin[1]}")
        else:
            print("No 2x display found; the capture will be 1x.", file=sys.stderr)
        app.events.put(("bridge", True))
        app.events.put(("message", {"type": "state", "state": "connected"}))
        app.readout.history = staged_history(time.monotonic())
        reading = {"type": "reading", "worn": True, "hr": 71, "spo2": 98, "hr_source": "Demo", "spo2_source": "Demo"}

        def feed() -> None:
            app.events.put(("message", reading))  # keeps the panel from dimming as stale
            root.after(1000, feed)

        result: list[str] = []

        def capture() -> None:
            root.lift()
            root.update()
            wid = window_number(os.getpid(), "Vital Sign")
            if wid is None:
                result.append("Couldn't find the window to capture.")
            else:
                # -o: no shadow, like the README's existing screenshot; -x: no sound.
                done = subprocess.run(["screencapture", "-o", "-x", f"-l{wid}", str(out)], capture_output=True, text=True)
                if done.returncode:
                    result.append(f"screencapture failed: {done.stderr.strip()}")
            root.destroy()

        feed()
        root.after(int(SETTLE_S * 1000), capture)
        root.mainloop()
        for p in patches:
            p.stop()
    if result:
        sys.exit(result[0])
    print(out)


if __name__ == "__main__":
    main()
