"""Database access: create, read, update and delete the model objects.

Generic helpers (`add`, `get`, `update`, `delete`, `list_where`) work for every
model class; the typed functions below them cover the common queries.
"""

from __future__ import annotations

import sqlite3
import typing
from dataclasses import asdict, fields
from datetime import date, datetime, time
from enum import Enum
from typing import TypeVar

from core.models import (
    ClassSession,
    Course,
    Disruption,
    FixedCommitment,
    Plan,
    PlanAdjustment,
    PlannedBlock,
    RecoveryAction,
    StudyWindow,
    Task,
    TaskStatus,
    User,
)

T = TypeVar("T")

TABLES: dict[type, str] = {
    User: "user",
    Course: "course",
    ClassSession: "class_session",
    StudyWindow: "study_window",
    FixedCommitment: "fixed_commitment",
    Task: "task",
    Disruption: "disruption",
    RecoveryAction: "recovery_action",
    Plan: "plan",
    PlannedBlock: "planned_block",
    PlanAdjustment: "plan_adjustment",
}

# Columns filled by SQLite defaults when the Python value is None.
_DB_DEFAULTS = {"created_at"}


# --------------------------------------------------------------------------
# Conversion between Python values and SQLite values
# --------------------------------------------------------------------------

def _to_db(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    return value


def _from_db(value, hint):
    """Convert a raw SQLite value to the type declared on the dataclass."""
    if value is None:
        return None
    # Unwrap `X | None` to `X`.
    args = [a for a in typing.get_args(hint) if a is not type(None)]
    target = args[0] if args else hint
    if isinstance(target, type):
        if issubclass(target, Enum):
            return target(value)
        if target is bool:
            return bool(value)
        if target is datetime:
            return datetime.fromisoformat(value)
        if target is date:
            return date.fromisoformat(value)
        if target is time:
            return time.fromisoformat(value)
    return value


def _row_to_obj(cls: type[T], row: sqlite3.Row) -> T:
    hints = typing.get_type_hints(cls)
    return cls(**{f.name: _from_db(row[f.name], hints[f.name]) for f in fields(cls)})


# --------------------------------------------------------------------------
# Generic CRUD
# --------------------------------------------------------------------------

def add(conn: sqlite3.Connection, obj: T) -> T:
    """Insert `obj`, then return it reloaded from the database (with its id)."""
    table = TABLES[type(obj)]
    data = {
        k: _to_db(v)
        for k, v in asdict(obj).items()
        if k != "id" and not (k in _DB_DEFAULTS and v is None)
    }
    cols = ", ".join(data)
    marks = ", ".join("?" for _ in data)
    with conn:
        cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(data.values()))
    return get(conn, type(obj), cur.lastrowid)


def get(conn: sqlite3.Connection, cls: type[T], obj_id: int) -> T | None:
    row = conn.execute(f"SELECT * FROM {TABLES[cls]} WHERE id = ?", (obj_id,)).fetchone()
    return _row_to_obj(cls, row) if row else None


def update(conn: sqlite3.Connection, obj) -> None:
    """Save every field of an already stored object."""
    if obj.id is None:
        raise ValueError("Cannot update an object that has not been added yet")
    data = {k: _to_db(v) for k, v in asdict(obj).items() if k != "id"}
    assignments = ", ".join(f"{k} = ?" for k in data)
    with conn:
        conn.execute(
            f"UPDATE {TABLES[type(obj)]} SET {assignments} WHERE id = ?",
            [*data.values(), obj.id],
        )


def delete(conn: sqlite3.Connection, cls: type, obj_id: int) -> None:
    with conn:
        conn.execute(f"DELETE FROM {TABLES[cls]} WHERE id = ?", (obj_id,))


