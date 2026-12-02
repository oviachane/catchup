"""Top navigation bar (replaces the sidebar menu).

    ( Overview ) ( Tasks ) ( Planner ) ( Timetable )      ( Report disruption )   Log out

Pages are pill buttons; the current page is filled (clay rose). "Report
disruption" always stands out (oxblood). "Log out" is plain text on the right.
Styles target the `st-key-<key>` classes Streamlit adds to keyed elements.
"""

from __future__ import annotations

import streamlit as st

from app.navigation import page
from app.ui import log_out

NAV_PAGES = [("overview", "Overview"), ("tasks", "Tasks"), ("planner", "Planner"), ("timetable", "Timetable")]

CSS = """
<style>
/* No sidebar: navigation lives in the top bar. */
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display: none; }
.block-container, [data-testid="stMainBlockContainer"] { padding-top: 4.5rem; }  /* clear the fixed Streamlit header */

.st-key-topnav { border-bottom: 1px solid #E3CBBE; padding-bottom: 0.9rem; margin-bottom: 0.6rem; }
.st-key-topnav button { border-radius: 999px; padding: 0.3rem 1.1rem; min-height: 2.4rem; font-weight: 500; }
.st-key-topnav button[kind="secondary"] { background: transparent; border: 1.5px solid #3B2420; color: #3B2420; }
.st-key-topnav button[kind="secondary"]:hover { border-color: #AA5C56; color: #AA5C56; }

/* Report disruption: different colour from the other pills. */
.st-key-nav_disruption button {
    background: #651F18 !important; border: 1.5px solid #651F18 !important; color: #FBF6F2 !important;
}
.st-key-nav_disruption button:hover { background: #4A1611 !important; }

/* Log out: plain text, no pill. */
.st-key-nav_logout button { border: none !important; background: transparent !important;
    color: #3B2420 !important; font-weight: 600; }
.st-key-nav_logout button:hover { color: #AA5C56 !important; text-decoration: underline; }
</style>
"""


def topbar(current_url_path: str, username: str, show_pages: bool = True) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    with st.container(key="topnav"):
        widths = [1.1, 1, 1, 1.15, 0.9, 1.7, 0.8] if show_pages else [8, 0.8]
        columns = st.columns(widths, vertical_alignment="center", gap="small")
        if show_pages:
            for (name, title), column in zip(NAV_PAGES, columns):
                active = page(name).url_path == current_url_path
                if column.button(title, key=f"nav_{name}", type="primary" if active else "secondary",
                                 width="stretch") and not active:
                    st.switch_page(page(name))
            if columns[5].button("Report disruption", key="nav_disruption", width="stretch",
                                 help="Sick, missed a class, running late? Get a recovery plan."):
                st.switch_page(page("disruption"))
        if columns[-1].button("Log out", key="nav_logout", type="tertiary", help=f"Logged in as {username}"):
            log_out()
