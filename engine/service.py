"""Glue between the database and the engine.

- build the engine input for a student;
- turn a chosen proposal into the student's active plan;
- let the student move, lock and unlock blocks, then re-plan around them.

Only one plan per student is APPLIED at a time; applying a new one marks the
previous one SUPERSEDED.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from core import calendar
from core import repository as repo
from core.models import Plan, PlannedBlock, PlanStatus, Task, TaskStatus
from engine.scheduler import STRATEGIES, Block, PlanningInput, PlanResult, Strategy, generate_variants, schedule
from engine.slots import round_up

MIN_HORIZON = timedelta(days=14)
MAX_HORIZON = timedelta(days=60)


# --------------------------------------------------------------------------
# Engine input
# --------------------------------------------------------------------------

def build_input(conn: sqlite3.Connection, user_id: int, now: datetime | None = None,
                locked: list[Block] | None = None) -> PlanningInput:
    """Collect everything the engine needs for one student.

    The period covers at least two weeks and reaches the last deadline
    (capped at 60 days).
    """
    now = now or datetime.now()
    tasks = repo.list_tasks(conn, user_id, include_done=False)
    last_deadline = max((t.deadline for t in tasks if t.deadline), default=now)
    horizon_end = min(max(now + MIN_HORIZON, last_deadline + timedelta(days=1)), now + MAX_HORIZON)
    task_ids = {t.id for t in tasks}
    deps = {t: {p for p in ps if p in task_ids}  # finished prerequisites no longer constrain
            for t, ps in repo.get_dependencies(conn, user_id).items() if t in task_ids}
    return PlanningInput(
        now=now,
        horizon_end=horizon_end,
        tasks=tasks,
        dependencies={t: ps for t, ps in deps.items() if ps},
        study_windows=repo.list_study_windows(conn, user_id),
        events=calendar.events_between(conn, user_id, now.date(), horizon_end.date()),
        locked=locked or [],
        day_limits=calendar.daily_limits(conn, user_id),
    )


# --------------------------------------------------------------------------
# Active plan
# --------------------------------------------------------------------------

def active_plan(conn: sqlite3.Connection, user_id: int) -> Plan | None:
    plans = repo.list_where(conn, Plan, order_by="id DESC", user_id=user_id, status=PlanStatus.APPLIED)
    return plans[0] if plans else None


def strategy_of(plan: Plan) -> Strategy:
    return next((s for s in STRATEGIES if s.name == plan.variant_name), STRATEGIES[0])


def locked_blocks(conn: sqlite3.Connection, user_id: int, now: datetime) -> list[Block]:
    """Future locked blocks of pending tasks in the active plan: the engine keeps them.

    A locked block that now clashes with the timetable (a class or commitment
    was moved onto it) is not kept: the engine places that task again.
    """
    plan = active_plan(conn, user_id)
    if plan is None:
        return []
    pending = {t.id for t in repo.list_tasks(conn, user_id, include_done=False)}
    clashing = {b.id for b, _ in plan_conflicts(conn, user_id, now)}
    return [Block(b.task_id, b.start, b.end, locked=True) for b in repo.list_plan_blocks(conn, plan.id)
            if b.locked and b.start >= now and b.task_id in pending and b.id not in clashing]


def proposals(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> tuple[PlanningInput, list[PlanResult]]:
    """2-3 plan variants, keeping the blocks the student locked."""
    now = now or datetime.now()
    inp = build_input(conn, user_id, now, locked_blocks(conn, user_id, now))
    return inp, generate_variants(inp)


def apply_result(conn: sqlite3.Connection, user_id: int, result: PlanResult,
                 disruption_id: int | None = None, now: datetime | None = None) -> Plan:
    """Make a proposal the student's active plan.

    Past blocks of finished tasks are carried over so the calendar keeps the
    history of what was done.
    """
    now = now or datetime.now()
    previous = active_plan(conn, user_id)
    plan = repo.add(conn, Plan(user_id=user_id, variant_name=result.strategy.name,
                               explanation=f"{result.strategy.description} {result.summary}",
                               disruption_id=disruption_id, status=PlanStatus.APPLIED))
    new_task_ids = {b.task_id for b in result.blocks}
    if previous is not None:
        done = {t.id for t in repo.list_tasks(conn, user_id) if t.status == TaskStatus.DONE}
        for b in repo.list_plan_blocks(conn, previous.id):
            if b.start < now and b.task_id in done and b.task_id not in new_task_ids:
                repo.add(conn, PlannedBlock(plan.id, b.task_id, b.start, b.end, b.locked))
        previous.status = PlanStatus.SUPERSEDED
        repo.update(conn, previous)
    for b in result.blocks:
        repo.add(conn, PlannedBlock(plan.id, b.task_id, b.start, b.end, b.locked))
    return plan


def replan(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> PlanResult:
    """Re-run the active plan's strategy around the locked blocks and apply it."""
    now = now or datetime.now()
    plan = active_plan(conn, user_id)
    strategy = strategy_of(plan) if plan else STRATEGIES[0]
    inp = build_input(conn, user_id, now, locked_blocks(conn, user_id, now))
    result = schedule(inp, strategy)
    apply_result(conn, user_id, result, disruption_id=plan.disruption_id if plan else None, now=now)
    return result


