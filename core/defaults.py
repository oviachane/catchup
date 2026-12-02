"""Default values offered to a new student during onboarding."""

from __future__ import annotations

from datetime import time

from core.models import Weekday

# (weekday, start, end): weekdays 8:00-20:00, weekend afternoons.
DEFAULT_STUDY_WINDOWS: list[tuple[Weekday, time, time]] = [
    *[(d, time(8), time(20)) for d in (Weekday.MONDAY, Weekday.TUESDAY, Weekday.WEDNESDAY,
                                       Weekday.THURSDAY, Weekday.FRIDAY)],
    (Weekday.SATURDAY, time(14), time(19)),
    (Weekday.SUNDAY, time(14), time(20)),
]
