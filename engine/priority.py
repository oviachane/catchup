"""Task scoring (TRD §3.4): type, deadline urgency, dependencies."""

from __future__ import annotations

from datetime import datetime, timedelta

from core.models import Task
from core.rules import base_priority

URGENCY_HORIZON = timedelta(days=14)  # deadlines further away add no urgency
MAX_URGENCY = 100
OVERDUE_URGENCY = 150


CATCH_UP_TARGET = timedelta(days=7)  # catch-up work has no deadline but should be done within a week


def urgency(task: Task, now: datetime) -> int:
    """0 for no/far deadline, up to 100 as the deadline approaches, 150 if overdue.

    A catch-up task without a deadline counts as due in a week.
    """
    deadline = task.deadline
    if deadline is None and task.disruption_id is not None:
        deadline = now + CATCH_UP_TARGET
    if deadline is None:
        return 0
    left = deadline - now
    if left < timedelta(0):
        return OVERDUE_URGENCY
    return round(MAX_URGENCY * max(0.0, 1 - left / URGENCY_HORIZON))


def _dependents(deps: dict[int, set[int]]) -> dict[int, set[int]]:
    """Invert prerequisites: prerequisite id -> ids of the tasks waiting for it."""
    waiting: dict[int, set[int]] = {}
    for task_id, prerequisites in deps.items():
        for p in prerequisites:
            waiting.setdefault(p, set()).add(task_id)
    return waiting


def scores(tasks: list[Task], deps: dict[int, set[int]], now: datetime) -> dict[int, int]:
    """Score of each task. A prerequisite is at least as important as what depends on it."""
    score = {t.id: base_priority(t) + urgency(t, now) for t in tasks}
    waiting = _dependents(deps)
    for _ in range(len(tasks)):  # propagate along chains (the graph is small and acyclic)
        changed = False
        for task_id in score:
            best = max((score[d] for d in waiting.get(task_id, ()) if d in score), default=score[task_id])
            if best > score[task_id]:
                score[task_id], changed = best, True
        if not changed:
            break
    return score


def effective_deadlines(tasks: list[Task], deps: dict[int, set[int]]) -> dict[int, datetime | None]:
    """Latest moment each task should be finished, counting the tasks that wait for it.

    If B (2 h) depends on A and B is due Friday 18:00, A is effectively due
    Friday 16:00 even when A has no deadline of its own. Used for ordering.
    """
    by_id = {t.id: t for t in tasks}
    due: dict[int, datetime | None] = {t.id: t.deadline for t in tasks}
    waiting = _dependents(deps)
    for _ in range(len(tasks)):
        changed = False
        for task_id in due:
            for d in waiting.get(task_id, ()):
                if d in by_id and due[d] is not None:
                    candidate = due[d] - timedelta(minutes=by_id[d].duration_minutes)
                    if due[task_id] is None or candidate < due[task_id]:
                        due[task_id], changed = candidate, True
        if not changed:
            break
    return due