def list_where(conn: sqlite3.Connection, cls: type[T], order_by: str = "id", **filters) -> list[T]:
    """List objects whose columns equal the given values, e.g. user_id=1."""
    valid = {f.name for f in fields(cls)}
    order_columns = [part.split()[0] for part in order_by.split(",")]
    for column in [*filters, *order_columns]:
        if column not in valid:
            raise ValueError(f"Unknown column {column!r} for {cls.__name__}")
    where = " AND ".join(f"{k} = ?" for k in filters) or "1"
    rows = conn.execute(
        f"SELECT * FROM {TABLES[cls]} WHERE {where} ORDER BY {order_by}",
        [_to_db(v) for v in filters.values()],
    ).fetchall()
    return [_row_to_obj(cls, r) for r in rows]


# --------------------------------------------------------------------------
# Typed queries
# --------------------------------------------------------------------------

def get_user_by_username(conn: sqlite3.Connection, username: str) -> User | None:
    found = list_where(conn, User, username=username)
    return found[0] if found else None


def list_courses(conn: sqlite3.Connection, user_id: int) -> list[Course]:
    return list_where(conn, Course, order_by="code", user_id=user_id)


def list_class_sessions(conn: sqlite3.Connection, user_id: int) -> list[ClassSession]:
    rows = conn.execute(
        """SELECT s.* FROM class_session s JOIN course c ON c.id = s.course_id
           WHERE c.user_id = ? ORDER BY s.weekday, s.start_time""",
        (user_id,),
    ).fetchall()
    return [_row_to_obj(ClassSession, r) for r in rows]


def list_study_windows(conn: sqlite3.Connection, user_id: int) -> list[StudyWindow]:
    return list_where(conn, StudyWindow, order_by="weekday, start_time", user_id=user_id)


def list_fixed_commitments(conn: sqlite3.Connection, user_id: int) -> list[FixedCommitment]:
    return list_where(conn, FixedCommitment, user_id=user_id)


def list_tasks(conn: sqlite3.Connection, user_id: int, include_done: bool = True) -> list[Task]:
    tasks = list_where(conn, Task, order_by="deadline", user_id=user_id)
    if not include_done:
        tasks = [t for t in tasks if t.status != TaskStatus.DONE]
    return tasks


def add_dependency(conn: sqlite3.Connection, task_id: int, depends_on_id: int) -> None:
    """Record that `task_id` can only start once `depends_on_id` is done."""
    if task_id == depends_on_id:
        raise ValueError("A task cannot depend on itself")
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO task_dependency (task_id, depends_on_id) VALUES (?, ?)",
            (task_id, depends_on_id),
        )


def remove_dependency(conn: sqlite3.Connection, task_id: int, depends_on_id: int) -> None:
    with conn:
        conn.execute(
            "DELETE FROM task_dependency WHERE task_id = ? AND depends_on_id = ?",
            (task_id, depends_on_id),
        )


def get_dependencies(conn: sqlite3.Connection, user_id: int) -> dict[int, set[int]]:
    """Map each task id to the ids of the tasks it depends on."""
    rows = conn.execute(
        """SELECT d.task_id, d.depends_on_id FROM task_dependency d
           JOIN task t ON t.id = d.task_id WHERE t.user_id = ?""",
        (user_id,),
    ).fetchall()
    deps: dict[int, set[int]] = {}
    for task_id, depends_on_id in rows:
        deps.setdefault(task_id, set()).add(depends_on_id)
    return deps


def list_recovery_actions(conn: sqlite3.Connection, disruption_id: int) -> list[RecoveryAction]:
    return list_where(conn, RecoveryAction, disruption_id=disruption_id)


def list_plan_blocks(conn: sqlite3.Connection, plan_id: int) -> list[PlannedBlock]:
    return list_where(conn, PlannedBlock, order_by="start", plan_id=plan_id)


def active_adjustments(conn: sqlite3.Connection, user_id: int) -> list[PlanAdjustment]:
    """Adjustments whose disruption is still open (closing a disruption ends them)."""
    rows = conn.execute(
        """SELECT a.* FROM plan_adjustment a JOIN disruption d ON d.id = a.disruption_id
           WHERE a.user_id = ? AND d.status = 'open' ORDER BY a.start_date, a.id""",
        (user_id,),
    ).fetchall()
    return [_row_to_obj(PlanAdjustment, r) for r in rows]
