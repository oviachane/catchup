from datetime import date, datetime, time

import pytest

from core import calendar
from core import repository as repo
from core.models import (ClassSession, CommitmentKind, Course, FixedCommitment, StudyWindow, Task,
                         TaskType, Weekday)
from core.tasks import creates_cycle, set_prerequisites

MONDAY = date(2026, 11, 30)


def test_events_expand_weekly_and_one_off(conn, user):
    course = repo.add(conn, Course(user.id, "CS1", "Intro"))
    repo.add(conn, ClassSession(course.id, Weekday.MONDAY, time(8), time(10)))
    repo.add(conn, FixedCommitment(user.id, "Job", CommitmentKind.JOB, time(18), time(20), weekday=Weekday.WEDNESDAY))
    repo.add(conn, FixedCommitment(user.id, "Exam", CommitmentKind.EXAM, time(9), time(11),
                                   date=date(2026, 12, 3), course_id=course.id))

    events = calendar.events_between(conn, user.id, MONDAY, date(2026, 12, 13))  # two weeks
    assert [(e.title, e.start) for e in events] == [
        ("CS1 lecture", datetime(2026, 11, 30, 8)),
        ("Job", datetime(2026, 12, 2, 18)),
        ("Exam", datetime(2026, 12, 3, 9)),
        ("CS1 lecture", datetime(2026, 12, 7, 8)),
        ("Job", datetime(2026, 12, 9, 18)),
    ]
    assert events[2].course_code == "CS1"


def test_study_windows_for_day(user):
    windows = [StudyWindow(user.id, Weekday.MONDAY, time(8), time(12)),
               StudyWindow(user.id, Weekday.MONDAY, time(14), time(18)),
               StudyWindow(user.id, Weekday.TUESDAY, time(8), time(20))]
    assert calendar.study_windows_for(windows, MONDAY) == [
        (datetime(2026, 11, 30, 8), datetime(2026, 11, 30, 12)),
        (datetime(2026, 11, 30, 14), datetime(2026, 11, 30, 18)),
    ]
    assert calendar.study_windows_for(windows, date(2026, 12, 6)) == []  # Sunday


def test_creates_cycle():
    deps = {2: {1}, 3: {2}}  # 3 after 2 after 1
    assert creates_cycle(deps, 1, {3})
    assert creates_cycle(deps, 1, {1})
    assert not creates_cycle(deps, 3, {1})


def test_set_prerequisites_replaces_and_refuses_loops(conn, user):
    a, b, c = (repo.add(conn, Task(user.id, n, TaskType.READING, 30)) for n in "abc")
    set_prerequisites(conn, user.id, c.id, {a.id, b.id})
    assert repo.get_dependencies(conn, user.id) == {c.id: {a.id, b.id}}

    set_prerequisites(conn, user.id, c.id, {b.id})
    assert repo.get_dependencies(conn, user.id) == {c.id: {b.id}}

    with pytest.raises(ValueError):
        set_prerequisites(conn, user.id, b.id, {c.id})
    assert repo.get_dependencies(conn, user.id) == {c.id: {b.id}}
