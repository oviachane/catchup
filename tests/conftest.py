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
