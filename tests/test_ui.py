"""Smoke tests of the Streamlit app, run headless with AppTest."""

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import config, db, seed

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app" / "main.py")


def page_script(module: str) -> str:
    """A one-page script that renders a single view, as st.navigation would."""
    return f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
from app.views import {module}
{module}.render()
"""


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    """Point the app at a fresh database file."""
    path = tmp_path / "test.db"
    monkeypatch.setattr(config, "DATABASE_PATH", path)
    from app import ui
    ui.get_conn.clear()
    yield path
    ui.get_conn.clear()


def run(at: AppTest) -> AppTest:
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at


def test_login_page_shown_when_logged_out(db_path):
    at = run(AppTest.from_file(APP))
    assert at.title[0].value == "CatchUp"
    assert any(b.label == "Log in" for b in at.button)


def test_sign_up_starts_onboarding(db_path):
    at = run(AppTest.from_file(APP))
    at.text_input(key="new_username").input("newstudent")
    at.text_input(key="new_password").input("password123")
    at.text_input[-1].input("password123")
    next(b for b in at.button if b.label == "Create account").click()
    run(at)
    assert at.title[0].value == "Welcome, newstudent!"
    assert at.subheader[0].value == "Your courses"


def test_onboarding_cannot_skip_courses(db_path):
    conn = db.connect(db_path)
    from core import auth
    user = auth.register(conn, "eve", "password123")
    at = AppTest.from_file(APP)
    at.session_state.user_id = user.id
    run(at)
    next_button = next(b for b in at.button if b.label == "Next →")
    assert next_button.disabled


@pytest.mark.parametrize("page,title", [("overview", "Overview"), ("tasks", "Tasks"),
                                        ("timetable", "Timetable"), ("onboarding", "Welcome, demo!")])
def test_pages_render_with_demo_data(db_path, page, title):
    conn = db.connect(db_path)
    uid = seed.seed(conn, today=date.today())
    at = AppTest.from_string(page_script(page))
    at.session_state.user_id = uid
    run(at)
    assert at.title[0].value == title


def test_logged_in_demo_lands_on_overview(db_path):
    conn = db.connect(db_path)
    uid = seed.seed(conn, today=date.today())
    at = AppTest.from_file(APP)
    at.session_state.user_id = uid
    run(at)
    assert at.title[0].value == "Overview"
    assert at.metric[0].value == "26"  # 30 demo tasks, 4 already done


def test_marking_task_done_from_overview(db_path):
    conn = db.connect(db_path)
    uid = seed.seed(conn, today=date.today())
    at = AppTest.from_string(page_script("overview"))
    at.session_state.user_id = uid
    run(at)
    before = int(at.metric[0].value)
    at.checkbox[0].check()
    run(at)
    assert int(at.metric[0].value) == before - 1


def click(at: AppTest, label: str) -> AppTest:
    next(b for b in at.button if b.label == label).click()
    return run(at)


def test_full_onboarding_then_add_task(db_path):
    from core import auth
    from core import repository as repo

    conn = db.connect(db_path)
    user = auth.register(conn, "zoe", "password123")
    at = AppTest.from_file(APP)
    at.session_state.user_id = user.id
    run(at)

    # Step 1: add a course
    at.text_input[0].input("math101")
    at.text_input[1].input("Calculus")
    click(at, "Add course")
    assert [c.code for c in repo.list_courses(conn, user.id)] == ["MATH101"]
    click(at, "Next →")

    # Step 2: add a weekly class (default Monday 08:30-10:00)
    assert at.subheader[0].value == "Your weekly timetable"
    click(at, "Add class")
    assert len(repo.list_class_sessions(conn, user.id)) == 1
    click(at, "Next →")

    # Step 3: save the pre-filled study hours
    click(at, "Save study hours")
    assert len(repo.list_study_windows(conn, user.id)) == 7
    click(at, "Next →")

    # Step 4: skip commitments and finish
    click(at, "Finish")
    assert at.title[0].value == "Overview"

    # Add a task from the Tasks page
    at2 = AppTest.from_string(page_script("tasks"))
    at2.session_state.user_id = user.id
    run(at2)
    at2.text_input(key="title_new").input("Problem set 1")
    click(at2, "Add task")
    tasks = repo.list_tasks(conn, user.id)
    assert [t.title for t in tasks] == ["Problem set 1"]
    assert tasks[0].deadline is not None


def test_planner_generates_variants(db_path):
    conn = db.connect(db_path)
    uid = seed.seed(conn, today=date.today())
    at = AppTest.from_string(page_script("planner"))
    at.session_state.user_id = uid
    run(at)
    click(at, "Generate plans")
    assert len(at.radio(key="proposal_choice").options) >= 2
    at.radio(key="proposal_choice").set_value("Balanced load")
    run(at)
    assert any(b.label == "Choose “Balanced load”" for b in at.button)
    first_choice = next(b for b in at.button if b.label.startswith("Choose"))
    first_choice.click()
    run(at)
    assert at.subheader[0].value.startswith("Your plan:")
    assert any(b.label == "Re-plan around my changes" for b in at.button)
    click(at, "Re-plan around my changes")
    assert at.subheader[0].value.startswith("Your plan:")


def test_disruption_flow_in_mock_mode(db_path):
    from core import repository as repo
    from core.models import Disruption

    conn = db.connect(db_path)
    uid = seed.seed(conn, today=date.today())
    at = AppTest.from_file(APP)
    at.session_state.user_id = uid
    run(at)
    click(at, "Report disruption")
    assert at.title[0].value == "Report a disruption"
    assert "Offline demo mode" in at.caption[0].value

    at.chat_input[0].set_value("I was sick")
    run(at)
    assert "Which days" in at.chat_message[-1].markdown[0].value  # clarification question

    at.chat_input[0].set_value("yesterday and today")
    run(at)
    assert any(h.value == "Proposed recovery" for h in at.subheader)

    click(at, "Confirm and plan my recovery")
    assert len(repo.list_where(conn, Disruption, user_id=uid)) == 1
    assert at.title[0].value == "Planner"
    assert any(b.label.startswith("Choose") for b in at.button)


def test_top_bar_navigation(db_path):
    conn = db.connect(db_path)
    uid = seed.seed(conn, today=date.today())
    at = AppTest.from_file(APP)
    at.session_state.user_id = uid
    run(at)
    labels = [b.label for b in at.button]
    assert labels[:6] == ["Overview", "Tasks", "Planner", "Timetable", "Report disruption", "Log out"]
    assert at.button(key="nav_overview").proto.type == "primary"  # current page is highlighted
    at.button(key="nav_tasks").click()
    run(at)
    assert at.title[0].value == "Tasks"
    assert at.button(key="nav_tasks").proto.type == "primary"
    at.button(key="nav_logout").click()
    run(at)
    assert at.title[0].value == "CatchUp"  # back to the login page
