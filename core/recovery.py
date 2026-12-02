"""Recovery checklist (FR4): catch-up tasks and actions of each open disruption."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core import repository as repo
from core.models import (ActionStatus, Disruption, DisruptionStatus, RecoveryAction, Task,
                         TaskStatus)


@dataclass
class Checklist:
    disruption: Disruption
    tasks: list[Task]
    actions: list[RecoveryAction]

    @property
    def total(self) -> int:
        return len(self.tasks) + len(self.actions)

    @property
    def done(self) -> int:
        return (sum(t.status == TaskStatus.DONE for t in self.tasks)
                + sum(a.status == ActionStatus.DONE for a in self.actions))

    @property
    def complete(self) -> bool:
        return self.done == self.total


def open_checklists(conn: sqlite3.Connection, user_id: int) -> list[Checklist]:
    disruptions = repo.list_where(conn, Disruption, order_by="start_date", user_id=user_id,
                                  status=DisruptionStatus.OPEN)
    tasks = repo.list_tasks(conn, user_id)
    return [Checklist(d, [t for t in tasks if t.disruption_id == d.id], repo.list_recovery_actions(conn, d.id))
            for d in disruptions]


def set_action_done(conn: sqlite3.Connection, action_id: int, done: bool) -> None:
    action = repo.get(conn, RecoveryAction, action_id)
    if action:
        action.status = ActionStatus.DONE if done else ActionStatus.TODO
        repo.update(conn, action)


def resolve(conn: sqlite3.Connection, disruption_id: int) -> None:
    """Close a disruption: it leaves the checklist (its tasks stay in the planner)."""
    disruption = repo.get(conn, Disruption, disruption_id)
    if disruption:
        disruption.status = DisruptionStatus.RESOLVED
        repo.update(conn, disruption)


def delete_disruption(conn: sqlite3.Connection, disruption_id: int) -> None:
    """Undo a reported disruption completely, e.g. to report it again differently.

    Removes its catch-up tasks (and their planned blocks), its actions and its
    temporary availability changes. The active plan is kept: re-plan afterwards.
    Changes already applied to existing tasks (deadline, duration, priority)
    are not reverted.
    """
    from core.models import Plan

    with conn:
        conn.execute("DELETE FROM task WHERE disruption_id = ?", (disruption_id,))
    for plan in repo.list_where(conn, Plan, disruption_id=disruption_id):
        plan.disruption_id = None  # keep the plan itself
        repo.update(conn, plan)
    repo.delete(conn, Disruption, disruption_id)  # cascades to actions and availability changes
