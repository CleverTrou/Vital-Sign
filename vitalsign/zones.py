"""Heart-rate zones: which one a reading is in, as a share of maximum heart rate.

The usual five zones, each a tenth of maximum heart rate wide from 50% up,
plus "Rest" below them, which is where someone sitting at a desk spends
most of their time. The bridge works the zone out and sends it with every
reading, so the overlay and the control window can't disagree about it.
"""

from __future__ import annotations

NAMES = ("Rest", "Warm-up", "Easy", "Moderate", "Hard", "Max")  # index = zone number
FLOORS_PERCENT = (0, 50, 60, 70, 80, 90)

MIN_MAX_HR, MAX_MAX_HR = 100, 240
DEFAULT_MAX_HR = 190

# A heart rate hovering on a boundary would flip the colors back and forth
# every second; dropping a zone takes this many bpm below its floor.
HYSTERESIS_BPM = 2


def floor_bpm(zone: int, max_hr: int) -> int:
    """The lowest whole bpm in ``zone``."""
    return -(-FLOORS_PERCENT[zone] * max_hr // 100)


def zone_for(hr: int, max_hr: int) -> int:
    return max(z for z in range(len(NAMES)) if hr >= floor_bpm(z, max_hr))


class ZoneTracker:
    """The current zone, steadied against readings that sit on a boundary."""

    def __init__(self, max_hr: int = DEFAULT_MAX_HR) -> None:
        self._max_hr = max_hr
        self._zone: int | None = None

    @property
    def max_hr(self) -> int:
        return self._max_hr

    @max_hr.setter
    def max_hr(self, value: int) -> None:
        if value != self._max_hr:
            self._max_hr = value
            self._zone = None  # the old zone means nothing on the new scale

    def update(self, hr: int | None) -> int | None:
        if hr is None:
            self._zone = None
            return None
        zone = zone_for(hr, self._max_hr)
        if self._zone is not None and zone < self._zone and hr >= floor_bpm(self._zone, self._max_hr) - HYSTERESIS_BPM:
            zone = self._zone
        self._zone = zone
        return zone
