import json
from datetime import date, datetime, time, timedelta

import pytest

from agent.agent import DisruptionAgent, save_recovery
from agent.mock_llm import MockLLM
from core import calendar, recovery, repository as repo, seed
from core.models import (AdjustmentKind, Disruption, PlanAdjustment, StudyWindow, Task, TaskType, Weekday)
from engine import service
from engine.scheduler import STRATEGIES, PlanningInput, schedule
from engine.validate import violations

NOW = datetime(2026, 12, 2, 18, 0)  # Wednesday evening
TODAY = NOW.date()


@pytest.fixture
def uid(conn):
    return seed.seed(conn, today=TODAY)


def disruption(conn, uid):
    return repo.add(conn, Disruption(uid, "test", TODAY, TODAY))


# --- Calendar expansion ------------------------------------------------------------------

def test_unavailable_whole_day_covers_study_hours_only(conn, uid):
    d = disruption(conn, uid)
    saturday = date(2026, 12, 5)
    repo.add(conn, PlanAdjustment(uid, d.id, AdjustmentKind.UNAVAILABLE, saturday, saturday, note="Away"))
    events = [e for e in calendar.events_between(conn, uid, saturday, saturday) if e.source == "adjustment"]
    assert [(e.start.time(), e.end.time()) for e in events] == [(time(14), time(19))]  # demo Saturday hours


def test_study_window_blocks_the_rest_of_the_study_hours(conn, uid):
    d = disruption(conn, uid)
    thursday = date(2026, 12, 3)
    repo.add(conn, PlanAdjustment(uid, d.id, AdjustmentKind.STUDY_WINDOW, thursday, thursday, time(8), time(12)))
    blocked = [(e.start.time(), e.end.time()) for e in calendar.events_between(conn, uid, thursday, thursday)
               if e.source == "adjustment"]
    assert blocked == [(time(12), time(20))]


def test_capacity_gives_daily_limits_and_closing_ends_everything(conn, uid):
    d = disruption(conn, uid)
    repo.add(conn, PlanAdjustment(uid, d.id, AdjustmentKind.CAPACITY, TODAY, TODAY + timedelta(days=1), minutes=120))
    repo.add(conn, PlanAdjustment(uid, d.id, AdjustmentKind.CAPACITY, TODAY, TODAY, minutes=60))
    assert calendar.daily_limits(conn, uid) == {TODAY: 60, TODAY + timedelta(days=1): 120}
    recovery.resolve(conn, d.id)
    assert calendar.daily_limits(conn, uid) == {}


# --- Engine ------------------------------------------------------------------------------

def _input(tasks, limits):
    monday = datetime(2026, 11, 30, 8)
    windows = [StudyWindow(1, Weekday(i), time(9), time(17)) for i in range(7)]
    return PlanningInput(monday, monday + timedelta(days=7), tasks, {}, windows, [], [], limits)


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.key)
def test_engine_respects_daily_limits(strategy):
    tasks = [Task(1, f"t{i}", TaskType.READING, 60, id=i + 1) for i in range(6)]
    limits = {date(2026, 11, 30): 60, date(2026, 12, 1): 0}
    inp = _input(tasks, limits)
    r = schedule(inp, strategy)
    load = r.minutes_per_day()
    assert load.get(date(2026, 11, 30), 0) <= 60 and date(2026, 12, 1) not in load
    assert violations(inp, r) == []


def test_capacity_conflict_is_explained():
    task = Task(1, "essay", TaskType.GRADED_ASSIGNMENT, 120, deadline=datetime(2026, 11, 30, 17), id=1)
    r = schedule(_input([task], {date(2026, 11, 30): 60}), STRATEGIES[0])
    assert "reduced study capacity" in r.conflicts[0].message


# --- Agent guardrails ---------------------------------------------------------------------

class Scripted:
    name = "scripted"

    def __init__(self, adjustments):
        self.answers = [json.dumps({"status": "ready", "summary": "s", "cause": "illness",
                                    "start_date": "2026-12-01", "end_date": "2026-12-02", "course_codes": [],
                                    "confirmed": [], "assumptions": [], "adjustments": adjustments}),
                        json.dumps({"tasks": [], "actions": []})]

    def complete(self, messages, max_tokens=1000, temperature=0.0):
        return self.answers.pop(0)


