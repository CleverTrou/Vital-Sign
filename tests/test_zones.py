import unittest

from vitalsign import brand, zones


class ZonesTest(unittest.TestCase):
    def test_boundaries(self):
        # With a maximum of 190, zone 1 starts at 95 bpm and zone 5 at 171.
        for hr, zone in ((40, 0), (94, 0), (95, 1), (113, 1), (114, 2), (133, 3), (152, 4), (170, 4), (171, 5), (230, 5)):
            self.assertEqual(zones.zone_for(hr, 190), zone, hr)

    def test_floors_round_up_to_a_whole_bpm(self):
        self.assertEqual(zones.floor_bpm(1, 185), 93)  # 92.5
        self.assertEqual((zones.zone_for(92, 185), zones.zone_for(93, 185)), (0, 1))

    def test_every_zone_has_a_name_a_floor_and_a_color(self):
        self.assertEqual({len(zones.NAMES), len(zones.FLOORS_PERCENT), len(brand.ZONES)}, {6})


class ZoneTrackerTest(unittest.TestCase):
    def test_a_rate_on_the_boundary_does_not_flicker(self):
        tracker = zones.ZoneTracker(190)
        self.assertEqual([tracker.update(hr) for hr in (113, 114, 113, 112, 114, 111)], [1, 2, 2, 2, 2, 1])

    def test_going_up_is_immediate_and_a_big_drop_skips_zones(self):
        tracker = zones.ZoneTracker(190)
        self.assertEqual([tracker.update(hr) for hr in (60, 175, 120)], [0, 5, 2])

    def test_no_heart_rate_has_no_zone_and_forgets_the_last_one(self):
        tracker = zones.ZoneTracker(190)
        self.assertEqual([tracker.update(hr) for hr in (114, None, 113)], [2, None, 1])

    def test_a_new_maximum_applies_at_once(self):
        tracker = zones.ZoneTracker(190)
        tracker.update(114)
        tracker.max_hr = 192  # zone 2 now starts at 116; 114 would otherwise be held
        self.assertEqual(tracker.update(114), 1)


if __name__ == "__main__":
    unittest.main()
