#!/usr/bin/env python3
"""Vital Sign control app: start/stop the bridge and choose its sources.

A small window around the same pieces OBS automation uses: it edits
config.sh / config.ps1 and runs start_bridge / stop_bridge, so the app
and Advanced Scene Switcher always agree on what's running. Live
readings come from the bridge's own WebSocket, like the overlay's.

Closing the window leaves the bridge running (your stream shouldn't
lose its overlay because a settings window closed); use Stop for that.
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox, ttk

import websockets

from vitalsign import brand, display, zones
from vitalsign.config_file import DEFAULT_WS_PORT, config_path, read_settings, write_sources
from vitalsign.protocols import HDS_DEFAULT_PORT
from vitalsign.sources import parse_source

ROOT = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
CONFIG = config_path(ROOT, WINDOWS)
PIDFILE = ROOT / ".bridge.pid"
LOGFILE = ROOT / "bridge.log"
# Device names from scans, keyed by source spec, so the list can say
# "O2M 3994" instead of a 36-character CoreBluetooth UUID.
NAMES_FILE = ROOT / ".gui-device-names.json"
# What OBS's Browser Source opens (as a Local file). Shown with a Copy
# button, because nothing else tells you where the app lives on disk.
OVERLAY = ROOT / "overlay.html"
# The overlay's style and what it shows. The bridge passes changes on to the
# open overlays by itself, so nothing here needs a restart.
DISPLAY_FILE = ROOT / display.FILENAME
OVERLAY_PORT = 8765  # overlay.html's WS_URL, which is not configurable

# Hide the console window PowerShell/python would otherwise flash up.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

STATE_TEXT = {
    "connected": "Connected",
    "connecting": "Connecting…",
    "waiting": "Waiting for device…",
    "idle": "Reconnecting…",
    "disconnected": "Disconnected",
}

TREND_WINDOW_S = 5 * 60  # overlay.html's TREND_WINDOW_MS
SPO2_HIDE_S = 30  # overlay.html's SPO2_HIDE_MS
STALE_S = 8  # overlay.html's STALE_MS
EMPTY_SOURCES = "(none: the bridge scans for one supported Bluetooth device)"
SOURCE_COLUMN_PX = 200
THUMBNAIL = (104, 62)  # tools/make_style_images.py's THUMB_W, THUMB_H
MAX_HR_SAVE_MS = 600  # after the last keystroke, so typing 185 doesn't save 18 on the way
# The platform's own text color (follows light/dark mode on macOS).
TEXT_COLOR = {"darwin": "systemTextColor", "win32": "SystemWindowText"}.get(sys.platform, "black")
STATUS_COLOR = {"darwin": "systemLabelColor", "win32": "SystemWindowText"}.get(sys.platform, "black")
# Tk drops the alpha of macOS's secondary label color, so a fixed gray
# that reads on both light and dark windows stands in for it.
STATUS_SECONDARY = "#8e8e93"

# bridge.log lines: "2026-10-11 21:20:58,376 INFO message"
_LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d),\d+ (\w+) (.*)$")


def lan_ip() -> str | None:
    """This machine's LAN address, for the HDS watch app's server setting.

    connect() on a UDP socket sends nothing; it only makes the OS pick the
    outgoing interface, whose address is the one the watch can reach.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return None


def run_script(name: str) -> subprocess.CompletedProcess:
    if WINDOWS:
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / f"{name}.ps1")]
    else:
        cmd = [str(ROOT / f"{name}.sh")]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW)


def short_log_line(line: str) -> tuple[str, str | None]:
    """'HH:MM:SS message' plus a color for warnings/errors (None = normal)."""
    m = _LOG_LINE.match(line)
    if not m:
        return line, None
    clock, level, message = m.groups()
    if level == "WARNING":
        return f"{clock} WARNING {message}", brand.LOG_WARNING
    if level in ("ERROR", "CRITICAL"):
        return f"{clock} {level} {message}", brand.LOG_ERROR
    return f"{clock} {message}", None