def test_guardrails_on_adjustments(conn, uid):
    task = next(t for t in repo.list_tasks(conn, uid, include_done=False) if t.deadline)
    llm = Scripted([
        {"type": "capacity", "start_date": "2026-12-02", "end_date": "2026-12-04", "max_hours_per_day": 2},
        {"type": "capacity", "start_date": "2026-12-02"},  # no hours -> ignored
        {"type": "unavailable", "start_date": "2026-11-01", "end_date": "2026-11-02"},  # over -> ignored
        {"type": "unavailable", "start_date": "2026-12-05", "end_date": "2027-06-01"},  # too long -> ignored
        {"type": "study_window", "start_date": "2026-12-03", "start_time": "14:00", "end_time": "10:00"},  # bad
        {"type": "prioritize", "course_code": "CS210"},
        {"type": "prioritize", "course_code": "NOPE"},  # unknown -> ignored
        {"type": "deadline_change", "task_id": str(task.id), "new_deadline": "2026-12-20T18:00",
         "source": "the professor extended it"},
        {"type": "deadline_change", "task_id": task.id, "new_deadline": "2026-11-01T18:00"},  # past -> ignored
        {"type": "duration_change", "task_id": 999999, "duration_minutes": 60},  # unknown task -> ignored
        {"type": "delete_everything"},  # unsupported -> ignored
    ])
    p = DisruptionAgent(llm, conn, uid, NOW).step([{"role": "user", "content": "..."}]).proposal
    assert [a.kind for a in p.adjustments] == ["capacity", "prioritize", "deadline_change"]
    assert p.adjustments[0].minutes == 120
    assert p.adjustments[0].description == "Study at most 2 h per day from Wed 02 Dec to Fri 04 Dec"
    assert len([n for n in p.notes if n.startswith("Ignored")]) == 8


def test_confirmed_adjustments_are_applied(conn, uid):
    task = next(t for t in repo.list_tasks(conn, uid, include_done=False) if t.deadline)
    llm = Scripted([
        {"type": "capacity", "start_date": "2026-12-03", "end_date": "2026-12-04", "max_hours_per_day": 1},
        {"type": "prioritize", "course_code": "CS210"},
        {"type": "deadline_change", "task_id": task.id, "new_deadline": "2026-12-20T18:00", "source": "extended"},
        {"type": "duration_change", "task_id": task.id, "duration_minutes": 200},
    ])
    p = DisruptionAgent(llm, conn, uid, NOW).step([{"role": "user", "content": "..."}]).proposal
    save_recovery(conn, uid, p, [], [], "still sick", p.adjustments)

    updated = repo.get(conn, Task, task.id)
    assert updated.deadline == datetime(2026, 12, 20, 18) and updated.duration_minutes == 200
    assert "extended" in updated.notes
    cs210 = repo.list_where(conn, type(repo.list_courses(conn, uid)[0]), user_id=uid, code="CS210")[0]
    assert all(t.priority_override for t in repo.list_tasks(conn, uid, include_done=False) if t.course_id == cs210.id)

    inp, results = service.proposals(conn, uid, NOW)
    assert inp.day_limits == {date(2026, 12, 3): 60, date(2026, 12, 4): 60}
    for r in results:
        assert violations(inp, r) == []
        load = r.minutes_per_day()
        assert load.get(date(2026, 12, 3), 0) <= 60 and load.get(date(2026, 12, 4), 0) <= 60


# --- Mock --------------------------------------------------------------------------------

def test_mock_asks_for_hours_when_still_sick(conn, uid):
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step(
        [{"role": "user", "content": "I was sick yesterday and I'm still sick"}])
    assert reply.kind == "questions" and "hours" in reply.questions[0]


def test_mock_light_days_end_to_end(conn, uid):
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step([{"role": "user", "content":
        "I was sick yesterday and I'm still sick, I can only study 2 hours a day until Friday"}])
    p = reply.proposal
    assert [(a.kind, a.minutes, a.end_date) for a in p.adjustments] == [("capacity", 120, date(2026, 12, 4))]
    save_recovery(conn, uid, p, p.tasks, p.actions, "still sick", p.adjustments)
    inp, results = service.proposals(conn, uid, NOW)
    assert all(not violations(inp, r) for r in results)


def test_missed_period_never_extends_into_the_future(conn, uid):
    """Regression: 'sick Monday, light days after' must not count Tue-Wed classes as missed."""
    llm = Scripted([{"type": "study_window", "start_date": "2026-12-03", "end_date": "2026-12-04",
                     "start_time": "08:00", "end_time": "19:00"}])
    first = json.loads(llm.answers[0])
    first.update(start_date="2026-11-30", end_date="2026-12-04")  # the model merged both periods
    llm.answers[0] = json.dumps(first)
    p = DisruptionAgent(llm, conn, uid, NOW).step([{"role": "user", "content": "..."}]).proposal
    assert (p.interpretation.start_date, p.interpretation.end_date) == (date(2026, 11, 30), TODAY)
    assert all(s.start.date() <= TODAY for s in p.impact.missed_sessions)
    assert any("handled as schedule changes" in a for a in p.interpretation.assumptions)
    assert [a.kind for a in p.adjustments] == ["study_window"]


# --- Trade-offs shown before confirming ----------------------------------------------------

def _change(uid, kind, start, end, minutes=None):
    return PlanAdjustment(uid, 0, kind, start, end, minutes=minutes)


