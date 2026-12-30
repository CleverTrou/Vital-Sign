"""Smoke test for the control app's source editing (skipped without a display)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gui
from vitalsign import brand, display

try:
    import tkinter as tk

    # Without this, a pending macOS window-restore prompt can hang Tk() --
    # see skip_window_restoration's docstring. Skip rather than risk it.
    if not gui.skip_window_restoration():
        raise RuntimeError("can't suppress the window-restore prompt")
    _root = tk.Tk()
    _root.destroy()
    HAVE_DISPLAY = True
except Exception:  # noqa: BLE001 -- no Tk, or no display (e.g. CI)
    HAVE_DISPLAY = False


@unittest.skipUnless(HAVE_DISPLAY, "needs Tk and a display")
class GuiTest(unittest.TestCase):
    def setUp(self):
        import gui

        self.gui = gui
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.patches = [
            mock.patch.object(gui, "CONFIG", root / "config.sh"),
            mock.patch.object(gui, "NAMES_FILE", root / "names.json"),
            mock.patch.object(gui, "PIDFILE", root / ".bridge.pid"),
            mock.patch.object(gui, "LOGFILE", root / "bridge.log"),
            mock.patch.object(gui, "DISPLAY_FILE", root / "overlay.json"),
            mock.patch.object(gui.LiveFeed, "start", lambda self: None),
        ]
        for p in self.patches:
            p.start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = gui.App(self.root)

    def tearDown(self):
        self.root.destroy()
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def rows(self):
        return [self.app.table.item(iid)["values"] for iid in self.app.table.get_children()]

    def test_edits_are_saved_to_the_config_file(self):
        self.app._add("viatom:AA:BB:CC:DD:EE:FF", "O2M 3994")
        self.app._add("hds")
        self.app._add("hds")  # re-adding is a no-op
        self.app.table.selection_set("1")
        self.app._move(-1)
        self.assertIn('SOURCES="hds viatom:AA:BB:CC:DD:EE:FF"', self.gui.CONFIG.read_text())
        self.assertEqual([r[1] for r in self.rows()], ["Watch (HDS app)", "O2M 3994"])
        self.assertIn("http://", self.app.hint_text())
        self.app.table.selection_set("0")
        self.app._remove()
        self.assertIn('SOURCES="viatom:AA:BB:CC:DD:EE:FF"', self.gui.CONFIG.read_text())

    def test_empty_list_row(self):
        self.assertEqual(self.app.table.get_children(), ("empty",))
        self.assertEqual(self.app._selected(), None)

    def test_long_specs_are_cut_with_an_ellipsis(self):
        spec = "viatom:5B1F0E2A-6C3D-4E9B-9A1E-0123456789AB"
        self.app._add(spec)
        shown = self.rows()[0][2]
        self.assertTrue(shown.endswith("…") and spec.startswith(shown[:-1]))

    def test_failed_save_shows_what_is_really_saved(self):
        self.app._add("hds")
        with mock.patch.object(self.gui, "write_sources", side_effect=OSError("disk full")), mock.patch.object(
            self.gui.messagebox, "showerror"
        ) as showerror:
            self.app._add("demo")
        showerror.assert_called_once()
        self.assertEqual(self.app.settings.sources, ["hds"])
        self.assertEqual(len(self.rows()), 1)

    def _press_start(self):
        with mock.patch.object(self.app, "_in_background") as run, mock.patch.object(
            self.gui.messagebox, "showinfo"
        ) as notice:
            self.app.start()
        return run, notice

    def test_start_with_a_matching_file_just_starts(self):
        self.app._add("hds")
        run, notice = self._press_start()
        run.assert_called_once_with("Starting…", "start_bridge")
        notice.assert_not_called()

    def test_start_restores_a_missing_file_from_the_window(self):
        self.app._add("hds")
        self.gui.CONFIG.unlink()
        run, notice = self._press_start()
        self.assertIn('SOURCES="hds"', self.gui.CONFIG.read_text())
        notice.assert_called_once()
        run.assert_called_once()

    def test_start_adopts_a_file_changed_elsewhere_and_holds_back(self):
        self.app._add("hds")
        self.gui.write_sources(self.gui.CONFIG, ["demo"])
        run, notice = self._press_start()
        self.assertEqual(self.app.settings.sources, ["demo"])
        self.assertEqual([r[1] for r in self.rows()], ["Demo readings"])
        notice.assert_called_once()
        run.assert_not_called()

    def test_start_keeps_a_custom_port_when_restoring_the_file(self):
        self.gui.CONFIG.write_text('SOURCES="hds"\nWS_PORT="8766"\n')
        self.app.settings = self.gui.read_settings(self.gui.CONFIG)
        self.gui.CONFIG.unlink()
        run, _ = self._press_start()
        self.assertEqual(self.gui.read_settings(self.gui.CONFIG).ws_port, 8766)
        run.assert_called_once()

    def test_start_keeps_a_custom_port_even_with_no_sources(self):
        self.gui.CONFIG.write_text('WS_PORT="8766"\n')
        self.app.settings = self.gui.read_settings(self.gui.CONFIG)
        self.gui.CONFIG.unlink()
        run, notice = self._press_start()
        self.assertEqual(self.gui.read_settings(self.gui.CONFIG).ws_port, 8766)
        run.assert_called_once()
        notice.assert_not_called()

    def test_start_refuses_a_saved_source_the_bridge_would_reject(self):
        self.app._add("hds")
        self.gui.CONFIG.write_text('SOURCES="pulsoid"\n')
        with mock.patch.object(self.app, "_in_background") as run, mock.patch.object(
            self.gui.messagebox, "showerror"
        ) as error:
            self.app.start()
        error.assert_called_once()
        self.assertIn("pulsoid", error.call_args.args[1])
        self.assertEqual(self.app.settings.sources, ["hds"])
        run.assert_not_called()

    def test_start_follows_a_port_changed_elsewhere(self):
        self.app._add("hds")
        self.gui.CONFIG.write_text(self.gui.CONFIG.read_text() + 'WS_PORT="8766"\n')
        run, notice = self._press_start()
        self.assertEqual(self.app.settings.ws_port, 8766)
        self.assertEqual(self.app.feed.port, 8766)
        notice.assert_called_once()
        run.assert_not_called()

    def test_restart_does_not_stop_the_bridge_when_it_will_not_start(self):
        self.app._add("hds")
        self.gui.write_sources(self.gui.CONFIG, [])
        with mock.patch.object(self.app, "_in_background") as run, mock.patch.object(
            self.gui.messagebox, "showinfo"
        ) as notice:
            self.app.restart()
        run.assert_not_called()
        self.assertIn("press Restart again", notice.call_args.args[1])

    def test_start_with_no_sources_and_no_file_just_starts(self):
        run, notice = self._press_start()
        run.assert_called_once()
        notice.assert_not_called()
        self.assertFalse(self.gui.CONFIG.exists())

    def test_opening_the_app_again_brings_the_window_back(self):
        # The window is withdrawn under test, so check what it asks Tk to do
        # rather than waiting on a real window to map.
        with mock.patch.object(self.root, "deiconify") as deiconify, mock.patch.object(
            self.root, "lift"
        ) as lift, mock.patch.object(self.root, "focus_force") as focus:
            self.root.tk.call("::tk::mac::ReopenApplication")
        deiconify.assert_called_once()
        lift.assert_called_once()
        focus.assert_called_once()

    def test_start_stop_is_one_button(self):
        self.app._update_status()
        self.assertEqual(self.app.status.cget("text"), "○ Stopped")
        self.assertEqual(str(self.app.toggle_btn.cget("text")), "Start")
        self.assertIn("disabled", self.app.restart_btn.state())
        self.app.bridge_up = True
        self.app._update_status()
        self.assertEqual(str(self.app.toggle_btn.cget("text")), "Stop")
        self.assertNotIn("disabled", self.app.restart_btn.state())
        self.app.busy = True
        self.app._update_status()
        self.assertIn("disabled", self.app.toggle_btn.state())

    def test_readout_follows_readings(self):
        self.app.bridge_up = True
        self.app._show_reading({"type": "reading", "hr": 66, "spo2": 91, "worn": True, "hr_source": "Ring", "spo2_source": "Ring"})
        r = self.app.readout
        self.assertEqual((r.hr, r.spo2, r.source_line, r.stale), (66, 91, "from Ring", False))
        self.assertEqual(len(r.history), 1)
        self.app._show_reading({"type": "reading", "worn": False, "source": "Ring"})
        self.assertEqual((r.hr, r.state_line, r.stale), (None, "Not worn", False))

    def test_panel_width_does_not_depend_on_the_digits(self):
        r = self.app.readout
        r.winfo_width = lambda: 552
        r.show_spo2 = True
        widths = set()
        for hr, spo2 in ((None, None), (61, 99), (111, 100), (188, 88), (72, 91)):
            r.hr, r.spo2 = hr, spo2
            r.redraw()
            widths.add(round(r.panel_width, 3))
        self.assertEqual(len(widths), 1, widths)

    def test_spo2_section_only_while_spo2_arrives(self):
        r = self.app.readout
        r.winfo_width = lambda: 552
        self.app.bridge_up = True
        # Shown at first, like the overlay right after it loads...
        self.app._show_reading({"type": "reading", "hr": 70, "spo2": None, "worn": True, "hr_source": "Watch"})
        self.assertTrue(r.show_spo2)
        # ...then a heart-rate-only source (a watch or strap) loses it after 30 s.
        self.app.last_spo2 -= self.gui.SPO2_HIDE_S + 1
        self.app._age_readout()
        self.assertFalse(r.show_spo2)
        hr_only = r.panel_width
        # An SpO2 value shows it straight away, and the panel widens.
        self.app._show_reading({"type": "reading", "hr": 70, "spo2": 97, "worn": True, "hr_source": "Ring"})
        self.assertTrue(r.show_spo2)
        self.assertGreater(r.panel_width, hr_only)
        # A brief gap (ring settling) keeps it...
        self.app.last_spo2 -= self.gui.SPO2_HIDE_S - 5
        self.app._age_readout()
        self.assertTrue(r.show_spo2)
        # ...30 s without SpO2 hides it again.
        self.app.last_spo2 -= 10
        self.app._age_readout()
        self.assertFalse(r.show_spo2)
        self.assertEqual(r.panel_width, hr_only)

    def test_long_source_names_stay_beside_the_panel(self):
        r = self.app.readout
        r.winfo_width = lambda: 552
        self.app.bridge_up = True
        name = "A Very Long Bluetooth Device Name That Goes On " * 3
        self.app._show_reading({"type": "reading", "hr": 100, "spo2": 100, "worn": True, "hr_source": name})
        source = next(i for i in r.find_all() if r.type(i) == "text" and r.itemcget(i, "text").startswith("from"))
        text = r.itemcget(source, "text")
        self.assertTrue(text.endswith("…"))
        left = r.coords(source)[0]
        self.assertGreater(left, r.panel_width)  # outside the panel...
        self.assertLessEqual(left + self.app.fonts.small.measure(text), 552)  # ...and inside the window

    def test_trend_spans_the_width_from_its_first_reading(self):
        r = self.app.readout
        # The window is withdrawn in tests, so give the canvas its width
        # directly: forcing a layout pass (update_idletasks) on a hidden
        # canvas crashes Tk 9 on macOS.
        r.winfo_width = lambda: 552
        now = self.gui.time.monotonic()
        r.history = [(now - 20, 70), (now - 10, 75), (now, 72)]
        r.redraw()
        line = [i for i in r.find_all() if r.type(i) == "line" and len(r.coords(i)) == 6]
        xs = r.coords(line[-1])[0::2]
        x0, _y0, width, _h = r.trend_box
        self.assertAlmostEqual(xs[0], x0 + 4, delta=1)  # first reading at the left edge...
        self.assertAlmostEqual(xs[-1], x0 + width - 4, delta=2)  # ...newest at the right

    def test_panel_is_sized_to_its_numbers_like_the_overlay(self):
        r = self.app.readout
        r.winfo_width = lambda: 552
        r.hr, r.spo2 = 72, 98
        r.redraw()
        x0, _y0, width, _h = r.trend_box
        self.assertLess(r.panel_width, 552 - 100)  # leaves room beside it for the status
        self.assertAlmostEqual(x0 + width + r.PAD_X, r.panel_width)  # trend as wide as the row

    def test_style_is_saved_for_the_bridge_to_pass_on(self):
        self.assertFalse(self.gui.DISPLAY_FILE.exists())  # opening the window saves nothing
        self.app.set_style("rings")
        self.assertEqual(display.load(self.gui.DISPLAY_FILE).style, "rings")
        self.assertEqual(self.app.style_var.get(), "rings")
        marked = [s for s, f in self.app.thumbnail_frames.items() if str(f.cget("background")) == brand.PULSE]
        self.assertEqual(marked, ["rings"])

    def test_switches_apply_to_the_file_and_the_readout(self):
        r = self.app.readout
        r.winfo_width = lambda: 552
        r.redraw()
        both = r.panel_width
        self.app.show_boxes["spo2"].invoke()
        self.app.show_boxes["zone"].invoke()
        self.assertEqual(display.load(self.gui.DISPLAY_FILE).show, {"hr": True, "spo2": False, "zone": True, "trend": True})
        self.assertLess(r.panel_width, both)
        self.app.bridge_up = True
        self.app._show_reading({"type": "reading", "hr": 140, "spo2": 98, "zone": 3, "worn": True})
        texts = [r.itemcget(i, "text") for i in r.find_all() if r.type(i) == "text"]
        self.assertIn("Z3 Moderate", texts)
        self.assertNotIn("98%", texts)
        fills = [r.itemcget(i, "fill") for i in r.find_all() if r.type(i) == "line"]
        self.assertEqual((fills.count(brand.ZONES[3]), fills.count(brand.TRACK)), (3, 2))
        self.app._show_reading({"type": "reading", "worn": False})
        self.assertIsNone(r.zone)

    def test_the_last_part_cannot_be_switched_off(self):
        for part in ("spo2", "trend"):
            self.app.show_boxes[part].invoke()
        self.assertIn("disabled", self.app.show_boxes["hr"].state())
        self.app.show_boxes["hr"].invoke()  # does nothing
        self.assertTrue(display.load(self.gui.DISPLAY_FILE).show["hr"])
        self.app.show_boxes["zone"].invoke()
        self.assertNotIn("disabled", self.app.show_boxes["hr"].state())

    def test_readout_draws_every_combination_inside_the_canvas(self):
        r = self.app.readout
        r.winfo_width = lambda: 552
        r.hr, r.spo2, r.zone, r.history = 188, 88, 5, [(self.gui.time.monotonic() - 9, 70), (self.gui.time.monotonic(), 80)]
        for bits in range(1, 16):
            r.show = {part: bool(bits >> i & 1) for i, part in enumerate(display.PARTS)}
            for r.show_spo2 in (True, False):
                r.redraw()
                _x0, y0, x1, y1 = r.bbox("all")
                self.assertTrue(y0 >= -2 and y1 <= int(r.cget("height")) + 2 and x1 <= 554, (r.show, r.show_spo2, r.bbox("all")))

    def test_max_heart_rate_is_saved_once_it_is_a_usable_number(self):
        def saved():
            return display.load(self.gui.DISPLAY_FILE).max_hr

        for text in ("1", "18", "abc", "999"):
            self.app.max_hr_var.set(text)
            self.app._save_max_hr()  # the typing pause
            self.assertEqual((saved(), self.app.max_hr_var.get()), (190, text))
        self.app._save_max_hr(done=True)  # leaving the field puts the saved one back
        self.assertEqual(self.app.max_hr_var.get(), "190")
        self.app.max_hr_var.set("185")
        self.app._save_max_hr()
        self.assertEqual(saved(), 185)

    def test_an_overlay_file_changed_elsewhere_shows_up_and_is_kept(self):
        self.app.set_style("bar")
        display.save(self.gui.DISPLAY_FILE, display.Display("monitor", max_hr=170))
        self.app.show_boxes["zone"].invoke()  # before the window has noticed
        d = display.load(self.gui.DISPLAY_FILE)
        self.assertEqual((d.style, d.max_hr, d.show["zone"]), ("monitor", 170, True))
        display.save(self.gui.DISPLAY_FILE, display.Display("minimal"))
        self.app._poll()
        self.assertEqual(self.app.style_var.get(), "minimal")

    def test_an_unusable_overlay_file_is_reported_and_the_last_look_kept(self):
        self.app.set_style("bar")
        self.gui.DISPLAY_FILE.write_text('{"style": "fancy"}')
        self.app._poll()
        self.assertIn("fancy", self.app.display_note.cget("text"))
        self.assertEqual(self.app.style_var.get(), "bar")
        self.app.set_style("rings")  # choosing something replaces it
        self.assertEqual(display.load(self.gui.DISPLAY_FILE).style, "rings")
        self.assertNotIn("fancy", self.app.display_note.cget("text"))

    def test_failed_overlay_save_shows_what_is_really_saved(self):
        self.app.set_style("bar")
        for broken_file_too in (False, True):
            if broken_file_too:
                self.gui.DISPLAY_FILE.write_text("{oops")
            with mock.patch.object(self.gui.display, "save", side_effect=OSError("disk full")), mock.patch.object(
                self.gui.messagebox, "showerror"
            ) as showerror:
                self.app.set_style("rings")
                self.app.set_part("zone", True)
            self.assertEqual(showerror.call_count, 2)
            self.assertEqual((self.app.style_var.get(), self.app.show_vars["zone"].get()), ("bar", False))

    def test_log_summary_line(self):
        line, color = self.gui.short_log_line("2026-10-11 21:20:58,376 INFO Overlay connected (1 total)")
        self.assertEqual((line, color), ("21:20:58 Overlay connected (1 total)", None))
        line, color = self.gui.short_log_line("2026-10-11 21:20:58,376 WARNING hrs X: no data")
        self.assertEqual(line, "21:20:58 WARNING hrs X: no data")
        self.assertIsNotNone(color)
        self.assertFalse(self.app.log_open)
        self.app.toggle_log()
        self.assertTrue(self.app.log_open)

    def test_copy_overlay_path(self):
        self.assertEqual(self.app.overlay_path.get(), str(self.gui.OVERLAY))
        self.assertTrue(self.gui.OVERLAY.is_file())  # the path shown is the real overlay
        self.app.copy_overlay_path()
        self.assertEqual(self.root.clipboard_get(), str(self.gui.OVERLAY))
        self.assertEqual(self.app.copy_btn.cget("text"), "Copied")

    def test_overlay_note_warns_about_a_port_the_overlay_will_not_use(self):
        self.assertNotIn("port", self.app.overlay_note.cget("text"))
        self.gui.CONFIG.write_text('SOURCES="hds"\nWS_PORT="8766"\n')
        self.app.settings = self.gui.read_settings(self.gui.CONFIG)
        self.app._refresh_sources()
        self.assertIn("port 8766", self.app.overlay_note.cget("text"))


if __name__ == "__main__":
    unittest.main()
