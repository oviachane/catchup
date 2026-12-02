"""CatchUp – Streamlit entry point.

Run with:  streamlit run app/main.py
"""

import sys
from pathlib import Path

# Make the project packages (app, core, engine, agent) importable.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from app.navigation import page
from app.topbar import topbar
from app.ui import current_user, get_conn
from app.views import login
from core import repository as repo

st.set_page_config(page_title="CatchUp", page_icon="📚", layout="wide")

user = current_user()

if user is None:
    navigation = st.navigation([st.Page(login.render, title="Log in", url_path="login")], position="hidden")
else:
    # New students (or students who have not added any course yet) go through the wizard.
    if not repo.list_courses(get_conn(), user.id):
        st.session_state.onboarding = True

    if st.session_state.get("onboarding"):
        navigation = st.navigation([page("onboarding")], position="hidden")
    else:
        navigation = st.navigation(
            [page("overview"), page("tasks"), page("planner"), page("timetable"), page("disruption")],
            position="hidden")
    topbar(navigation.url_path, user.username, show_pages=not st.session_state.get("onboarding"))

navigation.run()
