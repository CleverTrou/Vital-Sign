#!/usr/bin/env python3
"""Render docs/social-preview.png, the repo's GitHub social preview.

The layout lives in tools/social-preview.html, next to this script: edit
that, then rerun. It shows docs/control-window.png, so retake that first
if the window changed (tools/screenshot_control_window.py).

    python3 tools/make_social_preview.py [output.png]

Needs Google Chrome or Chromium; set CHROME to its executable if it isn't
found. GitHub can't take the image from the repo or the API: upload it in
the repository's Settings > General > Social preview.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "tools" / "social-preview.html"
DEFAULT_OUT = ROOT / "docs" / "social-preview.png"
WIDTH, HEIGHT = 1280, 640

CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)


def find_chrome() -> str:
    for name in filter(None, (os.environ.get("CHROME"), *CANDIDATES)):
        path = name if os.path.isfile(name) else shutil.which(name)
        if path:
            return path
    sys.exit("Chrome or Chromium not found; set CHROME to its executable.")


def main() -> None:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_OUT
    # A throwaway profile, so a Chrome you already have open isn't touched.
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                find_chrome(),
                "--headless",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--user-data-dir={profile}",
                "--force-device-scale-factor=1",
                f"--window-size={WIDTH},{HEIGHT}",
                # The page loads its font and pictures from ../assets and ../docs.
                "--allow-file-access-from-files",
                # Wait for the font and pictures before the capture.
                "--virtual-time-budget=3000",
                f"--screenshot={out}",
                PAGE.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    if not out.is_file():
        sys.exit(f"Chrome exited without writing {out}")
    print(out)


if __name__ == "__main__":
    main()
