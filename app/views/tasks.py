"""Task management (FR1): create, view, edit, delete tasks and their prerequisites."""

from __future__ import annotations

import sqlite3
from datetime import datetime, time

import pandas as pd
import streamlit as st

from app.ui import current_user, flash, get_conn, label, show_flash
from core import repository as repo
from core.models import Task, TaskStatus, TaskType
from core.rules import base_priority
from core.tasks import set_prerequisites


def _course_label(courses: dict, course_id: int | None) -> str:
    return courses[course_id].code if course_id in courses else "—"


def task_form(conn: sqlite3.Connection, user_id: int, task: Task | None) -> None:
    """Form to add a task (task=None) or edit an existing one."""
    is_new = task is None
    task = task or Task(user_id=user_id, title="", type=TaskType.GRADED_ASSIGNMENT, duration_minutes=60)
    key = "new" if is_new else str(task.id)
    courses = repo.list_courses(conn, user_id)
    others = [t for t in repo.list_tasks(conn, user_id) if t.id != task.id]
    current_prereqs = repo.get_dependencies(conn, user_id).get(task.id, set()) if not is_new else set()

    with st.form(f"task_form_{key}", clear_on_submit=is_new):
        title = st.text_input("Title", task.title, key=f"title_{key}")
        c1, c2, c3 = st.columns(3)
        course = c1.selectbox("Course", [None, *courses], key=f"course_{key}",
                              index=next((i + 1 for i, c in enumerate(courses) if c.id == task.course_id), 0),
                              format_func=lambda c: "— (no course)" if c is None else f"{c.code} — {c.name}")
        task_type = c2.selectbox("Type", list(TaskType), index=list(TaskType).index(task.type),
                                 format_func=label, key=f"type_{key}")
        status = c3.selectbox("Status", list(TaskStatus), index=list(TaskStatus).index(task.status),
                              format_func=label, key=f"status_{key}")

        c4, c5, c6 = st.columns(3)
        has_deadline = c4.checkbox("Has a deadline", task.deadline is not None or is_new, key=f"has_dl_{key}")
        deadline_day = c5.date_input("Deadline date", (task.deadline or datetime.now()).date(),
                                     format="DD/MM/YYYY", key=f"dl_day_{key}")
        deadline_time = c6.time_input("Deadline time", task.deadline.time() if task.deadline else time(23, 59),
                                      step=900, key=f"dl_time_{key}")

        c7, c8, c9 = st.columns(3)
        duration = c7.number_input("Duration (minutes)", min_value=15, max_value=12 * 60, step=15,
                                   value=task.duration_minutes, key=f"duration_{key}",
                                   help="One task is planned as one block: split long work into several tasks.")
        override = c8.number_input("Priority override (optional)", min_value=0, max_value=200, step=5,
                                   value=task.priority_override, key=f"prio_{key}",
                                   help="Leave empty to use the default priority of the task type.")
        c9.markdown("&nbsp;")
        is_assumption = c9.checkbox("Estimated (not confirmed)", task.is_assumption, key=f"assume_{key}",
                                    help="Tick if the duration or deadline is a guess.")

        if others:
            prereqs = st.multiselect(
                "Must be done after (prerequisites)", others, key=f"prereqs_{key}",
                default=[t for t in others if t.id in current_prereqs],
                format_func=lambda t: t.title,
                placeholder="Choose the tasks that must be finished before this one",
                help="Pick among your existing tasks. To link two new tasks, add both first, "
                     "then edit the second one.",
            )
        else:
            prereqs = []
            st.caption("Must be done after (prerequisites): none available yet. Prerequisites are chosen "
                       "among your existing tasks; add the other tasks first, then edit this one to link them.")
        notes = st.text_area("Notes", task.notes, height=68, key=f"notes_{key}")

        if is_new:
            submitted, deleted = st.form_submit_button("Add task", type="primary"), False
        else:
            b1, b2 = st.columns(2)
            submitted = b1.form_submit_button("Save changes", type="primary", width="stretch")
            deleted = b2.form_submit_button("Delete task", width="stretch")

    if deleted:
        repo.delete(conn, Task, task.id)
        flash("Task deleted")
        st.rerun()
    if not submitted:
        return
    if not title.strip():
        st.error("A title is required.")
        return

    task.title = title.strip()
    task.course_id = course.id if course else None
    task.type, task.status = task_type, status
    task.deadline = datetime.combine(deadline_day, deadline_time) if has_deadline else None
    task.duration_minutes = int(duration)
    task.priority_override = int(override) if override is not None else None
    task.is_assumption = is_assumption
    task.notes = notes.strip()

    saved = repo.add(conn, task) if is_new else task
    if not is_new:
        repo.update(conn, task)
    try:
        set_prerequisites(conn, user_id, saved.id, {t.id for t in prereqs})
    except ValueError as exc:
        st.error(f"Task saved, but prerequisites were not changed: {exc}")
        return
    flash("Task added" if is_new else "Task updated")
    st.rerun()


def render() -> None:
    show_flash()
    conn, user = get_conn(), current_user()
    st.title("Tasks")

    with st.expander("➕ Add a task", expanded=False):
        task_form(conn, user.id, None)

    courses = {c.id: c for c in repo.list_courses(conn, user.id)}
    f1, f2, f3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    course_filter = f1.multiselect("Course", list(courses.values()), format_func=lambda c: c.code)
    type_filter = f2.multiselect("Type", list(TaskType), format_func=label)
    show_done = f3.toggle("Show done tasks")

    tasks = repo.list_tasks(conn, user.id, include_done=show_done)
    if course_filter:
        tasks = [t for t in tasks if t.course_id in {c.id for c in course_filter}]
    if type_filter:
        tasks = [t for t in tasks if t.type in type_filter]
    tasks.sort(key=lambda t: (t.deadline is None, t.deadline or datetime.max))

    if not tasks:
        st.info("No tasks match. Add one above.")
        return

    deps = repo.get_dependencies(conn, user.id)
    titles = {t.id: t.title for t in repo.list_tasks(conn, user.id)}
    now = datetime.now()
    df = pd.DataFrame([{
        "Title": t.title,
        "Course": _course_label(courses, t.course_id),
        "Type": label(t.type),
        "Deadline": t.deadline,
        "Duration": f"{t.duration_minutes // 60}h{t.duration_minutes % 60:02d}",
        "Priority": base_priority(t),
        "Status": label(t.status),
        "Flags": " ".join(filter(None, [
            "⚠️ overdue" if t.deadline and t.deadline < now and t.status != TaskStatus.DONE else "",
            "≈ estimate" if t.is_assumption else "",
        ])),
        "After": ", ".join(titles[d] for d in sorted(deps.get(t.id, ()))),
    } for t in tasks])

    st.caption(f"{len(tasks)} task(s). Click a row to edit it.")
    selection = st.dataframe(
        df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={"Deadline": st.column_config.DatetimeColumn(format="ddd DD MMM, HH:mm")},
        key="task_table",
    )
    rows = [r for r in selection.selection.rows if r < len(tasks)]
    if rows:
        selected = tasks[rows[0]]
        st.subheader(f"Edit: {selected.title}")
        task_form(conn, user.id, selected)
