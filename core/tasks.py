"""Task rules that go beyond plain storage: dependency validation."""

from __future__ import annotations

import sqlite3

from core import repository as repo


def creates_cycle(deps: dict[int, set[int]], task_id: int, prerequisite_ids: set[int]) -> bool:
    """Would giving `task_id` these prerequisites create a dependency loop?

    A loop exists if `task_id` can be reached by following prerequisites from
    any of the new prerequisites.
    """
    stack = list(prerequisite_ids)
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if current == task_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(deps.get(current, ()))
    return False


def set_prerequisites(conn: sqlite3.Connection, user_id: int, task_id: int, prerequisite_ids: set[int]) -> None:
    """Replace the prerequisites of a task, refusing dependency loops."""
    deps = repo.get_dependencies(conn, user_id)
    deps.pop(task_id, None)
    if creates_cycle(deps, task_id, set(prerequisite_ids)):
        raise ValueError("These prerequisites would create a loop (a task would depend on itself).")
    for old in repo.get_dependencies(conn, user_id).get(task_id, set()) - set(prerequisite_ids):
        repo.remove_dependency(conn, task_id, old)
    for new in prerequisite_ids:
        repo.add_dependency(conn, task_id, new)