def test_tradeoffs_report_a_contradiction_with_a_deadline(conn, uid):
    # Lab report 1 (180 min) is due Wed 9 Dec 23:59: no study at all until then makes it impossible.
    now = datetime(2026, 12, 2, 8, 0)
    changes = [_change(uid, AdjustmentKind.CAPACITY, date(2026, 12, 2), date(2026, 12, 9), minutes=0)]
    messages = service.tradeoffs(conn, uid, changes, now=now)
    assert any("Lab report 1" in m and "can no longer be finished" in m for m in messages)
    assert repo.active_adjustments(conn, uid) == []  # simulation only: nothing saved


def test_tradeoffs_report_heavier_days_after_light_days(conn, uid):
    now = datetime(2026, 12, 7, 8, 0)  # Monday of week 1, many deadlines this week
    changes = [_change(uid, AdjustmentKind.CAPACITY, date(2026, 12, 7), date(2026, 12, 8), minutes=0)]
    messages = service.tradeoffs(conn, uid, changes, now=now)
    assert messages  # either deadlines become impossible or later days get heavier


def test_tradeoffs_silent_when_limits_fit(conn, uid):
    far = date(2027, 1, 20)  # after every deadline of the dataset
    changes = [_change(uid, AdjustmentKind.CAPACITY, far, far, minutes=60)]
    assert service.tradeoffs(conn, uid, changes, now=datetime(2026, 12, 2, 8)) == []


def test_lightest_capacity_is_the_smallest_limit_that_keeps_deadlines(conn, uid):
    now = datetime(2026, 12, 2, 8, 0)
    changes = [_change(uid, AdjustmentKind.CAPACITY, date(2026, 12, 2), date(2026, 12, 9), minutes=0)]
    assert service.simulate_changes(conn, uid, changes, now=now).impossible

    minutes = service.lightest_capacity(conn, uid, changes, 0, now=now)
    assert minutes is not None and minutes > 0 and minutes % 30 == 0
    fixed = [_change(uid, AdjustmentKind.CAPACITY, date(2026, 12, 2), date(2026, 12, 9), minutes=minutes)]
    assert not service.simulate_changes(conn, uid, fixed, now=now).impossible
    lower = [_change(uid, AdjustmentKind.CAPACITY, date(2026, 12, 2), date(2026, 12, 9), minutes=minutes - 30)]
    assert service.simulate_changes(conn, uid, lower, now=now).impossible


def test_review_offers_limit_and_extension_reminder(db_path_ui):
    """UI: a too-strict limit shows the lightest limit, a one-click fix and extension reminders."""
    at, conn, uid = db_path_ui
    assert any(b.label.startswith("Use ") and b.label.endswith(" h/day") for b in at.button)
    assert any("Ask for an extension" in c.value for c in at.caption)
    use = next(b for b in at.button if b.label.startswith("Use "))
    suggested = float(use.label.split()[1])
    use.click()
    at.run(timeout=60)
    assert at.number_input(key="adj_hours_0").value == suggested
    assert any("These changes fit" in s.value for s in at.success) or not any(
        b.label.startswith("Use ") for b in at.button)


@pytest.fixture
def db_path_ui(tmp_path, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from app import ui
    from core import config, db

    path = tmp_path / "ui.db"
    monkeypatch.setattr(config, "DATABASE_PATH", path)
    ui.get_conn.clear()
    conn = db.connect(path)
    uid = seed.seed(conn, today=date.today())
    # Scripted model: sick today, and no study at all for the next 10 days.
    today = date.today()
    answers = [json.dumps({"status": "ready", "summary": "sick", "cause": "illness", "start_date": today.isoformat(),
                           "end_date": today.isoformat(), "course_codes": [], "confirmed": [], "assumptions": [],
                           "adjustments": [{"type": "capacity", "start_date": today.isoformat(),
                                            "end_date": (today + timedelta(days=10)).isoformat(),
                                            "max_hours_per_day": 0}]}),
               json.dumps({"tasks": [], "actions": []})]

    # The app uses the mock (forced by conftest); only its answers are replaced, so nothing leaks.
    monkeypatch.setattr(MockLLM, "complete", lambda self, messages, max_tokens=1000, temperature=0.0: answers.pop(0))

    root = Path(__file__).resolve().parent.parent
    at = AppTest.from_string(f"import sys\nsys.path.insert(0, {str(root)!r})\nfrom app.views import disruption\n"
                             "disruption.render()")
    at.session_state.user_id = uid
    at.run(timeout=60)
    at.chat_input[0].set_value("I'm sick and can't study for 10 days")
    at.run(timeout=60)
    assert not at.exception, at.exception
    yield at, conn, uid
    ui.get_conn.clear()


def test_extension_reminders_are_saved_on_confirm(db_path_ui):
    from core.models import ActionKind, Disruption

    at, conn, uid = db_path_ui
    next(b for b in at.button if b.label == "Confirm and plan my recovery").click()
    at.run(timeout=60)
    [d] = repo.list_where(conn, Disruption, user_id=uid)
    actions = repo.list_recovery_actions(conn, d.id)
    assert actions and all(a.kind is ActionKind.REQUEST_EXTENSION for a in actions)
    assert all("Ask for an extension" in a.description for a in actions)
