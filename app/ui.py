"""Helpers shared by all pages: database connection, session, labels."""

from __future__ import annotations

import sqlite3
from datetime import datetime, time
from enum import Enum

import streamlit as st

from core import db
from core import repository as repo
from core.models import User, Weekday

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@st.cache_resource
def get_conn() -> sqlite3.Connection:
    return db.connect(check_same_thread=False)


def current_user() -> User | None:
    user_id = st.session_state.get("user_id")
    return repo.get(get_conn(), User, user_id) if user_id else None


def log_in(user: User) -> None:
    st.session_state.clear()
    st.session_state.user_id = user.id


def log_out() -> None:
    st.session_state.clear()
    st.rerun()


def label(value: Enum | str) -> str:
    """'graded_assignment' -> 'Graded assignment'."""
    raw = value.value if isinstance(value, Enum) else value
    return str(raw).replace("_", " ").capitalize()


def day_name(weekday: Weekday | int) -> str:
    return DAY_NAMES[int(weekday)]


def hhmm(t: time | datetime) -> str:
    return t.strftime("%H:%M")


def flash(message: str) -> None:
    """Show a success message on the next rerun (st.rerun clears the page)."""
    st.session_state["_flash"] = message


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if message:
        st.toast(message)
