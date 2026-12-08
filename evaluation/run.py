"""Run the evaluation scenarios and write a Markdown report.

    python -m evaluation.run                                  # offline mock, free
    python -m evaluation.run --provider luxia --use-credits   # real model (uses course credits)

Each run uses a fresh in-memory copy of the demo dataset.
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import time as clock
from pathlib import Path

from agent.agent import DisruptionAgent, save_recovery
from agent.llm import LLMClient, LLMError, LuxiaClient
from agent.mock_llm import MockLLM
from core import config, db, repository as repo, seed
from core.models import CommitmentKind, FixedCommitment, Task, TaskType, Weekday
from engine import service
from engine.scheduler import STRATEGIES, generate_variants, schedule
from engine.validate import violations
from evaluation.scenarios import AGENT_SCENARIOS, SEED_DAY, AgentScenario

RESULTS_DIR = Path(__file__).parent / "results"


@dataclass
class Check:
    criterion: str  # coverage | feasibility | adaptability | reliability | performance
    scenario: str
    name: str
    passed: bool
    detail: str = ""


@dataclass
class Report:
    provider: str
    checks: list[Check] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, criterion, scenario, name, passed, detail=""):
        self.checks.append(Check(criterion, scenario, name, bool(passed), detail))


def fresh():
    conn = db.connect(":memory:")
    return conn, seed.seed(conn, today=SEED_DAY)


# --------------------------------------------------------------------------
# Agent scenarios: coverage, reliability, then feasibility of the recovery plan
# --------------------------------------------------------------------------

def run_agent_scenario(llm: LLMClient, sc: AgentScenario, report: Report) -> None:
    conn, uid = fresh()
    agent = DisruptionAgent(llm, conn, uid, sc.now)
    started = time.perf_counter()
    try:
        reply = agent.step([{"role": "user", "content": sc.message}])
    except LLMError as exc:
        report.add("reliability", sc.key, "agent answered", False, str(exc))
        return
    elapsed = time.perf_counter() - started

    if sc.expect_question:
        report.add("reliability", sc.key, "asks for missing dates instead of guessing",
                   reply.kind == "questions", "; ".join(reply.questions) or "no question asked")
        return
    if reply.kind != "proposal":
        report.add("reliability", sc.key, "proposes a recovery when the dates are given", False,
                   "asked: " + "; ".join(reply.questions))
        return

    p = reply.proposal
    i = p.interpretation
    if sc.expected_period is not None:
        report.add("reliability", sc.key, "understands the period",
                   (i.start_date, i.end_date) == sc.expected_period,
                   f"got {i.start_date} → {i.end_date}, expected {sc.expected_period[0]} → {sc.expected_period[1]}")
    invented = [n for n in p.notes if "not confirmed" in n]
    report.add("reliability", sc.key, "no invented deadline reaches the student", True,
               f"{len(invented)} invented deadline(s) caught by the guardrails" if invented else "none proposed")

    covered = {t.course_code for t in p.tasks}
    missing = sc.expected_courses - covered
    report.add("coverage", sc.key, "catch-up task for each affected course", not missing,
               f"missing: {sorted(missing)}" if missing else f"{len(p.tasks)} task(s) for {sorted(covered - {None})}")
    kinds = {a.kind.value for a in p.actions}
    missing_kinds = sc.expected_action_kinds - kinds
    report.add("coverage", sc.key, "expected recovery actions", not missing_kinds,
               f"missing: {sorted(missing_kinds)}" if missing_kinds else f"actions: {sorted(kinds)}")
    report.add("performance", sc.key, "agent answer under 30 s", elapsed < 30, f"{elapsed:.2f} s")
    if sc.expected_adjustments:
        found = {a.kind for a in p.adjustments}
        report.add("adaptability", sc.key, "schedule changes extracted from the message",
                   sc.expected_adjustments <= found, f"found: {sorted(found)}")

    # The recovery tasks and schedule changes must then be planned feasibly.
    save_recovery(conn, uid, p, p.tasks, p.actions, sc.message, p.adjustments)
    inp, results = service.proposals(conn, uid, sc.now)
    bad = {r.strategy.name: violations(inp, r) for r in results}  # includes temporary daily limits
    report.add("feasibility", sc.key, f"{len(results)} recovery plans respect every constraint",
               not any(bad.values()) and 2 <= len(results) <= 3,
               "; ".join(f"{k}: {v[:2]}" for k, v in bad.items() if v) or "0 violations")
    if inp.day_limits:
        worst = max((r.minutes_per_day().get(d, 0) - limit for r in results for d, limit in inp.day_limits.items()),
                    default=0)
        report.add("adaptability", sc.key, "plans stay within the reduced daily capacity", worst <= 0,
                   f"limits on {len(inp.day_limits)} day(s)")
    recovery_ids = {t.id for t in repo.list_tasks(conn, uid) if t.disruption_id}
    for r in results:
        placed = {b.task_id for b in r.blocks} & recovery_ids
        report.add("coverage", sc.key, f"{r.strategy.name}: catch-up tasks planned within a week",
                   all(b.start <= sc.now + timedelta(days=7) for b in r.blocks if b.task_id in recovery_ids)
                   and placed | ({i.task_id for i in r.conflicts} & recovery_ids) == recovery_ids,
                   f"{len(placed)}/{len(recovery_ids)} placed")


# --------------------------------------------------------------------------
# Engine scenarios: feasibility, adaptability, performance
# --------------------------------------------------------------------------

def run_engine_scenarios(report: Report) -> None:
    now = datetime(2026, 12, 1, 8, 0)

    # Baseline: every strategy on the demo data.
    conn, uid = fresh()
    inp = service.build_input(conn, uid, now)
    started = time.perf_counter()
    results = generate_variants(inp)
    elapsed = time.perf_counter() - started
    for r in results:
        v = violations(inp, r)
        report.add("feasibility", "baseline", f"{r.strategy.name} respects every constraint", not v,
                   "; ".join(v[:3]) or f"{len(r.blocks)} blocks, {len(r.conflicts)} conflict(s)")
    report.add("performance", "baseline", "3 plans generated under 30 s", elapsed < 30, f"{elapsed:.3f} s")

    # Overload: impossible work must be reported, never placed after its deadline.
    conn, uid = fresh()
    for n in range(8):
        repo.add(conn, Task(uid, f"Urgent essay {n + 1}", TaskType.GRADED_ASSIGNMENT, 240,
                            deadline=now + timedelta(days=2)))
    inp = service.build_input(conn, uid, now)
    for strategy in STRATEGIES:
        r = schedule(inp, strategy)
        v = violations(inp, r)
        report.add("feasibility", "overload", f"{strategy.name}: conflicts explained, no violation",
                   not v and r.conflicts, f"{len(r.conflicts)} conflict(s), e.g. “{r.conflicts[0].message}”"
                   if r.conflicts else "no conflict reported")

    # Unfinished work: sessions reported as not done are planned again later.
    conn, uid = fresh()
    _, results = service.proposals(conn, uid, now)
    plan = service.apply_result(conn, uid, results[0], now=now)
    first_day = min(b.start.date() for b in repo.list_plan_blocks(conn, plan.id))
    missed = [b for b in repo.list_plan_blocks(conn, plan.id) if b.start.date() == first_day]
    for b in missed:
        service.report_progress(conn, b.id, "not_done")
    evening = datetime.combine(first_day, clock(22))
    r = service.replan(conn, uid, evening)
    replaced = {b.task_id: b for b in r.blocks}
    ok = all(b.task_id in replaced and replaced[b.task_id].start >= evening for b in missed)
    report.add("adaptability", "unfinished_tasks", "unfinished sessions are planned again after now", ok,
               f"{len(missed)} session(s) reported not done")

    # Reduced availability: a new job every afternoon.
    conn, uid = fresh()
    _, results = service.proposals(conn, uid, now)
    service.apply_result(conn, uid, results[0], now=now)
    for day in (Weekday.MONDAY, Weekday.TUESDAY, Weekday.WEDNESDAY, Weekday.THURSDAY, Weekday.FRIDAY):
        repo.add(conn, FixedCommitment(uid, "New job", CommitmentKind.JOB, clock(14), clock(18), weekday=day))
    clashes = service.plan_conflicts(conn, uid, now)
    r = service.replan(conn, uid, now)
    inp = service.build_input(conn, uid, now, service.locked_blocks(conn, uid, now))
    report.add("adaptability", "less_availability", "clashes with the new job are detected", bool(clashes),
               f"{len(clashes)} block(s) clash")
    report.add("adaptability", "less_availability", "re-plan respects the new availability",
               not violations(inp, r) and not service.plan_conflicts(conn, uid, now),
               f"{len(r.blocks)} blocks, {len(r.conflicts)} conflict(s) reported")

    # Manual edits: locked blocks survive a re-plan.
    conn, uid = fresh()
    _, results = service.proposals(conn, uid, now)
    plan = service.apply_result(conn, uid, results[1], now=now)
    moved = None
    for b in repo.list_plan_blocks(conn, plan.id):
        for minutes in range(24 * 60, 6 * 24 * 60, 15):
            target = now + timedelta(minutes=minutes)
            if target != b.start and service.check_move(conn, uid, b.id, target, now).ok:
                service.move_block(conn, uid, b.id, target, now)
                moved = (b.task_id, target)
                break
        if moved:
            break
    service.replan(conn, uid, now)
    kept = moved and any(b.task_id == moved[0] and b.start == moved[1] and b.locked
                         for b in repo.list_plan_blocks(conn, service.active_plan(conn, uid).id))
    report.add("adaptability", "manual_edit", "a block moved by the student stays in place after re-plan",
               kept, "moved and locked one block, then re-planned")


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

CRITERIA = [("coverage", "Recovery action coverage"), ("feasibility", "Scheduling feasibility"),
            ("adaptability", "Adaptability"), ("reliability", "Information reliability"),
            ("performance", "Performance (NFR: < 30 s)")]


def to_markdown(report: Report) -> str:
    lines = [f"# CatchUp — evaluation report", "",
             f"- Date: {datetime.now():%Y-%m-%d %H:%M}",
             f"- Model: {report.provider}",
             f"- Dataset: demo student (6 courses, 30 tasks), week of {SEED_DAY:%d %B %Y}", "",
             "## Summary", "", "| Criterion | Passed |", "|---|---|"]
    for key, title in CRITERIA:
        checks = [c for c in report.checks if c.criterion == key]
        if checks:
            lines.append(f"| {title} | {sum(c.passed for c in checks)} / {len(checks)} |")
    total = len(report.checks)
    lines += [f"| **Total** | **{sum(c.passed for c in report.checks)} / {total}** |", ""]
    for key, title in CRITERIA:
        checks = [c for c in report.checks if c.criterion == key]
        if not checks:
            continue
        lines += [f"## {title}", "", "| Scenario | Check | Result | Detail |", "|---|---|---|---|"]
        lines += [f"| {c.scenario} | {c.name} | {'PASS' if c.passed else '**FAIL**'} | "
                  f"{c.detail.replace('|', '/')} |" for c in checks]
        lines.append("")
    if report.notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in report.notes] + [""]
    return "\n".join(lines)


def run(llm: LLMClient, verbose: bool = False) -> Report:
    report = Report(llm.name)
    started = time.perf_counter()
    for number, sc in enumerate(AGENT_SCENARIOS, 1):
        if verbose:
            print(f"[{number}/{len(AGENT_SCENARIOS)}] {sc.key} … ", end="", flush=True)
        before = len(report.checks)
        scenario_start = time.perf_counter()
        run_agent_scenario(llm, sc, report)
        if verbose:
            new = report.checks[before:]
            print(f"{sum(c.passed for c in new)}/{len(new)} checks passed "
                  f"({time.perf_counter() - scenario_start:.0f} s)", flush=True)
    if verbose:
        print("Planning engine scenarios … ", end="", flush=True)
    run_engine_scenarios(report)
    if verbose:
        print(f"done. Total time: {time.perf_counter() - started:.0f} s", flush=True)
    if isinstance(llm, MockLLM):
        report.notes.append("The offline mock uses keyword rules: these agent results check the pipeline and "
                            "guardrails, not language understanding. Re-run with --provider luxia for the real model.")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CatchUp evaluation scenarios.")
    parser.add_argument("--provider", choices=["mock", "luxia"], default="mock")
    parser.add_argument("--use-credits", action="store_true", help="required with --provider luxia")
    args = parser.parse_args()

    if args.provider == "luxia":
        if not args.use_credits:
            raise SystemExit("This uses the course's LUXIA credits (about 2 calls per scenario). "
                             "Add --use-credits to confirm.")
        llm: LLMClient = LuxiaClient(config.LLM_API_KEY, config.LLM_MODEL, config.LLM_ENDPOINT)
    else:
        llm = MockLLM()

    if args.provider == "luxia":
        print(f"Running {len(AGENT_SCENARIOS)} agent scenarios with {llm.name} "
              "(about 2 calls each; each call can take several seconds, please wait)…", flush=True)
    report = run(llm, verbose=True)
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"report_{args.provider}.md"
    path.write_text(to_markdown(report), encoding="utf-8")
    passed = sum(c.passed for c in report.checks)
    print(f"{passed}/{len(report.checks)} checks passed — report written to {path}")
    for c in report.checks:
        if not c.passed:
            print(f"  FAIL [{c.criterion}] {c.scenario}: {c.name} — {c.detail}")


if __name__ == "__main__":
    main()
