"""Log in / create an account."""

import streamlit as st

from app.ui import get_conn, log_in
from core import auth


def render() -> None:
    _, center, _ = st.columns([1, 2, 1])
    with center:
        st.title("CatchUp")
        st.caption("The Student Academic Planner")
        log_in_tab, sign_up_tab = st.tabs(["Log in", "Create an account"])

        with log_in_tab, st.form("login"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Log in", type="primary", width="stretch"):
                user = auth.authenticate(get_conn(), username, password)
                if user:
                    log_in(user)
                    st.rerun()
                st.error("Wrong username or password.")

        with sign_up_tab, st.form("signup"):
            username = st.text_input("Username", key="new_username")
            password = st.text_input("Password", type="password", key="new_password",
                                     help=f"At least {auth.MIN_PASSWORD_LENGTH} characters")
            confirm = st.text_input("Confirm password", type="password")
            if st.form_submit_button("Create account", type="primary", width="stretch"):
                if password != confirm:
                    st.error("The passwords do not match.")
                else:
                    try:
                        user = auth.register(get_conn(), username, password)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        log_in(user)
                        st.session_state.onboarding = True
                        st.rerun()
