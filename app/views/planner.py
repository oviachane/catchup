"""Planner: compare 2-3 proposals, choose one, then adjust it by drag and drop.

Two states:
- proposals: one tab per variant with a calendar preview and "Choose this plan";
- active plan: an editable calendar. A dragged block is checked, then locked
  in place; "Re-plan around my changes" re-runs the engine around locked blocks.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import streamlit as st

from app import calendar_view as cv
from app.ui import current_user, flash, get_conn, hhmm, show_flash
from core import calendar, repository as repo
from core.models import PlannedBlock, Task, TaskStatus
from engine import service

KEY = "planner_cal"


def _week_events(conn, user_id, week_start, blocks, tasks, courses, editable_blocks, preview=False):
    week_end = week_start + timedelta(days=6)
    return (
        cv.study_hour_events(repo.list_study_windows(conn, user_id), week_start)
        + cv.timetable_events(calendar.events_between(conn, user_id, week_start, week_end), editable=False)
        + cv.block_events([b for b in blocks if week_start <= b.start.date() <= week_end],
                          tasks, courses, editable=editable_blocks, preview=preview)
    )


def _show_issues(result, tasks) -> None:
    for issue in result.conflicts:
        st.error(f"**{tasks[issue.task_id].title}** — {issue.message}", icon="⛔")
    if result.warnings:
        with st.expander(f"{len(result.warnings)} point(s) to check"):
            for issue in result.warnings:
                st.markdown(f"- **{tasks[issue.task_id].title}** — {issue.message}")


# --------------------------------------------------------------------------
# State 1: proposals
# --------------------------------------------------------------------------

def _render_proposals(conn, user, tasks, courses) -> None:
    inp, results = st.session_state.proposals
    st.subheader("Choose a plan")
    st.caption(f"{len(results)} proposal(s) generated at {inp.now:%H:%M}. "
               "Compare them, then choose the one that suits you. You can adjust it afterwards.")
    if st.button("Cancel"):
        del st.session_state.proposals
        st.session_state.pop("proposals_disruption", None)
        st.rerun()

    # One version at a time: a calendar drawn inside a hidden tab gets a zero size.
    names = [r.strategy.name for r in results]
    chosen_name = st.radio("Proposal", names, horizontal=True, key="proposal_choice")
    result = results[names.index(chosen_name)]

    st.markdown(f"*{result.strategy.description}*  \n**{result.summary}**")
    _show_issues(result, tasks)
    if st.button(f"Choose “{result.strategy.name}”", type="primary", key=f"choose_{result.strategy.key}"):
        service.apply_result(conn, user.id, result, now=inp.now,
                             disruption_id=st.session_state.pop("proposals_disruption", None))
        del st.session_state.proposals
        st.session_state.pop("proposal_choice", None)
        flash(f"Plan “{result.strategy.name}” applied")
        st.rerun()
    st.caption("This is a preview. Once you choose a plan, you can drag its blocks to adjust it.")

    week = cv.week_picker(KEY)
    blocks = [PlannedBlock(0, b.task_id, b.start, b.end, b.locked) for b in result.blocks]
    cv.week_calendar(_week_events(conn, user.id, week, blocks, tasks, courses, False, preview=True),
                     week, key=f"{KEY}_{result.strategy.key}", editable=False)
    cv.legend()


# --------------------------------------------------------------------------
# State 2: active plan
# --------------------------------------------------------------------------

def _block_panel(conn, user, block: PlannedBlock, task: Task, courses) -> None:
    with st.container(border=True):
        code = f"{courses[task.course_id]} · " if task.course_id in courses else ""
        st.markdown(f"**{code}{task.title}**  \n"
                    f"{block.start:%A %d %B}, {hhmm(block.start)}–{hhmm(block.end)}"
                    + (f" · due {task.deadline:%a %d %b %H:%M}" if task.deadline else "")
                    + (" · 🔒 locked" if block.locked else ""))
        c1, c2, c3 = st.columns(3)
        if block.locked and c1.button("Unlock", width="stretch", help="Let the engine move it when re-planning"):
            service.set_locked(conn, block.id, False)
            st.rerun()
        if not block.locked and c1.button("Lock here", width="stretch", help="Keep it here when re-planning"):
            service.set_locked(conn, block.id, True)
            st.rerun()
        if task.status != TaskStatus.DONE and c2.button("Mark task as done", width="stretch"):
            task.status = TaskStatus.DONE
            repo.update(conn, task)
            flash(f"Done: {task.title}")
            st.rerun()
        if c3.button("Close", width="stretch"):
            st.session_state.pop("selected_block", None)
            st.rerun()


def _check_in(conn, user, tasks, courses) -> None:
    """Ask what happened during past sessions (FR7)."""
    to_review = [b for b in service.blocks_to_review(conn, user.id) if b.task_id in tasks]
    if not to_review:
        return
    with st.container(border=True):
        st.markdown(f"**How did it go?** {len(to_review)} planned session(s) have passed. "
                    "Unfinished work goes back to be planned at the next re-plan.")
        for b in to_review[:6]:
            t = tasks[b.task_id]
            code = f"{courses[t.course_id]} · " if t.course_id in courses else ""
            c1, c2, c3, c4 = st.columns([4, 1, 1.3, 1.2], vertical_alignment="center")
            c1.markdown(f"{code}**{t.title}**  \n:gray[{b.start:%a %d %b}, {hhmm(b.start)}–{hhmm(b.end)}]")
            if c2.button("Done", key=f"ci_done_{b.id}", width="stretch"):
                service.report_progress(conn, b.id, "done")
                flash(f"Done: {t.title}")
                st.rerun()
            with c3.popover("Partly done", width="stretch"):
                left = st.number_input("Minutes still needed", min_value=15, max_value=12 * 60, step=15,
                                       value=max(15, t.duration_minutes // 2), key=f"ci_left_{b.id}")
                if st.button("Save", key=f"ci_partial_{b.id}", type="primary"):
                    service.report_progress(conn, b.id, "partial", int(left))
                    flash(f"{t.title}: {int(left)} min left, re-plan to place it")
                    st.rerun()
            if c4.button("Not done", key=f"ci_not_{b.id}", width="stretch"):
                service.report_progress(conn, b.id, "not_done")
                flash(f"{t.title} will be planned again at the next re-plan")
                st.rerun()


def _temporary_changes(conn, user) -> None:
    """Availability changes from open disruptions, with a way to remove them."""
    from core.models import PlanAdjustment

    adjustments = [a for a in repo.active_adjustments(conn, user.id) if a.end_date >= datetime.now().date()]
    if not adjustments:
        return
    with st.container(border=True):
        st.markdown("**Temporary changes to your availability** (from a reported disruption). "
                    "Re-plan after removing one.")
        for a in adjustments:
            c1, c2 = st.columns([6, 1], vertical_alignment="center")
            c1.markdown(a.note)
            if c2.button("Remove", key=f"adj_remove_{a.id}", type="tertiary"):
                repo.delete(conn, PlanAdjustment, a.id)
                flash("Change removed. Re-plan to use the freed time.")
                st.rerun()


def _render_active(conn, user, plan, tasks, courses) -> None:
    st.subheader(f"Your plan: {plan.variant_name}")
    st.caption("Drag a task block to move it: it is checked, then locked 🔒 in place. "
               "Click a block for details. Use “Re-plan around my changes” to reorganise the rest.")

    c1, c2, _ = st.columns([2, 2, 3])
    if c1.button("Re-plan around my changes", type="primary", width="stretch"):
        result = service.replan(conn, user.id)
        st.session_state.replan_issues = result
        flash("Plan updated around your locked blocks")
        st.rerun()
    if c2.button("See new proposals", width="stretch", help="Locked blocks are kept"):
        st.session_state.proposals = service.proposals(conn, user.id)
        st.rerun()

    if "replan_issues" in st.session_state:
        _show_issues(st.session_state.pop("replan_issues"), tasks)

    _check_in(conn, user, tasks, courses)
    _temporary_changes(conn, user)

    conflicts = service.plan_conflicts(conn, user.id)
    if conflicts:
        st.error(f"{len(conflicts)} planned block(s) no longer fit your timetable: "
                 + "; ".join(f"“{tasks[b.task_id].title}” {reason}" for b, reason in conflicts[:3] if b.task_id in tasks)
                 + ("…" if len(conflicts) > 3 else "") + ". Re-plan to move them (locked ones are freed).")

    unplanned = service.unplanned_tasks(conn, user.id)
    if unplanned:
        st.warning(f"{len(unplanned)} pending task(s) are not in your plan (new, or they could not be placed): "
                   + ", ".join(t.title for t in unplanned[:5]) + ("…" if len(unplanned) > 5 else "")
                   + ". Re-plan to include them.")

    blocks = repo.list_plan_blocks(conn, plan.id)
    week = cv.week_picker(KEY)
    action = cv.week_calendar(_week_events(conn, user.id, week, blocks, tasks, courses, True), week, key=KEY)
    cv.legend()

    if action and action.source == "block":
        if action.kind == "click":
            st.session_state.selected_block = action.source_id
        elif action.kind == "move":
            check = service.move_block(conn, user.id, action.source_id, action.start)
            cv.refresh(KEY)
            if check.ok:
                flash("Block moved and locked 🔒" + (f" — {' '.join(check.warnings)}" if check.warnings else ""))
            else:
                st.session_state.move_errors = check.errors
            st.rerun()

    for error in st.session_state.pop("move_errors", []):
        st.error(f"Move refused: {error}", icon="⛔")

    selected = st.session_state.get("selected_block")
    block = repo.get(conn, PlannedBlock, selected) if selected else None
    if block and block.plan_id == plan.id and block.task_id in tasks:
        _block_panel(conn, user, block, tasks[block.task_id], courses)


def render() -> None:
    show_flash()
    conn, user = get_conn(), current_user()
    st.title("Planner")

    if not repo.list_study_windows(conn, user.id):
        st.warning("Set your study hours in Timetable first.")
        return
    tasks = {t.id: t for t in repo.list_tasks(conn, user.id)}
    courses = {c.id: c.code for c in repo.list_courses(conn, user.id)}

    if "proposals" in st.session_state:
        _render_proposals(conn, user, tasks, courses)
        return

    plan = service.active_plan(conn, user.id)
    if plan is None:
        st.caption("CatchUp fits your pending tasks into your free study time, around your classes "
                   "and commitments, and proposes up to three different plans.")
        if not any(t.status != TaskStatus.DONE for t in tasks.values()):
            st.info("Add some tasks first, then come back to plan them.")
            return
        if st.button("Generate plans", type="primary"):
            st.session_state.proposals = service.proposals(conn, user.id)
            st.rerun()
        return
    _render_active(conn, user, plan, tasks, courses)
