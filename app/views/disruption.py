"""Report a disruption (FR2, FR3): chat with the agent, review its proposal, confirm.

Nothing is saved until the student confirms. Confirming creates the catch-up
tasks and actions, then opens the Planner with new proposals.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dataclasses import replace

from agent.agent import DisruptionAgent, Proposal, ProposedAction, ProposedTask, save_recovery
from agent.llm import LLMError, get_client
from app.ui import current_user, flash, get_conn, label, show_flash
from core import repository as repo
from engine import service

STATE = "disruption_chat"
INTRO = ("Tell me what happened: for example *“I was sick on Monday and Tuesday and missed my classes”* "
         "or *“I couldn't finish my lab report”*. I'll work out what you missed and what to do next.")


def _state() -> dict:
    return st.session_state.setdefault(STATE, {"messages": [], "proposal": None, "error": None})


def _reset() -> None:
    st.session_state.pop(STATE, None)


def _run_agent(conn, user, state: dict) -> None:
    try:
        llm = get_client()
        with st.spinner("Analysing your situation…"):
            reply = DisruptionAgent(llm, conn, user.id).step(state["messages"])
    except LLMError as exc:
        state["error"] = str(exc)
        return
    state["error"] = None
    if reply.kind == "questions":
        state["messages"].append({"role": "assistant", "content": "\n".join(f"- {q}" for q in reply.questions)})
    else:
        state["proposal"] = reply.proposal


def _review(conn, user, proposal: Proposal, state: dict) -> None:
    i, impact = proposal.interpretation, proposal.impact
    tasks_by_id = {t.id: t for t in impact.affected_tasks}

    st.subheader("What I understood")
    with st.container(border=True):
        period = (f"{i.start_date:%A %d %B}" if i.start_date == i.end_date
                  else f"{i.start_date:%A %d %B} → {i.end_date:%A %d %B}")
        st.markdown(f"**{i.summary}**  \nPeriod: {period} · Courses: "
                    f"{', '.join(i.course_codes) if i.course_codes else 'all courses in the period'}")
        c1, c2 = st.columns(2)
        c1.markdown("**Confirmed**\n" + ("".join(f"\n- {c}" for c in i.confirmed) or "\n- —"))
        c2.markdown("**Assumed** (check these)\n" + ("".join(f"\n- {a}" for a in i.assumptions) or "\n- —"))

    st.subheader("Impact")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"**Missed classes ({len(impact.missed_sessions)})**")
        for s in impact.missed_sessions:
            st.markdown(f"- {s.title} · {s.start:%a %d %b, %H:%M}")
        for e in impact.missed_exams:
            st.markdown(f"- :red[**Exam:** {e.title} · {e.start:%a %d %b, %H:%M}]")
        if not impact.missed_sessions and not impact.missed_exams:
            st.caption("No class in this period.")
    with c2:
        st.markdown(f"**Affected tasks ({len(impact.affected_tasks)})**")
        for t in impact.affected_tasks:
            risk = impact.at_risk.get(t.id)
            due = f" · due {t.deadline:%a %d %b %H:%M}" if t.deadline else ""
            st.markdown(f"- {t.title}{due}" + (f"  \n  :red[⚠ {risk}]" if risk else ""))
        if not impact.affected_tasks:
            st.caption("No pending task affected.")

    st.subheader("Proposed recovery")
    if proposal.explanation:
        st.markdown(f"*{proposal.explanation}*")
    for note in proposal.notes:
        st.info(note)

    st.markdown("**Catch-up tasks** — durations are estimates: adjust them, untick what you don't need.")
    tasks_df = pd.DataFrame([{"Keep": True, "Title": t.title, "Course": t.course_code or "—",
                              "Duration (min)": t.duration_minutes, "Why": t.reason} for t in proposal.tasks],
                            columns=["Keep", "Title", "Course", "Duration (min)", "Why"])
    edited_tasks = st.data_editor(
        tasks_df, hide_index=True, width="stretch", key="recovery_tasks", disabled=["Course", "Why"],
        column_config={"Duration (min)": st.column_config.NumberColumn(min_value=15, max_value=480, step=15)})

    st.markdown("**Actions** — CatchUp never contacts anyone for you: these are reminders.")
    actions_df = pd.DataFrame([{"Keep": True, "Action": a.description, "Type": label(a.kind)}
                               for a in proposal.actions], columns=["Keep", "Action", "Type"])
    edited_actions = st.data_editor(actions_df, hide_index=True, width="stretch", key="recovery_actions",
                                    disabled=["Type"])

    kept_adjustments, kept_keys = [], []  # kept_keys: widget key of each kept capacity's hours input
    if proposal.adjustments:
        st.markdown("**Changes to your schedule** — from what you told me. Untick what is wrong. "
                    "Temporary limits end on their last day or when you close this disruption.")
        for i, adj in enumerate(proposal.adjustments):
            with st.container(border=True):
                c_keep, c_text = st.columns([0.6, 9], vertical_alignment="center")
                keep = c_keep.checkbox("Keep", value=True, key=f"adj_keep_{i}", label_visibility="collapsed")
                c_text.markdown(f"**{adj.description}**" + (f"  \n:gray[you said: “{adj.source}”]" if adj.source else ""))
                if adj.kind == "capacity":
                    st.session_state.setdefault(f"adj_hours_{i}", adj.minutes / 60)
                    hours = st.number_input("Maximum hours of study per day", min_value=0.0, max_value=12.0,
                                            step=0.5, key=f"adj_hours_{i}")
                    adj = replace(adj, minutes=int(round(hours * 60 / 15) * 15),
                                  description=adj.description.replace(f"{adj.minutes / 60:g} h", f"{hours:g} h"))
                if keep:
                    kept_adjustments.append(adj)
                    kept_keys.append(f"adj_hours_{i}" if adj.kind == "capacity" else None)

    extension_actions = _show_tradeoffs(conn, user, proposal, kept_adjustments, kept_keys, edited_tasks)

    c1, c2, _ = st.columns([2, 1, 2])
    if c1.button("Confirm and plan my recovery", type="primary", width="stretch"):
        kept_tasks = [ProposedTask(row["Title"].strip(), t.course_code, t.type, int(row["Duration (min)"]),
                                   t.deadline, t.is_assumption, t.reason)
                      for t, (_, row) in zip(proposal.tasks, edited_tasks.iterrows())
                      if row["Keep"] and str(row["Title"]).strip()]
        kept_actions = [ProposedAction(row["Action"].strip(), a.kind, a.course_code, a.deadline)
                        for a, (_, row) in zip(proposal.actions, edited_actions.iterrows())
                        if row["Keep"] and str(row["Action"]).strip()]
        existing = {a.description for a in kept_actions}
        kept_actions += [a for a in extension_actions if a.description not in existing]
        first_message = next((m["content"] for m in state["messages"] if m["role"] == "user"), "")
        disruption = save_recovery(conn, user.id, proposal, kept_tasks, kept_actions, first_message,
                                   kept_adjustments)
        st.session_state.proposals = service.proposals(conn, user.id)
        st.session_state.proposals_disruption = disruption.id
        _reset()
        flash(f"{len(kept_tasks)} catch-up task(s), {len(kept_actions)} action(s) and "
              f"{len(kept_adjustments)} schedule change(s) saved. Choose a plan.")
        from app.navigation import page
        st.switch_page(page("planner"))
    if c2.button("Start over", width="stretch"):
        _reset()
        st.rerun()


def _use_hours(key: str, hours: float) -> None:
    st.session_state[key] = hours  # runs before the rerun, so the input can still be changed


def _show_tradeoffs(conn, user, proposal: Proposal, kept_adjustments, kept_keys, edited_tasks) -> list[ProposedAction]:
    """Simulate the schedule with the requested limits, say what they cost and how to fix it.

    Returns the "ask for an extension" actions to add for deadlines that no
    longer fit, so the student does not have to think of them.
    """
    from core.models import ActionKind, AdjustmentKind, PlanAdjustment, Task

    pairs = [(PlanAdjustment(user.id, 0, AdjustmentKind(a.kind), a.start_date, a.end_date, a.start_time,
                             a.end_time, a.minutes, note=a.description), key)
             for a, key in zip(kept_adjustments, kept_keys) if a.kind in ("capacity", "unavailable", "study_window")]
    if not pairs:
        return []
    changes = [change for change, _ in pairs]
    catch_up = [Task(user.id, row["Title"], t.type, int(row["Duration (min)"]), deadline=t.deadline,
                     disruption_id=0, id=-(i + 1))
                for i, (t, (_, row)) in enumerate(zip(proposal.tasks, edited_tasks.iterrows())) if row["Keep"]]
    with st.spinner("Checking these changes against your deadlines…"):
        result = service.simulate_changes(conn, user.id, changes, catch_up)
    if result.ok:
        st.success("These changes fit with your deadlines.")
        return []

    st.warning("**These changes conflict with your schedule.**\n\n" + "\n".join(f"- {m}" for m in result.messages()))

    if result.impossible:
        # 1. The lightest daily limit that still keeps every deadline, applied in one click.
        for index, (change, key) in enumerate(pairs):
            if change.kind != AdjustmentKind.CAPACITY or key is None:
                continue
            with st.spinner("Looking for a limit that keeps your deadlines…"):
                minutes = service.lightest_capacity(conn, user.id, changes, index, catch_up)
            span = f"{change.start_date:%a %d %b}" + (f" – {change.end_date:%a %d %b}"
                                                      if change.end_date != change.start_date else "")
            if minutes is None:
                st.info(f"No daily limit for {span} is enough to keep these deadlines: asking for an extension "
                        "is the way out.")
            else:
                c1, c2 = st.columns([4, 1], vertical_alignment="center")
                c1.info(f"The lightest limit for {span} that keeps all your deadlines is **{minutes / 60:g} h per day** "
                        f"(you asked for {change.minutes / 60:g} h).")
                c2.button(f"Use {minutes / 60:g} h/day", key=f"use_{key}", type="primary", width="stretch",
                          on_click=_use_hours, args=(key, minutes / 60))

    # 2. Deadlines that no longer fit: an "ask for an extension" reminder for each.
    codes = {c.id: c.code for c in repo.list_courses(conn, user.id)}
    actions = [ProposedAction(
        f"Ask for an extension for “{t.title}” (due {t.deadline:%a %d %b %H:%M}): it does not fit your reduced study time",
        ActionKind.REQUEST_EXTENSION, codes.get(t.course_id), None)
        for t in result.impossible if t.id and t.id > 0 and t.deadline]
    if actions:
        st.caption("If you keep these limits, these reminders will be added to your recovery checklist:  \n"
                   + "  \n".join(f"• {a.description}" for a in actions))
    return actions


def render() -> None:
    show_flash()
    conn, user = get_conn(), current_user()
    state = _state()
    try:
        llm_name = get_client().name
    except LLMError as exc:
        st.title("Report a disruption")
        st.error(f"The AI is not configured: {exc}")
        return

    st.title("Report a disruption")
    if llm_name.startswith("Offline"):
        st.caption("Offline demo mode: answers come from simple rules, no AI is called and no credits are used. "
                   "Set LLM_PROVIDER=luxia in .env to use the real model.")
    elif llm_name:
        st.caption(f"Model: {llm_name}")

    with st.chat_message("assistant"):
        st.markdown(INTRO)
    for m in state["messages"]:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    if state["error"]:
        st.error(f"The assistant could not answer: {state['error']}")
        if st.button("Try again"):
            _run_agent(conn, user, state)
            st.rerun()

    if state["proposal"] is not None:
        _review(conn, user, state["proposal"], state)
        return

    if prompt := st.chat_input("Describe what happened…"):
        state["messages"].append({"role": "user", "content": prompt})
        _run_agent(conn, user, state)
        st.rerun()
    if state["messages"] and st.button("Start over"):
        _reset()
        st.rerun()
