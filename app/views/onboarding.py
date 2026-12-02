"""First-login wizard: courses, timetable, study hours, commitments."""

import streamlit as st

from app import components
from app.ui import current_user, get_conn, show_flash
from core import repository as repo

STEPS = [
    ("Your courses", "Add the courses you are taking this semester."),
    ("Your weekly timetable", "Add your classes. They repeat every week."),
    ("Your study hours", "Tell CatchUp when you are willing to study."),
    ("Fixed commitments", "Optional: job, sport, commuting, exam dates… You can skip this step."),
]


def render() -> None:
    show_flash()
    conn, user = get_conn(), current_user()
    step = st.session_state.setdefault("onboarding_step", 0)

    st.title(f"Welcome, {user.username}!")
    st.progress((step + 1) / len(STEPS), text=f"Step {step + 1} of {len(STEPS)}")
    title, help_text = STEPS[step]
    st.subheader(title)
    st.caption(help_text)

    editor = [components.courses_editor, components.timetable_editor,
              components.study_hours_editor, components.commitments_editor][step]
    editor(conn, user.id)

    st.divider()
    back, _, forward = st.columns([1, 3, 1])
    if step > 0 and back.button("← Back", width="stretch"):
        st.session_state.onboarding_step -= 1
        st.rerun()

    blocker = None
    if step == 0 and not repo.list_courses(conn, user.id):
        blocker = "Add at least one course to continue."
    elif step == 2 and not repo.list_study_windows(conn, user.id):
        blocker = "Save your study hours to continue."

    last = step == len(STEPS) - 1
    if forward.button("Finish" if last else "Next →", type="primary", width="stretch",
                      disabled=blocker is not None, help=blocker):
        if last:
            st.session_state.onboarding = False
            st.session_state.pop("onboarding_step")
        else:
            st.session_state.onboarding_step += 1
        st.rerun()
