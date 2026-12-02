"""Editors shared by the onboarding wizard and the Timetable page."""

from __future__ import annotations

import sqlite3
from datetime import date, time

import pandas as pd
import streamlit as st

from app.ui import DAY_NAMES, day_name, flash, hhmm, label
from core import repository as repo
from core.defaults import DEFAULT_STUDY_WINDOWS
from core.models import (
    ClassSession,
    CommitmentKind,
    Course,
    FixedCommitment,
    SessionKind,
    StudyWindow,
    Weekday,
)


def _time_error(start: time, end: time) -> str | None:
    return "The end time must be after the start time." if start >= end else None


# --------------------------------------------------------------------------
# Courses
# --------------------------------------------------------------------------

def courses_editor(conn: sqlite3.Connection, user_id: int) -> None:
    with st.form("add_course", clear_on_submit=True, border=True):
        st.markdown("**Add a course**")
        c1, c2 = st.columns([1, 3])
        code = c1.text_input("Code", placeholder="MATH201")
        name = c2.text_input("Name", placeholder="Linear Algebra")
        if st.form_submit_button("Add course", type="primary"):
            code, name = code.strip().upper(), name.strip()
            if not code or not name:
                st.error("Code and name are both required.")
            elif any(c.code == code for c in repo.list_courses(conn, user_id)):
                st.error(f"A course with code {code} already exists.")
            else:
                repo.add(conn, Course(user_id, code, name))
                flash(f"Course {code} added")
                st.rerun()

    courses = repo.list_courses(conn, user_id)
    if not courses:
        st.info("No courses yet.")
        return
    for course in courses:
        with st.expander(f"**{course.code}** — {course.name}"):
            with st.form(f"edit_course_{course.id}", border=False):
                c1, c2 = st.columns([1, 3])
                new_code = c1.text_input("Code", course.code, key=f"code_{course.id}").strip().upper()
                new_name = c2.text_input("Name", course.name, key=f"name_{course.id}").strip()
                save, remove = st.columns(2)
                if save.form_submit_button("Save"):
                    if not new_code or not new_name:
                        st.error("Code and name are both required.")
                    elif new_code != course.code and any(c.code == new_code for c in courses):
                        st.error(f"A course with code {new_code} already exists.")
                    else:
                        course.code, course.name = new_code, new_name
                        repo.update(conn, course)
                        flash("Course updated")
                        st.rerun()
                if remove.form_submit_button("Delete course", help="Also deletes its classes and tasks"):
                    repo.delete(conn, Course, course.id)
                    flash(f"Course {course.code} deleted")
                    st.rerun()


# --------------------------------------------------------------------------
# Weekly class timetable
# --------------------------------------------------------------------------

def timetable_editor(conn: sqlite3.Connection, user_id: int) -> None:
    courses = repo.list_courses(conn, user_id)
    if not courses:
        st.info("Add a course first.")
        return

    with st.form("add_session", clear_on_submit=True, border=True):
        st.markdown("**Add a weekly class**")
        c1, c2, c3 = st.columns(3)
        course = c1.selectbox("Course", courses, format_func=lambda c: f"{c.code} — {c.name}")
        weekday = c2.selectbox("Day", list(Weekday), format_func=day_name)
        kind = c3.selectbox("Type", list(SessionKind), format_func=label)
        c4, c5, c6 = st.columns(3)
        start = c4.time_input("Start", time(8, 30), step=900)
        end = c5.time_input("End", time(10, 0), step=900)
        location = c6.text_input("Room (optional)")
        if st.form_submit_button("Add class", type="primary"):
            error = _time_error(start, end)
            if error:
                st.error(error)
            else:
                repo.add(conn, ClassSession(course.id, weekday, start, end, kind, location.strip()))
                flash("Class added")
                st.rerun()

    weekly_view(conn, user_id, deletable=True)


def weekly_view(conn: sqlite3.Connection, user_id: int, deletable: bool = False) -> None:
    """The timetable as a week calendar. Classes and commitments can be dragged.

    Moving a weekly class or commitment changes it for every week; moving a
    one-off commitment (e.g. an exam) changes its date.
    """
    from datetime import timedelta

    from app import calendar_view as cv
    from core import calendar

    key = "timetable_cal"
    week = cv.week_picker(key)
    events = calendar.events_between(conn, user_id, week, week + timedelta(days=6))
    st.caption("Drag a class or commitment to move it (weekly items move for every week). Click one to remove it.")
    action = cv.week_calendar(
        cv.study_hour_events(repo.list_study_windows(conn, user_id), week)
        + cv.timetable_events(events, editable=True),
        week, key=key)
    cv.legend()

    if action and action.kind == "move" and action.source in ("session", "commitment"):
        cls = ClassSession if action.source == "session" else FixedCommitment
        item = repo.get(conn, cls, action.source_id)
        cv.refresh(key)
        if item and action.start and action.end:
            if action.start.date() != action.end.date() or action.end.time() == time(0):
                st.session_state.timetable_error = "An item must start and end on the same day."
            else:
                item.start_time, item.end_time = action.start.time(), action.end.time()
                if getattr(item, "date", None) is not None:
                    item.date = action.start.date()
                else:
                    item.weekday = Weekday(action.start.weekday())
                repo.update(conn, item)
                flash("Moved")
        st.rerun()
    if action and action.kind == "click" and action.source in ("session", "commitment"):
        st.session_state.timetable_selected = (action.source, action.source_id)

    if error := st.session_state.pop("timetable_error", None):
        st.error(error)

    selected = st.session_state.get("timetable_selected")
    if deletable and selected:
        source, item_id = selected
        cls = ClassSession if source == "session" else FixedCommitment
        item = repo.get(conn, cls, item_id)
        if item is None:
            st.session_state.pop("timetable_selected")
            return
        if source == "session":
            course = repo.get(conn, Course, item.course_id)
            name = f"{course.code} {label(item.kind)}"
            when = f"every {day_name(item.weekday)}"
        else:
            name = item.title
            when = f"every {day_name(item.weekday)}" if item.weekday is not None else f"{item.date:%a %d %b %Y}"
        with st.container(border=True):
            st.markdown(f"**{name}** · {when}, {hhmm(item.start_time)}–{hhmm(item.end_time)}")
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("Remove", type="primary", width="stretch", key="tt_remove"):
                repo.delete(conn, cls, item_id)
                st.session_state.pop("timetable_selected")
                flash("Removed")
                st.rerun()
            if c2.button("Close", width="stretch", key="tt_close"):
                st.session_state.pop("timetable_selected")
                st.rerun()