def fit_text(text: str, font: tkfont.Font, width: float) -> str:
    """Cut ``text`` to ``width`` pixels with an ellipsis (Tk only clips)."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text + "…" if text else ""


def smooth_shape(canvas: tk.Canvas, points: list[float], color: str) -> None:
    """A filled shape with an antialiased edge.

    Tk on macOS draws polygons (fill and outline) without antialiasing, but
    lines with it, so the edge is traced with a thin line over the fill.
    """
    canvas.create_polygon(points, fill=color, outline="")
    canvas.create_line(*points, *points[:2], fill=color, width=1.25, joinstyle="round")


class Fonts:
    """Named fonts, defined once. Atkinson Hyperlegible when it registered,
    the system font otherwise (design variant 3c vs 3b)."""

    def __init__(self, root: tk.Misc, brand_font: bool) -> None:
        family = brand.BRAND_FAMILY if brand_font else tkfont.nametofont("TkDefaultFont").actual("family")
        self.brand_font = brand_font
        if brand_font:
            for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
                tkfont.nametofont(name).configure(family=family)
        # Negative sizes are pixels (= points on macOS), matching the mock.
        self.wordmark = tkfont.Font(root, family=family, size=-18 if brand_font else -17, weight="bold")
        self.status = tkfont.Font(root, family=family, size=-13, weight="bold")
        self.heading = tkfont.Font(root, family=family, size=-13, weight="bold")
        self.small = tkfont.Font(root, family=family, size=-12)
        self.value = tkfont.Font(root, family=family, size=-44, weight="bold")
        self.unit = tkfont.Font(root, family=family, size=-15)
        self.marker = tkfont.Font(root, family=family, size=-20, weight="bold")
        self.mono = tkfont.Font(root, family=brand.MONO_FAMILY, size=-11)
        self.mono_log = tkfont.Font(root, family=brand.MONO_FAMILY, size=-10)


def thumbnail(root: tk.Misc, style: str) -> tk.PhotoImage | str:
    """An overlay style's picture, for a label's ``image`` option.

    On macOS it comes from the 3x file through Tk's native images, which
    stay sharp on Retina displays; tk.PhotoImage only has whole points.
    """
    if sys.platform == "darwin":
        try:
            w, h = THUMBNAIL
            path = str(brand.STYLE_DIR / f"{style}@3x.png")
            return root.tk.call(
                "image", "create", "nsimage", f"style-{style}", "-source", path, "-as", "file", "-width", w, "-height", h
            )
        except tk.TclError:
            pass  # older Tk without nsimage
    return tk.PhotoImage(master=root, file=str(brand.STYLE_DIR / f"{style}.png"))


class Readout(tk.Canvas):
    """The live readings, laid out like the overlay's Classic style whatever
    style OBS shows, plus status lines beside the panel.

    The panel is sized to its numbers like overlay.html's (whose
    proportions are scaled here from its 56 px values to 44 px): heart and
    BPM, a divider and SpO2, with the zone and the trend underneath, exactly
    as wide as that row. It follows the same switches as the overlay. The
    connection status sits outside the panel, on the window.
    """

    SCALE = 44 / 56  # overlay.html's .value is 56 px
    PAD_X, PAD_Y = round(32 * SCALE), round(18 * SCALE)
    GAP = round(10 * SCALE)  # inside a metric, and between the row and the trend
    METRIC_GAP = round(28 * SCALE)  # around the divider
    DIVIDER_H = round(48 * SCALE)
    TREND_H = round(44 * SCALE)
    RADIUS = round(20 * SCALE)
    ROW_H = 44  # .value has line-height: 1
    ZONE_H = 17
    ZONE_GAP = round(12 * SCALE)  # between the zone's name and its segments
    NO_NUMBERS_W = round(240 * SCALE)  # the panel's content when neither number shows
    HEART = 30
    STATUS_GAP = 16

    def __init__(self, parent: tk.Misc, fonts: Fonts, bg: str) -> None:
        self.fonts = fonts
        # Pre-rendered: polygons come out stair-stepped on Retina in Tk.
        self.heart_images = {
            (zone, stale): tk.PhotoImage(
                master=parent,
                file=str(brand.UI_DIR / f"heart{'' if zone is None else f'-zone-{zone}'}{'-stale' if stale else ''}.png"),
            )
            for zone in (None, *range(len(zones.NAMES)))
            for stale in (False, True)
        }
        # Room for every part, whichever are switched on: if the canvas
        # changed height with them, their checkboxes would move away from
        # under the pointer.
        height = 2 * self.PAD_Y + self.ROW_H + self.ZONE_H + self.TREND_H + 2 * self.GAP
        # 552 wide sets the window's natural width (600 with its padding).
        super().__init__(parent, width=552, height=height, highlightthickness=0, bd=0, bg=bg)
        self.hr: int | None = None
        self.spo2: int | None = None
        self.zone: int | None = None
        self.show = dict(display.DEFAULT_SHOW)
        self.state_line = "Bridge not running"
        self.source_line = ""
        self.stale = True
        # Hidden for heart-rate-only sources; App decides (SPO2_HIDE_S).
        self.show_spo2 = True
        self.history: list[tuple[float, int]] = []
        self.panel_width = 0.0
        self.trend_box = (0.0, 0.0, 0.0, 0.0)
        # Fixed-width slots for the two metrics, wide enough for any value,
        # so the panel doesn't change width with the digits: Atkinson's
        # figures are proportional ("1" is narrower than "8").
        widest = str(max(range(10), key=lambda d: fonts.value.measure(str(d))))
        marker = max(fonts.marker.measure(m) for m in ("▲", "⚠\ufe0e"))
        self.hr_group = (
            self.HEART + self.GAP + fonts.value.measure(widest * 3) + self.GAP + fonts.unit.measure("bpm")
        )
        self.spo2_group = (
            max(fonts.value.measure("100%"), fonts.value.measure(widest * 2 + "%") + 3 + marker)
            + self.GAP
            + fonts.unit.measure("SpO₂")
        )
        self.zone_label_w = max(fonts.heading.measure(self.zone_text(z)) for z in range(len(zones.NAMES)))
        self.bind("<Configure>", lambda _e: self.redraw())

    @staticmethod
    def zone_text(zone: int | None) -> str:
        return "--" if zone is None else zones.NAMES[0] if zone == 0 else f"Z{zone} {zones.NAMES[zone]}"

    def color(self, c: str) -> str:
        return brand.blend(c, brand.PANEL, brand.STALE_OPACITY) if self.stale else c

    def record(self, hr: int) -> None:
        now = time.monotonic()
        self.history.append((now, hr))
        self.prune(now)

    def prune(self, now: float) -> None:
        cutoff = now - TREND_WINDOW_S
        while self.history and self.history[0][0] < cutoff:
            self.history.pop(0)

    def redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 1)
        h = int(self.cget("height"))
        f = self.fonts
        show = self.show
        # Like overlay.html's updateSpo2Visibility(): without readings the
        # SpO2 section goes, unless it's all there is.
        show_spo2 = show["spo2"] and (self.show_spo2 or not (show["hr"] or show["zone"] or show["trend"]))
        numbers = show["hr"] or show_spo2
        zone = self.zone if show["zone"] else None
        hr_color = brand.PULSE if zone is None else brand.ZONES[zone]

        parts = [height for on, height in ((numbers, self.ROW_H), (show["zone"], self.ZONE_H), (show["trend"], self.TREND_H)) if on]
        panel_h = 2 * self.PAD_Y + sum(parts) + self.GAP * (len(parts) - 1)
        panel_top = (h - panel_h) / 2
        top = panel_top + self.PAD_Y
        # Baseline of a line-height: 1 box, as in the overlay's CSS.
        ascent, descent = f.value.metrics("ascent"), f.value.metrics("descent")
        baseline = top + (self.ROW_H - (ascent + descent)) / 2 + ascent
        mid = top + self.ROW_H / 2

        # Lay the row out first: the panel is sized to it. Each metric gets a
        # fixed-width slot (see __init__) with its content centered in it, so
        # the panel and the divider never move as the digits change.
        items: list = []
        row_right = self.PAD_X if numbers else self.PAD_X + self.NO_NUMBERS_W
        if show["hr"]:
            hr_text = str(self.hr) if self.hr else "--"
            hr_w = self.HEART + self.GAP + f.value.measure(hr_text) + self.GAP + f.unit.measure("bpm")
            x = self.PAD_X + (self.hr_group - hr_w) / 2
            items.append(("heart", x))
            x += self.HEART + self.GAP
            items.append(("text", x, hr_text, f.value, brand.INK))
            x += f.value.measure(hr_text) + self.GAP
            items.append(("text", x, "bpm", f.unit, brand.INK_MUTED))
            row_right += self.hr_group
        if show_spo2:
            spo2_left = row_right
            if show["hr"]:
                divider_x = row_right + self.METRIC_GAP
                items.append(("divider", divider_x))
                spo2_left = divider_x + 1 + self.METRIC_GAP

            marker, spo2_color, spo2_text = "", brand.INK, "--"
            if self.spo2:
                spo2_color, marker = brand.spo2_severity(self.spo2)
                spo2_text = f"{self.spo2}%"
            marker_w = 3 + f.marker.measure(marker) if marker else 0
            spo2_w = f.value.measure(spo2_text) + marker_w + self.GAP + f.unit.measure("SpO₂")
            x = spo2_left + (self.spo2_group - spo2_w) / 2
            items.append(("text", x, spo2_text, f.value, spo2_color))
            x += f.value.measure(spo2_text)
            if marker:
                items.append(("marker", x + 3, marker, spo2_color))
                x += marker_w
            items.append(("text", x + self.GAP, "SpO₂", f.unit, brand.INK_MUTED))
            row_right = spo2_left + self.spo2_group
        self.panel_width = row_right + self.PAD_X

        smooth_shape(self, brand.rounded_rect_points(0.5, panel_top + 0.5, self.panel_width - 0.5, panel_top + panel_h - 0.5, self.RADIUS), brand.PANEL)
        for item in items:
            kind = item[0]
            if kind == "heart":
                # The overlay aligns the icon's box to the numbers' baseline.
                self.create_image(item[1], baseline + 3, image=self.heart_images[zone, self.stale], anchor="sw")
            elif kind == "text":
                _kind, ix, text, font, color = item
                self._text(ix, baseline, text, font, color)
            elif kind == "divider":
                self.create_line(item[1], mid - self.DIVIDER_H / 2, item[1], mid + self.DIVIDER_H / 2, fill=self.color(brand.DIVIDER))
            elif kind == "marker":
                _kind, ix, marker, color = item
                self.create_text(ix, baseline - ascent + 4, text=marker, font=f.marker, fill=self.color(color), anchor="nw")

        y = top + (self.ROW_H + self.GAP if numbers else 0)
        if show["zone"]:
            self._draw_zone(self.PAD_X, y, row_right - self.PAD_X, zone, hr_color)
            y += self.ZONE_H + self.GAP
        if show["trend"]:
            self.trend_box = (self.PAD_X, y, row_right - self.PAD_X, self.TREND_H)
            self._draw_trend(*self.trend_box, hr_color)

        # Status beside the panel, cut to the room that's left.
        line_h = f.small.metrics("linespace")
        sx = self.panel_width + self.STATUS_GAP
        room = max(w - sx, 0)
        y = h / 2 - (2 * line_h + 2) / 2
        for i, (text, color) in enumerate(((self.state_line, STATUS_COLOR), (self.source_line, STATUS_SECONDARY))):
            self.create_text(sx, y + i * (line_h + 2), text=fit_text(text, f.small, room), font=f.small, fill=color, anchor="nw")

    def _text(self, x: float, baseline: float, text: str, font: tkfont.Font, color: str) -> float:
        """Draw ``text`` on ``baseline``; return the x just after it."""
        self.create_text(x, baseline - font.metrics("ascent"), text=text, font=font, fill=self.color(color), anchor="nw")
        return x + font.measure(text)

    def _draw_zone(self, x0: float, y0: float, w: float, zone: int | None, color: str) -> None:
        """The zone's name, and a filled segment for each zone reached."""
        mid = y0 + self.ZONE_H / 2
        self.create_text(x0, mid, text=self.zone_text(zone), font=self.fonts.heading, fill=self.color(brand.INK), anchor="w")
        count, gap, thick = len(zones.NAMES) - 1, 3, 6
        left = x0 + self.zone_label_w + self.ZONE_GAP
        width = (x0 + w - left - gap * (count - 1)) / count
        for i in range(count):
            x = left + i * (width + gap)
            fill = self.color(color) if zone is not None and i < zone else self.color(brand.TRACK)
            # A line with round ends, because Tk antialiases those (see smooth_shape).
            self.create_line(x + thick / 2, mid, x + width - thick / 2, mid, width=thick, capstyle="round", fill=fill)

    def _draw_trend(self, x0: float, y0: float, w: float, h: float, color: str) -> None:
        """overlay.html's drawTrend(): last 5 minutes, scaled to its own min/max."""
        now = time.monotonic()
        self.prune(now)
        if len(self.history) < 2:
            return
        pad = 4
        # Span the oldest reading to now, so a young trend fills the width
        # instead of starting squeezed against the right edge; it settles
        # into a rolling 5-minute window once it has that much history.
        oldest = self.history[0][0]
        window = max(now - oldest, 1.0)
        hrs = [hr for _t, hr in self.history]
        lo, span = min(hrs), max(max(hrs) - min(hrs), 1)
        pts = []
        for t, hr in self.history:
            pts += [
                x0 + pad + (t - oldest) / window * (w - 2 * pad),
                y0 + pad + (1 - (hr - lo) / span) * (h - 2 * pad),
            ]
        area = [pts[0], y0 + h, *pts, pts[-2], y0 + h]
        self.create_polygon(area, fill=self.color(brand.blend(color, brand.PANEL, 0.12)), outline="")
        self.create_line(pts, fill=self.color(color), width=2, capstyle="round", joinstyle="round")
        dx, dy, r = pts[-2], pts[-1], 3.5
        self.create_oval(dx - r, dy - r, dx + r, dy + r, fill=self.color(color), outline=brand.PANEL, width=2)


