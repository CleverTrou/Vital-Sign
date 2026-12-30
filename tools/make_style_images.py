#!/usr/bin/env python3
"""Render the overlay styles' pictures from the real overlay.html.

    assets/styles/<style>.png      thumbnails for the control window...
    assets/styles/<style>@3x.png   ...and sharp ones for Retina displays
    docs/styles.png                all of them, for the README

Rerun after changing a style:

    .venv/bin/python tools/make_style_images.py

Needs ImageMagick, and Google Chrome or Chromium; set CHROME to its
executable if it isn't found.
"""

from __future__ import annotations

import base64
import html
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.make_social_preview import find_chrome  # noqa: E402
from tools.overlay_page import chrome, page, staged_history  # noqa: E402
from vitalsign import brand, display  # noqa: E402

THUMB_W, THUMB_H = 104, 62  # points; gui.py shows them at this size
SHEET = {"classic": (560, 230), "minimal": (560, 230), "rings": (560, 330), "monitor": (560, 330), "bar": (1140, 120)}

HR, MAX_HR, ZONE = 128, 190, 2
READING = {"type": "reading", "worn": True, "hr": HR, "spo2": 98, "zone": ZONE}
EXTRA = """<style>
  html {{ background: linear-gradient(135deg, #3a4a7a, #22264a 55%, #4a2f56) !important; }}
  body {{ transform: translate({m}px, {m}px); overflow: visible; }}
  * {{ transition: none !important; animation: none !important; }}
</style>
<script>
  // Once the messages, the bundled font and the layout have settled.
  setTimeout(() => document.fonts.ready.then(() => playFrames(3400)), 500);
</script>"""


def shoot(executable: str, style: str, size: tuple[int, int], scale: float, out: Path, parts=display.PARTS) -> None:
    show = {part: part in parts for part in display.PARTS}
    messages = [{"type": "display", "style": style, "show": show, "max_hr": MAX_HR}, READING]
    margin = round(0.05 * size[0])  # the overlay would otherwise fill its box edge to edge
    box = (size[0] - 2 * margin, size[1] - 2 * min(margin, size[1] // 10))
    extra = EXTRA.format(m=margin).replace(f", {margin}px)", f", {(size[1] - box[1]) // 2}px)")
    chrome(
        executable,
        page(messages, box, staged_history(84, HR), extra),
        f"--screenshot={out}",
        f"--force-device-scale-factor={scale}",
        "--virtual-time-budget=2000",
        size=size,
    )


def sheet(executable: str, pictures: dict[str, Path], out: Path) -> None:
    cells = "".join(
        f'<figure class="{style}"><img src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}" alt="">'
        f"<figcaption>{html.escape(display.STYLES[style])}</figcaption></figure>"
        for style, p in pictures.items()
    )
    font = (brand.FONT_DIR / "AtkinsonHyperlegible-Bold.ttf").as_uri()
    chrome(
        executable,
        f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Vital Sign overlay styles</title><style>
        @font-face {{ font-family: A; src: url("{font}"); }}
        body {{ margin: 0; padding: 20px; background: #14162a; font: 20px/28px A, sans-serif; color: #f5f5f7;
               display: grid; grid-template-columns: 560px 560px; gap: 12px 20px; }}
        figure {{ margin: 0; }} img {{ width: 100%; display: block; border-radius: 10px; }}
        .bar {{ grid-column: 1 / -1; }} figcaption {{ padding: 6px 4px 0; }}
        </style>{cells}""",
        f"--screenshot={out}",
        size=(1180, 230 + 330 + 120 + 3 * 34 + 2 * 12 + 40),
    )


def main() -> None:
    executable = find_chrome()
    thumbs = ROOT / "assets" / "styles"
    thumbs.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        big = {style: Path(tmp) / f"{style}.png" for style in SHEET}
        jobs = [pool.submit(shoot, executable, s, SHEET[s], 1, big[s]) for s in SHEET]
        # Drawn at 5x and shown small, so they stay sharp on any display.
        # The Bar style is too long to make out at that size with everything on it.
        jobs += [
            pool.submit(
                shoot, executable, s, (THUMB_W * 5, THUMB_H * 5), 0.6, thumbs / f"{s}@3x.png",
                ("hr", "spo2") if s == "bar" else display.PARTS,
            )
            for s in display.STYLES
        ]
        for job in jobs:
            job.result()
        for s in display.STYLES:
            # Tk itself can only drop pixels, which wrecks the text.
            shrunk = ["-resize", f"{THUMB_W}x{THUMB_H}!", "-strip", thumbs / f"{s}.png"]
            subprocess.run(["magick", thumbs / f"{s}@3x.png", *shrunk], check=True)
        sheet(executable, big, ROOT / "docs" / "styles.png")


if __name__ == "__main__":
    main()
