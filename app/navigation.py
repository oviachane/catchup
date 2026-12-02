"""Page registry, so pages can link to each other."""

import streamlit as st


def page(name: str) -> st.Page:
    from app.views import disruption, onboarding, overview, planner, tasks, timetable

    return {
        "overview": st.Page(overview.render, title="Overview", url_path="overview", default=True),
        "tasks": st.Page(tasks.render, title="Tasks", url_path="tasks"),
        "planner": st.Page(planner.render, title="Planner", url_path="planner"),
        "timetable": st.Page(timetable.render, title="Timetable", url_path="timetable"),
        "disruption": st.Page(disruption.render, title="Report a disruption", url_path="disruption"),
        "onboarding": st.Page(onboarding.render, title="Welcome", url_path="welcome"),
    }[name]