class App:
    def __init__(self, root: tk.Tk, brand_font: bool = False) -> None:
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.settings = read_settings(CONFIG)
        self.names: dict[str, str] = self._load_names()
        self.display = display.Display()
        self.bridge_up = False
        self.busy = False
        self.last_reading = 0.0
        # When an SpO2 value last arrived (monotonic seconds). Counted from
        # startup, so the full panel shows for the first SPO2_HIDE_S too.
        self.last_spo2 = time.monotonic()
        self.last_state = ""
        self._last_trend_draw = 0.0
        self.fonts = Fonts(root, brand_font)

        root.title("Vital Sign")
        # The window's natural height with the one-line HDS hint showing, so
        # shrinking it can't cut off the bottom rows. Re-measure after adding
        # a row: root.winfo_reqheight() once the window is up.
        root.minsize(600, 732)
        # macOS sends this when the app is opened again while it's running
        # (a second double-click, or its Dock icon), including when the
        # window is minimized or behind others.
        root.createcommand("::tk::mac::ReopenApplication", self.show)
        self._set_window_icon()
        self._build()
        self._refresh_sources()
        self._load_display()
        self.feed = LiveFeed(self.settings.ws_port, self.events)
        self.feed.start()
        self._poll()

    # -- layout -------------------------------------------------------

    def show(self) -> None:
        """Bring the window forward, restoring it if it was minimized."""
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _set_window_icon(self) -> None:
        try:
            self._icon_image = tk.PhotoImage(file=str(brand.ICON_PNG))
            self.root.iconphoto(True, self._icon_image)
            if WINDOWS:
                self.root.iconbitmap(default=str(brand.ICON_ICO))
        except tk.TclError:
            pass  # an icon is nice to have, never a reason not to open

    def _build(self) -> None:
        style = ttk.Style(self.root)
        window_bg = style.lookup("TFrame", "background") or self.root.cget("background")
        style.configure("Status.TLabel", font=self.fonts.status)
        style.configure("Wordmark.TLabel", font=self.fonts.wordmark)
        style.configure("Heading.TLabel", font=self.fonts.heading)
        style.configure("Muted.TLabel", font=self.fonts.small, foreground="gray")
        style.configure("Note.TLabel", font=self.fonts.small, foreground=TEXT_COLOR)
        style.configure("Log.TLabel", font=self.fonts.mono_log, foreground="gray")

        outer = ttk.Frame(self.root, padding=(24, 18, 24, 12))
        outer.pack(fill="both", expand=True)

        # Header: icon, wordmark, status, then Restart and Start/Stop.
        header = ttk.Frame(outer)
        header.pack(fill="x")
        self._header_icon = tk.PhotoImage(master=self.root, file=str(brand.UI_DIR / "header-icon.png"))
        ttk.Label(header, image=self._header_icon).pack(side="left")
        ttk.Label(header, text="Vital Sign", style="Wordmark.TLabel").pack(side="left", padx=(10, 0))
        self.status = ttk.Label(header, text="Checking…", style="Status.TLabel")
        self.status.pack(side="left", padx=(16, 0))
        self.toggle_btn = ttk.Button(header, text="Start", width=6, command=self.toggle)
        self.toggle_btn.pack(side="right")
        self.restart_btn = ttk.Button(header, text="Restart", command=self.restart)
        self.restart_btn.pack(side="right", padx=(0, 6))

        self.readout = Readout(outer, self.fonts, bg=window_bg)
        # Less space around it than between the other sections: with the zone
        # off (the default), the canvas has some of its own.
        self.readout.pack(fill="x", pady=(6, 0))

        # Sources: heading, table, buttons, hint.
        heading = ttk.Frame(outer)
        heading.pack(fill="x", pady=(6, 6))
        ttk.Label(heading, text="Sources", style="Heading.TLabel").pack(side="left")
        ttk.Label(heading, text="Top is preferred; the rest are fallbacks", style="Muted.TLabel").pack(
            side="left", padx=(8, 0)
        )

        self.table = ttk.Treeview(outer, columns=("n", "device", "source"), show="headings", selectmode="browse", height=4)
        for col, title, width, stretch in (
            ("n", "#", 28, False),
            ("device", "Device", 240, True),
            ("source", "Source", SOURCE_COLUMN_PX, False),
        ):
            self.table.heading(col, text=title, anchor="w")
            self.table.column(col, width=width, minwidth=width if not stretch else 120, stretch=stretch, anchor="w")
        self.table.tag_configure("empty", foreground="gray")
        self.table.pack(fill="both", expand=True)

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=(6, 0))
        ttk.Button(buttons, text="Scan for devices…", command=self.scan).pack(side="left")
        add = ttk.Menubutton(buttons, text="Add")
        menu = tk.Menu(add, tearoff=False)
        menu.add_command(label="Watch (HDS app)", command=lambda: self._add("hds"))
        menu.add_command(label="Demo readings", command=lambda: self._add("demo"))
        add["menu"] = menu
        add.pack(side="left", padx=(6, 0))
        ttk.Button(buttons, text="Remove", command=self._remove).pack(side="right")
        ttk.Button(buttons, text="↓", width=3, command=lambda: self._move(1)).pack(side="right", padx=(0, 6))
        ttk.Button(buttons, text="↑", width=3, command=lambda: self._move(-1)).pack(side="right", padx=(0, 6))

        self.hint = tk.Text(
            outer, width=1, height=1, wrap="word", font=self.fonts.small, foreground="gray", background=window_bg,
            borderwidth=0, highlightthickness=0, cursor="arrow", takefocus=False,
        )
        self.hint.tag_configure("mono", font=self.fonts.mono, foreground=TEXT_COLOR)
        self.hint.pack(fill="x", pady=(8, 0))
        self.hint.bind("<Configure>", lambda _e: self._fit_hint())

        ttk.Separator(outer).pack(fill="x", pady=(12, 0))
        self._build_display(outer, window_bg)

        # OBS overlay: the file a Browser Source opens, with a Copy button.
        ttk.Separator(outer).pack(fill="x", pady=(12, 0))
        overlay_row = ttk.Frame(outer)
        overlay_row.pack(fill="x", pady=(8, 0))
        # The heading sits in the row as the path field's visible name.
        ttk.Label(overlay_row, text="OBS overlay", style="Heading.TLabel").pack(side="left", padx=(0, 8))
        self._copied_after: str | None = None  # the timer that puts "Copy path" back
        self.copy_btn = ttk.Button(overlay_row, text="Copy path", width=10, command=self.copy_overlay_path)
        self.copy_btn.pack(side="right", padx=(6, 0))
        # Read-only rather than a label, so the path can also be selected by hand.
        self.overlay_path = tk.StringVar(master=self.root, value=str(OVERLAY))
        path_entry = ttk.Entry(overlay_row, textvariable=self.overlay_path, state="readonly", font=self.fonts.mono)
        path_entry.pack(side="left", fill="x", expand=True)
        # Full-contrast text: unlike the muted hints, this is the setup instruction.
        self.overlay_note = ttk.Label(outer, text=self.overlay_note_text(), style="Note.TLabel", wraplength=480)
        self.overlay_note.pack(fill="x", pady=(4, 0))
        self.overlay_note.bind("<Configure>", lambda e: self.overlay_note.configure(wraplength=max(e.width, 200)))

        # Recent log: one summary row, expandable to the last lines.
        ttk.Separator(outer).pack(fill="x", pady=(12, 0))
        log_row = ttk.Frame(outer, cursor="hand2")
        log_row.pack(fill="x", pady=(8, 0))
        self.log_arrow = ttk.Label(log_row, text="▶", style="Muted.TLabel")
        self.log_arrow.pack(side="left")
        ttk.Label(log_row, text="Recent log", style="Heading.TLabel").pack(side="left", padx=(6, 0))
        self.log_latest = ttk.Label(log_row, text="", style="Log.TLabel", width=1)
        self.log_latest.pack(side="left", fill="x", expand=True, padx=(8, 0))
        for widget in (log_row, *log_row.winfo_children()):
            widget.bind("<Button-1>", lambda _e: self.toggle_log())
        self.log = tk.Text(outer, height=8, wrap="none", font=self.fonts.mono_log)
        self.log.configure(state="disabled")
        self.log_open = False

    def _build_display(self, outer: ttk.Frame, window_bg: str) -> None:
        """Overlay style: a picture and radio button each, then what to show."""
        heading = ttk.Frame(outer)
        heading.pack(fill="x", pady=(8, 6))
        ttk.Label(heading, text="Overlay style", style="Heading.TLabel").pack(side="left")
        self.display_note = ttk.Label(heading, style="Muted.TLabel")
        self.display_note.pack(side="left", padx=(8, 0))

        self.style_var = tk.StringVar(master=self.root)
        self.window_bg = window_bg
        self.thumbnails, self.thumbnail_frames = {}, {}
        row = ttk.Frame(outer)
        row.pack(fill="x")
        for i, (style, label) in enumerate(display.STYLES.items()):
            row.columnconfigure(i, weight=1, uniform="styles")
            self.thumbnails[style] = thumbnail(self.root, style)
            # The colored edge marks the current style; so does its radio
            # button, so it doesn't rest on the color.
            frame = self.thumbnail_frames[style] = tk.Frame(row, background=window_bg)
            frame.grid(row=0, column=i)
            picture = tk.Label(frame, image=self.thumbnails[style], borderwidth=0, padx=0, pady=0, cursor="hand2")
            picture.pack(padx=2, pady=2)
            picture.bind("<Button-1>", lambda _e, s=style: self.set_style(s))
            ttk.Radiobutton(
                row, text=label, value=style, variable=self.style_var, command=lambda s=style: self.set_style(s)
            ).grid(row=1, column=i, pady=(2, 0))

        row = ttk.Frame(outer)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="Show", style="Heading.TLabel").pack(side="left", padx=(0, 8))
        self.show_vars: dict[str, tk.BooleanVar] = {}
        self.show_boxes: dict[str, ttk.Checkbutton] = {}
        for part, label in display.PARTS.items():
            self.show_vars[part] = tk.BooleanVar(master=self.root)
            box = self.show_boxes[part] = ttk.Checkbutton(
                row, text=label, variable=self.show_vars[part], command=lambda p=part: self.set_part(p, self.show_vars[p].get())
            )
            box.pack(side="left", padx=(0, 10))
        self.max_hr_var = tk.StringVar(master=self.root)
        self._max_hr_after: str | None = None
        self.max_hr_box = ttk.Spinbox(
            row, from_=zones.MIN_MAX_HR, to=zones.MAX_MAX_HR, width=5, textvariable=self.max_hr_var,
            command=self._max_hr_edited,
        )
        self.max_hr_box.pack(side="right")
        ttk.Label(row, text="Max heart rate").pack(side="right", padx=(0, 6))
        self.max_hr_box.bind("<KeyRelease>", lambda _e: self._max_hr_edited())
        for event in ("<Return>", "<FocusOut>"):
            self.max_hr_box.bind(event, lambda _e: self._save_max_hr(done=True))
        ttk.Label(
            outer, style="Muted.TLabel",
            text="Zones are shares of your max heart rate. 220 minus your age is a common estimate.",
        ).pack(fill="x", pady=(4, 0))

    def toggle_log(self) -> None:
        self.log_open = not self.log_open
        self.log_arrow.configure(text="▼" if self.log_open else "▶")
        if self.log_open:
            self.log.pack(fill="both", expand=True, pady=(6, 0))
        else:
            self.log.pack_forget()

    def overlay_note_text(self) -> str:
        note = (
            "Paste it into an OBS Browser Source with Local file checked. OBS on another computer"
            " needs its own copy of overlay.html, with the assets folder beside it."
        )
        if self.settings.ws_port != OVERLAY_PORT:
            note += (
                f" The bridge uses port {self.settings.ws_port}, but overlay.html connects to"
                f" {OVERLAY_PORT}: change WS_URL in overlay.html to match."
            )
        return note

    def copy_overlay_path(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(str(OVERLAY))
        self.copy_btn.configure(text="Copied")
        if self._copied_after:
            self.root.after_cancel(self._copied_after)
        self._copied_after = self.root.after(1500, lambda: self.copy_btn.configure(text="Copy path"))

    # -- overlay style ----------------------------------------------------

    def _load_display(self) -> None:
        """Read overlay.json: at startup, and when it's changed elsewhere."""
        self._display_stamp = display.stamp(DISPLAY_FILE)
        try:
            self.display = display.load(DISPLAY_FILE)
            self.display_note.configure(text="Changes show in OBS right away", foreground="gray")
        except (OSError, ValueError) as e:
            # The bridge does the same: keep what was last good.
            note = fit_text(f"Can't use {DISPLAY_FILE.name}: {e}", self.fonts.small, 440)
            self.display_note.configure(text=note, foreground=brand.LOG_ERROR)
        self._show_display()

    def _show_display(self) -> None:
        d = self.display
        self.style_var.set(d.style)
        for style, frame in self.thumbnail_frames.items():
            frame.configure(background=brand.PULSE if style == d.style else self.window_bg)
        for part, box in self.show_boxes.items():
            self.show_vars[part].set(d.show[part])
            # The last part left can't be switched off.
            box.state(["disabled" if d.show[part] and sum(d.show.values()) == 1 else "!disabled"])
        if self._max_hr_after is None:  # not while it's being typed in
            self.max_hr_var.set(str(d.max_hr))
        self.readout.show = dict(d.show)
        self.readout.redraw()

    def _change_display(self, change) -> None:
        """Apply ``change`` to what's in the file now, not to what this window
        last read, so an edit made elsewhere isn't undone."""
        try:
            current = display.load(DISPLAY_FILE)
        except (OSError, ValueError):
            # Replaces a file that can't be used. A copy, so that a failed
            # save leaves this window showing what the overlay still does.
            current = display.from_dict(self.display.as_dict())
        change(current)
        try:
            display.save(DISPLAY_FILE, current)
        except (OSError, ValueError) as e:
            messagebox.showerror("Vital Sign", f"Couldn't save {DISPLAY_FILE.name}:\n{e}")
        self._load_display()

    def set_style(self, style: str) -> None:
        self._change_display(lambda d: setattr(d, "style", style))

    def set_part(self, part: str, on: bool) -> None:
        self._change_display(lambda d: d.show.update({part: on}))

    def _max_hr_edited(self) -> None:
        if self._max_hr_after:
            self.root.after_cancel(self._max_hr_after)
        self._max_hr_after = self.root.after(MAX_HR_SAVE_MS, self._save_max_hr)

    def _save_max_hr(self, done: bool = False) -> None:
        """Save the maximum heart rate if it's a usable one.

        ``done`` says that typing is over, so anything else goes back to the
        saved value instead of being left for the rest of its digits.
        """
        if self._max_hr_after:
            self.root.after_cancel(self._max_hr_after)
            self._max_hr_after = None
        text = self.max_hr_var.get().strip()
        value = int(text) if text.isascii() and text.isdigit() else 0
        if zones.MIN_MAX_HR <= value <= zones.MAX_MAX_HR:
            if value != self.display.max_hr:
                self._change_display(lambda d: setattr(d, "max_hr", value))
        elif done:
            self.max_hr_var.set(str(self.display.max_hr))

    # -- sources --------------------------------------------------------

    def _load_names(self) -> dict[str, str]:
        try:
            return json.loads(NAMES_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _device_name(self, spec: str) -> str:
        kind = parse_source(spec).kind
        if kind == "hds":
            return "Watch (HDS app)"
        if kind == "demo":
            return "Demo readings"
        if spec == "auto":
            return "Any one supported Bluetooth device"
        return self.names.get(spec, "")

    def _refresh_sources(self) -> None:
        selected = self._selected()
        self.table.delete(*self.table.get_children())
        for i, spec in enumerate(self.settings.sources):
            spec_shown = fit_text(spec, tkfont.nametofont("TkDefaultFont"), SOURCE_COLUMN_PX - 12)
            self.table.insert("", "end", iid=str(i), values=(i + 1, self._device_name(spec), spec_shown))
        if not self.settings.sources:
            self.table.insert("", "end", iid="empty", values=("", EMPTY_SOURCES, ""), tags=("empty",))
        if selected is not None and selected < len(self.settings.sources):
            self.table.selection_set(str(selected))
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        self.hint.configure(state="normal")
        self.hint.delete("1.0", "end")
        if any(parse_source(s).kind == "hds" for s in self.settings.sources):
            ip = lan_ip() or "<this computer's IP>"
            self.hint.insert("end", "HDS watch app: set the server to ")
            self.hint.insert("end", f"http://{ip}:{HDS_DEFAULT_PORT}", "mono")
            self.hint.insert("end", " (with the http://).\n")
        if self.bridge_up:
            self.hint.insert("end", "Changes apply the next time the bridge starts. Use Restart to apply them now.")
        self.hint.configure(state="disabled")
        self.root.after_idle(self._fit_hint)
        self.overlay_note.configure(text=self.overlay_note_text())  # the port may have changed

    def _fit_hint(self) -> None:
        """Size the hint to its wrapped lines (Text has no auto-height).

        Runs from <Configure> and after_idle, so it must not force a layout
        pass itself, and only touches the height when it really changes;
        otherwise each resize would trigger the next.
        """
        # Counts the breaks between display lines, so one less than the lines.
        counted = self.hint.count("1.0", "end-1c", "displaylines")
        lines = 1 + ((counted[0] if isinstance(counted, tuple) else counted) or 0)
        if int(self.hint.cget("height")) != lines:
            self.hint.configure(height=lines)

    def hint_text(self) -> str:
        return self.hint.get("1.0", "end").strip()

    def _save(self) -> None:
        try:
            write_sources(CONFIG, self.settings.sources)
        except (OSError, ValueError) as e:
            messagebox.showerror("Vital Sign", f"Couldn't save {CONFIG.name}:\n{e}")
            self.settings = read_settings(CONFIG)  # show what's really saved
        self._refresh_sources()

    def _add(self, spec: str, name: str | None = None) -> None:
        if name:
            self.names[spec] = name
            try:
                NAMES_FILE.write_text(json.dumps(self.names, indent=1), encoding="utf-8")
            except OSError:
                pass
        if spec not in self.settings.sources:
            self.settings.sources.append(spec)
            self._save()

    def _selected(self) -> int | None:
        sel = self.table.selection() if hasattr(self, "table") else ()
        if not sel or not sel[0].isdigit():
            return None
        i = int(sel[0])
        return i if i < len(self.settings.sources) else None

    def _move(self, delta: int) -> None:
        i = self._selected()
        j = None if i is None else i + delta
        if j is None or not 0 <= j < len(self.settings.sources):
            return
        s = self.settings.sources
        s[i], s[j] = s[j], s[i]
        self._save()
        self.table.selection_set(str(j))

    def _remove(self) -> None:
        i = self._selected()
        if i is not None:
            del self.settings.sources[i]
            self._save()

    def scan(self) -> ScanDialog:
        return ScanDialog(self)

    # -- start / stop -----------------------------------------------------

    def _in_background(self, label: str, *scripts: str) -> None:
        if self.busy:
            return
        self.busy = True
        self.status.configure(text=label, foreground="")

        def work() -> None:
            errors = []
            for script in scripts:
                try:
                    result = run_script(script)
                    if result.returncode != 0:
                        errors.append((result.stderr or result.stdout).strip() or f"{script} exited {result.returncode}")
                except (OSError, subprocess.SubprocessError) as e:
                    errors.append(str(e))
            self.events.put(("done", errors))

        threading.Thread(target=work, daemon=True).start()

    def _matches_saved_settings(self, action: str) -> bool:
        """Check, before (re)starting, that the file the bridge will read
        agrees with the list this window shows.

        The start script reads config.sh, not this window, and a window left
        open can go stale (the file deleted, or edited by hand or by another
        copy of the app). A missing file is restored from the window, since
        nobody chose to empty it and starting without it would silently
        scan for any Bluetooth device. A file that exists but differs wins,
        because it is what OBS's automation starts with; the window is
        updated to match and the start is held back so the list can be
        checked first.
        """
        try:
            if not CONFIG.exists():
                if not self.settings.sources:
                    if self.settings.ws_port != DEFAULT_WS_PORT:
                        write_sources(CONFIG, [], self.settings.ws_port)
                    return True
                write_sources(CONFIG, self.settings.sources, self.settings.ws_port)
                messagebox.showinfo(
                    "Vital Sign",
                    f"{CONFIG.name} was missing, so the bridge would have scanned for any Bluetooth "
                    "device instead of using the sources listed here. It has been restored from this window.",
                )
                return True
            saved = read_settings(CONFIG)
            for spec in saved.sources:
                parse_source(spec)  # a hand-edited value the bridge would refuse
        except (OSError, ValueError) as e:
            messagebox.showerror("Vital Sign", f"Couldn't check {CONFIG.name}:\n{e}")
            return False
        if saved.sources == self.settings.sources and saved.ws_port == self.settings.ws_port:
            return True
        self.settings = saved
        self.feed.port = saved.ws_port
        self._refresh_sources()
        messagebox.showinfo(
            "Vital Sign",
            f"{CONFIG.name} was changed outside this window, so the window now shows what is saved. "
            f"Check it, then press {action} again.",
        )
        return False

    def start(self) -> None:
        if self._matches_saved_settings("Start"):
            self._in_background("Starting…", "start_bridge")

    def stop(self) -> None:
        self._in_background("Stopping…", "stop_bridge")

    def restart(self) -> None:
        if self._matches_saved_settings("Restart"):
            self._in_background("Restarting…", "stop_bridge", "start_bridge")

    def _stoppable(self) -> bool:
        return self.bridge_up or PIDFILE.exists()

    def toggle(self) -> None:
        self.stop() if self._stoppable() else self.start()

    # -- updates -----------------------------------------------------------

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "bridge":
                    if value != self.bridge_up:
                        self.bridge_up = value
                        self._refresh_hint()
                    if not value:
                        self._show_reading(None)
                elif kind == "message":
                    self._on_message(value)
                elif kind == "done":
                    self.busy = False
                    if value:
                        messagebox.showerror("Vital Sign", "\n\n".join(value))
                elif kind == "scan":
                    value()
        except queue.Empty:
            pass
        if display.stamp(DISPLAY_FILE) != self._display_stamp:
            self._load_display()
        self._update_status()
        self._age_readout()
        self._tail_log()
        self.root.after(300, self._poll)

    def _update_status(self) -> None:
        if self.busy:
            self.toggle_btn.state(["disabled"])
            self.restart_btn.state(["disabled"])
            return
        if self.bridge_up:
            self.status.configure(text="● Running", foreground=brand.RUNNING)
        elif PIDFILE.exists():
            self.status.configure(text="● Starting / not responding", foreground=brand.STARTING)
        else:
            self.status.configure(text="○ Stopped", foreground="")
        self.toggle_btn.configure(text="Stop" if self._stoppable() else "Start")
        self.toggle_btn.state(["!disabled"])
        self.restart_btn.state(["!disabled"] if self.bridge_up else ["disabled"])

    def _age_readout(self) -> None:
        """Dim the panel when readings stop, and keep the trend window moving."""
        now = time.monotonic()
        stale = not self.bridge_up or now - self.last_reading > STALE_S
        show_spo2 = now - self.last_spo2 <= SPO2_HIDE_S
        if stale != self.readout.stale or show_spo2 != self.readout.show_spo2 or now - self._last_trend_draw >= 5:
            self.readout.stale = stale
            self.readout.show_spo2 = show_spo2
            self._last_trend_draw = now
            self.readout.redraw()

    def _on_message(self, msg: dict) -> None:
        if msg.get("type") == "reading":
            self._show_reading(msg)
        elif msg.get("type") == "state":
            self.last_state = STATE_TEXT.get(msg.get("state"), msg.get("state", ""))
            self.readout.state_line = self.last_state
            self.readout.redraw()

    def _show_reading(self, msg: dict | None) -> None:
        r = self.readout
        if not msg:
            r.hr = r.spo2 = r.zone = None
            r.state_line = "Bridge not running" if not self.bridge_up else self.last_state
            r.source_line = ""
        elif not msg.get("worn"):
            # Still a live message, so not stale -- the overlay treats it the
            # same way and shows "--" on an undimmed panel.
            self.last_reading = time.monotonic()
            r.stale = False
            r.hr = r.spo2 = r.zone = None
            r.state_line = "Not worn"
            r.source_line = f"from {msg.get('source')}" if msg.get("source") else ""
        else:
            self.last_reading = time.monotonic()
            r.hr, r.spo2, r.zone = msg.get("hr"), msg.get("spo2"), msg.get("zone")
            if r.hr:
                r.record(r.hr)
            if r.spo2:
                self.last_spo2 = time.monotonic()
                r.show_spo2 = True
            r.state_line = self.last_state or "Connected"
            sources = sorted({s for s in (msg.get("hr_source"), msg.get("spo2_source")) if s})
            r.source_line = "from " + " + ".join(sources) if sources else ""
            r.stale = False
            self._last_trend_draw = time.monotonic()
        r.redraw()

    def _tail_log(self) -> None:
        try:
            with LOGFILE.open("rb") as f:
                f.seek(0, 2)
                size = f.tell()
                if size == getattr(self, "_log_size", None):
                    return
                self._log_size = size
                f.seek(max(0, size - 4000))
                lines = f.read().decode("utf-8", "replace").splitlines()[-8:]
        except OSError:
            return
        if lines:
            latest, color = short_log_line(lines[-1])
            self.log_latest.configure(text=latest, foreground=color or "gray")
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", "\n".join(lines))
        self.log.configure(state="disabled")


class ScanDialog:
    """Scan for Bluetooth devices and add one as a source."""

    def __init__(self, app: App) -> None:
        self.app = app
        self.devices: list[dict] = []
        self.win = tk.Toplevel(app.root)
        self.win.title("Scan for devices")
        self.win.transient(app.root)
        frame = ttk.Frame(self.win, padding=12)
        frame.pack(fill="both", expand=True)
        self.label = ttk.Label(frame, text="Scanning for 10 seconds…", wraplength=460, justify="left")
        self.label.pack(fill="x")
        self.listbox = tk.Listbox(frame, height=8, width=60, activestyle="none")
        self.listbox.pack(fill="both", expand=True, pady=8)
        row = ttk.Frame(frame)
        row.pack(fill="x")
        self.add_btn = ttk.Button(row, text="Add selected", command=self._add, state="disabled")
        self.add_btn.pack(side="right")
        self.again_btn = ttk.Button(row, text="Scan again", command=self._start, state="disabled")
        self.again_btn.pack(side="right", padx=6)
        ttk.Button(row, text="Close", command=self.win.destroy).pack(side="left")
        self._start()

    def _start(self) -> None:
        self.add_btn.state(["disabled"])
        self.again_btn.state(["disabled"])
        self.listbox.delete(0, "end")
        note = ""
        if self.app.bridge_up:
            note = (
                "\nWhile the bridge is running, a device it's already connected to "
                "doesn't advertise, so it won't appear here."
            )
        self.label.configure(text="Scanning for 10 seconds…" + note)
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self) -> None:
        cmd = [sys.executable, str(ROOT / "bridge.py"), "--list-devices", "--json", "--scan-duration", "10"]
        try:
            result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120, creationflags=_NO_WINDOW)
            if result.returncode != 0:
                devices, error = [], (result.stderr.strip().splitlines() or ["scan failed"])[-1]
            else:
                devices, error = json.loads(result.stdout or "[]"), None
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            devices, error = [], str(e)
        self.app.events.put(("scan", lambda: self._show(devices, error)))

    def _show(self, devices: list[dict], error: str | None) -> None:
        try:
            if not self.win.winfo_exists():
                return
        except tk.TclError:  # dialog closed while the scan was running
            return
        self.devices = devices
        self.again_btn.state(["!disabled"])
        for d in devices:
            self.listbox.insert("end", f"{d['name'] or '(unnamed)'}   —   {d['description']}")
        if error:
            self.label.configure(text=f"Scan failed: {error}")
        elif not devices:
            self.label.configure(
                text="Nothing found. Wake the device (put it on, or press its button), make sure "
                "its phone app isn't connected to it, and scan again. For a watch, turn on its "
                "heart-rate broadcast first (on Garmin, Broadcast Heart Rate; for Apple Watch, a "
                "relay app such as ECHO, kept open on the iPhone)."
            )
        else:
            self.label.configure(text="Pick a device to add it as a source:")
            self.add_btn.state(["!disabled"])
            self.listbox.selection_set(0)

    def _add(self) -> None:
        sel = self.listbox.curselection()
        if sel:
            d = self.devices[sel[0]]
            self.app._add(d["source"], d["name"])
        self.win.destroy()


