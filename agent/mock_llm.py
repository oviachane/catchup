"""Offline stand-in for the LLM: simple rules, no network, no credits.

It receives exactly the same prompts as the real model and answers in the same
JSON format, so the whole agent can be developed, demonstrated and tested for
free. Its understanding is basic (English and French keywords): the real model
is far better at reading free text.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from agent.llm import Message

WEEKDAYS = {
    0: ("monday", "lundi"), 1: ("tuesday", "mardi"), 2: ("wednesday", "mercredi"),
    3: ("thursday", "jeudi"), 4: ("friday", "vendredi"), 5: ("saturday", "samedi"), 6: ("sunday", "dimanche"),
}
CAUSES = {
    "illness": ("sick", "ill", "fever", "flu", "covid", "malade", "grippe", "fièvre", "fievre"),
    "missed_class": ("missed", "skipped", "raté", "rate", "manqué", "manque", "absent"),
    "late_work": ("late", "unfinished", "not finished", "retard", "pas fini", "pas terminé"),
    "less_time": ("less time", "busy", "work more", "moins de temps", "occupé", "occupe"),
}
SESSION_MINUTES = {"lecture": 90, "tutorial": 60, "lab": 120}
STILL_UNWELL = re.compile(r"\b(still|toujours|encore)\b.*\b(sick|ill|unwell|tired|malade|fatigu)", re.S)
HOURS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:h\b|hours?|heures?)")
FOCUS = re.compile(r"\b(focus on|prioriti[sz]e|priorit[ée]|concentrer sur)\b")
AWAY = re.compile(r"\b(away|can't study|cannot study|unavailable|pas disponible|indisponible)\b")


def _context(messages: list[Message]) -> dict:
    for m in messages:
        match = re.search(r"<context>\s*(\{.*\})\s*</context>", m["content"], re.S)
        if match:
            return json.loads(match.group(1))
    return {}


def _today(context: dict) -> date:
    return datetime.strptime(context["today"].split(" ", 1)[1], "%Y-%m-%d %H:%M").date()


def _dates_in(text: str, today: date) -> list[date]:
    found = []
    if re.search(r"\b(today|aujourd'hui|aujourdhui)\b", text):
        found.append(today)
    if re.search(r"\b(yesterday|hier)\b", text):
        found.append(today - timedelta(days=1))
    for weekday, names in WEEKDAYS.items():
        if any(re.search(rf"\b{n}\b", text) for n in names):
            found.append(today - timedelta(days=(today.weekday() - weekday) % 7))  # most recent one
    for d, m in re.findall(r"\b(\d{1,2})/(\d{1,2})\b", text):  # 03/12 = 3 December
        try:
            found.append(date(today.year, int(m), int(d)))
        except ValueError:
            pass
    return sorted(set(found))


def _upcoming(text: str, today: date, after_word: str | None = None) -> date | None:
    """The next occurrence (today or later) of the first weekday named in the text."""
    if after_word:
        match = re.search(rf"\b(?:{after_word})\s+(\w+)", text)
        text = match.group(1) if match else ""
    for weekday, names in WEEKDAYS.items():
        if any(re.search(rf"\b{n}\b", text) for n in names):
            return today + timedelta(days=(weekday - today.weekday()) % 7)
    return None


class MockLLM:
    name = "Offline demo (no AI)"

    def complete(self, messages: list[Message], max_tokens: int = 1000, temperature: float = 0.2) -> str:
        system = messages[0]["content"]
        context = _context(messages)
        if system.startswith("[[INTERPRET]]"):
            return json.dumps(self._interpret(messages, context))
        if system.startswith("[[RECOVERY]]"):
            return json.dumps(self._recover(context))
        return "{}"

    def _interpret(self, messages: list[Message], context: dict) -> dict:
        text = " ".join(m["content"] for m in messages[2:] if m["role"] == "user").lower()
        today = _today(context)
        # "away on Saturday" / "until Sunday" point to the future, not to days that were missed.
        away = AWAY.search(text)
        date_text = re.sub(r"\b(until|jusqu'à|jusqua)\s+\w+", "", text)
        if away:
            rest = date_text[away.end():]
            for names in WEEKDAYS.values():
                for n in names:
                    rest = re.sub(rf"\b{n}\b", "", rest, count=1)
            date_text = date_text[:away.end()] + rest
        dates = _dates_in(date_text, today)
        cause = next((c for c, words in CAUSES.items() if any(w in text for w in words)), "other")
        codes = [c["code"] for c in context.get("courses", [])
                 if c["code"].lower() in text
                 or any(len(w) > 4 and w in text for w in c["name"].lower().split())]
        if not dates:
            return {"status": "need_info", "questions": ["Which days were affected (e.g. “Monday and Tuesday”)?"],
                    "summary": "", "cause": cause, "start_date": None, "end_date": None,
                    "course_codes": codes, "confirmed": [], "assumptions": []}
        assumptions = [] if codes else ["All courses in the period are assumed to be affected."]
        adjustments = []
        if STILL_UNWELL.search(text):
            hours = HOURS.search(text)
            if not hours:
                return {"status": "need_info", "questions": [
                    "How many hours a day can you study until you feel better, and until when?"],
                    "summary": "", "cause": cause, "start_date": dates[0].isoformat(),
                    "end_date": today.isoformat(), "course_codes": codes, "confirmed": [], "assumptions": [],
                    "adjustments": []}
            until = _upcoming(text, today, after_word=r"until|jusqu'à|jusqua") or today + timedelta(days=2)
            if until == today + timedelta(days=2):
                assumptions.append("End of the reduced capacity assumed in 2 days.")
            adjustments.append({"type": "capacity", "start_date": today.isoformat(), "end_date": until.isoformat(),
                                "max_hours_per_day": float(hours.group(1).replace(",", ".")),
                                "source": hours.group(0)})
            dates = sorted(set(dates) | {today})
        if away:
            day = _upcoming(text[away.end():], today)
            if day:
                adjustments.append({"type": "unavailable", "start_date": day.isoformat(),
                                    "end_date": day.isoformat(), "start_time": None, "end_time": None,
                                    "source": away.group(0)})
        if FOCUS.search(text) and codes:
            adjustments.append({"type": "prioritize", "course_code": codes[0], "task_id": None,
                                "source": FOCUS.search(text).group(0)})
        return {
            "status": "ready", "questions": [],
            "summary": f"{cause.replace('_', ' ').capitalize()} from {dates[0]:%a %d %b} to {dates[-1]:%a %d %b}.",
            "cause": cause, "start_date": dates[0].isoformat(), "end_date": dates[-1].isoformat(),
            "course_codes": codes,
            "confirmed": [f"Affected days: {', '.join(d.strftime('%a %d %b') for d in dates)}"],
            "assumptions": assumptions,
            "adjustments": adjustments,
        }

    def _recover(self, context: dict) -> dict:
        tasks, actions = [], []
        for s in context.get("missed_classes", []):
            when = datetime.strptime(s["when"].split(" ", 1)[1], "%Y-%m-%d %H:%M")
            tasks.append({
                "title": f"Catch up on {s['course_code']} {s['kind']} of {when:%a %d %b}",
                "course_code": s["course_code"], "type": "lecture_catch_up",
                "duration_minutes": SESSION_MINUTES.get(s["kind"], 60), "deadline": None, "is_assumption": True,
                "reason": f"Missed {s['kind']} on {when:%a %d %b}.",
            })
            if s["kind"] == "lecture":
                actions.append({"description": f"Get the {s['course_code']} lecture notes from a classmate",
                                "kind": "get_materials", "course_code": s["course_code"], "deadline": None})
            else:
                actions.append({"description": f"Tell the {s['course_code']} {s['kind']} teacher you were absent",
                                "kind": "contact_professor", "course_code": s["course_code"], "deadline": None})
        for e in context.get("missed_exams", []):
            actions.append({"description": f"Contact the professor about the missed exam “{e['title']}”",
                            "kind": "contact_professor", "course_code": e["course_code"], "deadline": None})
        for t in context.get("affected_tasks", []):
            if t.get("at_risk"):
                actions.append({"description": f"Ask for an extension for “{t['title']}”",
                                "kind": "request_extension", "course_code": t["course_code"],
                                "deadline": t["deadline"]})
            if t["type"] == "project":
                actions.append({"description": f"Tell your teammates about the delay on “{t['title']}”",
                                "kind": "inform_teammates", "course_code": t["course_code"], "deadline": None})
        # The same action can come from several classes of the same course.
        unique = list({a["description"]: a for a in actions}.values())
        return {"tasks": tasks, "actions": unique,
                "explanation": f"{len(tasks)} catch-up task(s) and {len(unique)} action(s) proposed "
                               "from your missed classes and affected deadlines. Durations are estimates."}
