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
    if not journal_path.is_file():
        return []
    events = []
    for line in journal_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            # corrupt line: skip (journal must never break the pipeline)
            continue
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

    events = load_journal(journal_path)
    tasks = []
    exhausted = []
    for pair in sorted(missing):
        case_id, judge_id = pair.split("/", 1)
        key = _journal_key(plan_sha256, case_id, judge_id)
        prior = sum(
            1
            for e in events
            if e.get("key") == key and e.get("event") == "respawn-emitted"
        )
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
            if not _has_event(events, key, "respawn-emitted", attempt):
                append_event(
                    journal_path,
                    {
                        "key": key,
                        "event": "respawn-emitted",
                        "plan_sha256": plan_sha256,
                        "case_id": case_id,
                        "judge_id": judge_id,
                        "attempt": attempt,
                        "reason": "missing-transcript",
                        "ts": now.isoformat(),
                    },
                )
                events.append(
                    {"key": key, "event": "respawn-emitted", "attempt": attempt}
                )
            tasks.append(
                {
                    "case_id": case_id,
                    "judge_id": judge_id,
                    "agent_id": plan.get("agent_ids", {}).get(
                        judge_id, f"polymarket-{judge_id}"
                    ),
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
    args = ap.parse_args(argv)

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