class LiveFeed(threading.Thread):
    """Follows the bridge's WebSocket and hands messages to the UI thread."""

    def __init__(self, port: int, out: queue.Queue) -> None:
        super().__init__(daemon=True)
        self.port = port
        self.out = out

    def run(self) -> None:
        asyncio.run(self._follow())

    async def _follow(self) -> None:
        while True:
            try:
                async with websockets.connect(f"ws://localhost:{self.port}", open_timeout=3) as ws:
                    self.out.put(("bridge", True))
                    async for message in ws:
                        self.out.put(("message", json.loads(message)))
            except (OSError, websockets.WebSocketException, asyncio.TimeoutError, ValueError):
                pass
            self.out.put(("bridge", False))
            await asyncio.sleep(1.5)


_IGNORE_STATE = ["-ApplePersistenceIgnoreState", "YES"]


def skip_window_restoration() -> bool:
    """Stop macOS from offering to restore windows when Tk starts.

    After the window is force-quit or crashes, macOS asks on the next launch
    whether to reopen Python's windows -- with a modal alert a Tk app never
    shows, so tk.Tk() would hang forever waiting on it. Setting AppKit's
    ApplePersistenceIgnoreState in the argument domain skips restoration,
    which a Tk app doesn't use anyway. Call before tk.Tk(). Returns False if
    Foundation (pyobjc, which Bleak brings on macOS) isn't available.
    """
    if sys.platform != "darwin":
        return True
    try:
        from Foundation import NSArgumentDomain, NSUserDefaults
    except ImportError:
        return False
    defaults = NSUserDefaults.standardUserDefaults()
    domain = dict(defaults.volatileDomainForName_(NSArgumentDomain) or {})
    domain["ApplePersistenceIgnoreState"] = "YES"
    defaults.setVolatileDomain_forName_(domain, NSArgumentDomain)
    return True


def main() -> None:
    if not skip_window_restoration() and _IGNORE_STATE[0] not in sys.argv:
        # No Foundation: pass the same setting as a launch argument instead,
        # which AppKit only reads from the real process arguments.
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], *_IGNORE_STATE])
    if WINDOWS:
        # Without an app ID of its own, the taskbar groups this window under
        # pythonw.exe and shows Python's icon instead of Vital Sign's.
        import ctypes

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CleverTrou.VitalSign")
        except (OSError, AttributeError):
            pass
    # Before tk.Tk(): Tk only sees fonts that exist when it starts.
    brand_font = brand.register_brand_font()
    root = tk.Tk()
    App(root, brand_font=brand_font and brand.BRAND_FAMILY in tkfont.families(root))
    root.mainloop()


if __name__ == "__main__":
    main()
