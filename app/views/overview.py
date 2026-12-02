"""Schedule overview (FR8): upcoming commitments, pending tasks, recovery actions.

Colours follow the calendar's colour code (app/calendar_view.py), all taken
from the CatchUp palette: clay rose for classes, smoked moss for commitments,
oxblood for exams and deadlines, golden sage for planned tasks, powder pink
for catch-up tasks.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from html import escape

import streamlit as st

from app.calendar_view import COLORS, LEGEND
from app.ui import current_user, flash, get_conn, hhmm, label, show_flash
from core import calendar, recovery
from core import repository as repo
from core.models import ActionStatus, TaskStatus
from engine import service

DAYS_AHEAD = 7

# Light backgrounds matching each colour of the code (same hue, much lighter).
TINTS = {
    "class": "#F3E1DE", "commitment": "#ECEADF", "exam": "#F3DCD7", "task": "#EFECD9",
    "recovery": "#F8EAE3", "done": "#F1EEEC", "deadline": "#F3DCD7", "unavailable": "#EEEDE6",
}
# Darker shade of each colour, for small text (contrast >= 4.5:1 on the tints).
TEXT = {
    "class": "#8A443F", "commitment": "#4F4824", "exam": "#651F18", "task": "#4F4824",
    "recovery": "#7A3B2E", "done": "#6E625C", "deadline": "#651F18", "unavailable": "#4F4824",
}
KIND_LABELS = {"lecture": "Lecture", "tutorial": "Tutorial", "lab": "Lab", "job": "Job",
               "commute": "Commute", "exam": "Exam", "other": "Commitment", "unavailable": "Unavailable"}

# One palette colour per metric card: (key, background tint, accent).
KPI_STYLES = [
    ("kpi_pending", "#EFECD9", COLORS["task"], "#4F4824"),
    ("kpi_soon", "#F3E1DE", COLORS["class"], "#8A443F"),
    ("kpi_overdue", "#F3DCD7", COLORS["exam"], COLORS["exam"]),
    ("kpi_work", "#F8EAE3", COLORS["recovery"], "#7A3B2E"),
]

CSS = """
<style>
/* Metric cards: centred, each with its own palette colour. */
.st-key-kpis [data-testid="stMetric"] { text-align: center; border-width: 0 !important; border-top: 5px solid; }
.st-key-kpis [data-testid="stMetricLabel"], .st-key-kpis [data-testid="stMetricValue"] {
    display: flex; justify-content: center; width: 100%; }
.st-key-kpis [data-testid="stMetricLabel"] * { justify-content: center; text-align: center; font-weight: 600; }
.st-key-kpis [data-testid="stMetricValue"] { font-weight: 700; }
%KPI_RULES%

