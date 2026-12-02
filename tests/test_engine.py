import time as clock
from datetime import date, datetime, time, timedelta

import pytest

from core import seed
from core.calendar import Event
from core.models import StudyWindow, Task, TaskType, Weekday
from engine import priority
from engine.scheduler import STRATEGIES, Block, PlanningInput, generate_variants, schedule
from engine.service import build_input, save_plan
from engine.slots import free_ranges, round_up, subtract
from engine.validate import violations
from core import repository as repo

MON = datetime(2026, 11, 30, 8, 0)  # a Monday
DEADLINES, BALANCED, INTENSIVE = STRATEGIES


def dt(day_offset: int, hour: int, minute: int = 0) -> datetime:
    return MON.replace(hour=hour, minute=minute) + timedelta(days=day_offset)


def windows(start=9, end=17, days=range(7)):
    return [StudyWindow(1, Weekday(d), time(start), time(end)) for d in days]


_next_id = iter(range(1, 10_000))


def task(title="t", minutes=60, deadline=None, kind=TaskType.GRADED_ASSIGNMENT, **kw):
    return Task(user_id=1, title=title, type=kind, duration_minutes=minutes, deadline=deadline,
                id=next(_next_id), **kw)


def make_input(tasks, deps=None, events=None, locked=None, study=None, now=MON, days=14):
    return PlanningInput(now=now, horizon_end=now + timedelta(days=days), tasks=tasks,
                         dependencies=deps or {}, study_windows=study or windows(),
                         events=events or [], locked=locked or [])


def check_all_strategies(inp):
    results = [schedule(inp, s) for s in STRATEGIES]
    for r in results:
        assert violations(inp, r) == [], r.strategy.name
    return results


# --- Free time ----------------------------------------------------------------

def test_round_up():
    assert round_up(datetime(2026, 1, 1, 12, 7)) == datetime(2026, 1, 1, 12, 15)
    assert round_up(datetime(2026, 1, 1, 12, 15)) == datetime(2026, 1, 1, 12, 15)
    assert round_up(datetime(2026, 1, 1, 12, 15, 30)) == datetime(2026, 1, 1, 12, 30)


def test_subtract():
    free = [(dt(0, 9), dt(0, 17))]
    assert subtract(free, [(dt(0, 10), dt(0, 12)), (dt(0, 16), dt(0, 18))]) == [
        (dt(0, 9), dt(0, 10)), (dt(0, 12), dt(0, 16))]


def test_free_ranges_remove_busy_time_and_start_now():
    now = dt(0, 9, 10)
    ranges = free_ranges(windows(days=[0]), [(dt(0, 12), dt(0, 13))], now, now + timedelta(days=1))
    assert ranges == [(dt(0, 9, 15), dt(0, 12)), (dt(0, 13), dt(0, 17))]


# --- Priority -------------------------------------------------------------------

def test_urgency_grows_as_deadline_approaches():
    far, near = task(deadline=MON + timedelta(days=20)), task(deadline=MON + timedelta(days=1))
    late = task(deadline=MON - timedelta(hours=1))
    assert priority.urgency(far, MON) == 0
    assert 0 < priority.urgency(near, MON) <= 100
    assert priority.urgency(late, MON) == priority.OVERDUE_URGENCY


def test_prerequisite_inherits_dependent_score_and_deadline():
    prereq = task("reading", kind=TaskType.EXERCISE)
    exam = task("revision", 120, deadline=dt(4, 18), kind=TaskType.EXAM_REVISION)
    deps = {exam.id: {prereq.id}}
    scores = priority.scores([prereq, exam], deps, MON)
    assert scores[prereq.id] == scores[exam.id]
    assert priority.effective_deadlines([prereq, exam], deps)[prereq.id] == dt(4, 16)


# --- Hard constraints -----------------------------------------------------------

def test_never_overlaps_classes_or_commitments():
    events = [Event("Lecture", dt(0, 9), dt(0, 12), "lecture"), Event("Job", dt(0, 13), dt(0, 17), "job")]
    t = task(minutes=90, deadline=dt(1, 17))
    for r in check_all_strategies(make_input([t], events=events)):
        assert r.blocks[0].start >= dt(1, 9)  # Monday is full


def test_dependencies_are_respected():
    a, b, c = task("a", 120), task("b", 60), task("c", 60, deadline=dt(0, 17))
    deps = {b.id: {a.id}, c.id: {b.id}}
    for r in check_all_strategies(make_input([c, b, a], deps)):
        order = [blk.task_id for blk in r.blocks]
        assert order == [a.id, b.id, c.id]


def test_task_too_long_for_any_slot_is_a_conflict():
    t = task(minutes=10 * 60)
    r = schedule(make_input([t]), DEADLINES)
    assert r.blocks == []
    assert "No free slot of 600 min" in r.conflicts[0].message


def test_impossible_deadline_is_reported_not_moved():
    t = task(minutes=240, deadline=dt(0, 11))  # only 2 h before the deadline
    r = schedule(make_input([t]), DEADLINES)
    assert r.blocks == []
    assert "not enough free time before its deadline" in r.conflicts[0].message


