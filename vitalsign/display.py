"""What the overlay shows and how: overlay.json.

The control app writes this file and the bridge watches it, passing every
change to the open overlays over the WebSocket they already have. So a new
style shows up in OBS at once, on this computer or another one, without
restarting anything.

It's separate from config.sh / config.ps1 because the shell executes those,
and only when the bridge starts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .config_file import replace_file
from .zones import DEFAULT_MAX_HR, MAX_MAX_HR, MIN_MAX_HR

FILENAME = "overlay.json"

# Ids are overlay.html's body[data-style] values.
STYLES = {
    "classic": "Classic",
    "minimal": "Minimal",
    "bar": "Bar",
    "rings": "Rings",
    "monitor": "Monitor",
}
DEFAULT_STYLE = "classic"

PARTS = {"hr": "Heart rate", "spo2": "SpO₂", "zone": "Zone", "trend": "Graph"}
# Zones start off, so updating doesn't change what's already on a stream.
DEFAULT_SHOW = {"hr": True, "spo2": True, "zone": False, "trend": True}


@dataclass
class Display:
    style: str = DEFAULT_STYLE
    show: dict[str, bool] = field(default_factory=lambda: dict(DEFAULT_SHOW))
    max_hr: int = DEFAULT_MAX_HR

    def as_dict(self) -> dict:
        return {"style": self.style, "show": dict(self.show), "max_hr": self.max_hr}


def from_dict(raw: object) -> Display:
    """Check settings that may have been edited by hand; ValueError says what's wrong.

    Anything left out keeps its default.
    """
    if not isinstance(raw, dict):
        raise ValueError("expected an object with style, show and max_hr")
    display = Display()

    style = raw.get("style", display.style)
    if not isinstance(style, str) or style not in STYLES:
        raise ValueError(f"unknown style {style!r}; use one of: {', '.join(STYLES)}")
    display.style = style

    show = raw.get("show", {})
    if not isinstance(show, dict):
        raise ValueError("show must be an object")
    for part, value in show.items():
        if part not in PARTS:
            raise ValueError(f"unknown item in show: {part!r}; use: {', '.join(PARTS)}")
        if not isinstance(value, bool):
            raise ValueError(f"show.{part} must be true or false")
        display.show[part] = value
    if not any(display.show.values()):
        raise ValueError("at least one item in show has to be true")

    max_hr = raw.get("max_hr", display.max_hr)
    if isinstance(max_hr, bool) or not isinstance(max_hr, int) or not MIN_MAX_HR <= max_hr <= MAX_MAX_HR:
        raise ValueError(f"max_hr must be a whole number from {MIN_MAX_HR} to {MAX_MAX_HR}")
    display.max_hr = max_hr
    return display


def load(path: Path) -> Display:
    """The saved settings, or the defaults if there's no file.

    Raises ValueError (JSON errors included) or OSError if it can't be used.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Display()
    return from_dict(json.loads(text))


def save(path: Path, display: Display) -> None:
    checked = from_dict(display.as_dict())
    replace_file(path, json.dumps(checked.as_dict(), indent=2) + "\n")


def stamp(path: Path) -> tuple[int, int] | None:
    """Changes whenever the file does; None while there isn't one."""
    try:
        s = path.stat()
    except OSError:
        return None
    return s.st_mtime_ns, s.st_size
