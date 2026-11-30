import sqlite3
from datetime import date, datetime, time

import pytest

from core import repository as repo
from core.models import (
    ClassSession,
    CommitmentKind,
    Course,
    Disruption,
    FixedCommitment,
    Plan,
    PlannedBlock,
    RecoveryAction,
    SessionKind,
    Task,
    TaskStatus,
    TaskType,
    Weekday,
)


def make_task(user_id, title="Task", **kwargs):
    return Task(user_id=user_id, title=title, type=TaskType.GRADED_ASSIGNMENT,
                duration_minutes=60, **kwargs)


def test_add_and_get_roundtrip_types(conn, user):
    deadline = datetime(2026, 12, 5, 23, 59)
    task = repo.add(conn, make_task(user.id, deadline=deadline, is_assumption=True))

    loaded = repo.get(conn, Task, task.id)
    assert loaded.id is not None
    assert loaded.deadline == deadline
    assert loaded.type is TaskType.GRADED_ASSIGNMENT
    assert loaded.status is TaskStatus.TODO
    assert loaded.is_assumption is True


def test_created_at_is_filled_by_database(user):
    assert isinstance(user.created_at, datetime)


def test_update_and_delete(conn, user):
    task = repo.add(conn, make_task(user.id))
    task.status = TaskStatus.DONE
    task.title = "Renamed"
    repo.update(conn, task)
    assert repo.get(conn, Task, task.id).title == "Renamed"
    assert repo.get(conn, Task, task.id).status is TaskStatus.DONE

    repo.delete(conn, Task, task.id)
    assert repo.get(conn, Task, task.id) is None


def test_update_requires_id(conn, user):
    with pytest.raises(ValueError):
        repo.update(conn, make_task(user.id))


def test_list_tasks_can_hide_done(conn, user):
    repo.add(conn, make_task(user.id, "a"))
    repo.add(conn, make_task(user.id, "b", status=TaskStatus.DONE))
    assert len(repo.list_tasks(conn, user.id)) == 2
    assert [t.title for t in repo.list_tasks(conn, user.id, include_done=False)] == ["a"]


def test_list_where_rejects_unknown_column(conn):
    with pytest.raises(ValueError):
        repo.list_where(conn, Task, nope=1)


def test_class_sessions_belong_to_user_courses(conn, user):
    course = repo.add(conn, Course(user.id, "CS1", "Intro"))
    repo.add(conn, ClassSession(course.id, Weekday.TUESDAY, time(10), time(12), SessionKind.LAB))
    repo.add(conn, ClassSession(course.id, Weekday.MONDAY, time(8), time(9)))

    sessions = repo.list_class_sessions(conn, user.id)
    assert [s.weekday for s in sessions] == [Weekday.MONDAY, Weekday.TUESDAY]
    assert sessions[1].kind is SessionKind.LAB


def test_deleting_course_cascades(conn, user):
    course = repo.add(conn, Course(user.id, "CS1", "Intro"))
    repo.add(conn, ClassSession(course.id, Weekday.MONDAY, time(8), time(9)))
    task = repo.add(conn, make_task(user.id, course_id=course.id))

    repo.delete(conn, Course, course.id)
    assert repo.list_class_sessions(conn, user.id) == []
    assert repo.get(conn, Task, task.id) is None


def test_session_end_must_follow_start(conn, user):
    course = repo.add(conn, Course(user.id, "CS1", "Intro"))
    with pytest.raises(sqlite3.IntegrityError):
        repo.add(conn, ClassSession(course.id, Weekday.MONDAY, time(10), time(9)))


def test_commitment_is_either_weekly_or_dated(conn, user):
    weekly = FixedCommitment(user.id, "Job", CommitmentKind.JOB, time(9), time(12), weekday=Weekday.SATURDAY)
    exam = FixedCommitment(user.id, "Exam", CommitmentKind.EXAM, time(9), time(11), date=date(2026, 12, 10))
    repo.add(conn, weekly)
    repo.add(conn, exam)
    assert len(repo.list_fixed_commitments(conn, user.id)) == 2

    for bad in (
        FixedCommitment(user.id, "Both", CommitmentKind.OTHER, time(9), time(10),
                        weekday=Weekday.MONDAY, date=date(2026, 12, 1)),
        FixedCommitment(user.id, "Neither", CommitmentKind.OTHER, time(9), time(10)),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            repo.add(conn, bad)


def test_dependencies(conn, user):
    a = repo.add(conn, make_task(user.id, "a"))
    b = repo.add(conn, make_task(user.id, "b"))
    repo.add_dependency(conn, b.id, a.id)
    repo.add_dependency(conn, b.id, a.id)  # duplicates are ignored
    assert repo.get_dependencies(conn, user.id) == {b.id: {a.id}}

    with pytest.raises(ValueError):
        repo.add_dependency(conn, a.id, a.id)

    repo.remove_dependency(conn, b.id, a.id)
    assert repo.get_dependencies(conn, user.id) == {}


def test_disruption_actions_and_plan(conn, user):
    disruption = repo.add(conn, Disruption(user.id, "Sick for two days", date(2026, 12, 1), date(2026, 12, 2)))
    task = repo.add(conn, make_task(user.id, disruption_id=disruption.id))
    repo.add(conn, RecoveryAction(disruption.id, "Email the professor", task_id=task.id))

    plan = repo.add(conn, Plan(user.id, "Deadlines first", disruption_id=disruption.id))
    repo.add(conn, PlannedBlock(plan.id, task.id, datetime(2026, 12, 3, 9), datetime(2026, 12, 3, 10), locked=True))

    assert len(repo.list_recovery_actions(conn, disruption.id)) == 1
    blocks = repo.list_plan_blocks(conn, plan.id)
    assert blocks[0].locked is True
    assert blocks[0].end == datetime(2026, 12, 3, 10)


def test_deleting_user_removes_everything(conn, user):
    repo.add(conn, Course(user.id, "CS1", "Intro"))
    repo.add(conn, make_task(user.id))
    repo.delete(conn, type(user), user.id)
    assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM course").fetchone()[0] == 0