def test_dependent_of_failed_task_is_a_conflict():
    impossible = task("a", minutes=10 * 60)
    after = task("b", 60)
    r = schedule(make_input([impossible, after], {after.id: {impossible.id}}), DEADLINES)
    assert {i.task_id for i in r.conflicts} == {impossible.id, after.id}


def test_overdue_task_is_planned_with_a_warning():
    t = task(deadline=MON - timedelta(days=1))
    r = schedule(make_input([t]), DEADLINES)
    assert len(r.blocks) == 1
    assert "already passed" in r.warnings[0].message
    assert violations(make_input([t]), r) == []


def test_estimated_task_gets_a_warning():
    r = schedule(make_input([task(is_assumption=True)]), DEADLINES)
    assert "estimate" in r.warnings[0].message


def test_locked_blocks_are_kept_and_avoided():
    pinned, other = task("pinned"), task("other", 60, deadline=dt(0, 11))
    lock = Block(pinned.id, dt(0, 9), dt(0, 10), locked=True)
    inp = make_input([pinned, other], locked=[lock])
    for r in check_all_strategies(inp):
        assert lock in r.blocks
        other_block = next(b for b in r.blocks if b.task_id == other.id)
        assert other_block.start >= dt(0, 10)


# --- Strategies -------------------------------------------------------------------

def _many_tasks():
    return [task(f"t{i}", 120, deadline=dt(6, 17)) for i in range(8)]


def test_balanced_spreads_load_more_than_deadlines_first():
    inp = make_input(_many_tasks())
    eager, balanced = schedule(inp, DEADLINES), schedule(inp, BALANCED)
    assert max(balanced.minutes_per_day().values()) < max(eager.minutes_per_day().values())
    assert len(balanced.minutes_per_day()) > len(eager.minutes_per_day())


def test_priority_strategy_does_important_work_first():
    exercise = task("exercise", kind=TaskType.EXERCISE, deadline=dt(1, 17))
    exam = task("exam revision", kind=TaskType.EXAM_REVISION, deadline=dt(5, 17))
    first = lambda r: r.blocks[0].task_id
    assert first(schedule(make_input([exercise, exam]), DEADLINES)) == exercise.id
    assert first(schedule(make_input([exercise, exam]), INTENSIVE)) == exam.id


def test_daily_limit_is_preferred():
    tasks = [task(f"t{i}", 120, deadline=dt(3, 17)) for i in range(3)]
    r = schedule(make_input(tasks), BALANCED)  # 4 h/day limit
    assert max(r.minutes_per_day().values()) <= BALANCED.daily_limit_minutes
    assert not r.warnings


def test_variants_are_distinct():
    results = generate_variants(make_input(_many_tasks()))
    assert 2 <= len(results) <= 3
    fingerprints = {tuple((b.task_id, b.start) for b in r.blocks) for r in results}
    assert len(fingerprints) == len(results)


# --- Real dataset -------------------------------------------------------------------

@pytest.mark.parametrize("today", [date(2026, 11, 30), date(2026, 12, 3)])
def test_demo_dataset_plans_are_valid_and_fast(conn, today):
    uid = seed.seed(conn, today=today)
    inp = build_input(conn, uid, now=datetime.combine(today, time(8, 0)))
    started = clock.perf_counter()
    results = generate_variants(inp)
    assert clock.perf_counter() - started < 30  # NFR performance
    assert len(results) >= 2
    for r in results:
        assert violations(inp, r) == [], r.strategy.name
        planned = {b.task_id for b in r.blocks}
        assert planned | {i.task_id for i in r.conflicts} == {t.id for t in inp.tasks}


def test_save_plan(conn):
    uid = seed.seed(conn, today=date(2026, 11, 30))
    inp = build_input(conn, uid, now=datetime(2026, 11, 30, 8))
    result = schedule(inp, DEADLINES)
    plan = save_plan(conn, uid, result)
    assert plan.variant_name == "Deadlines first"
    assert len(repo.list_plan_blocks(conn, plan.id)) == len(result.blocks)


def test_catch_up_tasks_without_deadline_are_not_left_for_last():
    later = [task(f"t{i}", 60, deadline=dt(12, 17)) for i in range(5)]
    catch_up = task("catch up lecture", 90, kind=TaskType.LECTURE_CATCH_UP, disruption_id=1)
    r = schedule(make_input(later + [catch_up]), DEADLINES)
    assert r.blocks[0].task_id == catch_up.id


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.key)
def test_catch_up_tasks_are_placed_within_a_week_by_every_strategy(strategy):
    later = [task(f"t{i}", 120, deadline=dt(13, 17), kind=TaskType.EXAM_REVISION) for i in range(6)]
    catch_up = task("catch up lecture", 90, kind=TaskType.LECTURE_CATCH_UP, disruption_id=1)
    r = schedule(make_input(later + [catch_up], days=14), strategy)
    block = next(b for b in r.blocks if b.task_id == catch_up.id)
    assert block.end <= MON + timedelta(days=7)