# --------------------------------------------------------------------------
# Study hours
# --------------------------------------------------------------------------

def study_hours_editor(conn: sqlite3.Connection, user_id: int) -> None:
    st.caption("When are you willing to study? Your classes and fixed commitments are "
               "removed automatically from these hours. Leave a day out to keep it free.")
    windows = repo.list_study_windows(conn, user_id)
    rows = ([(w.weekday, w.start_time, w.end_time) for w in windows]
            if windows else DEFAULT_STUDY_WINDOWS)
    if not windows:
        st.info("Suggested hours are pre-filled. Adjust them, then save.")

    df = pd.DataFrame([{"Day": day_name(d), "Start": s, "End": e} for d, s, e in rows])
    edited = st.data_editor(
        df,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key="study_hours_table",
        column_config={
            "Day": st.column_config.SelectboxColumn("Day", options=DAY_NAMES, required=True),
            "Start": st.column_config.TimeColumn("Start", format="HH:mm", step=900, required=True),
            "End": st.column_config.TimeColumn("End", format="HH:mm", step=900, required=True),
        },
    )
    if st.button("Save study hours", type="primary"):
        new_windows = []
        for i, row in edited.dropna().iterrows():
            if row["Start"] >= row["End"]:
                st.error(f"Row {i + 1}: the end time must be after the start time.")
                return
            new_windows.append(StudyWindow(user_id, Weekday(DAY_NAMES.index(row["Day"])),
                                           row["Start"], row["End"]))
        for w in windows:
            repo.delete(conn, StudyWindow, w.id)
        for w in new_windows:
            repo.add(conn, w)
        flash("Study hours saved")
        st.rerun()


# --------------------------------------------------------------------------
# Fixed commitments
# --------------------------------------------------------------------------

def commitments_editor(conn: sqlite3.Connection, user_id: int) -> None:
    st.caption("Blocks the planner must never move: a part-time job, sport, commuting, exam dates…")
    courses = repo.list_courses(conn, user_id)

    with st.container(border=True):
        st.markdown("**Add a commitment**")
        recurring = st.radio("Repeats", ["Every week", "Once (specific date)"],
                             horizontal=True, key="commitment_repeat") == "Every week"
        with st.form("add_commitment", clear_on_submit=True, border=False):
            c1, c2 = st.columns([2, 1])
            title = c1.text_input("Title", placeholder="Part-time job")
            kind = c2.selectbox("Type", list(CommitmentKind), format_func=label)
            c3, c4, c5 = st.columns(3)
            if recurring:
                weekday, when = c3.selectbox("Day", list(Weekday), format_func=day_name), None
            else:
                weekday, when = None, c3.date_input("Date", date.today(), format="DD/MM/YYYY")
            start = c4.time_input("Start", time(9), step=900)
            end = c5.time_input("End", time(12), step=900)
            course = st.selectbox("Related course (optional, e.g. for an exam)", [None, *courses],
                                  format_func=lambda c: "—" if c is None else f"{c.code} — {c.name}")
            if st.form_submit_button("Add commitment", type="primary"):
                error = _time_error(start, end) or (None if title.strip() else "A title is required.")
                if error:
                    st.error(error)
                else:
                    repo.add(conn, FixedCommitment(user_id, title.strip(), kind, start, end, weekday=weekday,
                                                   date=when, course_id=course.id if course else None))
                    flash("Commitment added")
                    st.rerun()

    commitments = repo.list_fixed_commitments(conn, user_id)
    if not commitments:
        st.info("No fixed commitments.")
        return
    for c in sorted(commitments, key=lambda c: (c.date or date.min, c.weekday or 0, c.start_time)):
        when = f"Every {day_name(c.weekday)}" if c.weekday is not None else c.date.strftime("%a %d %b %Y")
        left, right = st.columns([5, 1], vertical_alignment="center")
        left.markdown(f"**{c.title}** · {label(c.kind)} · {when}, {hhmm(c.start_time)}–{hhmm(c.end_time)}")
        if right.button("Remove", key=f"del_commitment_{c.id}", type="tertiary"):
            repo.delete(conn, FixedCommitment, c.id)
            flash("Commitment removed")
            st.rerun()
