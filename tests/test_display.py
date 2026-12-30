import json
import os
import tempfile
import unittest
from pathlib import Path

from vitalsign import display


class DisplayTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / display.FILENAME

    def test_no_file_means_the_look_from_before_there_were_styles(self):
        d = display.load(self.path)
        self.assertEqual(d.style, "classic")
        self.assertEqual(d.show, {"hr": True, "spo2": True, "zone": False, "trend": True})
        self.assertFalse(self.path.exists())  # reading doesn't create it

    def test_saved_settings_come_back(self):
        d = display.Display("rings", {"hr": True, "spo2": False, "zone": True, "trend": False}, 176)
        display.save(self.path, d)
        self.assertEqual(display.load(self.path), d)

    def test_anything_left_out_keeps_its_default(self):
        self.path.write_text('{"show": {"zone": true}}')
        d = display.load(self.path)
        self.assertEqual((d.style, d.max_hr), (display.DEFAULT_STYLE, 190))
        self.assertEqual(d.show, {**display.DEFAULT_SHOW, "zone": True})
        self.assertFalse(display.DEFAULT_SHOW["zone"])  # and the defaults themselves don't change

    def test_mistakes_are_named(self):
        for raw, expected in (
            ([], "object"),
            ({"style": "fancy"}, "fancy"),
            ({"style": ["rings"]}, "rings"),
            ({"show": ["hr"]}, "show"),
            ({"show": {"pulse": True}}, "pulse"),
            ({"show": {"zone": "yes"}}, "zone"),
            ({"show": dict.fromkeys(display.PARTS, False)}, "at least one"),
            ({"max_hr": 99}, "100 to 240"),
            ({"max_hr": 241}, "100 to 240"),
            ({"max_hr": "190"}, "whole number"),
            ({"max_hr": True}, "whole number"),
        ):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, expected):
                display.from_dict(raw)
        self.path.write_text('{"style": "rings",}')
        with self.assertRaises(ValueError):
            display.load(self.path)

    def test_an_unusable_save_leaves_the_file_alone(self):
        display.save(self.path, display.Display("bar"))
        with self.assertRaises(ValueError):
            display.save(self.path, display.Display("bar", dict.fromkeys(display.PARTS, False)))
        self.assertEqual(json.loads(self.path.read_text())["show"], display.DEFAULT_SHOW)
        self.assertEqual(os.listdir(self.dir.name), [display.FILENAME])  # no temporary files left

    def test_stamp_follows_the_file(self):
        self.assertIsNone(display.stamp(self.path))
        display.save(self.path, display.Display("bar"))
        first = display.stamp(self.path)
        display.save(self.path, display.Display("monitor"))
        self.assertNotEqual(display.stamp(self.path), first)


if __name__ == "__main__":
    unittest.main()
