"""Turn the weekly timetable into dated events.

Class sessions and weekly commitments repeat every week; one-off commitments
(e.g. exams) happen on their date. `events_between` expands all of them for a
date range. The planning engine (phase 3) uses the same events to find the
student's free study time.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from core import repository as repo
from core.models import AdjustmentKind, PlanAdjustment, StudyWindow, Weekday


@dataclass(frozen=True)
class Event:
    title: str
    start: datetime
    end: datetime
    kind: str  # "lecture", "tutorial", "lab", "job", "commute", "exam", "other", "unavailable"
    course_code: str | None = None
    source: str = ""  # "session", "commitment" or "adjustment": where the event comes from
    source_id: int | None = None


def _days(start: date, end: date):
    """Every date from start to end, both included."""
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def _at(day: date, t: time) -> datetime:
    return datetime.combine(day, t)


def events_between(conn: sqlite3.Connection, user_id: int, start: date, end: date,
                   include_adjustments: bool = True) -> list[Event]:
    """All classes, fixed commitments and temporary unavailability from `start` to `end`, sorted."""
    courses = {c.id: c for c in repo.list_courses(conn, user_id)}
    sessions = repo.list_class_sessions(conn, user_id)
    commitments = repo.list_fixed_commitments(conn, user_id)

    events: list[Event] = []
    for day in _days(start, end):
        weekday = Weekday(day.weekday())
        for s in sessions:
            if s.weekday == weekday:
                course = courses[s.course_id]
                events.append(Event(f"{course.code} {s.kind.value}", _at(day, s.start_time),
                                    _at(day, s.end_time), s.kind.value, course.code, "session", s.id))
        for c in commitments:
            if c.weekday == weekday or c.date == day:
                code = courses[c.course_id].code if c.course_id in courses else None
                events.append(Event(c.title, _at(day, c.start_time), _at(day, c.end_time), c.kind.value, code,
                                    "commitment", c.id))

    if include_adjustments:
        windows = repo.list_study_windows(conn, user_id)
        for adjustment in repo.active_adjustments(conn, user_id):
            events.extend(adjustment_events(adjustment, windows, start, end))

    events.sort(key=lambda e: (e.start, e.end))
    return events


def study_windows_for(windows: list[StudyWindow], day: date) -> list[tuple[datetime, datetime]]:
    """The study windows that apply to a given date, as datetimes."""
    weekday = Weekday(day.weekday())
    return [(_at(day, w.start_time), _at(day, w.end_time)) for w in windows if w.weekday == weekday]


# --------------------------------------------------------------------------
# Temporary adjustments (reported disruptions)
# --------------------------------------------------------------------------

def _minus(ranges: list[tuple[datetime, datetime]], cut: tuple[datetime, datetime]):
    out = []
    for s, e in ranges:
        if cut[1] <= s or cut[0] >= e:
            out.append((s, e))
            continue
        if s < cut[0]:
            out.append((s, cut[0]))
        if cut[1] < e:
            out.append((cut[1], e))
    return out


def adjustment_events(adjustment: PlanAdjustment, windows: list[StudyWindow], start: date, end: date) -> list[Event]:
    """The time an adjustment takes away, shown and treated like a commitment.

    Only the part that overlaps the student's study hours is produced: that is
    the time that actually stops being available for study.
    """
    if adjustment.kind == AdjustmentKind.CAPACITY:
        return []  # a daily limit, not a time range: see daily_limits()
    title = adjustment.note or ("Unavailable" if adjustment.kind == AdjustmentKind.UNAVAILABLE
                                else "Outside temporary study hours")
    events = []
    for day in _days(max(start, adjustment.start_date), min(end, adjustment.end_date)):
        study = study_windows_for(windows, day)
        if adjustment.kind == AdjustmentKind.UNAVAILABLE:
            if adjustment.start_time and adjustment.end_time:
                blocked = [(max(s, _at(day, adjustment.start_time)), min(e, _at(day, adjustment.end_time)))
                           for s, e in study]
            else:
                blocked = study
        else:  # STUDY_WINDOW: everything outside the allowed hours is blocked
            blocked = _minus(study, (_at(day, adjustment.start_time), _at(day, adjustment.end_time)))
        for s, e in blocked:
            if s < e:
                events.append(Event(title, s, e, "unavailable", None, "adjustment", adjustment.id))
    return events


def daily_limits(conn: sqlite3.Connection, user_id: int) -> dict[date, int]:
    """Maximum study minutes per date set by active CAPACITY adjustments (the lowest wins)."""
    limits: dict[date, int] = {}
    for a in repo.active_adjustments(conn, user_id):
        if a.kind == AdjustmentKind.CAPACITY and a.minutes is not None:
            for day in _days(a.start_date, a.end_date):
                limits[day] = min(limits.get(day, a.minutes), a.minutes)
    return limits
