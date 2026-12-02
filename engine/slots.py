"""Free study time: study windows minus classes, commitments and locked blocks.

Time ranges are (start, end) tuples of datetimes, end excluded.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from core.calendar import study_windows_for
from core.models import StudyWindow

Range = tuple[datetime, datetime]

GRID_MINUTES = 15  # blocks start on a quarter hour


def round_up(moment: datetime, minutes: int = GRID_MINUTES) -> datetime:
    """Round up to the next multiple of `minutes` (12:07 -> 12:15)."""
    moment = moment.replace(second=0, microsecond=0) + (timedelta(minutes=1) if moment.second or moment.microsecond else timedelta())
    extra = moment.minute % minutes
    return moment + timedelta(minutes=minutes - extra) if extra else moment


def subtract(free: list[Range], busy: list[Range]) -> list[Range]:
    """Remove every busy range from the free ranges."""
    result = list(free)
    for b_start, b_end in busy:
        updated = []
        for f_start, f_end in result:
            if b_end <= f_start or b_start >= f_end:  # no overlap
                updated.append((f_start, f_end))
                continue
            if f_start < b_start:
                updated.append((f_start, b_start))
            if b_end < f_end:
                updated.append((b_end, f_end))
        result = updated
    return result


def free_ranges(windows: list[StudyWindow], busy: list[Range], start: datetime, end: datetime) -> list[Range]:
    """Free study time between `start` and `end`, aligned on the grid."""
    ranges: list[Range] = []
    day: date = start.date()
    while day <= end.date():
        for w_start, w_end in study_windows_for(windows, day):
            clipped = (max(w_start, start), min(w_end, end))
            if clipped[0] < clipped[1]:
                ranges.append(clipped)
        day += timedelta(days=1)

    aligned = []
    for r_start, r_end in sorted(subtract(ranges, busy)):
        r_start = round_up(r_start)
        if r_end - r_start >= timedelta(minutes=GRID_MINUTES):
            aligned.append((r_start, r_end))
    return aligned
