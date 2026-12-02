"""Courses, weekly timetable, study hours and fixed commitments."""

import streamlit as st

from app import components
from app.ui import current_user, get_conn, show_flash


def render() -> None:
    show_flash()
    conn, user = get_conn(), current_user()
    st.title("Timetable")
    timetable, courses, hours, commitments = st.tabs(
        ["Weekly classes", "Courses", "Study hours", "Fixed commitments"])
    with timetable:
        components.timetable_editor(conn, user.id)
    with courses:
        components.courses_editor(conn, user.id)
    with hours:
        components.study_hours_editor(conn, user.id)
    with commitments:
        components.commitments_editor(conn, user.id)