/* Agenda items. */
.ov-day { display: flex; align-items: baseline; gap: 0.5rem; margin-bottom: 0.4rem; }
.ov-day b { font-size: 1.02rem; }
.ov-day .today { color: #AA5C56; }
.ov-day span { color: #7A6560; font-size: 0.85rem; }
.ov-item { display: flex; align-items: center; gap: 0.6rem; border-left: 4px solid; border-radius: 6px;
           padding: 0.35rem 0.6rem; margin: 0.3rem 0; font-size: 0.9rem; color: #3B2420; }
.ov-time { font-variant-numeric: tabular-nums; font-weight: 600; white-space: nowrap; }
.ov-title { flex: 1; }
.ov-tag { font-size: 0.72rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em;
          padding: 0.1rem 0.45rem; border-radius: 999px; color: #FBF6F2; white-space: nowrap; }
.ov-done .ov-title { text-decoration: line-through; color: #7A6560; }
.ov-empty { color: #7A6560; font-size: 0.88rem; font-style: italic; }
.ov-legend { font-size: 0.82rem; color: #3B2420; margin: -0.3rem 0 0.6rem; }
.ov-legend i { display: inline-block; width: 0.75em; height: 0.75em; border-radius: 3px;
               margin: 0 0.3rem 0 0.8rem; vertical-align: middle; }
.ov-legend i:first-child { margin-left: 0; }
</style>
"""


def _css() -> str:
    rules = "\n".join(
        f".st-key-{key} [data-testid='stMetric'] {{ background: {tint}; border-top-color: {accent} !important; }}\n"
        f".st-key-{key} [data-testid='stMetricValue'] {{ color: {number}; }}"
        for key, tint, accent, number in KPI_STYLES)
    return CSS.replace("%KPI_RULES%", rules)


def _item(kind: str, start: datetime, end: datetime | None, title: str, tag: str, extra_class: str = "") -> str:
    color = COLORS["exam"] if kind == "deadline" else COLORS[kind]
    when = hhmm(start) if end is None else f"{hhmm(start)}–{hhmm(end)}"
    return (f"<div class='ov-item {extra_class}' style='border-left-color:{color};background:{TINTS[kind]}'>"
            f"<span class='ov-time' style='color:{TEXT[kind]}'>{when}</span>"
            f"<span class='ov-title'>{escape(title)}</span>"
            f"<span class='ov-tag' style='background:{TEXT[kind]}'>{escape(tag)}</span></div>")


def _day_card(day, today, events, blocks, all_tasks, pending, courses) -> None:
    """One day of the agenda: classes, commitments, planned tasks, deadlines."""
    offset = (day - today).days
    name = "Today" if offset == 0 else "Tomorrow" if offset == 1 else day.strftime("%A")
    heading = (f"<div class='ov-day'><b class='{'today' if offset == 0 else ''}'>{name}</b>"
               f"<span>{day:%d %B}</span></div>")

    items = []
    for e in (e for e in events if e.start.date() == day):
        kind = ("unavailable" if e.source == "adjustment" else "class" if e.source == "session"
                else "exam" if e.kind == "exam" else "commitment")
        items.append((e.start, _item(kind, e.start, e.end, e.title, KIND_LABELS.get(e.kind, "Event"))))
    for b in (b for b in blocks if b.start.date() == day and b.task_id in all_tasks):
        t = all_tasks[b.task_id]
        code = f"{courses[t.course_id].code} · " if t.course_id in courses else ""
        if t.status == TaskStatus.DONE:
            items.append((b.start, _item("done", b.start, b.end, code + t.title, "Done", "ov-done")))
        elif t.disruption_id is not None:
            items.append((b.start, _item("recovery", b.start, b.end, code + t.title, "Catch-up")))
        else:
            items.append((b.start, _item("task", b.start, b.end, code + t.title, "Study")))
    for t in (t for t in pending if t.deadline and t.deadline.date() == day):
        code = f"{courses[t.course_id].code} · " if t.course_id in courses else ""
        items.append((t.deadline, _item("deadline", t.deadline, None, code + t.title, "Deadline")))

    body = "".join(html for _, html in sorted(items, key=lambda item: item[0])) or \
        "<div class='ov-empty'>Nothing scheduled</div>"
    with st.container(border=True, height="stretch"):
        st.markdown(heading + body, unsafe_allow_html=True)


def render() -> None:
    show_flash()
    conn, user = get_conn(), current_user()
    now = datetime.now()
    today = now.date()
    horizon = today + timedelta(days=DAYS_AHEAD - 1)

    courses = {c.id: c for c in repo.list_courses(conn, user.id)}
    pending = repo.list_tasks(conn, user.id, include_done=False)
    pending.sort(key=lambda t: (t.deadline is None, t.deadline or datetime.max))
    overdue = [t for t in pending if t.deadline and t.deadline < now]
    due_soon = [t for t in pending if t.deadline and now <= t.deadline and t.deadline.date() <= horizon]

    st.title("Overview")
    st.markdown(_css(), unsafe_allow_html=True)
    to_review = service.blocks_to_review(conn, user.id, now)
    if to_review:
        from app.navigation import page
        st.info(f"{len(to_review)} planned session(s) have passed. Tell CatchUp how they went so it can adapt "
                "your plan.")
        st.page_link(page("planner"), label="Check in now →")
    values = [len(pending), len(due_soon), len(overdue), f"{sum(t.duration_minutes for t in due_soon) / 60:.1f} h"]
    titles = ["Pending tasks", f"Due in the next {DAYS_AHEAD} days", "Overdue", "Work due this week"]
    for column, (key, *_), title, value in zip(st.container(key="kpis").columns(4), KPI_STYLES, titles, values):
        column.container(key=key).metric(title, value, border=True)

    left, right = st.columns([3, 2], gap="large")

    # --- Agenda: classes, commitments, planned tasks and deadlines -------------
    with left:
        st.subheader(f"Next {DAYS_AHEAD} days")
        st.markdown("<div class='ov-legend'>" + "".join(
            f"<i style='background:{color}'></i>{name}" for name, color in LEGEND if name != "Study hours")
            + f"<i style='background:{COLORS['exam']}'></i>Deadline</div>", unsafe_allow_html=True)
        events = calendar.events_between(conn, user.id, today, horizon)
        plan = service.active_plan(conn, user.id)
        all_tasks = {t.id: t for t in repo.list_tasks(conn, user.id)}
        blocks = repo.list_plan_blocks(conn, plan.id) if plan else []
        days = [today + timedelta(days=offset) for offset in range(DAYS_AHEAD)]
        for pair in (days[i:i + 2] for i in range(0, len(days), 2)):  # two days per row
            for day, column in zip(pair, st.columns(2)):
                with column:
                    _day_card(day, today, events, blocks, all_tasks, pending, courses)

    # --- Pending tasks and recovery actions -----------------------------------
    with right:
        st.subheader("Pending tasks")
        if not pending:
            st.success("Nothing pending.")
        for t in pending[:12]:
            code = f":orange-background[{courses[t.course_id].code}] " if t.course_id in courses else ""
            if t.deadline is None:
                when = ":gray[no deadline]"
            elif t.deadline < now:
                when = f":red-background[overdue since {t.deadline:%d %b}]"
            elif t.deadline - now < timedelta(days=2):
                when = f":red[**due {t.deadline:%a %d %b, %H:%M}**]"
            else:
                when = f":green[due {t.deadline:%a %d %b, %H:%M}]"
            estimate = " · :gray-background[estimate]" if t.is_assumption else ""
            if st.checkbox(f"{code}{t.title}  \n{when} · {t.duration_minutes} min{estimate}", key=f"done_{t.id}"):
                t.status = TaskStatus.DONE
                repo.update(conn, t)
                flash(f"Done: {t.title}")
                st.rerun()
        if len(pending) > 12:
            from app.navigation import page
            st.page_link(page("tasks"), label=f"See all {len(pending)} tasks →")

        _recovery_checklists(conn, user.id)


def _recovery_checklists(conn, user_id) -> None:
    """One card per open disruption: its catch-up tasks and actions, with progress (FR4)."""
    st.subheader("Recovery checklist")
    checklists = recovery.open_checklists(conn, user_id)
    if not checklists:
        st.caption("Nothing to catch up on. After you report a disruption, its catch-up tasks and actions "
                   "appear here.")
        return
    for cl in checklists:
        d = cl.disruption
        period = f"{d.start_date:%d %b}" + (f" – {d.end_date:%d %b}" if d.end_date != d.start_date else "")
        with st.container(border=True, key=f"checklist_{d.id}"):
            st.markdown(f"**{escape(d.description[:80])}**  \n:gray[{period}]")
            st.progress(cl.done / cl.total if cl.total else 1.0, text=f"{cl.done} of {cl.total} done")
            for t in cl.tasks:
                done = t.status == TaskStatus.DONE
                checked = st.checkbox(f"{t.title}  \n:orange-background[catch-up task] · {t.duration_minutes} min",
                                      value=done, key=f"cl_task_{t.id}")
                if checked != done:
                    t.status = TaskStatus.DONE if checked else TaskStatus.TODO
                    repo.update(conn, t)
                    st.rerun()
            for a in cl.actions:
                done = a.status == ActionStatus.DONE
                checked = st.checkbox(f"{a.description}  \n:green-background[{label(a.kind)}]",
                                      value=done, key=f"cl_action_{a.id}")
                if checked != done:
                    recovery.set_action_done(conn, a.id, checked)
                    st.rerun()
            if cl.complete:
                st.success("Everything is done: you are back on track.")
            c1, c2 = st.columns(2)
            if c1.button("Close this disruption" if cl.complete else "Close anyway", key=f"close_{d.id}",
                         type="primary" if cl.complete else "tertiary"):
                recovery.resolve(conn, d.id)
                flash("Disruption closed")
                st.rerun()
            with c2.popover("Delete this disruption", type="tertiary"):
                st.markdown("Removes its catch-up tasks, actions and temporary schedule changes, so you can "
                            "report it again. Changes made to existing tasks (deadline, duration, priority) "
                            "are kept.")
                if st.button("Delete", key=f"delete_{d.id}", type="primary"):
                    recovery.delete_disruption(conn, d.id)
                    flash("Disruption deleted. Re-plan in the Planner.")
                    st.rerun()
