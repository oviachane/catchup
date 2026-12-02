"""Disruption agent: conversation -> interpretation -> impact -> recovery proposal.

    step(conversation)
      1. LLM "interpret": period, courses, confirmed facts / assumptions,
         or clarification questions;
      2. deterministic impact analysis (agent/impact.py);
      3. LLM "recovery": catch-up tasks and actions;
      4. guardrails: drop invented deadlines, unknown courses, bad values.

Nothing is saved until the student confirms (`save_recovery`).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from agent import prompts
from agent.impact import Impact, analyse
from agent.llm import LLMClient, LLMError, Message, complete_json
from core import config
from core import repository as repo
from core.models import (ActionKind, AdjustmentKind, Disruption, PlanAdjustment, RecoveryAction, Task,
                         TaskStatus, TaskType)
from core.rules import base_priority

MAX_CLARIFICATION_ROUNDS = 2  # after that, continue with explicit assumptions
MIN_DURATION, MAX_DURATION = 15, 480
MAX_ADJUSTMENT_DAYS = 60  # an adjustment cannot reach further than this
ADJUSTMENT_TYPES = ("capacity", "unavailable", "study_window", "prioritize", "deadline_change", "duration_change")
PRIORITY_BOOST = 50


@dataclass
class Interpretation:
    summary: str
    cause: str
    start_date: date
    end_date: date
    course_codes: list[str]
    confirmed: list[str]
    assumptions: list[str]


@dataclass
class ProposedTask:
    title: str
    course_code: str | None
    type: TaskType
    duration_minutes: int
    deadline: datetime | None
    is_assumption: bool
    reason: str


@dataclass
class ProposedAction:
    description: str
    kind: ActionKind
    course_code: str | None
    deadline: datetime | None


@dataclass
class ProposedAdjustment:
    """A change to the schedule the student asked for, checked by the program.

    `description` is written by the program (not the model) so the student
    always reads exactly what will be applied.
    """
    kind: str  # one of ADJUSTMENT_TYPES
    description: str
    start_date: date | None = None
    end_date: date | None = None
    start_time: time | None = None
    end_time: time | None = None
    minutes: int | None = None  # capacity: per day; duration_change: new duration
    course_code: str | None = None
    task_id: int | None = None
    new_deadline: datetime | None = None
    source: str = ""


@dataclass
class Proposal:
    interpretation: Interpretation
    impact: Impact
    tasks: list[ProposedTask]
    actions: list[ProposedAction]
    explanation: str
    notes: list[str] = field(default_factory=list)  # what the guardrails changed
    adjustments: list[ProposedAdjustment] = field(default_factory=list)


@dataclass
class AgentReply:
    kind: str  # "questions" or "proposal"
    questions: list[str] = field(default_factory=list)
    proposal: Proposal | None = None


def _context_block(data: dict) -> str:
    return f"<context>\n{json.dumps(data, ensure_ascii=False, indent=1, default=str)}\n</context>"


def _parse_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _parse_datetime(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _parse_time(value) -> time | None:
    try:
        return time.fromisoformat(str(value)[:5]) if value else None
    except ValueError:
        return None


def _span(start: date, end: date) -> str:
    return f"on {start:%a %d %b}" if start == end else f"from {start:%a %d %b} to {end:%a %d %b}"


class DisruptionAgent:
    def __init__(self, llm: LLMClient, conn: sqlite3.Connection, user_id: int, now: datetime | None = None):
        self.llm, self.conn, self.user_id = llm, conn, user_id
        self.now = now or datetime.now()
        self.courses = {c.code: c for c in repo.list_courses(conn, user_id)}

    # --- Step 1: understand ------------------------------------------------------

    def interpret(self, conversation: list[Message]) -> dict:
        context = {
            "today": self.now.strftime("%A %Y-%m-%d %H:%M"),
            "courses": [{"code": c.code, "name": c.name} for c in self.courses.values()],
            "pending_tasks": [{"id": t.id, "title": t.title, "course_code": self._code(t.course_id),
                               "deadline": t.deadline.strftime("%Y-%m-%dT%H:%M") if t.deadline else None,
                               "duration_minutes": t.duration_minutes}
                              for t in repo.list_tasks(self.conn, self.user_id, include_done=False)],
        }
        messages = [{"role": "system", "content": prompts.with_language(prompts.INTERPRET, config.LLM_LANGUAGE)},
                    {"role": "user", "content": _context_block(context)},
                    *conversation]
        return complete_json(self.llm, messages, max_tokens=600)

    def step(self, conversation: list[Message]) -> AgentReply:
        """Answer the latest student message: either ask questions or propose a recovery."""
        raw = self.interpret(conversation)
        rounds = sum(1 for m in conversation if m["role"] == "assistant")
        start, end = _parse_date(raw.get("start_date")), _parse_date(raw.get("end_date"))

        if (raw.get("status") == "need_info" or start is None) and rounds < MAX_CLARIFICATION_ROUNDS:
            questions = [str(q) for q in raw.get("questions") or []][:2] or [
                "Which days were affected (for example: “Monday and Tuesday”)?"]
            return AgentReply("questions", questions=questions)

        assumptions = [str(a) for a in raw.get("assumptions") or []]
        if start is None:
            start = self.now.date()
            assumptions.append("No date was given: the disruption is assumed to be today only.")
        end = end or start
        start, end = min(start, end), max(start, end)
        today = self.now.date()
        if end > today:
            # Missed days cannot be in the future: coming days with less time are adjustments.
            assumptions.append(f"Missed days counted up to today ({today:%a %d %b}); the following days are "
                               "handled as schedule changes, not as missed classes.")
            end = max(start, today) if start <= today else start
            if start > today:
                start = end = today
        interpretation = Interpretation(
            summary=str(raw.get("summary") or "Unexpected disruption"),
            cause=str(raw.get("cause") or "other"),
            start_date=start, end_date=end,
            course_codes=[c for c in (str(x).upper() for x in raw.get("course_codes") or []) if c in self.courses],
            confirmed=[str(c) for c in raw.get("confirmed") or []],
            assumptions=assumptions,
        )
        notes: list[str] = []
        adjustments = self._validate_adjustments(raw.get("adjustments") or [], notes)
        proposal = self.recover(interpretation)
        proposal.adjustments = adjustments
        proposal.notes = notes + proposal.notes
        return AgentReply("proposal", proposal=proposal)

    # --- Schedule adjustments (guardrails) ------------------------------------------

    def _validate_adjustments(self, items: list, notes: list[str]) -> list[ProposedAdjustment]:
        pending = {t.id: t for t in repo.list_tasks(self.conn, self.user_id, include_done=False)}
        today = self.now.date()
        result: list[ProposedAdjustment] = []

        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or item.get("type") not in ADJUSTMENT_TYPES:
                notes.append(f"Ignored an unsupported schedule change: {str(item)[:60]}")
                continue
            kind, source = item["type"], str(item.get("source") or "")

            if kind in ("capacity", "unavailable", "study_window"):
                start = _parse_date(item.get("start_date"))
                end = _parse_date(item.get("end_date")) or start
                if start is None:
                    notes.append(f"Ignored a {kind.replace('_', ' ')} change without a date.")
                    continue
                start, end = min(start, end), max(start, end)
                if end < today:
                    notes.append(f"Ignored a {kind.replace('_', ' ')} change that is already over.")
                    continue
                start = max(start, today)
                if (end - today).days > MAX_ADJUSTMENT_DAYS:
                    notes.append(f"Ignored a {kind.replace('_', ' ')} change lasting more than "
                                 f"{MAX_ADJUSTMENT_DAYS} days.")
                    continue
                if kind == "capacity":
                    try:
                        hours = float(item.get("max_hours_per_day"))
                    except (TypeError, ValueError):
                        notes.append("Ignored a reduced-capacity change without a number of hours.")
                        continue
                    minutes = int(round(min(max(hours, 0), 12) * 60 / 15) * 15)
                    text = (f"No study {_span(start, end)}" if minutes == 0
                            else f"Study at most {minutes / 60:g} h per day {_span(start, end)}")
                    result.append(ProposedAdjustment(kind, text, start, end, minutes=minutes, source=source))
                    continue
                t1, t2 = _parse_time(item.get("start_time")), _parse_time(item.get("end_time"))
                if (t1 is None) != (t2 is None) or (t1 and t2 and t1 >= t2) or (kind == "study_window" and not t1):
                    notes.append(f"Ignored a {kind.replace('_', ' ')} change with invalid hours.")
                    continue
                if kind == "unavailable":
                    hours = f" between {t1:%H:%M} and {t2:%H:%M}" if t1 else " (whole day)"
                    text = f"Unavailable {_span(start, end)}{hours}"
                else:
                    text = f"Study only between {t1:%H:%M} and {t2:%H:%M} {_span(start, end)}"
                result.append(ProposedAdjustment(kind, text, start, end, t1, t2, source=source))
                continue

            try:
                task_id = int(item.get("task_id")) if item.get("task_id") is not None else None
            except (TypeError, ValueError):
                task_id = None
            task = pending.get(task_id)
            if kind == "prioritize":
                code = str(item.get("course_code") or "").upper() or None
                if task is not None:
                    result.append(ProposedAdjustment(kind, f"Give priority to “{task.title}”", task_id=task.id,
                                                     source=source))
                elif code in self.courses:
                    result.append(ProposedAdjustment(kind, f"Give priority to {code} tasks", course_code=code,
                                                     source=source))
                else:
                    notes.append("Ignored a priority change for an unknown course or task.")
                continue
            if task is None:
                notes.append(f"Ignored a {kind.replace('_', ' ')} for an unknown task.")
                continue
            if kind == "deadline_change":
                new = _parse_datetime(item.get("new_deadline"))
                if new is None or new <= self.now:
                    notes.append(f"Ignored a deadline change for “{task.title}”: the new date is missing or past.")
                    continue
                result.append(ProposedAdjustment(kind, f"Move the deadline of “{task.title}” to {new:%a %d %b %H:%M}",
                                                 task_id=task.id, new_deadline=new, source=source))
            else:  # duration_change
                try:
                    minutes = int(item.get("duration_minutes"))
                except (TypeError, ValueError):
                    notes.append(f"Ignored a duration change for “{task.title}” without a duration.")
                    continue
                minutes = min(max(minutes, MIN_DURATION), MAX_DURATION)
                result.append(ProposedAdjustment(kind, f"Set the duration of “{task.title}” to {minutes} min",
                                                 task_id=task.id, minutes=minutes, source=source))
        return result

    # --- Steps 2-4: impact, recovery, guardrails -----------------------------------

    def recover(self, interpretation: Interpretation) -> Proposal:
        impact = analyse(self.conn, self.user_id, interpretation.start_date, interpretation.end_date,
                         interpretation.course_codes, self.now)
        tasks_by_id = {t.id: t for t in impact.affected_tasks}
        known_deadlines = sorted({t.deadline for t in repo.list_tasks(self.conn, self.user_id) if t.deadline}
                                 | {datetime.combine(e.start.date(), e.start.time()) for e in impact.missed_exams})
        context = {
            "today": self.now.strftime("%A %Y-%m-%d %H:%M"),
            "situation": interpretation.summary,
            "cause": interpretation.cause,
            "period": [interpretation.start_date.isoformat(), interpretation.end_date.isoformat()],
            "missed_classes": [{"course_code": s.course_code, "kind": s.kind,
                                "when": s.start.strftime("%A %Y-%m-%d %H:%M"),
                                "duration_minutes": int((s.end - s.start).total_seconds() // 60)}
                               for s in impact.missed_sessions],
            "missed_exams": [{"title": e.title, "course_code": e.course_code,
                              "when": e.start.strftime("%Y-%m-%dT%H:%M")} for e in impact.missed_exams],
            "affected_tasks": [{"title": t.title, "course_code": self._code(t.course_id), "type": t.type.value,
                                "deadline": t.deadline.strftime("%Y-%m-%dT%H:%M") if t.deadline else None,
                                "duration_minutes": t.duration_minutes,
                                "at_risk": impact.at_risk.get(t.id)} for t in tasks_by_id.values()],
            "known_deadlines": [d.strftime("%Y-%m-%dT%H:%M") for d in known_deadlines],
        }
        messages = [{"role": "system", "content": prompts.with_language(prompts.RECOVERY, config.LLM_LANGUAGE)},
                    {"role": "user", "content": _context_block(context)}]
        raw = complete_json(self.llm, messages, max_tokens=1500)
        return self._validate(raw, interpretation, impact, set(known_deadlines))

    def _code(self, course_id: int | None) -> str | None:
        return next((code for code, c in self.courses.items() if c.id == course_id), None)

    def _validate(self, raw: dict, interpretation: Interpretation, impact: Impact,
                  known_deadlines: set[datetime]) -> Proposal:
        notes: list[str] = []

        def check_course(value, what: str) -> str | None:
            if value in (None, "", "null"):
                return None
            code = str(value).upper()
            if code not in self.courses:
                notes.append(f"Unknown course “{value}” removed from {what}.")
                return None
            return code

        def check_deadline(value, what: str) -> datetime | None:
            moment = _parse_datetime(value)
            if moment is None:
                return None
            if moment not in known_deadlines:
                notes.append(f"Deadline {moment:%d %b %H:%M} for {what} was not confirmed and has been removed.")
                return None
            return moment

        tasks, seen = [], set()
        for item in raw.get("tasks") or []:
            if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                continue
            title = str(item["title"]).strip()
            if title.lower() in seen:
                continue
            seen.add(title.lower())
            try:
                task_type = TaskType(item.get("type"))
            except ValueError:
                task_type = TaskType.OTHER
            try:
                duration = int(item.get("duration_minutes") or 60)
            except (TypeError, ValueError):
                duration = 60
            clamped = min(max(duration, MIN_DURATION), MAX_DURATION)
            if clamped != duration:
                notes.append(f"Duration of “{title}” adjusted to {clamped} min.")
            tasks.append(ProposedTask(
                title=title, course_code=check_course(item.get("course_code"), f"“{title}”"),
                type=task_type, duration_minutes=clamped,
                deadline=check_deadline(item.get("deadline"), f"“{title}”"),
                is_assumption=True,  # always to be confirmed by the student
                reason=str(item.get("reason") or ""),
            ))

        actions = []
        for item in raw.get("actions") or []:
            if not isinstance(item, dict) or not str(item.get("description") or "").strip():
                continue
            description = str(item["description"]).strip()
            try:
                kind = ActionKind(item.get("kind"))
            except ValueError:
                kind = ActionKind.OTHER
            actions.append(ProposedAction(description, kind,
                                          check_course(item.get("course_code"), f"“{description}”"),
                                          check_deadline(item.get("deadline"), f"“{description}”")))

        return Proposal(interpretation, impact, tasks, actions,
                        explanation=str(raw.get("explanation") or ""), notes=notes)


# --------------------------------------------------------------------------
# Saving what the student confirmed
# --------------------------------------------------------------------------

def save_recovery(conn: sqlite3.Connection, user_id: int, proposal: Proposal,
                  tasks: list[ProposedTask], actions: list[ProposedAction], description: str,
                  adjustments: list[ProposedAdjustment] | None = None) -> Disruption:
    """Store the disruption with the tasks, actions and schedule changes the student kept."""
    courses = {c.code: c.id for c in repo.list_courses(conn, user_id)}
    i = proposal.interpretation
    disruption = repo.add(conn, Disruption(user_id, description or i.summary, i.start_date, i.end_date))
    for t in tasks:
        repo.add(conn, Task(user_id=user_id, title=t.title, type=t.type, duration_minutes=t.duration_minutes,
                            deadline=t.deadline, course_id=courses.get(t.course_code), is_assumption=t.is_assumption,
                            disruption_id=disruption.id, notes=t.reason))
    for a in actions:
        repo.add(conn, RecoveryAction(disruption.id, a.description, a.kind, deadline=a.deadline))
    for adj in adjustments or []:
        apply_adjustment(conn, user_id, disruption.id, adj)
    return disruption


def apply_adjustment(conn: sqlite3.Connection, user_id: int, disruption_id: int, adj: ProposedAdjustment) -> None:
    """Availability changes are stored (temporary, tied to the disruption); task changes are applied."""
    if adj.kind in ("capacity", "unavailable", "study_window"):
        repo.add(conn, PlanAdjustment(user_id, disruption_id, AdjustmentKind(adj.kind), adj.start_date, adj.end_date,
                                      adj.start_time, adj.end_time, adj.minutes, note=adj.description))
        return
    if adj.kind == "prioritize":
        courses = {c.code: c.id for c in repo.list_courses(conn, user_id)}
        targets = [t for t in repo.list_tasks(conn, user_id, include_done=False)
                   if t.id == adj.task_id or (adj.course_code and t.course_id == courses.get(adj.course_code))]
        for t in targets:
            t.priority_override = min(base_priority(t) + PRIORITY_BOOST, 200)
            repo.update(conn, t)
        return
    task = repo.get(conn, Task, adj.task_id)
    if task is None or task.status == TaskStatus.DONE:
        return
    if adj.kind == "deadline_change":
        old = f"{task.deadline:%d %b %H:%M}" if task.deadline else "none"
        task.deadline = adj.new_deadline
        task.notes = (task.notes + f"\nDeadline changed from {old} (you said: “{adj.source}”).").strip()
    elif adj.kind == "duration_change":
        task.duration_minutes = adj.minutes
    repo.update(conn, task)


__all__ = ["AgentReply", "DisruptionAgent", "LLMError", "Proposal", "ProposedAction", "ProposedAdjustment",
           "ProposedTask", "apply_adjustment", "save_recovery"]
