"""Week calendar (FullCalendar via streamlit-calendar) with the CatchUp colour code.

The page builds a list of events with the helpers below, then calls
`week_calendar`, which returns what the student did (a click or a drag) as a
simple `CalendarAction`.

Times are passed to FullCalendar in its "UTC" mode without any offset, so
what is displayed is exactly our local, timezone-free datetimes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import streamlit as st
from streamlit_calendar import calendar as fullcalendar

from core.calendar import Event
from core.models import PlannedBlock, StudyWindow, Task, TaskStatus

# Colour code (palette: powder pink, clay rose, golden sage, oxblood, smoked moss).
COLORS = {
    "class": "#AA5C56",       # clay rose: weekly classes
    "commitment": "#4F4824",  # smoked moss: job, sport, commute...
    "exam": "#651F18",        # oxblood: exams
    "study": "#DCD6B4",       # golden sage, light: study hours (background)
    "task": "#928238",        # golden sage: planned tasks
    "recovery": "#D5A18A",    # powder pink: catch-up tasks after a disruption
    "done": "#CFC6BF",        # muted: finished tasks
    "preview": "#B9AD6E",     # lighter sage: blocks of a proposal not yet chosen
    "unavailable": "#A9A48A",  # smoked moss, lightened: temporary unavailability (reported disruption)
}
LEGEND = [
    ("Weekly class", COLORS["class"]), ("Fixed commitment", COLORS["commitment"]),
    ("Exam", COLORS["exam"]), ("Study hours", COLORS["study"]), ("Planned task", COLORS["task"]),
    ("Catch-up task", COLORS["recovery"]), ("Unavailable (temporary)", COLORS["unavailable"]),
    ("Done", COLORS["done"]),
]

CUSTOM_CSS = """
.fc { font-family: inherit; font-size: 0.85rem; }
.fc .fc-toolbar-title { font-family: serif; font-size: 1.2rem; color: #3B2420; }
.fc .fc-timegrid-slot { height: 1.6em; }
.fc .fc-bg-event { opacity: 0.55; }
.fc .fc-day-today { background: #F6ECE6 !important; }
.fc .fc-timegrid-now-indicator-line { border-color: #651F18; }
.fc-event.locked { border-width: 3px !important; border-color: #651F18 !important; }
.fc-event { cursor: pointer; }
"""


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def _parse(value: str) -> datetime:
    """FullCalendar returns e.g. '2026-12-01T10:00:00Z' in UTC mode."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)


# --------------------------------------------------------------------------
# Event builders
# --------------------------------------------------------------------------

def timetable_events(events: list[Event], editable: bool) -> list[dict]:
    """Classes, commitments and exams."""
    result = []
    for e in events:
        movable = editable and e.source in ("session", "commitment")
        if e.source == "adjustment":
            color = COLORS["unavailable"]
        elif e.source == "session":
            color = COLORS["class"]
        elif e.kind == "exam":
            color = COLORS["exam"]
        else:
            color = COLORS["commitment"]
        result.append({
            "id": f"{e.source}:{e.source_id}:{e.start.date().isoformat()}",
            "title": e.title,
            "start": _iso(e.start), "end": _iso(e.end),
            "backgroundColor": color, "borderColor": color,
            "textColor": "#2E2A1A" if e.source == "adjustment" else "#FBF6F2",
            "editable": movable, "durationEditable": movable,
        })
    return result


def study_hour_events(windows: list[StudyWindow], week_start: date) -> list[dict]:
    """Study hours as a shaded background."""
    from core.calendar import study_windows_for

    result = []
    for offset in range(7):
        for start, end in study_windows_for(windows, week_start + timedelta(days=offset)):
            result.append({"start": _iso(start), "end": _iso(end), "display": "background",
                           "backgroundColor": COLORS["study"]})
    return result


def block_events(blocks: list[PlannedBlock], tasks: dict[int, Task], courses: dict[int, str],
                 editable: bool, preview: bool = False) -> list[dict]:
    """Planned task blocks. Locked blocks get a thick border and a lock icon."""
    result = []
    for i, b in enumerate(blocks):
        task = tasks.get(b.task_id)
        if task is None:
            continue
        done = task.status == TaskStatus.DONE
        if done:
            color = COLORS["done"]
        elif preview:
            color = COLORS["preview"]
        elif task.disruption_id is not None:
            color = COLORS["recovery"]
        else:
            color = COLORS["task"]
        code = f"{courses[task.course_id]} · " if task.course_id in courses else ""
        prefix = "✓ " if done else "🔒 " if b.locked else ""
        result.append({
            "id": f"block:{b.id if b.id is not None else f'preview{i}'}",
            "title": f"{prefix}{code}{task.title}",
            "start": _iso(b.start), "end": _iso(b.end),
            "backgroundColor": color, "borderColor": color,
            "textColor": "#3B2420" if done or task.disruption_id else "#FBF6F2",
            "classNames": ["locked"] if b.locked else [],
            "editable": editable and not done, "durationEditable": False,
        })
    return result


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

@dataclass
class CalendarAction:
    kind: str  # "click" or "move"
    source: str  # "block", "session" or "commitment"
    source_id: int
    start: datetime | None = None
    end: datetime | None = None
    old_start: datetime | None = None


def week_picker(key: str) -> date:
    """Previous / this week / next buttons; returns the Monday of the shown week."""
    state_key = f"{key}_week"
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    week = st.session_state.setdefault(state_key, monday)
    c1, c2, c3, c4 = st.columns([1, 1, 1, 5], vertical_alignment="center")
    if c1.button("◀ Previous", key=f"{key}_prev", width="stretch"):
        st.session_state[state_key] = week - timedelta(weeks=1)
        st.rerun()
    if c2.button("This week", key=f"{key}_today", width="stretch"):
        st.session_state[state_key] = monday
        st.rerun()
    if c3.button("Next ▶", key=f"{key}_next", width="stretch"):
        st.session_state[state_key] = week + timedelta(weeks=1)
        st.rerun()
    c4.markdown(f"**Week of {week:%d %B %Y}**")
    return week


def legend() -> None:
    st.markdown(" &nbsp; ".join(
        f"<span style='display:inline-block;width:0.8em;height:0.8em;border-radius:3px;"
        f"background:{color};vertical-align:middle'></span> {name}" for name, color in LEGEND),
        unsafe_allow_html=True)


def _hour_range(events: list[dict]) -> tuple[str, str]:
    """Show from 1 h before the earliest item to 1 h after the latest (default 08:00-20:00)."""
    starts = [_parse(e["start"]).time() for e in events] or [time(8)]
    ends = [_parse(e["end"]).time() for e in events] or [time(20)]
    first = max(0, min(min(starts).hour, 8) - 1)
    last = min(24, max(max(e.hour + (1 if e.minute else 0) for e in ends), 20) + 1)
    return f"{first:02d}:00:00", f"{last:02d}:00:00"


def week_calendar(events: list[dict], week_start: date, key: str, editable: bool = True) -> CalendarAction | None:
    """Show one week; return the student's new click or drag, if any."""
    version = st.session_state.get(f"{key}_version", 0)
    slot_min, slot_max = _hour_range(events)
    hhmm = {"hour": "2-digit", "minute": "2-digit", "hour12": False}
    value = fullcalendar(
        events=events,
        options={
            "initialView": "timeGridWeek",
            "initialDate": week_start.isoformat(),
            "headerToolbar": False,
            "firstDay": 1,
            "allDaySlot": False,
            "timeZone": "UTC",
            "now": _iso(datetime.now()),
            "nowIndicator": True,
            "slotMinTime": slot_min,
            "slotMaxTime": slot_max,
            "slotDuration": "00:30:00",
            "snapDuration": "00:15:00",
            "editable": editable,
            "eventDurationEditable": False,
            "slotLabelFormat": hhmm,
            "eventTimeFormat": hhmm,
            "dayHeaderFormat": {"weekday": "short", "day": "numeric", "month": "short"},
            "height": "auto",
            "expandRows": True,
        },
        custom_css=CUSTOM_CSS,
        callbacks=["eventClick", "eventChange"],
        key=f"{key}_{week_start.isoformat()}_{version}",
    )
    if not value:
        return None

    # The component keeps returning its last value on every rerun: handle each one once.
    fingerprint = json.dumps(value, sort_keys=True, default=str)
    if st.session_state.get(f"{key}_last") == fingerprint:
        return None
    st.session_state[f"{key}_last"] = fingerprint

    if value.get("callback") == "eventClick":
        event = value["eventClick"]["event"]
        kind = "click"
    elif value.get("callback") == "eventChange":
        event = value["eventChange"]["event"]
        kind = "move"
    else:
        return None

    source, raw_id, *_ = event.get("id", "").split(":") + [""]
    if not raw_id.isdigit():
        return None
    old = value.get("eventChange", {}).get("oldEvent", {})
    return CalendarAction(kind, source, int(raw_id),
                          _parse(event["start"]) if event.get("start") else None,
                          _parse(event["end"]) if event.get("end") else None,
                          _parse(old["start"]) if old.get("start") else None)


def refresh(key: str) -> None:
    """Remount the calendar (e.g. to undo a refused drag) on the next run."""
    st.session_state[f"{key}_version"] = st.session_state.get(f"{key}_version", 0) + 1
