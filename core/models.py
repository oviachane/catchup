"""Data model of CatchUp.

Each class maps to one SQLite table (see core/db.py). Ids are None until the
object has been saved to the database.

Availability is not stored directly: free study time is derived from the
student's study windows minus their weekly classes and fixed commitments.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from enum import Enum


class Weekday(int, Enum):
    MONDAY = 0
    TUESDAY = 1
    WEDNESDAY = 2
    THURSDAY = 3
    FRIDAY = 4
    SATURDAY = 5
    SUNDAY = 6


class SessionKind(str, Enum):
    LECTURE = "lecture"
    TUTORIAL = "tutorial"
    LAB = "lab"


class CommitmentKind(str, Enum):
    JOB = "job"
    COMMUTE = "commute"
    EXAM = "exam"
    OTHER = "other"


class TaskType(str, Enum):
    GRADED_ASSIGNMENT = "graded_assignment"
    PROJECT = "project"
    EXAM_REVISION = "exam_revision"
    LECTURE_CATCH_UP = "lecture_catch_up"
    READING = "reading"
    EXERCISE = "exercise"  # optional, ungraded
    OTHER = "other"


class TaskStatus(str, Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class DisruptionStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"


class ActionKind(str, Enum):
    CONTACT_PROFESSOR = "contact_professor"
    INFORM_TEAMMATES = "inform_teammates"
    GET_MATERIALS = "get_materials"
    REQUEST_EXTENSION = "request_extension"
    OTHER = "other"


class ActionStatus(str, Enum):
    TODO = "todo"
    DONE = "done"


class AdjustmentKind(str, Enum):
    CAPACITY = "capacity"  # at most `minutes` of study per day
    UNAVAILABLE = "unavailable"  # no study (whole days, or between start_time and end_time)
    STUDY_WINDOW = "study_window"  # study only between start_time and end_time


class PlanStatus(str, Enum):
    PROPOSED = "proposed"
    APPLIED = "applied"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


@dataclass
class User:
    username: str
    password_hash: str
    created_at: datetime | None = None
    id: int | None = None


@dataclass
class Course:
    user_id: int
    code: str
    name: str
    id: int | None = None


@dataclass
class ClassSession:
    """A recurring weekly class slot (the student's timetable)."""

    course_id: int
    weekday: Weekday
    start_time: time
    end_time: time
    kind: SessionKind = SessionKind.LECTURE
    location: str = ""
    id: int | None = None


@dataclass
class StudyWindow:
    """Hours of a weekday during which the student is willing to study."""

    user_id: int
    weekday: Weekday
    start_time: time
    end_time: time
    id: int | None = None


@dataclass
class FixedCommitment:
    """A time block the planner must never touch.

    Recurring weekly when `weekday` is set (job, commute), one-off when `date`
    is set (exam). Exactly one of the two must be provided.
    """

    user_id: int
    title: str
    kind: CommitmentKind
    start_time: time
    end_time: time
    weekday: Weekday | None = None
    date: date | None = None
    course_id: int | None = None
    id: int | None = None


@dataclass
class Task:
    user_id: int
    title: str
    type: TaskType
    duration_minutes: int
    deadline: datetime | None = None
    course_id: int | None = None
    priority_override: int | None = None  # replaces the type's base priority
    status: TaskStatus = TaskStatus.TODO
    is_assumption: bool = False  # duration/deadline estimated, not confirmed
    disruption_id: int | None = None  # set when created by a recovery
    notes: str = ""
    id: int | None = None


@dataclass
class Disruption:
    user_id: int
    description: str
    start_date: date
    end_date: date
    status: DisruptionStatus = DisruptionStatus.OPEN
    created_at: datetime | None = None
    id: int | None = None


@dataclass
class RecoveryAction:
    """A non-study action needed after a disruption (e.g. email a professor)."""

    disruption_id: int
    description: str
    kind: ActionKind = ActionKind.OTHER
    task_id: int | None = None
    deadline: datetime | None = None
    status: ActionStatus = ActionStatus.TODO
    is_assumption: bool = False
    id: int | None = None


@dataclass
class Plan:
    """A schedule proposal; a disruption produces 2-3 variants."""

    user_id: int
    variant_name: str
    explanation: str = ""
    disruption_id: int | None = None
    status: PlanStatus = PlanStatus.PROPOSED
    created_at: datetime | None = None
    id: int | None = None


@dataclass
class PlannedBlock:
    """One task placed in one time slot of a plan."""

    plan_id: int
    task_id: int
    start: datetime
    end: datetime
    locked: bool = False  # the student pinned it; the engine must keep it
    id: int | None = None


@dataclass
class PlanAdjustment:
    """A temporary change to the student's availability, from a reported disruption.

    It applies from `start_date` to `end_date` (inclusive) while its disruption
    is open: closing the disruption returns the schedule to normal.
    """

    user_id: int
    disruption_id: int
    kind: AdjustmentKind
    start_date: date
    end_date: date
    start_time: time | None = None
    end_time: time | None = None
    minutes: int | None = None  # CAPACITY: maximum study minutes per day
    note: str = ""
    id: int | None = None
