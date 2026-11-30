"""CatchUp – Streamlit entry point.

Run with:  streamlit run app/main.py
"""

import sys
from pathlib import Path

# Make the project packages (core, engine, agent) importable from Streamlit.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

st.set_page_config(page_title="CatchUp", page_icon="📚", layout="wide")

st.title("CatchUp")
st.caption("The Student Academic Planner")
st.info("Setup complete. Features will be added in the next phases.")
