from datetime import datetime, time, timedelta

import pytest

from agent.agent import DisruptionAgent, save_recovery
from agent.mock_llm import MockLLM
from core import recovery, repository as repo, seed
from core.models import (CommitmentKind, DisruptionStatus, FixedCommitment, PlannedBlock, Task, TaskStatus,
                         Weekday)
from engine import service
from engine.validate import violations

NOW = datetime(2026, 12, 1, 8, 0)  # Tuesday morning


@pytest.fixture
def planned(conn):
    uid = seed.seed(conn, today=NOW.date())
    _, results = service.proposals(conn, uid, NOW)
    plan = service.apply_result(conn, uid, results[0], now=NOW)
    return uid, plan


def first_day_blocks(conn, plan):
    blocks = repo.list_plan_blocks(conn, plan.id)
    return [b for b in blocks if b.start.date() == blocks[0].start.date()]


# --- Check-in on past blocks ---------------------------------------------------------------

def test_blocks_to_review_are_past_and_unfinished(conn, planned):
    uid, plan = planned
    assert service.blocks_to_review(conn, uid, NOW) == []
    evening = NOW.replace(hour=23)
    past = service.blocks_to_review(conn, uid, evening)
    assert past and all(b.end <= evening for b in past)


def test_report_done(conn, planned):
    uid, plan = planned
    block = first_day_blocks(conn, plan)[0]
    service.report_progress(conn, block.id, "done")
    assert repo.get(conn, Task, block.task_id).status is TaskStatus.DONE
    assert repo.get(conn, PlannedBlock, block.id) is not None  # kept as history
    assert block.id not in {b.id for b in service.blocks_to_review(conn, uid, NOW.replace(hour=23))}


def test_report_not_done_then_replan_places_the_task_again(conn, planned):
    uid, plan = planned
    block = first_day_blocks(conn, plan)[0]
    service.report_progress(conn, block.id, "not_done")
    assert block.task_id in {t.id for t in service.unplanned_tasks(conn, uid)}

    later = block.end + timedelta(hours=1)
    service.replan(conn, uid, later)
    new_block = next(b for b in repo.list_plan_blocks(conn, service.active_plan(conn, uid).id)
                     if b.task_id == block.task_id)
    assert new_block.start >= later


def test_report_partial_keeps_remaining_time(conn, planned):
    uid, plan = planned
    block = first_day_blocks(conn, plan)[0]
    service.report_progress(conn, block.id, "partial", 30)
    task = repo.get(conn, Task, block.task_id)
    assert task.duration_minutes == 30 and task.status is TaskStatus.IN_PROGRESS
    with pytest.raises(ValueError):
        service.report_progress(conn, first_day_blocks(conn, plan)[0].id, "partial", 5)


# --- Availability changes ---------------------------------------------------------------------

def test_new_commitment_creates_conflict_and_replan_fixes_it(conn, planned):
    uid, plan = planned
    block = next(b for b in repo.list_plan_blocks(conn, plan.id) if b.start > NOW + timedelta(days=1))
    service.set_locked(conn, block.id, True)  # even a locked block must move
    repo.add(conn, FixedCommitment(uid, "Doctor", CommitmentKind.OTHER, block.start.time(), block.end.time(),
                                   date=block.start.date()))
    assert [b.id for b, _ in service.plan_conflicts(conn, uid, NOW)] == [block.id]

    result = service.replan(conn, uid, NOW)
    assert service.plan_conflicts(conn, uid, NOW) == []
    assert violations(service.build_input(conn, uid, NOW, service.locked_blocks(conn, uid, NOW)), result) == []


def test_reduced_availability_is_reported_not_hidden(conn, planned):
    uid, _ = planned
    for day in Weekday:  # a job every afternoon and evening
        repo.add(conn, FixedCommitment(uid, "Extra job", CommitmentKind.JOB, time(12), time(22), weekday=day))
    result = service.replan(conn, uid, NOW)
    planned_ids = {b.task_id for b in result.blocks}
    pending = {t.id for t in repo.list_tasks(conn, uid, include_done=False)}
    assert pending == planned_ids | {i.task_id for i in result.conflicts}
    assert result.conflicts  # not everything fits any more, and it is said


# --- Recovery checklist -------------------------------------------------------------------------

def test_checklist_progress_and_resolve(conn):
    uid = seed.seed(conn, today=NOW.date())
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step([{"role": "user", "content": "sick monday"}])
    p = reply.proposal
    disruption = save_recovery(conn, uid, p, p.tasks, p.actions, "sick monday")

    [cl] = recovery.open_checklists(conn, uid)
    assert cl.total == len(p.tasks) + len(p.actions) and cl.done == 0
    for t in cl.tasks:
        t.status = TaskStatus.DONE
        repo.update(conn, t)
    for a in cl.actions:
        recovery.set_action_done(conn, a.id, True)
    [cl] = recovery.open_checklists(conn, uid)
    assert cl.complete

    recovery.resolve(conn, disruption.id)
    assert recovery.open_checklists(conn, uid) == []
    assert repo.get(conn, type(disruption), disruption.id).status is DisruptionStatus.RESOLVED


def test_delete_disruption_removes_everything_it_created(conn):
    from core.models import AdjustmentKind, PlanAdjustment
    uid = seed.seed(conn, today=NOW.date())
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step([{"role": "user", "content": "sick monday"}])
    p = reply.proposal
    d = save_recovery(conn, uid, p, p.tasks, p.actions, "sick monday")
    repo.add(conn, PlanAdjustment(uid, d.id, AdjustmentKind.CAPACITY, NOW.date(), NOW.date(), minutes=60))
    _, results = service.proposals(conn, uid, NOW)
    plan = service.apply_result(conn, uid, results[0], disruption_id=d.id, now=NOW)
    before = len(repo.list_tasks(conn, uid))

    recovery.delete_disruption(conn, d.id)
    assert len(repo.list_tasks(conn, uid)) == before - len(p.tasks)
    assert not any(t.disruption_id for t in repo.list_tasks(conn, uid))
    assert recovery.open_checklists(conn, uid) == [] and repo.active_adjustments(conn, uid) == []
    assert service.active_plan(conn, uid).id == plan.id  # the plan is kept
