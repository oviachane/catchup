"""Deterministic impact analysis of a disruption (no AI).

Given the affected period (and optionally the affected courses), find in the
student's own data:
- the classes they missed;
- the exams that fell in the period;
- the pending tasks that are affected (due during or just after the period,
  or planned during it);
- among those, the deadlines at risk (not enough free time left before them).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from core import calendar
from core import repository as repo
from core.models import Task
from engine import service
from engine.slots import free_ranges

AFTER_PERIOD = timedelta(days=3)  # deadlines this close after the period count as affected


@dataclass(frozen=True)
class MissedSession:
    course_code: str
    title: str
    kind: str
    start: datetime
    end: datetime


@dataclass
class Impact:
    start_date: date
    end_date: date
    missed_sessions: list[MissedSession] = field(default_factory=list)
    missed_exams: list[calendar.Event] = field(default_factory=list)
    affected_tasks: list[Task] = field(default_factory=list)
    at_risk: dict[int, str] = field(default_factory=dict)  # task id -> reason


def free_minutes_between(conn: sqlite3.Connection, user_id: int, start: datetime, end: datetime) -> int:
    if end <= start:
        return 0
    windows = repo.list_study_windows(conn, user_id)
    busy = [(e.start, e.end) for e in calendar.events_between(conn, user_id, start.date(), end.date())]
    return sum(int((e - s).total_seconds() // 60) for s, e in free_ranges(windows, busy, start, end))


def analyse(conn: sqlite3.Connection, user_id: int, start_date: date, end_date: date,
            course_codes: list[str] | None = None, now: datetime | None = None) -> Impact:
    now = now or datetime.now()
    if end_date < start_date:
        start_date, end_date = end_date, start_date
    codes = {c.upper() for c in course_codes or []}
    impact = Impact(start_date, end_date)

    for e in calendar.events_between(conn, user_id, start_date, end_date):
        if codes and e.course_code not in codes:
            continue
        if e.source == "session":
            impact.missed_sessions.append(MissedSession(e.course_code, e.title, e.kind, e.start, e.end))
        elif e.kind == "exam":
            impact.missed_exams.append(e)

    period_start = datetime.combine(start_date, time.min)
    period_end = datetime.combine(end_date, time.max)
    plan = service.active_plan(conn, user_id)
    planned_in_period = {b.task_id for b in repo.list_plan_blocks(conn, plan.id)
                         if period_start <= b.start <= period_end} if plan else set()
    courses = {c.id: c.code for c in repo.list_courses(conn, user_id)}

    for task in repo.list_tasks(conn, user_id, include_done=False):
        if codes and courses.get(task.course_id) not in codes and task.id not in planned_in_period:
            continue
        due_soon = task.deadline is not None and period_start <= task.deadline <= period_end + AFTER_PERIOD
        if due_soon or task.id in planned_in_period:
            impact.affected_tasks.append(task)

    # A deadline is at risk if the free time from the end of the period is not enough.
    resume = max(now, datetime.combine(end_date + timedelta(days=1), time.min))
    for task in impact.affected_tasks:
        if task.deadline is None:
            continue
        if task.deadline <= resume:
            impact.at_risk[task.id] = "Its deadline falls during the disruption."
            continue
        free = free_minutes_between(conn, user_id, resume, task.deadline)
        if free < task.duration_minutes:
            impact.at_risk[task.id] = (f"Only {free} min of free study time left before the deadline "
                                       f"for {task.duration_minutes} min of work.")
    return impact