def unplanned_tasks(conn: sqlite3.Connection, user_id: int) -> list[Task]:
    """Pending tasks that have no block in the active plan (new, or could not be placed)."""
    plan = active_plan(conn, user_id)
    planned = {b.task_id for b in repo.list_plan_blocks(conn, plan.id)} if plan else set()
    return [t for t in repo.list_tasks(conn, user_id, include_done=False) if t.id not in planned]


# --------------------------------------------------------------------------
# Follow-up (FR7): what happened to past blocks, what no longer fits
# --------------------------------------------------------------------------

def blocks_to_review(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> list[PlannedBlock]:
    """Past blocks of the active plan whose task is not marked as done."""
    now = now or datetime.now()
    plan = active_plan(conn, user_id)
    if plan is None:
        return []
    pending = {t.id for t in repo.list_tasks(conn, user_id, include_done=False)}
    return [b for b in repo.list_plan_blocks(conn, plan.id) if b.end <= now and b.task_id in pending]


def report_progress(conn: sqlite3.Connection, block_id: int, outcome: str,
                    remaining_minutes: int | None = None) -> None:
    """Record what happened during a past block.

    - "done": the task is finished (the block stays as history);
    - "partial": the task keeps only the remaining time and goes back to be planned;
    - "not_done": the block is removed, the whole task goes back to be planned.
    """
    block = repo.get(conn, PlannedBlock, block_id)
    task = repo.get(conn, Task, block.task_id) if block else None
    if task is None:
        return
    if outcome == "done":
        task.status = TaskStatus.DONE
        repo.update(conn, task)
        return
    if outcome == "partial":
        if not remaining_minutes or remaining_minutes < 15:
            raise ValueError("The remaining time must be at least 15 minutes.")
        task.duration_minutes = int(remaining_minutes)
        task.status = TaskStatus.IN_PROGRESS
        repo.update(conn, task)
    elif outcome != "not_done":
        raise ValueError(f"Unknown outcome {outcome!r}")
    repo.delete(conn, PlannedBlock, block.id)


def plan_conflicts(conn: sqlite3.Connection, user_id: int, now: datetime | None = None) -> list[tuple[PlannedBlock, str]]:
    """Future blocks that no longer fit: they overlap a class or commitment added or moved since."""
    now = now or datetime.now()
    plan = active_plan(conn, user_id)
    if plan is None:
        return []
    blocks = [b for b in repo.list_plan_blocks(conn, plan.id) if b.end > now]
    if not blocks:
        return []
    events = calendar.events_between(conn, user_id, min(b.start for b in blocks).date(),
                                     max(b.end for b in blocks).date())
    conflicts = []
    for b in blocks:
        clash = next((e for e in events if b.start < e.end and e.start < b.end), None)
        if clash:
            conflicts.append((b, f"overlaps '{clash.title}' ({clash.start:%a %d %b %H:%M})"))
    return conflicts


# --------------------------------------------------------------------------
# Manual edits
# --------------------------------------------------------------------------

@dataclass
class MoveCheck:
    errors: list[str] = field(default_factory=list)  # the move is refused
    warnings: list[str] = field(default_factory=list)  # allowed, but worth knowing

    @property
    def ok(self) -> bool:
        return not self.errors


def _fmt(moment: datetime) -> str:
    return moment.strftime("%a %d %b %H:%M")


def check_move(conn: sqlite3.Connection, user_id: int, block_id: int, new_start: datetime,
               now: datetime | None = None) -> MoveCheck:
    """Can this block move to `new_start` (same duration) without breaking a constraint?"""
    now = now or datetime.now()
    check = MoveCheck()
    block = repo.get(conn, PlannedBlock, block_id)
    task = repo.get(conn, Task, block.task_id) if block else None
    if block is None or task is None:
        check.errors.append("This block no longer exists.")
        return check

    new_start = round_up(new_start)
    new_end = new_start + (block.end - block.start)
    if new_start < now:
        check.errors.append("A block cannot be moved into the past.")

    for e in calendar.events_between(conn, user_id, new_start.date(), new_end.date()):
        if new_start < e.end and e.start < new_end:
            check.errors.append(f"It would overlap '{e.title}' ({e.start:%H:%M}–{e.end:%H:%M}).")

    others = [b for b in repo.list_plan_blocks(conn, block.plan_id) if b.id != block.id]
    titles = {t.id: t.title for t in repo.list_tasks(conn, user_id)}
    for b in others:
        if new_start < b.end and b.start < new_end:
            check.errors.append(f"It would overlap the block for '{titles.get(b.task_id, 'another task')}'.")

    if task.deadline and new_end > task.deadline:
        if task.deadline > now:
            check.errors.append(f"It would end after the deadline ({_fmt(task.deadline)}).")
        else:
            check.warnings.append("The deadline has already passed; consider asking for an extension.")

    deps = repo.get_dependencies(conn, user_id)
    by_task = {b.task_id: b for b in others}
    for p in deps.get(task.id, set()):
        if p in by_task and by_task[p].end > new_start:
            check.errors.append(f"It must start after '{titles[p]}' ends ({_fmt(by_task[p].end)}).")
    for dependent, prerequisites in deps.items():
        if task.id in prerequisites and dependent in by_task and by_task[dependent].start < new_end:
            check.errors.append(f"'{titles[dependent]}' depends on it and starts at {_fmt(by_task[dependent].start)}.")

    windows = calendar.study_windows_for(repo.list_study_windows(conn, user_id), new_start.date())
    if not any(s <= new_start and new_end <= e for s, e in windows):
        check.warnings.append("It is outside your usual study hours.")
    limit = calendar.daily_limits(conn, user_id).get(new_start.date())
    if limit is not None:
        same_day = sum(int((b.end - b.start).total_seconds() // 60) for b in others if b.start.date() == new_start.date())
        if same_day + int((new_end - new_start).total_seconds() // 60) > limit:
            check.warnings.append(f"That day goes over your temporary limit of {limit / 60:g} h of study.")
    return check


def move_block(conn: sqlite3.Connection, user_id: int, block_id: int, new_start: datetime,
               now: datetime | None = None) -> MoveCheck:
    """Move a block if the move is valid; a moved block is locked in place."""
    check = check_move(conn, user_id, block_id, new_start, now)
    if check.ok:
        block = repo.get(conn, PlannedBlock, block_id)
        duration = block.end - block.start
        block.start = round_up(new_start)
        block.end = block.start + duration
        block.locked = True
        repo.update(conn, block)
    return check


def set_locked(conn: sqlite3.Connection, block_id: int, locked: bool) -> None:
    block = repo.get(conn, PlannedBlock, block_id)
    if block:
        block.locked = locked
        repo.update(conn, block)


def save_plan(conn: sqlite3.Connection, user_id: int, result: PlanResult,
              disruption_id: int | None = None) -> Plan:
    """Store a plan as a proposal (not applied)."""
    plan = repo.add(conn, Plan(user_id=user_id, variant_name=result.strategy.name,
                               explanation=f"{result.strategy.description} {result.summary}",
                               disruption_id=disruption_id))
    for b in result.blocks:
        repo.add(conn, PlannedBlock(plan.id, b.task_id, b.start, b.end, b.locked))
    return plan


# --------------------------------------------------------------------------
# Trade-offs of requested schedule changes (checked before the student confirms)
# --------------------------------------------------------------------------

REBOUND_MIN_EXTRA = 90  # minutes added to a day before it is worth mentioning
REBOUND_MIN_LOAD = 240  # ...and only if that day becomes a long study day
MAX_DAILY_MINUTES = 12 * 60  # highest limit tried when looking for one that works


@dataclass
class Tradeoffs:
    """What requested availability changes cost, found by simulating the schedule."""
    impossible: list[Task] = field(default_factory=list)  # can no longer meet their deadline
    heavier_days: list[tuple[date, int, int]] = field(default_factory=list)  # (day, minutes before, after)

    @property
    def ok(self) -> bool:
        return not self.impossible and not self.heavier_days

    def messages(self) -> list[str]:
        lines = []
        for t in self.impossible:
            due = f" ({t.deadline:%a %d %b %H:%M})" if t.deadline else ""
            lines.append(f"“{t.title}” can no longer be finished before its deadline{due} with these limits.")
        for day, before, after in self.heavier_days:
            lines.append(f"{day:%a %d %b}: {after / 60:g} h of study instead of {before / 60:g} h, "
                         "because work moves out of your lighter days.")
        return lines


class _Simulator:
    """Plans once without the changes, then with any variant of them (lightest strategy: Balanced)."""

    def __init__(self, conn, user_id, extra_tasks, now):
        self.strategy = next(s for s in STRATEGIES if s.key == "balanced")
        self.base = build_input(conn, user_id, now or datetime.now())
        self.base.tasks = self.base.tasks + list(extra_tasks or [])
        self.before = schedule(self.base, self.strategy)

    def run(self, changes: list) -> Tradeoffs:
        from core.models import AdjustmentKind

        base = self.base
        limits, events = dict(base.day_limits), list(base.events)
        for change in changes:
            if change.kind == AdjustmentKind.CAPACITY:
                day = change.start_date
                while day <= change.end_date:
                    limits[day] = min(limits.get(day, change.minutes), change.minutes)
                    day += timedelta(days=1)
            else:
                events += calendar.adjustment_events(change, base.study_windows, base.now.date(),
                                                     base.horizon_end.date())
        limited = PlanningInput(base.now, base.horizon_end, base.tasks, base.dependencies, base.study_windows,
                                sorted(events, key=lambda e: e.start), base.locked, limits)
        after = schedule(limited, self.strategy)

        tasks = {t.id: t for t in base.tasks}
        already = {i.task_id for i in self.before.conflicts}
        result = Tradeoffs(impossible=[tasks[i.task_id] for i in after.conflicts if i.task_id not in already])
        load_before, load_after = self.before.minutes_per_day(), after.minutes_per_day()
        for day in sorted(load_after):
            extra = load_after[day] - load_before.get(day, 0)
            if day not in limits and extra >= REBOUND_MIN_EXTRA and load_after[day] >= REBOUND_MIN_LOAD:
                result.heavier_days.append((day, load_before.get(day, 0), load_after[day]))
        return result


def simulate_changes(conn: sqlite3.Connection, user_id: int, changes: list, extra_tasks: list[Task] | None = None,
                     now: datetime | None = None) -> Tradeoffs:
    """Simulate the requested changes (PlanAdjustment objects, not saved) and the proposed catch-up tasks."""
    return _Simulator(conn, user_id, extra_tasks, now).run(changes)


def tradeoffs(conn: sqlite3.Connection, user_id: int, changes: list, extra_tasks: list[Task] | None = None,
              now: datetime | None = None) -> list[str]:
    """The trade-offs as plain sentences (empty when the changes fit)."""
    return simulate_changes(conn, user_id, changes, extra_tasks, now).messages()


def lightest_capacity(conn: sqlite3.Connection, user_id: int, changes: list, index: int,
                      extra_tasks: list[Task] | None = None, now: datetime | None = None,
                      step: int = 30) -> int | None:
    """Smallest daily limit for changes[index] that keeps every deadline, or None if none does.

    Only the deadlines matter here (heavier days are acceptable): it answers
    "how much do I need to study per day to still make it?".
    """
    from dataclasses import replace

    simulator = _Simulator(conn, user_id, extra_tasks, now)
    requested = changes[index].minutes or 0
    minutes = (requested // step + 1) * step
    while minutes <= MAX_DAILY_MINUTES:
        trial = changes[:index] + [replace(changes[index], minutes=minutes)] + changes[index + 1:]
        if not simulator.run(trial).impossible:
            return minutes
        minutes += step
    return None
