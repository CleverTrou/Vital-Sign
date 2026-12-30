"""overlay.html: its copies of shared constants, and its layout in a real browser."""

import json
import re
import unittest

from tools.make_social_preview import find_chrome
from tools.overlay_page import OVERLAY, chrome, page
from vitalsign import brand, display, zones

try:
    CHROME = find_chrome()
except SystemExit:
    CHROME = None

HTML = OVERLAY.read_text(encoding="utf-8")

# Every style with every combination of parts, in one page load. Each case
# reports what's wrong with it, so an empty list means all is well.
PROBE = """<pre id="problems"></pre><script>
setTimeout(async () => {
  await document.fonts.ready;
  const problems = [];
  const el = { hr: hrMetric, spo2: spo2Metric, zone: document.querySelector(".zone-row"), trend: document.querySelector(".trend-row") };
  const reading = (hr, spo2, zone) => sendToOverlay({ type: "reading", worn: true, hr, spo2, zone });
  const inBox = (r) => r.width > 0 && r.height > 0 && r.left >= -1 && r.top >= -1 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1;
  for (const style of STYLES_UNDER_TEST) {
    for (let bits = 1; bits < 16; bits++) {
      const show = { hr: !!(bits & 1), spo2: !!(bits & 2), zone: !!(bits & 4), trend: !!(bits & 8) };
      const name = style + " " + Object.keys(show).filter((k) => show[k]).join("+");
      const bad = (what) => problems.push(name + ": " + what);
      sendToOverlay({ type: "display", style, show, max_hr: 190 });
      reading(71, 98, 0);
      for (const part in show)
        if (el[part].getBoundingClientRect().width > 0 !== show[part]) bad(part + (show[part] ? " is missing" : " is showing"));
      rescaleStage();
      const width = panel.offsetWidth;
      for (const values of [[111, 100, 1], [188, 88, 5], [140, 91, 3], [60, 97, 0]]) {
        reading(...values);
        if (panel.offsetWidth !== width) bad(`width went from ${width} to ${panel.offsetWidth} at ${values}`);
        if (panel.scrollWidth > panel.clientWidth) bad(`content sticks out of the panel at ${values}`);
      }
      if (!inBox(panel.getBoundingClientRect())) bad("panel is outside the box");
      sendToOverlay({ type: "reading", worn: false });
      rescaleStage();
      if (!inBox(statusEl.getBoundingClientRect())) bad("status is outside the box");
      if (panel.dataset.zone !== undefined) bad("zone color left over when not worn");

      // A source without SpO2: that part goes after 30 seconds, unless it's all there is.
      reading(71, null, 0);
      const now = Date.now;
      Date.now = () => now() + 31000;
      updateSpo2Visibility();
      const kept = show.spo2 && bits === 2;
      if (spo2Metric.getBoundingClientRect().width > 0 !== kept) bad("SpO2 without readings: expected " + (kept ? "kept" : "hidden"));
      if (!inBox(panel.getBoundingClientRect())) bad("panel is outside the box without SpO2");
      Date.now = now;
      reading(71, 98, 0);
    }
  }
  // Rings: the low-SpO2 mark has to be inside the ring, not under it.
  sendToOverlay({ type: "display", style: "rings", show: { hr: true, spo2: true, zone: true, trend: true }, max_hr: 190 });
  for (const spo2 of [92, 88]) {
    reading(71, spo2, 0);
    const mark = spo2Marker.getBoundingClientRect(), dial = document.getElementById("spo2Dial").getBoundingClientRect();
    const [cx, cy] = [dial.left + dial.width / 2, dial.top + dial.height / 2];
    const farthest = Math.max(...[mark.left, mark.right].flatMap((x) => [mark.top, mark.bottom].map((y) => Math.hypot(x - cx, y - cy))));
    if (!mark.width || farthest > dial.width * 0.385) problems.push(`rings: the mark at ${spo2}% is on the ring`);
  }
  // The trace only runs in its own style, and draws something when it does.
  // With reduced motion, the ordinary graph is there instead.
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduced !== REDUCED_MOTION) problems.push("the browser ignored the motion setting");
  const inked = () => pulseTrace.width > 0 && pulseTrace.getContext("2d").getImageData(0, 0, pulseTrace.width, pulseTrace.height).data.some((v) => v);
  const all = { hr: true, spo2: true, zone: true, trend: true };
  sendToOverlay({ type: "display", style: "monitor", show: all, max_hr: 190 });
  reading(71, 98, 0);
  playFrames(1000);
  if (inked() === reduced) problems.push("monitor: " + (reduced ? "trace despite reduced motion" : "no trace"));
  if (hrTrend.getBoundingClientRect().width > 0 !== reduced) problems.push("monitor: graph " + (reduced ? "missing" : "under the trace"));
  reading(null, 98, null);
  playFrames(1000);
  if (inked()) problems.push("monitor: trace without a heart rate");
  sendToOverlay({ type: "display", style: "no-such-style", show: all, max_hr: 190 });
  if (document.body.dataset.style !== "classic") problems.push("an unknown style should fall back to classic");
  document.getElementById("problems").textContent = JSON.stringify(problems);
}, 200);
</script>"""


class SharedConstantsTest(unittest.TestCase):
    """overlay.html is one self-contained file, so it repeats a few lists."""

    def js_list(self, name):
        return json.loads(re.search(rf"const {name} = (\[.*?\]);", HTML).group(1))

    def test_styles(self):
        self.assertEqual(self.js_list("STYLES"), list(display.STYLES))
        for style in set(display.STYLES) - {display.DEFAULT_STYLE}:
            self.assertIn(f'body[data-style="{style}"]', HTML)

    def test_zones(self):
        self.assertEqual(self.js_list("ZONE_NAMES"), list(zones.NAMES))
        self.assertEqual(tuple(re.findall(r"--zone-\d: (#\w+);", HTML)), brand.ZONES)

    def test_defaults(self):
        show, max_hr = re.search(r'let display = \{ style: "classic", show: (\{.*?\}), max_hr: (\d+) \}', HTML).groups()
        self.assertEqual(json.loads(re.sub(r"(\w+):", r'"\1":', show)), display.DEFAULT_SHOW)
        self.assertEqual(int(max_hr), zones.DEFAULT_MAX_HR)


@unittest.skipUnless(CHROME, "needs Chrome or Chromium")
class LayoutTest(unittest.TestCase):
    def check(self, styles, reduced_motion):
        probe = PROBE.replace("STYLES_UNDER_TEST", json.dumps(styles))
        probe = probe.replace("REDUCED_MOTION", json.dumps(reduced_motion))
        motion = "--force-prefers-reduced-motion" if reduced_motion else "--force-prefers-no-reduced-motion"
        dom = chrome(
            CHROME, page([], (600, 180), extra=probe), motion, "--virtual-time-budget=5000", "--dump-dom", size=(800, 600)
        )
        report = re.search(r'<pre id="problems">(.*?)</pre>', dom, re.DOTALL).group(1)
        self.assertTrue(report, "the page never finished its checks")
        self.assertEqual(json.loads(report), [])

    def test_every_style_with_every_combination_of_parts(self):
        self.check(list(display.STYLES), reduced_motion=False)

    def test_reduced_motion(self):
        self.check(["monitor"], reduced_motion=True)


if __name__ == "__main__":
    unittest.main()
