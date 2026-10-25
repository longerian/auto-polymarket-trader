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
from datetime import datetime, timezone

try:  # Python 3.11+
    from datetime import UTC
except ImportError:  # Python 3.10 (Issue #363): system python compat shim
    UTC = timezone.utc

from pathlib import Path

# Issue #363 gap 2: finalize validation hard-rejections (e.g. #318 unknown
# evidence ID, #195 packet_digest mismatch) with transcripts PRESENT are
# also respawnable.  finalize_dual_judge journals them here; this planner
# reads that journal (same bounded retry budget, same respawn-journal).
FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME = "finalize-validation-errors.jsonl"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.collect_judge_transcripts import collect  # noqa: E402

DEFAULT_MAX_ATTEMPTS = 2


# Issue #480 P3-3 sentinel: pass ``attempt=ANY_ATTEMPT`` to match events at
# ANY attempt value.  ``attempt=None`` now means literally "the event's
# attempt field is None/absent" — the old None-means-any behavior silently
# matched across attempts and could mask budget consumption.
class _AnyAttempt:
    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return "ANY_ATTEMPT"


ANY_ATTEMPT = _AnyAttempt()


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
    events: list[dict], key: str, event: str, attempt: int | _AnyAttempt | None = None
) -> bool:
    """Exact-match journal lookup (Issue #480 P3-3 explicit attempt scope).

    - ``attempt`` given as int → match ONLY that attempt number;
    - ``attempt=None`` (default) → match ONLY events whose attempt field is
      absent/None ("unspecified" == unspecified, never a wildcard);
    - ``attempt=ANY_ATTEMPT`` → the explicit "any attempt" wildcard.
    """
    for e in events:
        if e.get("key") == key and e.get("event") == event:
            if attempt is ANY_ATTEMPT or e.get("attempt") == attempt:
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


