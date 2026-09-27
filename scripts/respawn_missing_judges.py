#!/usr/bin/env python3
"""Deterministic Dual-Judge missing-transcript respawn planner (Issue #331).

Run 2 collect adapter companion: after collect_judge_transcripts reports
missing judge transcripts (Run 1 "accepted" != transcript-on-disk; incidents
2026-09-16 / 09-21 / 09-26), this script deterministically decides WHICH
missing (case_id, judge_id) pairs may be re-spawned, enforces the bounded
retry budget, and journals every decision. It never spawns anything itself
(Python cannot call sessions_spawn) — it emits a ``respawn-tasks.json``
whose entries carry the plan's ``spawn_task_text`` VERBATIM (byte-for-byte
reuse of the Run 1 blind packet; regenerating or re-assembling packet
content is forbidden, Issue #218 contract). The LLM orchestrator's only
duty is to relay each task text verbatim via sessions_spawn.

Bounded retry (fail-closed): per (plan_sha256, case_id, judge_id) at most
``--max-attempts`` (default 2) respawn emissions across runs; a still-missing
pair past the budget gets ONE idempotent ``exhausted-fail-closed`` journal
event and stays a normal retryable finalize error — no unbounded retry, no
blocking.

Journal: append-only JSONL at data/research-bench/respawn-journal.jsonl.
Dedup by (key, event, attempt): re-running the script (or a crashed run)
never double-counts attempts or duplicates events. Journal is operational
state, not a plan artifact — timestamps inside are allowed.

Exit codes: 0 = decision made (possibly nothing to respawn); 2 = plan
missing. Missing judges are NOT an error here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.collect_judge_transcripts import collect  # noqa: E402

DEFAULT_MAX_ATTEMPTS = 2


def _journal_key(plan_sha256: str, case_id: str, judge_id: str) -> str:
    return f"{plan_sha256[:12]}/{case_id}/{judge_id}"


def load_journal(journal_path: Path) -> list[dict]:
    """Load journal events, failing CLOSED on corruption (P2-1, #331 review).

    An unparsable line is never silently skipped: it prints a PROBLEM line
    to stdout and is counted as a conservative synthetic ``respawn-planned``
    attempt. If the corrupt line's ``key`` is still extractable, the attempt
    is attributed to that (plan, case, judge) pair; otherwise it carries
    ``key=None`` and counts toward EVERY pair's budget — conservative in the
    fail-closed direction (budget may be consumed early, never exceeded).
    """
    if not journal_path.is_file():
        return []
    events = []
    for lineno, line in enumerate(
        journal_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            print(
                f"PROBLEM: unparsable journal line {lineno} in {journal_path}; "
                "counted conservatively as one planned respawn attempt"
            )
            m = re.search(r'"key"\s*:\s*"([^"]+)"', line)
            events.append(
                {
                    "key": m.group(1) if m else None,
                    "event": "respawn-planned",
                    "corrupt": True,
                }
            )
    return events


def _has_event(
    events: list[dict], key: str, event: str, attempt: int | None = None
) -> bool:
    for e in events:
        if e.get("key") == key and e.get("event") == event:
            if attempt is None or e.get("attempt") == attempt:
                return True
    return False


def append_event(journal_path: Path, event: dict) -> None:
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with journal_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def _prior_attempts(events: list[dict], key: str) -> int:
    """Planned-attempt count for a pair key (P2-2 semantics).

    Counts every ``respawn-planned`` event for this key, PLUS corrupt-line
    synthetic attempts whose key could not be recovered (key is None) — they
    count toward every pair's budget as a fail-closed conservative measure.
    """
    return sum(
        1
        for e in events
        if e.get("event") == "respawn-planned"
        and (e.get("key") == key or e.get("key") is None and e.get("corrupt"))
    )


def _spawn_text_for(plan: dict, case_id: str, judge_id: str) -> str | None:
    for case in plan.get("cases", []):
        if case.get("case_id") != case_id:
            continue
        for entry in case.get("spawn", []):
            if entry.get("judge_id") == judge_id:
                return entry.get("spawn_task_text")
    return None


def plan_respawns(
    *,
    plan_path: Path,
    sessions_root: Path,
    journal_path: Path,
    max_attempts: int,
    since: datetime,
    include_topic: bool = False,
    now: datetime | None = None,
):
    """Return (tasks, exhausted, missing) after applying the retry budget.

    ``tasks`` entries carry the plan's spawn_task_text verbatim. Idempotent:
    repeated invocations without new journal state produce no new emissions.
    """
    now = now or datetime.now(UTC)
    plan_bytes = plan_path.read_bytes()
    plan_sha256 = hashlib.sha256(plan_bytes).hexdigest()
    plan = json.loads(plan_bytes.decode("utf-8"))

    _, missing, _problems = collect(
        plan_path, sessions_root, since, include_topic=include_topic
    )

    # Race-safety note (P3-3, #331 review; accepted-by-review, documented):
    # the collect() "missing" detection below may observe a judge transcript
    # mid-write (half-written JSONL). That is benign here: (a) collect dedups
    # sessions latest-mtime-wins, so a completed rewrite supersedes the
    # half-written snapshot on re-collection; (b) this planner is idempotent
    # per (key, event, attempt) — a spurious extra emission caused by a
    # half-written transcript still consumes one bounded attempt and the
    # fail-closed journal prevents unbounded retry; (c) actual spawn
    # confirmation is recorded separately via --confirm-emitted, so a planned
    # attempt is never confused with a spawned one.
    events = load_journal(journal_path)
    tasks = []
    exhausted = []
    for pair in sorted(missing):
        # rsplit not split (P3-1): case_id may itself contain '/' (paths,
        # composite ids) while judge_id never does; taking the LAST '/'
        # segment as judge_id keeps attribution safe either way.
        case_id, judge_id = pair.rsplit("/", 1)
        key = _journal_key(plan_sha256, case_id, judge_id)
        prior = _prior_attempts(events, key)
        if prior < max_attempts:
            task_text = _spawn_text_for(plan, case_id, judge_id)
            if not task_text:
                # no verbatim payload in plan → fail-closed, never improvise
                if not _has_event(events, key, "exhausted-fail-closed"):
                    append_event(
                        journal_path,
                        {
                            "key": key,
                            "event": "exhausted-fail-closed",
                            "plan_sha256": plan_sha256,
                            "case_id": case_id,
                            "judge_id": judge_id,
                            "attempts": prior,
                            "reason": "spawn-entry-missing-in-plan",
                            "ts": now.isoformat(),
                        },
                    )
                exhausted.append(
                    {
                        "case_id": case_id,
                        "judge_id": judge_id,
                        "reason": "spawn-entry-missing-in-plan",
                    }
                )
                continue
            attempt = prior + 1
            if not _has_event(events, key, "respawn-planned", attempt):
                # P2-2 semantics: this event is written at PLAN time (before
                # the orchestrator actually spawns). Actual spawn completion
                # is confirmed separately and idempotently via the CLI
                # ``--confirm-emitted`` step, which appends a
                # ``respawn-emitted`` event for the same attempt.
                append_event(
                    journal_path,
                    {
                        "key": key,
                        "event": "respawn-planned",
                        "plan_sha256": plan_sha256,
                        "case_id": case_id,
                        "judge_id": judge_id,
                        "attempt": attempt,
                        "reason": "missing-transcript",
                        "ts": now.isoformat(),
                    },
                )
                events.append(
                    {"key": key, "event": "respawn-planned", "attempt": attempt}
                )
            tasks.append(
                {
                    "case_id": case_id,
                    "judge_id": judge_id,
                    # P3-2: fallback must match prepare_dual_judge.py's
                    # top-level ``agent_ids`` construction
                    # (``agent_ids.get(jid, jid)`` — plain judge_id, NOT
                    # "polymarket-{judge_id}") so respawn and Run 1 spawn
                    # target the same agent id either way.
                    "agent_id": plan.get("agent_ids", {}).get(judge_id, judge_id),
                    "spawn_task_text": task_text,
                    "attempt": attempt,
                    "respawn": True,
                }
            )
        else:
            if not _has_event(events, key, "exhausted-fail-closed"):
                append_event(
                    journal_path,
                    {
                        "key": key,
                        "event": "exhausted-fail-closed",
                        "plan_sha256": plan_sha256,
                        "case_id": case_id,
                        "judge_id": judge_id,
                        "attempts": prior,
                        "reason": "max-respawn-exhausted",
                        "ts": now.isoformat(),
                    },
                )
            exhausted.append(
                {
                    "case_id": case_id,
                    "judge_id": judge_id,
                    "reason": "max-respawn-exhausted",
                }
            )
    return tasks, exhausted, missing


def confirm_emitted(
    journal_path: Path,
    tasks_path: Path,
    plan_path: Path,
    now: datetime | None = None,
) -> int:
    """P2-2: idempotently confirm that planned respawns were actually spawned.

    Called by the orchestrator (CLI ``--confirm-emitted``) AFTER every
    sessions_spawn relay of respawn-tasks.json entries. For each task whose
    (key, "respawn-emitted", attempt) is not already journaled, append one
    ``respawn-emitted`` event. Re-running is a no-op (dedup per
    (key, event, attempt)).
    """
    now = now or datetime.now(UTC)
    if not tasks_path.is_file():
        print(f"CONFIRM: tasks file missing: {tasks_path}", file=sys.stderr)
        return 2
    if not plan_path.is_file():
        print(f"PLAN-MISSING: {plan_path}", file=sys.stderr)
        return 2
    plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    events = load_journal(journal_path)
    confirmed = 0
    for t in tasks:
        key = _journal_key(plan_sha, t["case_id"], t["judge_id"])
        attempt = t.get("attempt")
        if _has_event(events, key, "respawn-emitted", attempt):
            continue
        append_event(
            journal_path,
            {
                "key": key,
                "event": "respawn-emitted",
                "plan_sha256": plan_sha,
                "case_id": t["case_id"],
                "judge_id": t["judge_id"],
                "attempt": attempt,
                "ts": now.isoformat(),
            },
        )
        events.append(
            {"key": key, "event": "respawn-emitted", "attempt": attempt}
        )
        confirmed += 1
    print(f"CONFIRM: emitted-confirmed={confirmed} total={len(tasks)}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--plan", required=True, type=Path, help="judge-plan.json from run 1 prepare"
    )
    ap.add_argument(
        "--sessions-root", type=Path, default=Path.home() / ".openclaw" / "agents"
    )
    ap.add_argument(
        "--journal",
        type=Path,
        default=Path("data/research-bench/respawn-journal.jsonl"),
    )
    ap.add_argument(
        "--tasks-out",
        type=Path,
        default=Path("data/research-bench/respawn-tasks.json"),
        help=(
            "respawn task file consumed by the orchestrator "
            "(spawn_task_text verbatim from plan)"
        ),
    )
    ap.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS)
    ap.add_argument(
        "--since", type=str, default=None, help="ISO datetime; default: plan mtime"
    )
    ap.add_argument("--include-topic", action="store_true")
    ap.add_argument(
        "--confirm-emitted",
        action="store_true",
        help=(
            "post-spawn confirmation mode: idempotently journal one "
            "respawn-emitted event per entry of --tasks-out "
            "(run by the orchestrator after sessions_spawn relays)"
        ),
    )
    args = ap.parse_args(argv)

    if args.confirm_emitted:
        return confirm_emitted(args.journal, args.tasks_out, args.plan)

    plan_path: Path = args.plan
    if not plan_path.is_file():
        print(f"PLAN-MISSING: {plan_path}", file=sys.stderr)
        return 2
    if args.since:
        since = datetime.fromisoformat(args.since)
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
    else:
        since = datetime.fromtimestamp(plan_path.stat().st_mtime, tz=UTC)

    tasks, exhausted, missing = plan_respawns(
        plan_path=plan_path,
        sessions_root=args.sessions_root,
        journal_path=args.journal,
        max_attempts=args.max_attempts,
        since=since,
        include_topic=args.include_topic,
    )
    args.tasks_out.parent.mkdir(parents=True, exist_ok=True)
    args.tasks_out.write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    summary = f"RESPAWN: missing={len(missing)} emit={len(tasks)} "
    print(summary + f"exhausted={len(exhausted)} journal={args.journal}")
    for t in tasks:
        print(f"EMIT: {t['case_id']}/{t['judge_id']} (attempt {t['attempt']})")
    for e in exhausted:
        print(f"EXHAUSTED: {e['case_id']}/{e['judge_id']} ({e['reason']})")
    print(f"OUTPUT: {args.tasks_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
