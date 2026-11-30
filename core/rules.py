"""Base priority rules used by the planning engine.

Higher number = more important. Graded work and exam revision come before
optional, ungraded work (TRD §3.4). A task's `priority_override` replaces the
base value. Deadline urgency and dependencies are added by the engine
(phase 3).
"""

from __future__ import annotations

from core.models import Task, TaskType

BASE_PRIORITY: dict[TaskType, int] = {
    TaskType.EXAM_REVISION: 100,
    TaskType.GRADED_ASSIGNMENT: 90,
    TaskType.PROJECT: 80,
    TaskType.LECTURE_CATCH_UP: 70,
    TaskType.READING: 40,
    TaskType.OTHER: 30,
    TaskType.EXERCISE: 20,
}


def base_priority(task: Task) -> int:
    if task.priority_override is not None:
        return task.priority_override
    return BASE_PRIORITY[task.type]
