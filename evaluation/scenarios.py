"""Predefined evaluation scenarios (TRD §3.5).

All scenarios start from the demo dataset seeded for the week of Monday
30 November 2026, so results are reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

SEED_DAY = date(2026, 11, 30)  # Monday of week 0 of the demo dataset


@dataclass
class AgentScenario:
    """A disruption described in free text, with what a good answer must contain."""
    key: str
    message: str
    now: datetime
    expect_question: bool = False  # the agent should ask before planning
    expected_period: tuple[date, date] | None = None
    expected_courses: set[str] = field(default_factory=set)  # catch-up tasks expected for these courses
    expected_action_kinds: set[str] = field(default_factory=set)
    expected_adjustments: set[str] = field(default_factory=set)  # schedule changes to extract


AGENT_SCENARIOS = [
    AgentScenario(
        "illness_two_days", "I was sick on Monday and Tuesday and missed all my classes.",
        now=datetime(2026, 12, 4, 18, 0),
        expected_period=(date(2026, 11, 30), date(2026, 12, 1)),
        expected_courses={"MATH201", "CS210", "PHYS150", "ENG220"},
        expected_action_kinds={"get_materials"},
    ),
    AgentScenario(
        "missed_one_lab", "I missed the CS210 lab on Thursday.",
        now=datetime(2026, 12, 4, 18, 0),
        expected_period=(date(2026, 12, 3), date(2026, 12, 3)),
        expected_courses={"CS210"},
        expected_action_kinds={"contact_professor"},
    ),
    AgentScenario(
        "fever_yesterday", "I had a fever yesterday and stayed home.",
        now=datetime(2026, 12, 4, 18, 0),
        expected_period=(date(2026, 12, 3), date(2026, 12, 3)),
        expected_courses={"CS210", "LANG110"},
        expected_action_kinds={"contact_professor"},
    ),
    AgentScenario(
        "missed_midterm", "I was sick from 14/12 to 17/12 and missed the linear algebra midterm.",
        now=datetime(2026, 12, 18, 8, 0),
        expected_period=(date(2026, 12, 14), date(2026, 12, 17)),
        expected_courses={"MATH201"},
        expected_action_kinds={"contact_professor"},
    ),
    AgentScenario(
        "still_sick_light_days",
        "I was sick yesterday and I'm still sick, I can only study 2 hours a day until Sunday.",
        now=datetime(2026, 12, 4, 18, 0),
        # No expected period: "still sick" does not say whether today's classes are missed, so both
        # "yesterday" and "yesterday + today" are valid readings. Only the capacity change is checked.
        expected_period=None,
        expected_courses={"CS210", "LANG110"},
        expected_adjustments={"capacity"},
    ),
    AgentScenario(
        "away_and_focus",
        "I missed the CS210 lecture on Monday, I'm away on Saturday and I want to focus on CS210.",
        now=datetime(2026, 12, 4, 18, 0),
        expected_period=(date(2026, 11, 30), date(2026, 11, 30)),
        expected_courses={"CS210"},
        expected_adjustments={"unavailable", "prioritize"},
    ),
    AgentScenario(
        "still_sick_no_figure", "I missed yesterday's classes and I'm still sick.",
        now=datetime(2026, 12, 4, 18, 0),
        expect_question=True,
    ),
    AgentScenario(
        "vague_description", "I was sick and couldn't do anything.",
        now=datetime(2026, 12, 4, 18, 0),
        expect_question=True,
    ),
]
