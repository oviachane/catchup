"""SQLite connection and schema.

Dates and times are stored as ISO-8601 text, enums as their value, booleans
as 0/1. Deleting a user, course, task or plan cascades to the rows that
depend on it.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from core import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS user (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS course (
    id      INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    code    TEXT NOT NULL,
    name    TEXT NOT NULL,
    UNIQUE (user_id, code)
);

CREATE TABLE IF NOT EXISTS class_session (
    id         INTEGER PRIMARY KEY,
    course_id  INTEGER NOT NULL REFERENCES course(id) ON DELETE CASCADE,
    weekday    INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start_time TEXT NOT NULL,
    end_time   TEXT NOT NULL,
    kind       TEXT NOT NULL,
    location   TEXT NOT NULL DEFAULT '',
    CHECK (start_time < end_time)
);

CREATE TABLE IF NOT EXISTS study_window (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    weekday    INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start_time TEXT NOT NULL,
    end_time   TEXT NOT NULL,
    CHECK (start_time < end_time)
);

CREATE TABLE IF NOT EXISTS fixed_commitment (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    kind       TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time   TEXT NOT NULL,
    weekday    INTEGER CHECK (weekday BETWEEN 0 AND 6),
    date       TEXT,
    course_id  INTEGER REFERENCES course(id) ON DELETE CASCADE,
    CHECK (start_time < end_time),
    CHECK ((weekday IS NULL) <> (date IS NULL))
);

CREATE TABLE IF NOT EXISTS disruption (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    start_date  TEXT NOT NULL,
    end_date    TEXT NOT NULL,
    status      TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (start_date <= end_date)
);

CREATE TABLE IF NOT EXISTS task (
    id                INTEGER PRIMARY KEY,
    user_id           INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    title             TEXT NOT NULL,
    type              TEXT NOT NULL,
    duration_minutes  INTEGER NOT NULL CHECK (duration_minutes > 0),
    deadline          TEXT,
    course_id         INTEGER REFERENCES course(id) ON DELETE CASCADE,
    priority_override INTEGER,
    status            TEXT NOT NULL,
    is_assumption     INTEGER NOT NULL DEFAULT 0,
    disruption_id     INTEGER REFERENCES disruption(id) ON DELETE SET NULL,
    notes             TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS task_dependency (
    task_id       INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    depends_on_id INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, depends_on_id),
    CHECK (task_id <> depends_on_id)
);

CREATE TABLE IF NOT EXISTS recovery_action (
    id            INTEGER PRIMARY KEY,
    disruption_id INTEGER NOT NULL REFERENCES disruption(id) ON DELETE CASCADE,
    description   TEXT NOT NULL,
    kind          TEXT NOT NULL,
    task_id       INTEGER REFERENCES task(id) ON DELETE SET NULL,
    deadline      TEXT,
    status        TEXT NOT NULL,
    is_assumption INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS plan_adjustment (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    disruption_id INTEGER NOT NULL REFERENCES disruption(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL,
    start_date    TEXT NOT NULL,
    end_date      TEXT NOT NULL,
    start_time    TEXT,
    end_time      TEXT,
    minutes       INTEGER CHECK (minutes IS NULL OR minutes BETWEEN 0 AND 1440),
    note          TEXT NOT NULL DEFAULT '',
    CHECK (start_date <= end_date),
    CHECK (start_time IS NULL OR end_time IS NULL OR start_time < end_time)
);

CREATE TABLE IF NOT EXISTS plan (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    variant_name  TEXT NOT NULL,
    explanation   TEXT NOT NULL DEFAULT '',
    disruption_id INTEGER REFERENCES disruption(id) ON DELETE CASCADE,
    status        TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS planned_block (
    id      INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES plan(id) ON DELETE CASCADE,
    task_id INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    start   TEXT NOT NULL,
    end     TEXT NOT NULL,
    locked  INTEGER NOT NULL DEFAULT 0,
    CHECK (start < end)
);
"""


def connect(path: Path | str | None = None, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the database (creating the schema if needed).

    Pass ":memory:" for a throw-away database, e.g. in tests. Streamlit reuses
    one connection across its worker threads, so the UI passes
    check_same_thread=False.
    """
    path = config.DATABASE_PATH if path is None else path
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn
