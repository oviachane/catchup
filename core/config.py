"""Application settings loaded from environment variables (.env)."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")

DATABASE_PATH = PROJECT_ROOT / os.getenv("DATABASE_PATH", "data/catchup.db")
# "mock" (offline, free) unless the student explicitly switches to "luxia".
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "mock").strip().lower() or "mock"
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_LANGUAGE = os.getenv("LLM_LANGUAGE", "English").strip() or "English"  # language of the assistant's answers
LLM_ENDPOINT = os.getenv(
    "LLM_ENDPOINT", "https://bridge.luxiacloud.com/llm/openai/chat/completions/dynamic/create").strip()
