"""Synthetic demo dataset: one student, 6 courses, ~30 tasks over 4 weeks.

Dates are relative to the Monday of the current week, so the data always
looks current. Run from the project root:

    python -m core.seed          # fails if the demo user already exists
    python -m core.seed --reset  # deletes the database first

Demo login: username "demo", password "demo1234".
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import date, datetime, time, timedelta

from core import auth, config, db
from core import repository as repo
from core.models import (
    ClassSession,
    CommitmentKind,
    Course,
    FixedCommitment,
    SessionKind,
    StudyWindow,
    Task,
    TaskStatus,
    TaskType,
    Weekday,
)

DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demo1234"

MON, TUE, WED, THU, FRI, SAT, SUN = Weekday

COURSES = [
    # code, name, [(weekday, start, end, kind, location)]
    ("MATH201", "Linear Algebra", [
        (MON, "08:30", "10:00", SessionKind.LECTURE, "Amphi A"),
        (WED, "10:15", "11:45", SessionKind.TUTORIAL, "Room 204"),
    ]),
    ("CS210", "Algorithms and Data Structures", [
        (MON, "10:15", "11:45", SessionKind.LECTURE, "Amphi B"),
        (THU, "13:30", "16:30", SessionKind.LAB, "Lab 3"),
    ]),
    ("PHYS150", "Mechanics", [
        (TUE, "08:30", "10:00", SessionKind.LECTURE, "Amphi A"),
        (FRI, "10:15", "11:45", SessionKind.TUTORIAL, "Room 112"),
    ]),
    ("ENG220", "Introduction to Engineering Design", [
        (TUE, "13:30", "16:30", SessionKind.TUTORIAL, "Design Studio"),
    ]),
    ("CS230", "Databases", [
        (WED, "13:30", "15:00", SessionKind.LECTURE, "Amphi C"),
        (FRI, "13:30", "15:00", SessionKind.LAB, "Lab 1"),
    ]),
    ("LANG110", "Technical English", [
        (THU, "08:30", "10:00", SessionKind.TUTORIAL, "Room 015"),
    ]),
]

STUDY_WINDOWS = [(d, "08:00", "20:00") for d in (MON, TUE, WED, THU, FRI)] + [
    (SAT, "14:00", "19:00"),
    (SUN, "14:00", "20:00"),
]


def _t(hhmm: str) -> time:
    return time.fromisoformat(hhmm)


def _at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, _t(hhmm))


def seed(conn: sqlite3.Connection, today: date | None = None) -> int:
    """Insert the demo dataset and return the demo user's id."""
    today = today or date.today()
    week0 = today - timedelta(days=today.weekday())  # Monday of this week

    def day(week: int, weekday: Weekday) -> date:
        return week0 + timedelta(weeks=week, days=int(weekday))

    user = auth.register(conn, DEMO_USERNAME, DEMO_PASSWORD)
    uid = user.id

    # --- Courses and weekly timetable ------------------------------------
    course_ids: dict[str, int] = {}
    for code, name, sessions in COURSES:
        course = repo.add(conn, Course(user_id=uid, code=code, name=name))
        course_ids[code] = course.id
        for weekday, start, end, kind, location in sessions:
            repo.add(conn, ClassSession(course.id, weekday, _t(start), _t(end), kind, location))

    for weekday, start, end in STUDY_WINDOWS:
        repo.add(conn, StudyWindow(uid, weekday, _t(start), _t(end)))

    # --- Fixed commitments -------------------------------------------------
    commitments = [
        FixedCommitment(uid, "Part-time job (library)", CommitmentKind.JOB, _t("18:00"), _t("21:00"), weekday=WED),
        FixedCommitment(uid, "Part-time job (library)", CommitmentKind.JOB, _t("09:00"), _t("13:00"), weekday=SAT),
        FixedCommitment(uid, "Sports club", CommitmentKind.OTHER, _t("18:30"), _t("20:00"), weekday=MON),
        FixedCommitment(uid, "Linear Algebra midterm", CommitmentKind.EXAM, _t("09:00"), _t("11:00"),
                        date=day(2, THU), course_id=course_ids["MATH201"]),
        FixedCommitment(uid, "Mechanics exam", CommitmentKind.EXAM, _t("14:00"), _t("16:00"),
                        date=day(3, TUE), course_id=course_ids["PHYS150"]),
    ]
    for c in commitments:
        repo.add(conn, c)

    # --- Tasks ---------------------------------------------------------------
    # (key, course, title, type, minutes, deadline, status, is_assumption)
    G, P, X, R, E, L, O = (TaskType.GRADED_ASSIGNMENT, TaskType.PROJECT, TaskType.EXAM_REVISION,
                           TaskType.READING, TaskType.EXERCISE, TaskType.LECTURE_CATCH_UP, TaskType.OTHER)
    done, todo, wip = TaskStatus.DONE, TaskStatus.TODO, TaskStatus.IN_PROGRESS
    rows = [
        # Week 0
        ("m_hw1", "MATH201", "Homework 1: matrices", G, 120, _at(day(0, FRI), "23:59"), done, False),
        ("m_ex1", "MATH201", "Practice exercises chapter 1", E, 60, None, done, False),
        ("c_read1", "CS210", "Read chapter on sorting", R, 60, _at(day(0, THU), "13:30"), done, False),
        ("p_hw1", "PHYS150", "Problem set 1: kinematics", G, 150, _at(day(1, MON), "08:30"), wip, False),
        ("d_brief", "ENG220", "Write project brief", P, 120, _at(day(1, TUE), "13:30"), todo, False),
        ("db_read1", "CS230", "Read: relational model", R, 45, _at(day(0, WED), "13:30"), done, False),
        ("l_vocab", "LANG110", "Vocabulary list unit 3", E, 30, _at(day(1, THU), "08:30"), todo, False),
        # Week 1
        ("c_lab1", "CS210", "Lab report 1: sorting benchmarks", G, 180, _at(day(1, WED), "23:59"), todo, False),
        ("m_hw2", "MATH201", "Homework 2: determinants", G, 150, _at(day(1, FRI), "23:59"), todo, False),
        ("db_ex1", "CS230", "SQL exercises set 1", E, 90, None, todo, False),
        ("db_tp1", "CS230", "Lab 1: schema design", G, 120, _at(day(1, FRI), "13:30"), todo, False),
        ("d_research", "ENG220", "User research interviews", P, 180, _at(day(1, SUN), "20:00"), todo, True),
        ("l_essay", "LANG110", "Short essay: a technical process", G, 90, _at(day(2, THU), "08:30"), todo, False),
        ("p_read2", "PHYS150", "Read: Newton's laws", R, 60, _at(day(1, TUE), "08:30"), todo, False),
        # Week 2
        ("m_rev1", "MATH201", "Midterm revision: chapters 1-2", X, 120, _at(day(2, WED), "20:00"), todo, False),
        ("m_rev2", "MATH201", "Midterm revision: chapters 3-4", X, 120, _at(day(2, WED), "20:00"), todo, False),
        ("m_mock", "MATH201", "Midterm mock exam", X, 120, _at(day(2, THU), "09:00"), todo, False),
        ("c_hw2", "CS210", "Assignment 2: graph algorithms", G, 240, _at(day(2, FRI), "23:59"), todo, False),
        ("d_proto", "ENG220", "Build low-fidelity prototype", P, 240, _at(day(2, TUE), "13:30"), todo, False),
        ("db_tp2", "CS230", "Lab 2: SQL queries", G, 120, _at(day(2, FRI), "13:30"), todo, False),
        ("p_hw2", "PHYS150", "Problem set 2: dynamics", G, 150, _at(day(2, MON), "08:30"), todo, False),
        ("c_ex2", "CS210", "Optional graph exercises", E, 60, None, todo, False),
        # Week 3
        ("p_rev1", "PHYS150", "Exam revision: kinematics", X, 120, _at(day(3, MON), "20:00"), todo, False),
        ("p_rev2", "PHYS150", "Exam revision: dynamics", X, 120, _at(day(3, MON), "20:00"), todo, False),
        ("p_mock", "PHYS150", "Mechanics past paper", X, 120, _at(day(3, TUE), "14:00"), todo, False),
        ("d_test", "ENG220", "Usability test of prototype", P, 120, _at(day(3, TUE), "13:30"), todo, True),
        ("d_report", "ENG220", "Design report draft", P, 180, _at(day(3, SUN), "20:00"), todo, False),
        ("db_proj", "CS230", "Database mini-project", G, 300, _at(day(3, FRI), "23:59"), todo, False),
        ("l_pres", "LANG110", "Prepare oral presentation", G, 90, _at(day(3, THU), "08:30"), todo, False),
        ("o_admin", None, "Renew student card", O, 30, None, todo, False),
    ]
    task_ids: dict[str, int] = {}
    for key, code, title, ttype, minutes, deadline, status, assumption in rows:
        task = repo.add(conn, Task(
            user_id=uid,
            title=title,
            type=ttype,
            duration_minutes=minutes,
            deadline=deadline,
            course_id=course_ids[code] if code else None,
            status=status,
            is_assumption=assumption,
        ))
        task_ids[key] = task.id

    # --- Dependencies (task, depends on) ---------------------------------------
    for task, prerequisite in [
        ("m_mock", "m_rev1"), ("m_mock", "m_rev2"),
        ("p_mock", "p_rev1"), ("p_mock", "p_rev2"),
        ("d_research", "d_brief"), ("d_proto", "d_research"),
        ("d_test", "d_proto"), ("d_report", "d_test"),
        ("db_tp2", "db_tp1"), ("db_proj", "db_tp2"),
    ]:
        repo.add_dependency(conn, task_ids[task], task_ids[prerequisite])

    return uid


def main() -> None:
    parser = argparse.ArgumentParser(description="Load the CatchUp demo dataset.")
    parser.add_argument("--reset", action="store_true", help="delete the existing database first")
    args = parser.parse_args()

    if args.reset and config.DATABASE_PATH.exists():
        config.DATABASE_PATH.unlink()
    conn = db.connect()
    try:
        seed(conn)
    except ValueError as exc:
        raise SystemExit(f"{exc}. Use --reset to recreate the database.")
    print(f"Demo data loaded into {config.DATABASE_PATH}")
    print(f"Login: {DEMO_USERNAME} / {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
