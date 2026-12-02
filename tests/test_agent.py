import json
from datetime import date, datetime

import pytest

from agent.agent import DisruptionAgent, save_recovery
from agent.impact import analyse
from agent.mock_llm import MockLLM
from core import repository as repo, seed
from core.models import Disruption, RecoveryAction, TaskType

NOW = datetime(2026, 12, 2, 18, 0)  # Wednesday evening


@pytest.fixture
def uid(conn):
    return seed.seed(conn, today=NOW.date())


def user_says(text):
    return [{"role": "user", "content": text}]


# --- Impact (deterministic) --------------------------------------------------------

def test_impact_finds_missed_classes(conn, uid):
    impact = analyse(conn, uid, date(2026, 11, 30), date(2026, 12, 1), now=NOW)  # Mon-Tue
    codes = sorted({s.course_code for s in impact.missed_sessions})
    assert codes == ["CS210", "ENG220", "MATH201", "PHYS150"]


def test_impact_can_be_limited_to_courses(conn, uid):
    impact = analyse(conn, uid, date(2026, 11, 30), date(2026, 12, 1), ["MATH201"], now=NOW)
    assert {s.course_code for s in impact.missed_sessions} == {"MATH201"}


def test_impact_flags_deadline_during_period(conn, uid):
    # Week 1 Wednesday: lab report 1 due 23:59
    impact = analyse(conn, uid, date(2026, 12, 9), date(2026, 12, 9), now=NOW)
    lab = next(t for t in impact.affected_tasks if t.title.startswith("Lab report 1"))
    assert lab.id in impact.at_risk


# --- Agent with the offline mock ------------------------------------------------------

def test_agent_asks_for_dates_when_missing(conn, uid):
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step(user_says("I was sick and missed classes"))
    assert reply.kind == "questions" and reply.questions


def test_agent_proposes_recovery(conn, uid):
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step(user_says("I was sick on Monday and Tuesday"))
    assert reply.kind == "proposal"
    p = reply.proposal
    assert p.interpretation.start_date == date(2026, 11, 30)
    assert p.interpretation.end_date == date(2026, 12, 1)
    assert len(p.tasks) == len(p.impact.missed_sessions)
    assert all(t.is_assumption and t.deadline is None for t in p.tasks)
    assert any(a.kind.value == "get_materials" for a in p.actions)


def test_agent_stops_asking_after_two_rounds(conn, uid):
    conversation = user_says("I was sick") + [{"role": "assistant", "content": "Which days?"},
                                              {"role": "user", "content": "not sure"},
                                              {"role": "assistant", "content": "Which days?"},
                                              {"role": "user", "content": "really not sure"}]
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step(conversation)
    assert reply.kind == "proposal"
    assert any("assumed" in a for a in reply.proposal.interpretation.assumptions)


# --- Guardrails, with a model that misbehaves --------------------------------------------

class Scripted:
    name = "scripted"

    def __init__(self, interpretation, recovery):
        self.answers = [json.dumps(interpretation), json.dumps(recovery)]
        self.prompts = []

    def complete(self, messages, max_tokens=1000, temperature=0.2):
        self.prompts.append(messages)
        return self.answers.pop(0)


READY = {"status": "ready", "summary": "Sick", "cause": "illness", "start_date": "2026-11-30",
         "end_date": "2026-11-30", "course_codes": ["MATH201", "FAKE999"], "confirmed": [], "assumptions": []}


def test_guardrails_remove_invented_deadline_and_unknown_course(conn, uid):
    real_deadline = next(t.deadline for t in repo.list_tasks(conn, uid) if t.deadline)
    llm = Scripted(READY, {
        "tasks": [
            {"title": "Catch up MATH201", "course_code": "MATH201", "type": "lecture_catch_up",
             "duration_minutes": 9999, "deadline": "2026-12-24T12:00", "is_assumption": False},
            {"title": "Catch up MATH201", "course_code": "MATH201", "type": "lecture_catch_up"},  # duplicate
            {"title": "Mystery", "course_code": "FAKE999", "type": "weird", "duration_minutes": 30,
             "deadline": real_deadline.strftime("%Y-%m-%dT%H:%M")},
        ],
        "actions": [{"description": "Email the professor", "kind": "contact_professor", "course_code": "MATH201"}],
        "explanation": "ok"})
    p = DisruptionAgent(llm, conn, uid, NOW).step(user_says("sick monday"))
    assert p.kind == "proposal"
    first, mystery = p.proposal.tasks
    assert first.deadline is None  # invented deadline removed
    assert first.duration_minutes == 480  # clamped
    assert first.is_assumption  # always to confirm
    assert mystery.course_code is None and mystery.type is TaskType.OTHER
    assert mystery.deadline == real_deadline  # a known deadline is kept
    assert p.proposal.interpretation.course_codes == ["MATH201"]
    assert any("not confirmed" in n for n in p.proposal.notes)


def test_only_needed_data_is_sent(conn, uid):
    llm = Scripted(READY, {"tasks": [], "actions": []})
    DisruptionAgent(llm, conn, uid, NOW).step(user_says("sick monday"))
    sent = json.dumps(llm.prompts)
    user = repo.get(conn, type(repo.get_user_by_username(conn, seed.DEMO_USERNAME)), uid)
    assert user.password_hash not in sent
    assert f'"{user.username}"' not in sent


# --- Saving ---------------------------------------------------------------------------------

def test_save_recovery(conn, uid):
    reply = DisruptionAgent(MockLLM(), conn, uid, NOW).step(user_says("I was sick on Monday"))
    p = reply.proposal
    disruption = save_recovery(conn, uid, p, p.tasks[:1], p.actions, "sick monday")
    assert repo.get(conn, Disruption, disruption.id).start_date == date(2026, 11, 30)
    new = [t for t in repo.list_tasks(conn, uid) if t.disruption_id == disruption.id]
    assert len(new) == 1 and new[0].is_assumption
    assert len(repo.list_recovery_actions(conn, disruption.id)) == len(p.actions)


def test_answer_language_is_fixed_and_temperature_is_zero(conn, uid, monkeypatch):
    from core import config
    monkeypatch.setattr(config, "LLM_LANGUAGE", "French")
    llm = Scripted(READY, {"tasks": [], "actions": []})
    temperatures = []
    original = llm.complete
    def spy(messages, max_tokens=1000, temperature=0.2):
        temperatures.append(temperature)
        return original(messages, max_tokens, temperature)
    llm.complete = spy
    DisruptionAgent(llm, conn, uid, NOW).step(user_says("malade lundi"))
    systems = [p[0]["content"] for p in llm.prompts]
    assert all("in French, whatever language" in s for s in systems)
    assert all("{LANGUAGE}" not in s for s in systems)
    assert temperatures == [0.0, 0.0]
