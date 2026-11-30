"""Password hashing and account helpers (bcrypt)."""

from __future__ import annotations

import sqlite3

import bcrypt

from core import repository as repo
from core.models import User

MIN_PASSWORD_LENGTH = 8


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def register(conn: sqlite3.Connection, username: str, password: str) -> User:
    username = username.strip()
    if not username:
        raise ValueError("Username is required")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if repo.get_user_by_username(conn, username):
        raise ValueError("This username is already taken")
    return repo.add(conn, User(username=username, password_hash=hash_password(password)))


def authenticate(conn: sqlite3.Connection, username: str, password: str) -> User | None:
    """Return the user if the credentials are valid, otherwise None."""
    user = repo.get_user_by_username(conn, username.strip())
    if user and verify_password(password, user.password_hash):
        return user
    return None
