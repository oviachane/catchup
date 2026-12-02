from datetime import date, datetime, timedelta

import pytest

from core import repository as repo, seed
from core.models import PlanStatus, PlannedBlock, Task, TaskStatus
from engine import service
from engine.scheduler import STRATEGIES

NOW = datetime(2026, 12, 1, 8, 0)  # Tuesday


@pytest.fixture
def demo(conn):
    uid = seed.seed(conn, today=NOW.date())
    _, results = service.proposals(conn, uid, NOW)
    plan = service.apply_result(conn, uid, results[0], now=NOW)
    return uid, plan


def blocks_of(conn, plan):
    return repo.list_plan_blocks(conn, plan.id)


def free_spot(conn, uid, block, days_ahead=1):
    """A start time where `block` can legally move, or None."""
    for minutes in range(0, 7 * 24 * 60, 15):
        candidate = NOW + timedelta(days=days_ahead, minutes=minutes)
        if candidate != block.start and service.check_move(conn, uid, block.id, candidate, NOW).ok:
            return candidate
    return None


def movable(conn, uid, plan, days_ahead=1):
    """The first block of the plan that can be moved, and where."""
    for block in blocks_of(conn, plan):
        target = free_spot(conn, uid, block, days_ahead)
        if target:
            return block, target
    raise AssertionError("no block can be moved")


def test_apply_makes_single_active_plan(conn, demo):
    uid, plan = demo
    assert service.active_plan(conn, uid).id == plan.id
    _, results = service.proposals(conn, uid, NOW)
    second = service.apply_result(conn, uid, results[1], now=NOW)
    assert service.active_plan(conn, uid).id == second.id
    assert repo.get(conn, type(plan), plan.id).status is PlanStatus.SUPERSEDED


def test_valid_move_is_applied_and_locked(conn, demo):
    uid, plan = demo
    block, target = movable(conn, uid, plan)
    check = service.move_block(conn, uid, block.id, target, NOW)
    assert check.ok
    moved = repo.get(conn, PlannedBlock, block.id)
    assert moved.start == target and moved.locked
    assert moved.end - moved.start == block.end - block.start


def test_move_into_the_past_or_over_a_class_is_refused(conn, demo):
    uid, plan = demo
    block = blocks_of(conn, plan)[0]
    assert not service.check_move(conn, uid, block.id, NOW - timedelta(days=1), NOW).ok
    # Wednesday 10:15 is the MATH201 tutorial in the demo timetable
    check = service.check_move(conn, uid, block.id, datetime(2026, 12, 2, 10, 15), NOW)
    assert any("overlap" in e for e in check.errors)
    assert repo.get(conn, PlannedBlock, block.id).start == block.start  # unchanged


def test_move_after_deadline_is_refused(conn, demo):
    uid, plan = demo
    tasks = {t.id: t for t in repo.list_tasks(conn, uid)}
    block = next(b for b in blocks_of(conn, plan) if tasks[b.task_id].deadline)
    late = tasks[block.task_id].deadline + timedelta(days=1)
    check = service.check_move(conn, uid, block.id, late, NOW)
    assert any("deadline" in e for e in check.errors)


def test_move_before_prerequisite_is_refused(conn, demo):
    uid, plan = demo
    deps = repo.get_dependencies(conn, uid)
    blocks = {b.task_id: b for b in blocks_of(conn, plan)}
    task_id, prereq_id = next((t, p) for t, ps in deps.items() for p in ps if t in blocks and p in blocks)
    before = blocks[prereq_id].start - (blocks[task_id].end - blocks[task_id].start)
    check = service.check_move(conn, uid, blocks[task_id].id, before, NOW)
    assert not check.ok


def test_replan_keeps_locked_blocks(conn, demo):
    uid, plan = demo
    block, target = movable(conn, uid, plan, days_ahead=2)
    assert service.move_block(conn, uid, block.id, target, NOW).ok

    service.replan(conn, uid, NOW)
    new_plan = service.active_plan(conn, uid)
    assert new_plan.id != plan.id
    assert new_plan.variant_name == plan.variant_name  # same strategy
    kept = next(b for b in blocks_of(conn, new_plan) if b.task_id == block.task_id)
    assert kept.start == target and kept.locked


def test_new_task_is_unplanned_until_replan(conn, demo):
    uid, _ = demo
    task = repo.add(conn, Task(uid, "New essay", seed.TaskType.GRADED_ASSIGNMENT, 60,
                               deadline=NOW + timedelta(days=10)))
    assert task.id in {t.id for t in service.unplanned_tasks(conn, uid)}
    service.replan(conn, uid, NOW)
    assert task.id not in {t.id for t in service.unplanned_tasks(conn, uid)}


def test_done_tasks_history_is_kept_after_replan(conn, demo):
    uid, plan = demo
    first = blocks_of(conn, plan)[0]
    task = repo.get(conn, Task, first.task_id)
    task.status = TaskStatus.DONE
    repo.update(conn, task)
    later = first.end + timedelta(minutes=1)
    service.replan(conn, uid, later)
    new_blocks = blocks_of(conn, service.active_plan(conn, uid))
    assert any(b.task_id == task.id and b.start == first.start for b in new_blocks)


def test_unlock(conn, demo):
    uid, plan = demo
    block = blocks_of(conn, plan)[0]
    service.set_locked(conn, block.id, True)
    assert repo.get(conn, PlannedBlock, block.id).locked
    service.set_locked(conn, block.id, False)
    assert not repo.get(conn, PlannedBlock, block.id).locked