def load_validation_rejected(
    journal_path: Path | None, plan_sha256: str
) -> set[tuple[str, str]]:
    """Load (case_id, judge_id) pairs finalize hard-rejected (Issue #363).

    Only entries whose ``plan_sha256`` matches the CURRENT plan count —
    a fresh Run 1 plan (different sha) never inherits another plan's
    rejections.  A ``finalize-validation-resolved`` entry for the same
    (plan_sha256, case_id, judge_id) suppresses the pair: the respawned
    judge output has since passed finalize, so no further respawn.
    Unparsable lines fail CLOSED (printed as PROBLEM, pair not respawned)
    — a corrupt rejection journal never widens the respawn set.
    """
    if journal_path is None or not journal_path.is_file():
        return set()
    rejected: set[tuple[str, str]] = set()
    resolved: set[tuple[str, str]] = set()
    for lineno, line in enumerate(
        journal_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            print(
                f"PROBLEM: unparsable validation-errors journal line {lineno} "
                f"in {journal_path}; entry ignored (fail-closed, no respawn)"
            )
            continue
        if not isinstance(e, dict) or e.get("plan_sha256") != plan_sha256:
            continue
        pair = (str(e.get("case_id", "")), str(e.get("judge_id", "")))
        kind = e.get("kind")
        if kind == "finalize-validation-rejected":
            rejected.add(pair)
        elif kind == "finalize-validation-resolved":
            resolved.add(pair)
        else:
            # R1 P3-4: observability parity with load_journal — never widen
            # the respawn set on a half-broken record (fail-closed above),
            # but DO surface it so operators can see journal corruption.
            print(
                f"PROBLEM: unrecognized validation-errors record (line "
                f"{lineno}, kind={kind!r}) in {journal_path}; entry ignored "
                "(fail-closed, no respawn)"
            )
    return rejected - resolved


def plan_respawns(
    *,
    plan_path: Path,
    sessions_root: Path,
    journal_path: Path,
    max_attempts: int,
    since: datetime,
    include_topic: bool = False,
    now: datetime | None = None,
    validation_errors_path: Path | None = None,
):
    """Return (tasks, exhausted, missing, rejected) after applying the budget.

    ``tasks`` entries carry the plan's spawn_task_text verbatim. Idempotent:
    repeated invocations without new journal state produce no new emissions.
    ``rejected`` is the Issue #363 set of finalize hard-rejected (case_id,
    judge_id) pairs (transcript present, content validation-refused) that
    entered the respawn decision; they share the SAME bounded retry budget
    and respawn-journal as missing-transcript pairs.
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
    validation_rejected = load_validation_rejected(
        validation_errors_path, plan_sha256
    )
    tasks = []
    exhausted = []
    # Issue #363: candidates = missing transcripts ∪ finalize hard-rejected
    # pairs.  Rejected pairs render as "case_id/judge_id" strings so the
    # shared budget loop below treats both gap kinds identically.
    candidates = sorted(set(missing) | {f"{c}/{j}" for c, j in validation_rejected})
    for pair in candidates:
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
                        "reason": (
                            "finalize-validation-rejected"
                            if (case_id, judge_id) in validation_rejected
                            else "missing-transcript"
                        ),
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
                    "reason": (
                        "finalize-validation-rejected"
                        if (case_id, judge_id) in validation_rejected
                        else "missing-transcript"
                    ),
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
    return tasks, exhausted, missing, sorted(validation_rejected)


def _transcript_present(judges_dir: Path | None, case_id: str, judge_id: str) -> bool:
    """Issue #478 P2: does a judge transcript artifact exist on disk?

    Accepts the canonical ``{case_id}_{judge_id}_v<tv>.json`` name plus the
    legacy agent-id variant (same contract as audit_spawn_vs_transcripts).
    """
    if judges_dir is None or not judges_dir.is_dir():
        return False
    for pattern in (
        f"{case_id}_{judge_id}_v*.json",
        f"{case_id}_polymarket-{judge_id}_v*.json",
    ):
        if any(judges_dir.glob(pattern)):
            return True
    return False


def _parse_event_ts(value: Any) -> datetime | None:
    try:
        ts = datetime.fromisoformat(str(value))
        return ts if ts.tzinfo else ts.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def confirm_emitted(
    journal_path: Path,
    tasks_path: Path,
    plan_path: Path,
    judges_dir: Path | None = None,
    grace_minutes: int = 60,
    now: datetime | None = None,
) -> int:
    """Idempotently confirm planned respawns, WITH artifact verification.

    Called by the orchestrator (CLI ``--confirm-emitted``) after every
    sessions_spawn relay of respawn-tasks.json entries.

    Issue #478 P2: the old behavior trusted the agent's declaration and
    unconditionally recorded ``respawn-emitted`` — on 2026-10-24 22:32 an
    emission was confirmed with ZERO transcripts on disk and the gap went
    invisible. Now each emission records ``artifact_verified`` from the
    judges/ transcript dir, and a STILL-missing transcript past the grace
    window (since the recorded emission ts) escalates to one idempotent
    ``respawn-failed`` event + an ALERT line — re-run this command after
    the grace window to escalate; missing artifacts are never silently
    accepted as emitted-and-done.
    """
    now = now or datetime.now(UTC)
    if not tasks_path.is_file():
        print(f"CONFIRM: tasks file missing: {tasks_path}", file=sys.stderr)
        return 2
    if not plan_path.is_file():
        print(f"PLAN-MISSING: {plan_path}", file=sys.stderr)
        return 2
    if judges_dir is not None and not judges_dir.is_dir():
        print(
            f"WARN: judges dir missing: {judges_dir}; artifact verification "
            "skipped (Issue #478)"
        )
        judges_dir = None
    plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    events = load_journal(journal_path)
    confirmed = 0
    verified = 0
    failed_alerts = 0
    for t in tasks:
        key = _journal_key(plan_sha, t["case_id"], t["judge_id"])
        attempt = t.get("attempt")
        artifact = _transcript_present(judges_dir, t["case_id"], t["judge_id"])
        emitted_events = [
            e for e in events
            if e.get("key") == key
            and e.get("event") == "respawn-emitted"
            and (attempt is None or e.get("attempt") == attempt)
        ]
        if emitted_events:
            # Already confirmed once. Escalate when the artifact is STILL
            # absent past the grace window since the recorded emission.
            if (
                judges_dir is not None
                and not artifact
                and not _has_event(events, key, "respawn-failed", attempt)
            ):
                emitted_at = min(
                    (ts for ts in (_parse_event_ts(e.get("ts"))
                                   for e in emitted_events) if ts),
                    default=None,
                )
                if (
                    emitted_at is not None
                    and (now - emitted_at).total_seconds()
                    > grace_minutes * 60
                ):
                    append_event(
                        journal_path,
                        {
                            "key": key,
                            "event": "respawn-failed",
                            "plan_sha256": plan_sha,
                            "case_id": t["case_id"],
                            "judge_id": t["judge_id"],
                            "attempt": attempt,
                            "reason": "no-transcript-artifact-after-grace",
                            "emitted_ts": emitted_at.isoformat(),
                            "ts": now.isoformat(),
                        },
                    )
                    events.append(
                        {"key": key, "event": "respawn-failed", "attempt": attempt}
                    )
                    failed_alerts += 1
                    print(
                        f"ALERT: respawn-failed {t['case_id']}/{t['judge_id']} "
                        f"(attempt {attempt}): no transcript artifact in "
                        f"{judges_dir} {grace_minutes}m after emission "
                        "(Issue #478 P2)"
                    )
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
                "artifact_verified": artifact,
                "ts": now.isoformat(),
            },
        )
        events.append(
            {"key": key, "event": "respawn-emitted", "attempt": attempt}
        )
        confirmed += 1
        if artifact:
            verified += 1
        else:
            print(
                f"WARN: emitted {t['case_id']}/{t['judge_id']} without "
                f"transcript artifact yet (grace {grace_minutes}m; re-run "
                "--confirm-emitted after the window to verify, Issue #478)"
            )
    print(
        f"CONFIRM: emitted-confirmed={confirmed} "
        f"artifact-verified-now={verified} total={len(tasks)} "
        f"failed-alerts={failed_alerts}"
    )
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
        "--validation-errors",
        type=Path,
        default=Path("data/research-bench") / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME,
        help=(
            "finalize validation-errors journal written by "
            "finalize_dual_judge.py (Issue #363); judge-attributable hard "
            "rejections for THIS plan sha enter the same bounded respawn "
            "budget as missing transcripts"
        ),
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
    ap.add_argument(
        "--judges-dir", type=Path,
        default=Path("data/research-bench/judges"),
        help=(
            "judges/ transcript dir used by --confirm-emitted artifact "
            "verification (Issue #478 P2): a still-missing transcript past "
            "--grace-minutes escalates to respawn-failed"
        ),
    )
    ap.add_argument(
        "--grace-minutes", type=int, default=60,
        help=(
            "artifact-verification grace window in minutes for "
            "--confirm-emitted (Issue #478 P2)"
        ),
    )
    args = ap.parse_args(argv)

    if args.confirm_emitted:
        return confirm_emitted(
            args.journal, args.tasks_out, args.plan,
            judges_dir=args.judges_dir, grace_minutes=args.grace_minutes,
        )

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

    tasks, exhausted, missing, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=args.sessions_root,
        journal_path=args.journal,
        max_attempts=args.max_attempts,
        since=since,
        include_topic=args.include_topic,
        validation_errors_path=args.validation_errors,
    )
    args.tasks_out.parent.mkdir(parents=True, exist_ok=True)
    args.tasks_out.write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    summary = (
        f"RESPAWN: missing={len(missing)} rejected={len(rejected)} "
        f"emit={len(tasks)} "
    )
    print(summary + f"exhausted={len(exhausted)} journal={args.journal}")
    for t in tasks:
        print(f"EMIT: {t['case_id']}/{t['judge_id']} (attempt {t['attempt']})")
    for e in exhausted:
        print(f"EXHAUSTED: {e['case_id']}/{e['judge_id']} ({e['reason']})")
    if tasks:
        # Issue #363: explicit relay instruction — the LLM orchestrator's
        # ONLY duty is to relay each spawn_task_text VERBATIM (#331/#218
        # contract; no reassembly, no regeneration, no attachments).
        print(
            f"RELAY: {args.tasks_out} has {len(tasks)} entry(ies); read it "
            "with the OpenClaw read tool and relay each entry's "
            "spawn_task_text VERBATIM via sessions_spawn "
            "(agentId = entry agent_id), then run this script again with "
            "--confirm-emitted"
        )
    print(f"OUTPUT: {args.tasks_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
