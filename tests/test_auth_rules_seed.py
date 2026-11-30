from datetime import date

import pytest

from core import auth, seed
from core import repository as repo
from core.models import Task, TaskType
from core.rules import BASE_PRIORITY, base_priority


# --- Authentication ---------------------------------------------------------

def test_password_is_hashed_and_verified(conn):
    user = auth.register(conn, "bob", "correct-horse")
    assert user.password_hash != "correct-horse"
    assert auth.authenticate(conn, "bob", "correct-horse").id == user.id
    assert auth.authenticate(conn, "bob", "wrong-password") is None
    assert auth.authenticate(conn, "nobody", "correct-horse") is None


def test_register_validation(conn):
    with pytest.raises(ValueError):
        auth.register(conn, "bob", "short")
    with pytest.raises(ValueError):
        auth.register(conn, "  ", "long-enough")
    auth.register(conn, "bob", "long-enough")
    with pytest.raises(ValueError):
        auth.register(conn, "bob", "another-one")


# --- Priority rules ---------------------------------------------------------

def test_every_task_type_has_a_base_priority():
    assert set(BASE_PRIORITY) == set(TaskType)


def test_graded_work_beats_optional_exercises():
    assert BASE_PRIORITY[TaskType.EXAM_REVISION] > BASE_PRIORITY[TaskType.EXERCISE]
    assert BASE_PRIORITY[TaskType.GRADED_ASSIGNMENT] > BASE_PRIORITY[TaskType.READING]


def test_priority_override():
    task = Task(user_id=1, title="t", type=TaskType.EXERCISE, duration_minutes=30)
    assert base_priority(task) == BASE_PRIORITY[TaskType.EXERCISE]
    task.priority_override = 95
    assert base_priority(task) == 95


# --- Synthetic dataset ------------------------------------------------------

def test_seed_matches_prototype_scope(conn):
    uid = seed.seed(conn, today=date(2026, 12, 1))

    assert 5 <= len(repo.list_courses(conn, uid)) <= 10
    tasks = repo.list_tasks(conn, uid)
    assert 20 <= len(tasks) <= 50
    assert repo.list_class_sessions(conn, uid)
    assert repo.list_study_windows(conn, uid)
    assert any(t.is_assumption for t in tasks)
    assert auth.authenticate(conn, seed.DEMO_USERNAME, seed.DEMO_PASSWORD)


def test_seed_dependencies_have_no_cycle(conn):
    uid = seed.seed(conn, today=date(2026, 12, 1))
    deps = repo.get_dependencies(conn, uid)
    assert deps

    visiting, done = set(), set()

    def visit(node):
        assert node not in visiting, "dependency cycle"
        if node in done:
            return
        visiting.add(node)
        for parent in deps.get(node, ()):
            visit(parent)
        visiting.remove(node)
        done.add(node)

    for node in deps:
        visit(node)


def test_seed_prerequisites_are_due_before_dependents(conn):
    uid = seed.seed(conn, today=date(2026, 12, 1))
    tasks = {t.id: t for t in repo.list_tasks(conn, uid)}
    for task_id, prerequisites in repo.get_dependencies(conn, uid).items():
        for pre_id in prerequisites:
            assert tasks[pre_id].deadline <= tasks[task_id].deadline
