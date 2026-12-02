"""Independent check of a plan against every hard constraint (TRD §3.4).

Used by the tests and the evaluation: an empty list means the plan is valid.
"""

from __future__ import annotations

from core.calendar import study_windows_for
from engine.scheduler import PlanningInput, PlanResult


def violations(inp: PlanningInput, result: PlanResult) -> list[str]:
    problems: list[str] = []
    tasks = {t.id: t for t in inp.tasks}
    blocks = sorted(result.blocks, key=lambda b: b.start)
    by_task = {b.task_id: b for b in blocks}
    warned = {(i.task_id, "overdue") for i in result.warnings if "already passed" in i.message}

    for a, b in zip(blocks, blocks[1:]):
        if b.start < a.end:
            problems.append(f"Blocks of tasks {a.task_id} and {b.task_id} overlap")

    for block in blocks:
        task = tasks.get(block.task_id)
        if task and not block.locked:
            if (block.end - block.start).total_seconds() // 60 != task.duration_minutes:
                problems.append(f"Task {task.id} block does not match its duration")
            if task.deadline and block.end > task.deadline and (task.id, "overdue") not in warned:
                problems.append(f"Task {task.id} ends after its deadline without warning")
        if not block.locked:
            if block.start < inp.now:
                problems.append(f"Task {block.task_id} is planned in the past")
            if not any(s <= block.start and block.end <= e
                       for s, e in study_windows_for(inp.study_windows, block.start.date())):
                problems.append(f"Task {block.task_id} is outside the study hours")
            for event in inp.events:
                if block.start < event.end and event.start < block.end:
                    problems.append(f"Task {block.task_id} overlaps '{event.title}'")

    for task_id, prerequisites in inp.dependencies.items():
        if task_id not in by_task:
            continue
        for p in prerequisites:
            if p in by_task and by_task[p].end > by_task[task_id].start:
                problems.append(f"Task {task_id} starts before its prerequisite {p} ends")
            if p in tasks and p not in by_task:
                problems.append(f"Task {task_id} is planned but its prerequisite {p} is not")

    for day, minutes in result.minutes_per_day().items():
        limit = inp.day_limits.get(day)
        if limit is not None and minutes > limit:
            problems.append(f"{day:%a %d %b}: {minutes} min planned, over the temporary limit of {limit} min")

    conflicted = {i.task_id for i in result.conflicts}
    for task_id in tasks:
        if task_id not in by_task and task_id not in conflicted:
            problems.append(f"Task {task_id} was dropped without explanation")
    return problems
