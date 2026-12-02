"""Constraint-aware planning engine (FR5).

Places every pending task in one free slot (one task = one block) while
respecting fixed commitments, study windows, deadlines, prerequisites and the
blocks the student locked. When a task cannot be placed, it is reported as a
conflict with the reason; nothing is ever moved past its deadline silently.

`generate_variants` runs the three strategies and returns the distinct plans
(2-3) the student chooses from.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from core.calendar import Event
from core.models import StudyWindow, Task
from engine import priority
from engine.priority import CATCH_UP_TARGET
from engine.slots import Range, free_ranges, round_up, subtract


# --------------------------------------------------------------------------
# Inputs and outputs
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Block:
    task_id: int
    start: datetime
    end: datetime
    locked: bool = False


@dataclass(frozen=True)
class Issue:
    task_id: int
    severity: str  # "conflict" (not planned, needs the student) or "warning" (planned, but check it)
    message: str


@dataclass
class PlanningInput:
    now: datetime
    horizon_end: datetime
    tasks: list[Task]  # pending tasks only
    dependencies: dict[int, set[int]]  # task id -> prerequisite ids
    study_windows: list[StudyWindow]
    events: list[Event]  # classes and fixed commitments in the period
    locked: list[Block] = field(default_factory=list)
    day_limits: dict[date, int] = field(default_factory=dict)  # hard max study minutes per date


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    description: str
    order_by: str  # "deadline" or "priority"
    spread: bool  # prefer the least loaded day instead of the earliest slot
    daily_limit_minutes: int  # preferred maximum of planned study per day
    break_minutes: int  # gap kept after each block


STRATEGIES = [
    Strategy("deadlines", "Deadlines first",
             "Works through tasks in deadline order and does each one as early as possible, "
             "which leaves free time at the end of the period.",
             order_by="deadline", spread=False, daily_limit_minutes=360, break_minutes=15),
    Strategy("balanced", "Balanced load",
             "Spreads tasks over the days before their deadlines so that each day stays light.",
             order_by="deadline", spread=True, daily_limit_minutes=240, break_minutes=15),
    Strategy("intensive", "Priority catch-up",
             "Tackles the most important work first (exams, graded work), in longer study days.",
             order_by="priority", spread=False, daily_limit_minutes=480, break_minutes=10),
]


@dataclass
class PlanResult:
    strategy: Strategy
    blocks: list[Block]
    issues: list[Issue]
    scores: dict[int, int]

    @property
    def conflicts(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "conflict"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    def minutes_per_day(self) -> dict[date, int]:
        load: dict[date, int] = defaultdict(int)
        for b in self.blocks:
            load[b.start.date()] += int((b.end - b.start).total_seconds() // 60)
        return dict(load)

    @property
    def summary(self) -> str:
        planned = len({b.task_id for b in self.blocks})
        total = planned + len(self.conflicts)
        busiest = max(self.minutes_per_day().values(), default=0)
        text = f"{planned} of {total} tasks planned, busiest day {busiest / 60:.1f} h."
        if self.blocks:
            text += f" Everything done by {max(b.end for b in self.blocks):%a %d %b, %H:%M}."
        if self.conflicts:
            text += f" {len(self.conflicts)} task(s) need your input."
        return text


# --------------------------------------------------------------------------
# Scheduling
# --------------------------------------------------------------------------

SAFETY_MARGIN = timedelta(days=1)  # "Balanced" tries to finish a day before deadlines

def _minutes(minutes: int) -> timedelta:
    return timedelta(minutes=minutes)


def _fmt(moment: datetime) -> str:
    return moment.strftime("%a %d %b %H:%M")


def schedule(inp: PlanningInput, strategy: Strategy) -> PlanResult:
    start = round_up(inp.now)
    busy = [(e.start, e.end) for e in inp.events] + [(b.start, b.end) for b in inp.locked]
    free: list[Range] = free_ranges(inp.study_windows, busy, start, inp.horizon_end)

    scores = priority.scores(inp.tasks, inp.dependencies, inp.now)
    due = priority.effective_deadlines(inp.tasks, inp.dependencies)

    placed: dict[int, Block] = {b.task_id: b for b in inp.locked}
    load: dict[date, int] = defaultdict(int)
    for b in inp.locked:
        load[b.start.date()] += int((b.end - b.start).total_seconds() // 60)

    issues: list[Issue] = []
    failed: set[int] = set()
    pending = {t.id: t for t in inp.tasks if t.id not in placed}

    def sort_key(t: Task):
        # Catch-up work has no real deadline, but should not wait until the end of the period.
        catch_up_target = inp.now + CATCH_UP_TARGET if t.disruption_id is not None else datetime.max
        deadline = due[t.id] or catch_up_target
        return (deadline, -scores[t.id]) if strategy.order_by == "deadline" else (-scores[t.id], deadline)

    while pending:
        ready = [t for t in pending.values()
                 if not (inp.dependencies.get(t.id, set()) & pending.keys())]
        if not ready:  # only possible with a dependency loop
            for t in pending.values():
                issues.append(Issue(t.id, "conflict", "Its prerequisites form a loop, so it cannot be ordered."))
            break
        task = min(ready, key=sort_key)
        del pending[task.id]

        prerequisites = inp.dependencies.get(task.id, set())
        blocked_by = prerequisites & failed
        if blocked_by:
            failed.add(task.id)
            issues.append(Issue(task.id, "conflict",
                                "Waits for a prerequisite that could not be planned."))
            continue

        earliest = max([start] + [placed[p].end for p in prerequisites if p in placed])
        overdue = task.deadline is not None and task.deadline <= inp.now
        latest_end = None if (task.deadline is None or overdue) else task.deadline
        duration = _minutes(task.duration_minutes)

        def fits_day_limit(slot_start: datetime) -> bool:
            limit = inp.day_limits.get(slot_start.date())
            return limit is None or load[slot_start.date()] + task.duration_minutes <= limit

        def slots_ending_by(limit: datetime | None, respect_day_limits: bool = True) -> list[datetime]:
            found = []
            for r_start, r_end in free:
                slot_start = round_up(max(r_start, earliest))
                slot_end = slot_start + duration
                if slot_end <= r_end and (limit is None or slot_end <= limit) \
                        and (not respect_day_limits or fits_day_limit(slot_start)):
                    found.append(slot_start)
            return found

        # Soft targets, tried first: finish early enough for the tasks that wait for this
        # one, and do catch-up work (which has no deadline) within a week.
        candidates = []
        if due[task.id] is not None and due[task.id] != task.deadline and not overdue:
            candidates = slots_ending_by(due[task.id])
        if not candidates and task.disruption_id is not None and task.deadline is None:
            candidates = slots_ending_by(inp.now + CATCH_UP_TARGET)
        if not candidates:
            candidates = slots_ending_by(latest_end)
        if strategy.spread and latest_end is not None:
            # Spreading should not push work to the last minute: keep a day of margin if possible.
            with_margin = [s for s in candidates if s + duration <= latest_end - SAFETY_MARGIN]
            candidates = with_margin or candidates

        within_limit = [s for s in candidates
                        if load[s.date()] + task.duration_minutes <= strategy.daily_limit_minutes]
        pool = within_limit or candidates
        if not pool:
            failed.add(task.id)
            if slots_ending_by(latest_end, respect_day_limits=False):
                message = ("Your reduced study capacity on the days before its deadline leaves no room for it. "
                           "Ask for an extension, shorten the task or raise the daily limit.")
            else:
                message = _explain_failure(task, free, earliest, latest_end)
            issues.append(Issue(task.id, "conflict", message))
            continue

        chosen = min(pool, key=lambda s: (load[s.date()], s)) if strategy.spread else min(pool)
        block = Block(task.id, chosen, chosen + duration)
        placed[task.id] = block
        load[chosen.date()] += task.duration_minutes
        free = subtract(free, [(block.start, block.end + _minutes(strategy.break_minutes))])

        if overdue:
            issues.append(Issue(task.id, "warning",
                                f"The deadline ({_fmt(task.deadline)}) has already passed. Planned for "
                                f"{_fmt(block.start)}; consider asking for an extension."))
        if not within_limit and task.duration_minutes <= strategy.daily_limit_minutes:
            issues.append(Issue(task.id, "warning",
                                f"{block.start:%a %d %b} goes over the usual limit of "
                                f"{strategy.daily_limit_minutes // 60} h of study."))
        if task.is_assumption:
            issues.append(Issue(task.id, "warning",
                                "Its duration or deadline is an estimate; confirm it to make the plan reliable."))

    blocks = sorted(placed.values(), key=lambda b: b.start)
    return PlanResult(strategy, blocks, issues, scores)


def _explain_failure(task: Task, free: list[Range], earliest: datetime, latest_end: datetime | None) -> str:
    duration = _minutes(task.duration_minutes)
    after = [(max(s, earliest), e) for s, e in free if e > earliest]
    longest = max((e - s for s, e in after), default=timedelta(0))
    if longest < duration:
        return (f"No free slot of {task.duration_minutes} min is available (the longest is "
                f"{int(longest.total_seconds() // 60)} min). Split the task or free up some time.")
    return (f"There is not enough free time before its deadline ({_fmt(latest_end)}). "
            "Free up time, shorten the task or ask for an extension.")


def generate_variants(inp: PlanningInput) -> list[PlanResult]:
    """Run every strategy and keep the distinct plans (usually 3, at least 1)."""
    results, seen = [], set()
    for strategy in STRATEGIES:
        result = schedule(inp, strategy)
        fingerprint = tuple((b.task_id, b.start) for b in result.blocks)
        if fingerprint not in seen:
            seen.add(fingerprint)
            results.append(result)
    return results
