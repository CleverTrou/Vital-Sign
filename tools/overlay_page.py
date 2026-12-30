"""Run overlay.html in headless Chrome with staged readings instead of a bridge.

Used by tools/make_style_images.py for the pictures and by
tests/test_overlay.py for the layout checks. The page is the real
overlay.html; only its WebSocket is replaced, so nothing has to be running
and a bridge that is running isn't disturbed.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "overlay.html"

# Hands the page `history` (one heart rate per 5 seconds, ending now) and
# then `messages`, as if they had come from the bridge.
# The page believes its window is `size`: headless Chrome's own viewport is
# shorter than the window it's asked for. Animation frames wait to be run by
# playFrames(), since headless Chrome doesn't keep a steady frame rate.
_FAKE_BRIDGE = """<base href="{base}">
<script>
  Object.defineProperty(window, "innerWidth", {{ get: () => {width} }});
  Object.defineProperty(window, "innerHeight", {{ get: () => {height} }});
  let frames = [], clock = 0;
  performance.now = () => clock;
  window.requestAnimationFrame = (fn) => frames.push(fn);
  window.playFrames = (ms) => {{
    for (const end = clock + ms; clock < end; ) {{
      clock += 16;
      const due = frames;
      frames = [];
      due.forEach((fn) => fn(clock));
    }}
  }};
  window.WebSocket = class {{
    constructor() {{ setTimeout(() => this.deliver(), 0); }}
    close() {{}}
    deliver() {{
      const send = (m) => this.onmessage({{ data: JSON.stringify(m) }});
      window.sendToOverlay = send;
      this.onopen();
      const now = Date.now, history = {history};
      history.forEach((hr, i) => {{
        Date.now = () => now() - (history.length - i) * 5000;
        send({{ type: "reading", worn: true, hr, spo2: 98, zone: 0 }});
      }});
      Date.now = now;
      {messages}.forEach(send);
    }}
  }};
</script>
"""


def staged_history(low: int, high: int) -> list[int]:
    """Five minutes of plausible heart rate drifting from ``low`` to ``high``."""
    n = 60
    return [round(low + (high - low) * i / n + 2.5 * math.sin(i / 5) + math.sin(i / 1.7)) for i in range(n)]


def page(messages: list[dict], size: tuple[int, int], history: list[int] = (), extra: str = "") -> str:
    """overlay.html in a ``size`` box, fed with ``messages``; ``extra`` HTML ends the body."""
    html = OVERLAY.read_text(encoding="utf-8")
    fake = _FAKE_BRIDGE.format(
        base=ROOT.as_uri() + "/", width=size[0], height=size[1], history=json.dumps(list(history)), messages=json.dumps(messages)
    )
    return html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + fake, 1).replace(
        "</body>", extra + "</body>", 1
    )


def chrome(executable: str, html: str, *flags: str, size: tuple[int, int], timeout: float = 60) -> str:
    """Load ``html`` in a throwaway Chrome profile; return what Chrome prints."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        file = Path(tmp) / "page.html"
        file.write_text(html, encoding="utf-8")
        result = subprocess.run(
            [
                executable,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--hide-scrollbars",
                "--allow-file-access-from-files",  # the page's font, from another folder
                f"--user-data-dir={tmp}/profile",
                f"--window-size={size[0]},{size[1]}",
                *flags,
                file.as_uri(),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            check=True,
        )
    return result.stdout
