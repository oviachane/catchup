import pytest

from core import db
from core import repository as repo
from core.models import User


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def user(conn):
    return repo.add(conn, User(username="alice", password_hash="x"))


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Tests never call the LUXIA API (it uses the course's limited credits)."""
    from agent import llm
    from core import config

    monkeypatch.setattr(config, "LLM_PROVIDER", "mock")

    def refuse(*args, **kwargs):
        raise AssertionError("A test tried to call the real LLM API")

    monkeypatch.setattr(llm.LuxiaClient, "_post", refuse)
    import requests
    monkeypatch.setattr(requests, "post", refuse)
