import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from hashlib import sha256
from typing import Any, Literal, cast
from zoneinfo import ZoneInfo

from trader.daily import (
    BASE_SCAN_SLOT_INTERVAL,
    SCAN_RESEARCH_BATCH_LIMIT,
)
from trader.operations_models import (
    AutomationDirective,
    AutomationKind,
    DiagnosticSeverity,
    NON_TERMINAL_T2_REQUIRED_ACTIONS,
)
from trader.operations_storage import OperationsStorage

# Issue #54 R2 (review 4943983201 blocker 2): the ONE authoritative
# production base cadence — one fixed base occurrence every twelve hours
# at Beijing 08:00/20:00. This RRULE must stay in lockstep with
# trader.daily.BASE_SCAN_SLOT_INTERVAL (whose length drives the deadline
# tier of rank_research_candidates via next_base_occurrence) and the
# production cron job
# (openclaw/cron/cron-manifest.yaml, `0 8,20 * * *` Asia/Shanghai,
# applied operator-side at deployment). Never widen this gap to fix
# deadline pressure — make the batching deadline-aware instead.
BASE_AUTOMATION_RRULE = (
    "RRULE:FREQ=DAILY;BYHOUR=8,20;BYMINUTE=0;BYSECOND=0"
)
BASE_AUTOMATION_TIMEZONE = "Asia/Shanghai"
BASE_AUTOMATION_PROMPT = (
    "Use $run-polymarket-daily to resume or create today's workflow in "
    "automation read-only mode. Scan the next 48 hours, complete due T-24/T-2 "
    "research and read-only preflight, update local SQLite/reports/diagnostics, "
    "and report only actionable changes. Never submit, cancel, replace, close, "
    "or reprice a real order. Every future T-2 directive is already persisted "
    "as durable scheduled work in project SQLite; the fixed recurring T-2 "
    "dispatcher job claims and runs due work via `python trader.py "
    "t2-dispatch --now --json`. Do not create, modify, or delete any platform "
    "cron or one-shot task for T-2 directives. For T-24 research, consume the "
    "machine-readable scan_batch block of the daily-run JSON output: complete "
    "exactly the candidates listed in scan_batch.batch_keys (the bounded "
    f"unfinished occurrence batch, at most {SCAN_RESEARCH_BATCH_LIMIT}, "
    "deterministic priority order), "
    "writing each research/<candidate>.json file before moving on — every "
    "written file is a durable checkpoint, so never redo a candidate listed "
    "in scan_batch.completed_keys. Immediately before researching one "
    "candidate and right after its research JSON lands, record a durable "
    "local progress marker: `python trader.py scan-note --workflow "
    "<workflow-id> --candidate <key> --stage started|completed` (append-only "
    "audit row, never a scheduler; scan-progress uses it to report the "
    "candidate/stage in flight at a hard kill). After the batch, rerun the same daily-run "
    "command so finalize covers the finished candidates, then report the "
    "returned scan_batch progress (completed / remaining / blocker) and stop "
    "researching for this occurrence — the next scheduled occurrence resumes "
    "from the durable remaining set. If approval is required, display the "
    "exact snapshot and tell the user to reply in that match-specific task."
)

REMOTE_MUTATIONS = frozenset({"submit", "cancel", "replace", "close", "reprice"})
BACKGROUND_ACTIONS = frozenset(
    {
        "diagnostics",
        "local_write",
        "preflight",
        "remote_read",
        "report",
        "research",
        "scan",
        "schedule",
        "sync",
    }
)
AUTOMATION_STATUSES = frozenset(
    {"scheduled", "running", "completed", "failed", "missed"}
)
_BEIJING = ZoneInfo(BASE_AUTOMATION_TIMEZONE)
# Issue #54 R4 (review 4945411142, blocker 1): this module, the storage
# layer's repair predicate, and any future consumer all share ONE
# definition of which recorded required_actions keep a durable T-2 row
# non-terminal (falsely-completed rows carrying them are repairable).
_NON_TERMINAL_T2_ACTIONS = NON_TERMINAL_T2_REQUIRED_ACTIONS
# Retired by issue #55 R2 (review blocker 2): scheduled rows are no
# longer terminally missed at scheduled_for + 30m; they stay claimable
# for their whole usable T-2 window (kickoff − 60s). Kept exported for
# evals/back-compat consumers of the historical constant.
_T2_SCHEDULE_GRACE = timedelta(minutes=30)
_T2_RUNNING_TIMEOUT = timedelta(hours=1)
_T2_EXPIRY_AFTER_SCHEDULE = timedelta(hours=2)

# Shared constants for use by other modules (e.g. evals.py)
T2_SCHEDULE_GRACE_MINUTES = int(_T2_SCHEDULE_GRACE.total_seconds() / 60)  # 30
T2_RUNNING_TIMEOUT_MINUTES = int(_T2_RUNNING_TIMEOUT.total_seconds() / 60)  # 60
T2_EXPIRY_HOURS = int(_T2_EXPIRY_AFTER_SCHEDULE.total_seconds() / 3600)  # 2

# Issue #55: fixed recurring dispatcher semantics. The repo/SQLite layer is
# the scheduling authority; the fixed OpenClaw dispatcher job is a stateless
# worker that consumes due work and never creates platform scheduling state.
_T2_KICKOFF_OFFSET = timedelta(hours=2)
_T2_USABLE_WINDOW_MARGIN = timedelta(seconds=60)
T2_DISPATCH_LEASE_MINUTES = T2_RUNNING_TIMEOUT_MINUTES  # 60
T2_DISPATCH_MAX_CLAIMS = 3
# Issue #102 P0-B: true-failure exhaustion budget, SEPARATE from the
# audit-only claim_count. Cooperative yields (budget_deferred,
# checkpoint-capacity defer, session stop + durable requeue) never
# increment failure_count; only real retry obligations do — expired
# lease / worker-crash recovery and retryable execution failures.
# Terminal exhaustion (missed t2_failures_exhausted) is judged on
# THIS counter, so legitimate budget defers can no longer starve a
# candidate into t2_claims_exhausted (the #102 root cause P0-3).
T2_DISPATCH_MAX_FAILURES = 3
# Issue #102 P0-D: production runs TWO fixed dispatcher lanes over the
# same SQLite authority (safe concurrent CAS lookahead, batch stays 1
# per lane). Lane registration is an operator-side fixed cron step —
# see openclaw/cron/cron-manifest.yaml and docs/automation.md.
T2_WORKER_CONCURRENCY = 4  # 2026-11-01: Lane D registered (operator), aligns capacity accounting
# Issue #102 P0-C: bounded claim lookahead. Two concurrent lanes may
# both SELECT the same head row; the loser's CAS returns rowcount=0 and
# must fall through to the NEXT eligible row instead of idling the
# whole tick (head-of-line starvation). Lookahead bounds the scan;
# a lane still claims at most batch_size (production: 1) rows.
T2_CLAIM_LOOKAHEAD = 10
# Issue #102 P1-B: conservative heavy-step estimates per durable
# required_action for the cohort capacity view.
T2_CAPACITY_HEAVY_STEPS = {"research_t24": 2, "research_t2": 1}
T2_CAPACITY_PRESSURE_RATIO = 0.8
# Diagnostic codes emitted while the cohort window is still remediable.
T2_CAPACITY_PRESSURE_CODE = "t2_capacity_pressure"
T2_CAPACITY_OVERLOAD_CODE = "t2_capacity_overload"
# Production contract (issue #55, R3): the fixed recurring dispatcher claims
# exactly ONE candidate per tick. The Agent worker consumes claimed jobs
# sequentially and has no per-job start/ack mechanism, so a lease must protect
# only work actually handed to the worker — pre-claiming due siblings would
# strand them leased-but-never-worked (running until the kickoff-60s cutoff)
# if the worker dies mid-job. A larger explicit --batch-size remains a
# diagnostics/manual opt-in; it is never the production default.
T2_DISPATCH_DEFAULT_BATCH = 1
T2_DISPATCH_MAX_BATCH = 10
# Issue #55 R4 (review 4943390797): durable-row outcomes after which the
# dispatcher session may immediately claim the next due sibling. Anything
# else — a retry-later requeue back to ``scheduled``, terminal ``failed``,
# or fail-closed ``missed`` — stops the session so the next fixed
# 15-minute scheduler tick owns any reclaim; an in-session re-dispatch
# would otherwise burn the bounded claim budget on the same transient
# failure within minutes instead of spreading attempts across ticks.
# Issue #55 R4: clearly successful durable outcomes (completed, or
# running while the research ladder is still in progress) keep a
# DISPATCHER-TICK session looping — completion frees the session to
# claim the next sibling candidate within the same occurrence.
T2_SESSION_CONTINUE_STATUSES = frozenset({"completed", "running"})
# Issue #63 P1-2: the CANDIDATE-SCOPED daily-run signal is stricter than
# the tick-level loop signal: only ``running`` (this candidate itself
# still has a legal next ladder step) continues the daily-run lineage.
# A terminal occurrence (``completed`` NO_TRADE/approve_trade report,
# deterministic ``failed``, fail-closed ``missed``) STOPS the session
# with an explicit terminal reason so the Agent never reruns a finished
# candidate through the batch-level wait_t2 view (#63 timeline: the
# 17:00 tick burned a full 15-minute slot diagnosing exactly this).
T2_CANDIDATE_CONTINUE_STATUSES = frozenset({"running"})
# R2 review P1-3: statuses that terminally end a candidate's lineage; a
# terminal row's session_reason must identify terminality, never echo a
# stale non-terminal required_action like wait_t2.
T2_TERMINAL_STATUSES = frozenset({"completed", "failed", "missed"})
# Issue #53 alignment: the T2 strategy itself expires at kickoff − 60s, so
# that moment is also the durable scheduler's fail-closed boundary.
T2_USABLE_WINDOW_SECONDS = int(
    _T2_USABLE_WINDOW_MARGIN.total_seconds()
)  # 60


@dataclass(frozen=True)
class T2DispatchJob:
    """One claimed due T-2 occurrence, ready for the Agent research loop."""

    run_id: str
    workflow_id: str
    market_id: str
    scheduled_for: datetime
    kickoff: datetime
    prompt: str
    command: str
    claim_count: int
    lease_expires_at: datetime
    claimed_at: datetime | None = None
    failure_count: int = 0


@dataclass(frozen=True)
class T2DispatchClaim:
    """Result of one claim pass (dispatcher tick phase 2)."""

    claimed: tuple[T2DispatchJob, ...]
    missed: tuple[str, ...]


@dataclass(frozen=True)
class T2DispatchResult:
    """Result of one full dispatcher tick (reconcile then claim).

    ``session_action`` is the machine-readable, state-driven loop signal
    for the production Agent (issue #55 R4): ``"continue"`` when this tick
    handed out work the session should process, ``"stop"`` when there is
    nothing further to do in this session. The per-candidate processing
    outputs (candidate-scoped ``daily-run`` / ``daily-auto-execute``)
    carry the same field derived from the durable row outcome — see
    :func:`t2_occurrence_session_action` — and only a ``"continue"``
    there permits re-invoking ``t2-dispatch`` in the same session.
    """

    now: datetime
    claimed: tuple[T2DispatchJob, ...]
    missed: tuple[str, ...]
    reconciled: tuple[str, ...]
    session_action: str = "stop"
    capacity: list[dict[str, object]] | None = None


class BackgroundPolicy:
    """Fail-closed permission policy for unattended operations."""

    def assert_allowed(self, action: str) -> None:
        normalized = action.strip().lower()
        if normalized in REMOTE_MUTATIONS:
            raise PermissionError(
                f"background remote mutation is forbidden: {normalized}"
            )
        if normalized not in BACKGROUND_ACTIONS:
            raise PermissionError(
                f"background action is not permitted: {normalized or '<empty>'}"
            )


def t2_scheduled_for(kickoff: datetime) -> datetime:
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("kickoff must be timezone-aware")
    return kickoff.astimezone(UTC) - timedelta(hours=2)


def t2_usable_until(kickoff: datetime) -> datetime:
    """Last moment a durable T-2 occurrence stays claimable/runnable.

    Issue #55 R2 (review blocker 2): the T-2 strategy itself is only
    usable until kickoff − 60s (issue #53 kickoff-relative terminality:
    past that moment every strategy would be born-expired and must stop
    consuming work as terminally ``expired_no_trade``). The durable
    scheduler fails closed at the exact same boundary: a scheduled row
    stays claimable for its whole usable window — dispatcher lateness
    alone never terminally consumes still-usable work — and only past
    this moment is it marked ``missed`` (``t2_window_passed``).
    """

    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ValueError("kickoff must be timezone-aware")
    return kickoff.astimezone(UTC) - _T2_USABLE_WINDOW_MARGIN


def t2_directive_usable_until(directive: AutomationDirective) -> datetime:
    """Usable-window cutoff of one T-2 directive (kickoff − 60s).

    Convenience for callers holding a directive rather than a kickoff:
    the T-2 moment is ``scheduled_for`` and kickoff follows two hours
    later, so the directive stays runnable until
    ``t2_usable_until(scheduled_for + 2h)``.
    """
    return t2_usable_until(directive.scheduled_for + _T2_KICKOFF_OFFSET)


def t2_directive_kickoff(directive: AutomationDirective) -> datetime:
    """Real kickoff of one T-2 directive (``scheduled_for + 2h``).

    Issue #35 R3 (review P0-3): durable state keyed by a T-2 directive
    must store the *kickoff*, never ``scheduled_for`` (the T-2 moment
    itself) — otherwise deadline-aware consumers terminalize ~2h early.
    Single shared definition; no duplicated arithmetic.
    """
    if directive.scheduled_for.tzinfo is None or (
        directive.scheduled_for.utcoffset() is None
    ):
        raise ValueError("scheduled_for must be timezone-aware")
    return directive.scheduled_for.astimezone(UTC) + _T2_KICKOFF_OFFSET


def one_shot_rrule(scheduled_for: datetime) -> str:
    """Return a date-anchored one-shot rule in the production timezone."""

    if scheduled_for.tzinfo is None or scheduled_for.utcoffset() is None:
        raise ValueError("scheduled_for must be timezone-aware")
    local = scheduled_for.astimezone(_BEIJING)
    return (
        "RRULE:FREQ=YEARLY;COUNT=1"
        f";BYMONTH={local.month};BYMONTHDAY={local.day}"
        f";BYHOUR={local.hour};BYMINUTE={local.minute}"
        f";BYSECOND={local.second}"
    )


def base_scheduled_for(now: datetime) -> datetime:
    """Return the current twelve-hour Beijing occurrence boundary in UTC.

    The production base cadence is one fixed occurrence every 12 hours at
    Beijing 08:00/20:00 (issue #75): before 08:00 local the current
    occurrence is the previous day's 20:00; from 08:00 to before 20:00 it
    is 08:00; from 20:00 onward it is 20:00.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(_BEIJING)
    if local.hour < 8:
        slot = (local - timedelta(days=1)).replace(
            hour=20, minute=0, second=0, microsecond=0
        )
    elif local.hour < 20:
        slot = local.replace(hour=8, minute=0, second=0, microsecond=0)
    else:
        slot = local.replace(hour=20, minute=0, second=0, microsecond=0)
    return slot.astimezone(UTC)


def next_base_occurrence(now: datetime) -> datetime:
    """Return the NEXT twelve-hour Beijing occurrence boundary in UTC.

    Issue #75 (PR #78 R1 review, blocker 1): the base cadence is FIXED
    occurrences at Beijing 08:00/20:00 — not a rolling
    ``BASE_SCAN_SLOT_INTERVAL`` window. The deadline tier of
    ``rank_research_candidates`` (trader/daily.py) must compare cutoffs
    against this true grid, so a 19:50 retry sees 20:00 (10 minutes
    away), never a next-day boundary. ``base_scheduled_for`` returns the
    occurrence slot that CONTAINS ``now`` (08:00 inclusive through
    19:59:59), so one slot interval later is strictly the next grid
    point; the same branch logic therefore stays the single source of
    truth, with no duplicated grid arithmetic here.
    """

    return base_scheduled_for(now) + BASE_SCAN_SLOT_INTERVAL


def build_base_directive(
    workflow_id: str,
    scheduled_for: datetime,
) -> AutomationDirective:
    if not workflow_id.strip():
        raise ValueError("workflow_id must not be empty")
    if scheduled_for.tzinfo is None or scheduled_for.utcoffset() is None:
        raise ValueError("scheduled_for must be timezone-aware")
    return AutomationDirective(
        kind=AutomationKind.BASE,
        workflow_id=workflow_id,
        scheduled_for=base_scheduled_for(scheduled_for),
        market_id=None,
        prompt=BASE_AUTOMATION_PROMPT,
        rrule=BASE_AUTOMATION_RRULE,
    )


def build_t2_directive(
    workflow_id: str,
    market_id: str,
    kickoff: datetime,
    *,
    auto_execute: bool = False,
) -> AutomationDirective:
    if not workflow_id.strip():
        raise ValueError("workflow_id must not be empty")
    if not market_id.strip():
        raise ValueError("market_id must not be empty")
    scheduled_for = t2_scheduled_for(kickoff)
    manual_tail = (
        "If an exact approval snapshot is produced, display it and tell the "
        "user to reply `批准当前策略` in this task; this scheduled turn must "
        "never approve or execute it."
    )
    auto_tail = (
        "If an exact approval snapshot is produced, run only the exact "
        "`auto_execute_command` emitted in the candidate-scoped daily-run "
        "output payload (it carries the ORIGINAL `--claim-token` handed to "
        "this worker at t2-dispatch claim time; never drop or re-derive the "
        "token). Every candidate-scoped daily-run output payload also echoes "
        "`claim_token` and `rerun_command` (Issue #198): when re-invoking "
        "daily-run at ANY ladder step — including after a k3-dispatch "
        "promote — use that exact `rerun_command`, never a command "
        "reconstructed from this prompt (this prompt's template is "
        "tokenless by design; only the t2-dispatch claim command embeds the "
        "token). If the `auto_execute_command` payload field is absent while "
        "the ladder is still in progress, keep rerunning `rerun_command`. A "
        "tokenless `python trader.py daily-auto-execute --workflow "
        f"{workflow_id} --market {market_id} "
        "--json` is only valid for a flow without a durable T-2 occurrence; "
        "against a durable occurrence it is fenced. Never "
        "call execute or daily-approve from automation. The dedicated "
        "command must return eligible and an order id before this task may "
        "report an automatic submission. For manual_review, display the "
        "exact snapshot and request `批准当前策略`; for disabled, rejected, "
        "halted, or any error, perform no remote mutation and report the reason."
    )
    execution_boundary = (
        "The research and preflight phase must remain read-only: do not submit, "
        "cancel, replace, close, or reprice an order. Only the dedicated "
        "daily-auto-execute command described below may submit one new order "
        "after every automatic policy gate passes. "
        if auto_execute
        else (
            "Never perform any remote write: do not submit, cancel, replace, "
            "close, or reprice an order. "
        )
    )
    prompt_prefix = (
        f"Invoke $run-polymarket-daily for workflow {workflow_id} and "
        f"market {market_id} in background-read-only mode. Remote reads "
        "and local project writes are permitted. "
        + execution_boundary
    )
    return AutomationDirective(
        kind=AutomationKind.T2,
        workflow_id=workflow_id,
        scheduled_for=scheduled_for,
        market_id=market_id,
        prompt=(
            prompt_prefix
            +
            "Run `python trader.py daily-run "
            f"--workflow {workflow_id} --market {market_id} "
            "--source automation --read-only --hours 48 --json`. Do not stop "
            "after preparing T-2 templates. If required_action is research_t24, "
            "this candidate's T-24 research is missing: run the sanctioned "
            "single-candidate producer `python trader.py k3-dispatch "
            f"--workflow {workflow_id} --candidate-key <candidate_key> "
            "--run-started-at-epoch $(date +%s) --json` (envelope → specialist "
            "staging → schema/provenance validation → atomic promote). NEVER "
            "write research/<candidate>.json yourself — direct authoritative "
            "writes are quarantined into .routing-violations/. If the producer "
            "fails, times out, or reports an insufficient budget, leave the "
            "candidate pending (the next occurrence retries it), report the "
            "blocker, and do not fake research success; after a successful "
            "promote, rerun the original candidate-scoped daily-run command "
            "from this directive (NOT k3-dispatch) so finalize_t24 covers "
            "its digest, then continue the ladder below. If "
            "required_action is research_t2, "
            "read the returned candidate, brief, and template; complete the "
            "local-language source ladder; write the exact research JSON; and "
            "rerun the same command. Continue until the result is approve_trade, "
            "a terminal no_trade/none result, or a blocker. "
            + (auto_tail if auto_execute else manual_tail)
        ),
        rrule=one_shot_rrule(scheduled_for),
    )


def automation_run_id(directive: AutomationDirective) -> str:
    """Deterministic run id for one logical automation occurrence.

    Issue #55: the same formula the background occurrence recorder uses, so
    a durably persisted scheduled row and the row the running occurrence
    updates are always the same physical ``automation_runs`` row.
    """

    scope = directive.market_id or "base"
    digest = sha256(
        (
            f"{directive.kind.value}:{directive.workflow_id}:"
            f"{scope}:{directive.scheduled_for.isoformat()}"
        ).encode()
    ).hexdigest()[:24]
    return f"{directive.kind.value}-{digest}"


def persist_future_t2_directives(
    operations: OperationsStorage,
    directives: Iterable[AutomationDirective],
    *,
    now: datetime,
    competition_by_market: Mapping[str, str] | None = None,
    no_trade_competitions: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Persist T-2 directives as durable ``scheduled`` work.

    Issue #55: the moment a prepared manifest exists, every candidate
    whose T-2 moment (kickoff minus two hours) is still in the future
    becomes a durable SQLite row — before any research runs and before
    any platform scheduling side effect, so a later Agent timeout cannot
    lose the work.

    Issue #55 R2 (review blocker 3): a candidate first discovered *after*
    its T-2 moment (the #54 long-scan-outage failure mode) is persisted
    too, as long as its usable trading window is still open
    (``now < kickoff − 60s``, issue #53 alignment — see
    :func:`t2_usable_until`). Those due-now rows are immediately
    claimable durable work (``scheduled_for`` in the past, claimable by
    the next dispatcher tick), because the fallback assumption that the
    base scan occurrence would run them is false: the batch view only
    returns ``wait_t2`` while candidates are non-terminal and the real
    prepare_t2 → research_t2 → finalize_t2 → preflight path needs a
    concrete candidate_key. Only candidates already past the true usable
    cutoff are omitted — they are handled terminally by the existing
    #53 ``expired_no_trade`` semantics instead of double-failing.

    Idempotent: an existing logical occurrence (kind, workflow_id,
    scope_key, scheduled_for) is never modified here. The durable row's
    lifecycle is owned exclusively by claim/lease transitions, occurrence
    results, and reconciliation, so re-running a scan or a base occurrence
    is a no-op.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    persisted: list[str] = []
    competitions = competition_by_market or {}
    with operations.storage.transaction() as conn:
        for directive in directives:
            if directive.kind is not AutomationKind.T2:
                continue
            if directive.market_id is None:
                continue
            # Issue #63 P1-1: fused/no-trade leagues never create T-2
            # durable work — no row, no claim budget, no research burn.
            competition = competitions.get(directive.market_id, "").strip().lower()
            if competition and competition in no_trade_competitions:
                continue
            kickoff = directive.scheduled_for + _T2_KICKOFF_OFFSET
            if now >= t2_usable_until(kickoff):
                # Past the real usable cutoff: terminally untradeable, the
                # existing #53 expired_no_trade path owns the candidate —
                # do not create runnable durable work or double-fail it.
                continue
            scheduled_for = _utc_stamp(directive.scheduled_for)
            kickoff = directive.scheduled_for + _T2_KICKOFF_OFFSET
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO automation_runs(
                    id, kind, workflow_id, scope_key, scheduled_for,
                    started_at, completed_at, status, finding_json,
                    claimed_at, lease_expires_at, claim_count
                ) VALUES (?, 't2', ?, ?, ?, NULL, NULL, 'scheduled', ?,
                          NULL, NULL, 0)
                """,
                (
                    automation_run_id(directive),
                    directive.workflow_id,
                    directive.market_id,
                    scheduled_for,
                    _canonical_finding(
                        {
                            "competition": competition,
                            "kickoff": _utc_stamp(kickoff),
                            "market_id": directive.market_id,
                            "prompt": directive.prompt,
                            "required_action": "wait_t2",
                            "rrule": directive.rrule,
                            "source": "durable_t2_scheduler",
                        }
                    ),
                ),
            )
            if cursor.rowcount == 1:
                persisted.append(automation_run_id(directive))
    return tuple(persisted)


def claim_due_t2_work(
    operations: OperationsStorage,
    *,
    now: datetime,
    batch_size: int = T2_DISPATCH_DEFAULT_BATCH,
    lease: timedelta | None = None,
    no_trade_competitions: frozenset[str] = frozenset(),
) -> T2DispatchClaim:
    """Claim due T-2 work ordered fairly across a same-slot cohort.

    Issue #102 P0-A: rows are ordered ``scheduled_for ASC, claim_count
    ASC, id ASC`` — within the same deadline slot, candidates never
    attempted (claim_count = 0) are handed out before a requeued
    retrying sibling, so one unlucky candidate cannot starve its
    same-slot siblings (head-of-line blocking). Issue #102 P0-C: the
    claim scans a bounded lookahead (``T2_CLAIM_LOOKAHEAD``) and CASes
    rows one at a time, so a concurrent lane winning the head row only
    pushes this lane to the next untouched sibling — never a wasted
    empty tick.

    Production semantics: the default ``batch_size`` is 1 — one dispatcher
    tick leases only the earliest due candidate, the worker processes it to
    a terminal outcome, and the next invocation claims the next sibling
    (loop-until-empty). The lease therefore protects only work actually
    handed to/started by the worker; if the worker dies, untouched due
    siblings remain ``scheduled`` and the next tick claims them immediately.
    A larger explicit ``batch_size`` is a diagnostics/manual opt-in only.

    Bounded and idempotent: at most ``batch_size`` rows move from
    ``scheduled`` to ``running`` per pass, each guarded by an atomic
    ``UPDATE ... WHERE status = 'scheduled'`` so overlapping dispatcher
    ticks can never double-claim one candidate. A claimed row carries a
    lease; a row past its usable T-2 window (kickoff − 60s, issue #53
    alignment — see :func:`t2_usable_until`) is marked missed instead of
    claimed (fail closed), and a row past ``T2_DISPATCH_MAX_CLAIMS`` is
    terminal-missed (bounded recovery, no infinite reclaim loop).
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if not 1 <= batch_size <= T2_DISPATCH_MAX_BATCH:
        raise ValueError(
            f"batch_size must be between 1 and {T2_DISPATCH_MAX_BATCH}"
        )
    now = now.astimezone(UTC)
    lease = lease or timedelta(minutes=T2_DISPATCH_LEASE_MINUTES)
    lease_expires_at = now + lease
    claimed: list[T2DispatchJob] = []
    missed: list[str] = []
    with operations.storage.transaction() as conn:
        # Issue #35: the network_retries sidecar (keyed by the exact
        # automation run id) is a retry-not-before gate inside the same
        # BEGIN IMMEDIATE transaction as the claim — automation_runs +
        # t2-dispatch remain the sole T-2 authority; this gate only
        # prevents reclaiming a candidate whose network backoff window
        # (5/15/30/60m) has not elapsed yet.
        gated = {
            str(r[0])
            for r in conn.execute(
                """
                SELECT scope_key FROM network_retries
                WHERE retry_kind = 't2_candidate' AND next_retry_at > ?
                """,
                (_utc_stamp(now),),
            ).fetchall()
        }
        # Issue #63 P1-1: fused-league rows are filtered in SQL so they
        # never occupy a batch_size slot that would otherwise starve the
        # next healthy sibling (reconcile owns the terminal skip; claim
        # simply never hands fused work out). Empty competition (missing
        # or "") means not fused: the COALESCE/NULLIF pair keeps those
        # rows claimable, and an empty fuse set omits the clause entirely
        # (x NOT IN ('') would be a silent full filter).
        fused_filter = ""
        if no_trade_competitions:
            slots = ",".join("?" for _ in no_trade_competitions)
            fused_filter = (
                "AND COALESCE("
                "NULLIF(lower(json_extract(finding_json, '$.competition')), ''),"
                "'') NOT IN "
                f"({slots})"
            )
        rows = conn.execute(
            f"""
            SELECT id, workflow_id, scope_key, scheduled_for, claim_count,
                   failure_count, finding_json
            FROM automation_runs
            WHERE kind = 't2' AND status = 'scheduled'
              AND scheduled_for <= ?
              {fused_filter}
            ORDER BY scheduled_for ASC, claim_count ASC, id ASC
            LIMIT ?
            """,
            (
                _utc_stamp(now),
                *sorted(no_trade_competitions),
                max(T2_CLAIM_LOOKAHEAD, batch_size),
            ),
        ).fetchall()
        for row in rows:
            run_id = str(row["id"])
            if run_id in gated:
                # Network backoff window not elapsed: not claimable in
                # this occurrence. The authoritative row stays scheduled;
                # a later fixed tick re-evaluates the gate.
                continue
            scheduled_for = _parse_timestamp(str(row["scheduled_for"]))
            kickoff = scheduled_for + _T2_KICKOFF_OFFSET
            claim_count = int(row["claim_count"] or 0)
            failure_count = int(row["failure_count"] or 0)
            if now >= t2_usable_until(kickoff):
                _mark_t2_missed(
                    operations,
                    conn,
                    run_id=run_id,
                    workflow_id=str(row["workflow_id"]),
                    scheduled_for=scheduled_for,
                    finding=_finding(str(row["finding_json"])),
                    now=now,
                    reason="t2_window_passed",
                )
                missed.append(run_id)
                continue
            if failure_count >= T2_DISPATCH_MAX_FAILURES:
                # Issue #102 P0-B: terminal exhaustion is judged on the
                # true-failure counter, never on claim_count — a candidate
                # that legitimately deferred for budget reasons many times
                # stays claimable. (Legacy diagnostic name
                # ``t2_claims_exhausted`` is retired; this is the exhaustion
                # reason the #102 capacity diagnostics build on.)
                _mark_t2_missed(
                    operations,
                    conn,
                    run_id=run_id,
                    workflow_id=str(row["workflow_id"]),
                    scheduled_for=scheduled_for,
                    finding=_finding(str(row["finding_json"])),
                    now=now,
                    reason="t2_failures_exhausted",
                )
                missed.append(run_id)
                continue
            updated = conn.execute(
                """
                UPDATE automation_runs
                SET status = 'running', started_at = ?, claimed_at = ?,
                    lease_expires_at = ?, claim_count = claim_count + 1
                WHERE id = ? AND status = 'scheduled'
                """,
                (
                    _utc_stamp(now),
                    _utc_stamp(now),
                    _utc_stamp(lease_expires_at),
                    run_id,
                ),
            ).rowcount
            if updated != 1:
                # Issue #102 P0-C: another concurrent lane won this row
                # between SELECT and CAS. Do NOT idle the tick — fall
                # through to the next lookahead row (bounded above by
                # T2_CLAIM_LOOKAHEAD) instead of returning empty-handed
                # while untouched siblings stay scheduled.
                continue
            finding = _finding(str(row["finding_json"]))
            prompt = str(finding.get("prompt") or "")
            market_id = str(row["scope_key"])
            workflow_id = str(row["workflow_id"])
            claimed.append(
                T2DispatchJob(
                    run_id=run_id,
                    workflow_id=workflow_id,
                    market_id=market_id,
                    scheduled_for=scheduled_for,
                    kickoff=kickoff,
                    claimed_at=now,
                    prompt=prompt,
                    command=(
                        "python trader.py daily-run "
                        f"--workflow {workflow_id} --market {market_id} "
                        "--source automation --read-only --hours 48 --json "
                        # Issue #63 R3 review P0: the claim token binds the
                        # worker's ownership at handoff time; daily-run's
                        # budget-defer CASs against THIS token, never an
                        # identity rediscovered from the live row.
                        f"--claim-token {run_id}:{_utc_stamp(now)}"
                    ),
                    claim_count=claim_count + 1,
                    lease_expires_at=lease_expires_at,
                    failure_count=failure_count,
                )
            )
            if len(claimed) >= batch_size:
                break
    # #236 PR-C2 (T2 dispatch capture): fail-open write-once sidecar
    # of the EXACT claim prompt/command handed to the automation
    # worker — occurrence-scoped (automation run id) with the claim
    # count as the attempt analogue, same fence semantics as the T24
    # dispatch sidecar. Capture NEVER blocks the claim path.
    # PR #259 final-review P2: PER-JOB isolation — a poisoned/conflicting
    # sidecar for one job must never abort the capture of the remaining
    # jobs in the same batch (the previous whole-loop try/except let one
    # job's DispatchCaptureConflictError silently skip every later
    # job's capture). Each failure is journaled per job.
    # PR #259 final-review R3 P1: the capture-hook import itself must
    # be fail-open too — if the import raises (broken install, syntax
    # error in the module, etc.) the function must still return the
    # already-claimed jobs; a lease has been granted for each and the
    # caller would otherwise lose the claim result. Capture is skipped
    # and the failure journaled fail-open.
    try:
        from trader.replay.pipeline_hooks import (
            _default_runs_dir,
            persist_t2_dispatch_capture,
            record_capture_failure,
        )
        from trader.replay.readiness import CAPTURE_HOOK_EXCEPTION
    except Exception:  # noqa: BLE001 — import must never block claims
        import logging

        logging.getLogger(__name__).exception(
            "T2 dispatch capture hook import failed "
            "(reason: capture_hook_import_failure; fail-open — "
            "returning claimed jobs, capture silently skipped for "
            "this batch)"
        )
        return T2DispatchClaim(claimed=tuple(claimed), missed=tuple(missed))

    for job in claimed:
        try:
            persist_t2_dispatch_capture(
                run_id=job.run_id,
                workflow_id=job.workflow_id,
                market_id=job.market_id,
                attempt=job.claim_count,
                prompt=job.prompt,
                command=job.command,
                scheduled_for=job.scheduled_for.isoformat(),
                lease_expires_at=job.lease_expires_at.isoformat(),
            )
        except Exception:  # noqa: BLE001 — capture must never block claims
            import logging

            logging.getLogger(__name__).exception(
                "T2 dispatch capture sidecar failed for run %s market %s "
                "(fail-open, per-job isolation)",
                job.run_id,
                job.market_id,
            )
            try:
                record_capture_failure(
                    runs_dir=_default_runs_dir(),
                    run_id=job.run_id,
                    bundle_id="unknown",
                    lineage_key=f"{job.run_id}:{job.market_id}",
                    market_id=job.market_id,
                    reason_code=CAPTURE_HOOK_EXCEPTION,
                    detail=(
                        "T2 dispatch capture sidecar failed for claimed "
                        f"job {job.run_id} (market {job.market_id}, "
                        f"claim_count={job.claim_count})"
                    ),
                )
            except Exception:  # noqa: BLE001 — journal is fail-open too
                import logging

                logging.getLogger(__name__).exception(
                    "T2 dispatch capture-failure journal write failed "
                    "(fail-open)"
                )
    return T2DispatchClaim(claimed=tuple(claimed), missed=tuple(missed))


def t2_capacity_view(
    operations: OperationsStorage,
    *,
    now: datetime,
    worker_concurrency: int = T2_WORKER_CONCURRENCY,
) -> list[dict[str, object]]:
    """Issue #102 P1-B (PR #105 blocker 2): per-cohort capacity views.

    Estimated BEFORE kickoff (while the window is still remediable),
    from durable required_action only — never from kickoff-time
    ``window_passed`` outcomes. Heavy-step estimates are conservative:
    ``research_t24`` counts 2 heavy steps (T-24 catch-up ladder),
    ``research_t2`` counts 1, everything else (light/finalize) 0.

    PR #105 blocker 2 contracts:

    - Each canonical cohort is the set of rows sharing one
      ``scheduled_for`` deadline (the canonical cutoff); different
      same-day deadlines are NEVER merged into one cohort, and each
      returned view carries its own ``cohort_scheduled_for`` scope.
    - Demand counts BOTH still-``scheduled`` rows AND live ``running``
      rows claimed by another lane: a claimed-but-still-executing
      candidate's remaining heavy demand must not vanish from the
      view.
    - ``remaining_dispatch_slots_per_worker`` follows the #63
      heavy-start contract: one heavy research step needs
      ``HEAVY_RESEARCH_MIN_SECONDS`` plus the finalize reserve
      (720 + 120 = 840s) of remaining window; every further
      ``TICK_BUDGET_SECONDS`` (900s) buys one more heavy-start slot,
      and the CURRENT tick's startable slot is included, i.e.
      ``0 if remaining < 840 else 1 + floor((remaining - 840) / 900)``.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    rows = operations.conn.execute(
        """
        SELECT scheduled_for, status, failure_count, finding_json
        FROM automation_runs
        WHERE kind = 't2' AND status IN ('scheduled', 'running')
        ORDER BY scheduled_for ASC, claim_count ASC, id ASC
        """
    ).fetchall()
    cohorts: dict[str, dict[str, object]] = {}
    for row in rows:
        scheduled_for = _parse_timestamp(str(row["scheduled_for"]))
        kickoff = scheduled_for + _T2_KICKOFF_OFFSET
        if now < scheduled_for or now >= t2_usable_until(kickoff):
            continue
        if int(row["failure_count"] or 0) >= T2_DISPATCH_MAX_FAILURES:
            continue
        finding = _finding(str(row["finding_json"]))
        action = str(finding.get("required_action") or "")
        key = _utc_stamp(scheduled_for)
        cohort = cohorts.get(key)
        if cohort is None:
            cohort = {
                "scheduled_for": scheduled_for,
                "scheduled": 0,
                "running": 0,
                "required": 0,
            }
            cohorts[key] = cohort
        if str(row["status"]) == "running":
            cohort["running"] = int(cohort["running"]) + 1
        else:
            cohort["scheduled"] = int(cohort["scheduled"]) + 1
        cohort["required"] = (
            int(cohort["required"]) + T2_CAPACITY_HEAVY_STEPS.get(action, 0)
        )

    # One heavy-start slot needs the full #63 heavy budget (research
    # floor + finalize reserve) of remaining window; each further tick
    # budget (900s) buys one more, and the current tick's startable
    # slot is included (the 1 + floor(...) shape).
    heavy_start_floor = (
        HEAVY_RESEARCH_MIN_SECONDS + HEAVY_RESEARCH_FINALIZE_RESERVE_SECONDS
    )
    views: list[dict[str, object]] = []
    for key in sorted(cohorts):
        cohort = cohorts[key]
        scheduled_for = cast(datetime, cohort["scheduled_for"])
        remaining_window_seconds = max(
            0.0,
            (
                t2_usable_until(scheduled_for + _T2_KICKOFF_OFFSET) - now
            ).total_seconds(),
        )
        if remaining_window_seconds < heavy_start_floor:
            slots_per_worker = 0
        else:
            slots_per_worker = 1 + int(
                (remaining_window_seconds - heavy_start_floor)
                // TICK_BUDGET_SECONDS
            )
        required = int(cohort["required"])
        capacity_slots = slots_per_worker * worker_concurrency
        utilization = (
            round(required / capacity_slots, 4) if capacity_slots > 0 else None
        )
        severity: str | None = None
        if capacity_slots > 0 and required / capacity_slots >= T2_CAPACITY_PRESSURE_RATIO:
            severity = T2_CAPACITY_PRESSURE_CODE
        if capacity_slots == 0 or required > capacity_slots:
            if required > 0:
                severity = T2_CAPACITY_OVERLOAD_CODE
        views.append(
            {
                "due_cohort_size": int(cohort["scheduled"])
                + int(cohort["running"]),
                "scheduled_cohort_size": int(cohort["scheduled"]),
                "running_cohort_size": int(cohort["running"]),
                "cohort_scheduled_for": key,
                "remaining_window_seconds": int(remaining_window_seconds),
                "remaining_dispatch_slots_per_worker": slots_per_worker,
                "worker_concurrency": worker_concurrency,
                "estimated_remaining_heavy_steps": required,
                "capacity_slots": capacity_slots,
                "utilization": utilization,
                "severity": severity,
            }
        )
    return views


def _refresh_capacity_diagnostics(
    operations: OperationsStorage,
    conn: sqlite3.Connection,
    *,
    views: list[dict[str, object]],
    now: datetime,
) -> None:
    """Keep the #102 capacity diagnostics in lockstep with the views.

    PR #105 blocker 2: diagnostics are strictly per-cohort — each view
    with a severity upserts under its OWN ``cohort_scheduled_for``
    scope, and stale open capacity diagnostics are resolved only for
    scopes that no longer carry a severity (other cohorts' diagnostics
    are never touched).
    """

    codes = (T2_CAPACITY_PRESSURE_CODE, T2_CAPACITY_OVERLOAD_CODE)
    scoped: dict[str, dict[str, object]] = {}
    for view in views:
        severity = view.get("severity")
        if severity is None:
            continue
        scope_id = str(view.get("cohort_scheduled_for") or "none")
        scoped[scope_id] = view
        evidence = {
            "capacity": view,
            "produced_while_window_remained": True,
            "remaining_window_seconds": view.get("remaining_window_seconds"),
        }
        recommendation = (
            "Cohort heavy-research demand is close to or above the fixed "
            "dispatcher capacity (2 lanes x 1 candidate per 15-minute tick). "
            "Prioritize unattempted siblings (fairness order), keep budget "
            "defers cooperative, and consider manual t2-dispatch ticks while "
            "the window is still open."
        )
        for code in codes:
            if code == severity:
                operations.upsert_diagnostic_in_transaction(
                    conn,
                    code=code,
                    severity=(
                        DiagnosticSeverity.WARNING
                        if code == T2_CAPACITY_PRESSURE_CODE
                        else DiagnosticSeverity.CRITICAL
                    ),
                    scope_type="automation_cohort",
                    scope_id=scope_id,
                    approval_required=False,
                    evidence=evidence,
                    recommendation=recommendation,
                    now=now,
                )
            else:
                _resolve_capacity_diagnostic(
                    operations, conn, code=code, scope_id=scope_id, now=now
                )
    for code in codes:
        for row in conn.execute(
            "SELECT id, scope_id FROM diagnostics "
            "WHERE code = ? AND status = 'open'",
            (code,),
        ).fetchall():
            if str(row["scope_id"]) in scoped:
                continue
            operations.resolve_diagnostic_in_transaction(
                conn,
                int(row["id"]),
                evidence={
                    "code": code,
                    "scope_id": str(row["scope_id"]),
                    "resolved_reason": "capacity_pressure_cleared",
                },
                now=now,
            )


def _resolve_capacity_diagnostic(
    operations: OperationsStorage,
    conn: sqlite3.Connection,
    *,
    code: str,
    scope_id: str | None,
    now: datetime,
) -> None:
    query = (
        "SELECT id FROM diagnostics WHERE code = ? AND status = 'open'"
    )
    params: list[object] = [code]
    if scope_id is not None:
        query += " AND scope_type = 'automation_cohort' AND scope_id = ?"
        params.append(scope_id)
    for row in conn.execute(query, params).fetchall():
        operations.resolve_diagnostic_in_transaction(
            conn,
            int(row["id"]),
            evidence={
                "code": code,
                "scope_id": scope_id,
                "resolved_reason": "capacity_pressure_cleared",
            },
            now=now,
        )


def dispatch_due_t2_work(
    operations: OperationsStorage,
    *,
    now: datetime,
    batch_size: int = T2_DISPATCH_DEFAULT_BATCH,
    no_trade_competitions: frozenset[str] = frozenset(),
) -> T2DispatchResult:
    """One fixed dispatcher tick: reconcile, then claim due work.

    Production contract (issue #55, R3): claims ONE candidate per tick
    (default ``batch_size`` = 1). The Agent worker completes that candidate
    fully, then re-invokes the tick for the next due candidate while the
    job still has time; untouched due siblings never hold leases.

    Reconciliation first applies the existing usable-window/missed and
    expired-lease semantics (including bounded reclaim up to
    ``T2_DISPATCH_MAX_CLAIMS``), so a tick before due time performs no
    work, a tick after the real usable cutoff fails closes overdue
    candidates with the normal ``t2_recheck_missing`` diagnostics, and
    only genuinely due, recoverable candidates are claimed for the Agent
    research loop.
    """

    reconciled = reconcile_t2_occurrences(
        operations, now=now, no_trade_competitions=no_trade_competitions
    )
    # Issue #102 P1-B: cohort capacity pressure is evaluated at tick
    # START (pre-claim, over the full due cohort) on EVERY tick — while
    # the window is still remediable, never only after the fact via
    # window_passed outcomes.
    with operations.storage.transaction() as conn:
        capacity = t2_capacity_view(
            operations, now=now, worker_concurrency=T2_WORKER_CONCURRENCY
        )
        _refresh_capacity_diagnostics(
            operations, conn, views=capacity, now=now
        )
    claim = claim_due_t2_work(
        operations,
        now=now,
        batch_size=batch_size,
        no_trade_competitions=no_trade_competitions,
    )
    return T2DispatchResult(
        now=now.astimezone(UTC),
        claimed=claim.claimed,
        missed=claim.missed,
        reconciled=reconciled,
        session_action="continue" if claim.claimed else "stop",
        capacity=capacity,
    )


def t2_dispatcher_session_action(status: str) -> Literal["continue", "stop"]:
    """Map one durable T-2 row outcome to the dispatcher loop decision.

    Issue #55 R4 (review 4943390797): only clearly successful durable
    outcomes keep the session looping — ``completed`` (terminal
    no-trade / approve_trade / reported occurrence) and ``running``
    (the candidate is mid research-ladder, still healthy). Every other
    durable state stops the dispatcher session: a retry-later requeue
    back to ``scheduled`` must be retried by a LATER 15-minute tick,
    and terminal ``failed`` / fail-closed ``missed`` conservatively stop
    too (a later tick moves on to the next sibling because those rows
    are no longer claimable). The decision is derived purely from the
    durable row status enum — never from parsing error strings.
    """

    return "continue" if status in T2_SESSION_CONTINUE_STATUSES else "stop"


def t2_occurrence_session_action(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
) -> Literal["continue", "stop"]:
    """Derive the dispatcher session decision from the durable row state.

    Reads the authoritative ``automation_runs`` row for one claimed
    candidate-scoped job (the exact row ``t2-dispatch`` handed out) and
    maps its current status through
    :func:`t2_dispatcher_session_action`. Called after the candidate's
    ``daily-run`` processing wrote its durable outcome, this yields the
    state-driven signal the production Agent uses to decide whether the
    dispatcher session may re-invoke ``t2-dispatch`` (claim the next due
    sibling) or must stop and leave the retry cadence to the next fixed
    15-minute tick. A missing row fails conservative (``"stop"``).
    """

    return t2_occurrence_outcome(
        operations, workflow_id=workflow_id, market_id=market_id
    )[0]


def t2_occurrence_outcome(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
) -> tuple[Literal["continue", "stop"], str]:
    """Issue #63 P1-2: the candidate-scoped session signal WITH reason.

    Returns ``(action, reason)`` derived purely from the authoritative
    durable row. Only ``running`` (the candidate itself still has a legal
    next ladder step) continues; every terminal outcome stops the
    dispatcher session with an explicit machine-readable reason so the
    Agent never reruns a finished candidate through the batch-level
    wait_t2 view. A missing row fails conservative.
    """
    row = operations.conn.execute(
        """
        SELECT status, finding_json FROM automation_runs
        WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?
        ORDER BY scheduled_for DESC, id DESC
        LIMIT 1
        """,
        (workflow_id, market_id),
    ).fetchone()
    if row is None:
        return "stop", "automation_row_missing"
    status = str(row["status"])
    # Candidate-scoped: ONLY a running ladder continues the daily-run
    # lineage (see T2_CANDIDATE_CONTINUE_STATUSES above). Every terminal
    # status — including ``completed`` (a finished NO_TRADE/approve_trade
    # report for THIS candidate) — stops with a machine-readable reason.
    action = (
        "continue"
        if status in T2_CANDIDATE_CONTINUE_STATUSES
        else "stop"
    )
    if action == "continue":
        return action, "candidate_ladder_in_progress"
    finding = _finding(str(row["finding_json"]))
    # R2 review P1-3: a TERMINAL status must never be reported through a
    # stale non-terminal ``required_action`` (a missed row whose finding
    # still says wait_t2 must NOT report "wait_t2"). Terminality is
    # dominated by the status: a real terminal finding reason
    # (league_no_trade_skip / t2_window_passed / t2_claims_exhausted ...)
    # wins when present; otherwise a stable status-derived reason.
    written = str(finding.get("reason") or "").strip()
    if status in T2_TERMINAL_STATUSES:
        reason = written or f"terminal_{status}"
    else:
        # Non-terminal stop (a #49 retry-later requeue back to scheduled):
        # report the requeue, never a stale wait_t2-style action either.
        reason = written or "retry_later_requeued"
    return action, reason


def inspect_t2_dispatch_state(
    operations: OperationsStorage,
    *,
    now: datetime,
) -> dict[str, object]:
    """Read-only view of durable T-2 scheduler state for observability."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    rows = operations.conn.execute(
        """
        SELECT id, workflow_id, scope_key, scheduled_for, started_at,
               completed_at, status, claimed_at, lease_expires_at,
               claim_count, failure_count, finding_json
        FROM automation_runs
        WHERE kind = 't2'
        ORDER BY scheduled_for ASC, id ASC
        """
    ).fetchall()
    jobs: list[dict[str, object]] = []
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row["status"])
        counts[status] = counts.get(status, 0) + 1
        scheduled_for = _parse_timestamp(str(row["scheduled_for"]))
        kickoff = scheduled_for + _T2_KICKOFF_OFFSET
        lease_expires_at = (
            None
            if row["lease_expires_at"] is None
            else _parse_timestamp(str(row["lease_expires_at"]))
        )
        due = (
            status == "scheduled"
            and now >= scheduled_for
            and now < t2_usable_until(kickoff)
            and int(row["failure_count"] or 0) < T2_DISPATCH_MAX_FAILURES
        )
        jobs.append(
            {
                "run_id": str(row["id"]),
                "workflow_id": str(row["workflow_id"]),
                "market_id": str(row["scope_key"]),
                "scheduled_for": _utc_stamp(scheduled_for),
                "kickoff": _utc_stamp(kickoff),
                "status": status,
                "claim_count": int(row["claim_count"] or 0),
                "failure_count": int(row["failure_count"] or 0),
                "claimed_at": row["claimed_at"],
                "lease_expires_at": (
                    None
                    if lease_expires_at is None
                    else _utc_stamp(lease_expires_at)
                ),
                "lease_expired": bool(
                    lease_expires_at is not None and now >= lease_expires_at
                ),
                "due_now": due,
                "max_claims": T2_DISPATCH_MAX_CLAIMS,
                "max_failures": T2_DISPATCH_MAX_FAILURES,
            }
        )
    return {
        "now": _utc_stamp(now),
        "total": len(jobs),
        "status_counts": counts,
        "due_now": sum(1 for job in jobs if job["due_now"]),
        "jobs": jobs,
    }


def _utc_stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _canonical_finding(finding: dict[str, object]) -> str:
    return json.dumps(finding, sort_keys=True, separators=(",", ":"))


def _resolve_row_competition(
    conn: sqlite3.Connection,
    *,
    row: sqlite3.Row,
    finding: dict[str, object],
) -> str:
    """Issue #63 P1-1 (R2 review P1-4): classify a durable T-2 row's
    league, backfilling legacy rows.

    Rows persisted by this PR carry ``competition`` in their durable
    finding. Rows persisted BEFORE the PR do not — for those, resolve
    the league from the workflow's scanned candidates manifest (the
    same manifest the service persists directives from) and backfill
    the finding in the same transaction, so the fuse filters can
    classify every real pre-PR row without a manual retrofit. Returns
    the lowercase competition code, or ``""`` when unresolvable (row
    stays claimable — conservative for throughput, never a silent
    veto of unclassifiable work).
    """
    competition = str(finding.get("competition") or "").strip().lower()
    if competition:
        return competition
    competition = _competition_from_scanned_manifest(
        conn, workflow_id=str(row["workflow_id"]), market_id=str(row["scope_key"])
    )
    if competition:
        finding["competition"] = competition
        conn.execute(
            "UPDATE automation_runs SET finding_json = ? WHERE id = ?",
            (_canonical_finding(finding), str(row["id"])),
        )
    return competition


def _competition_from_scanned_manifest(
    conn: sqlite3.Connection, *, workflow_id: str, market_id: str
) -> str:
    """Latest completed ``scanned`` stage manifest lookup for one market."""
    attempts = conn.execute(
        """
        SELECT output_json FROM workflow_stage_attempts
        WHERE workflow_id = ? AND stage = 'scanned' AND status = 'completed'
          AND output_json IS NOT NULL
        ORDER BY attempt DESC
        """,
        (workflow_id,),
    ).fetchall()
    for attempt in attempts:
        try:
            output = json.loads(str(attempt["output_json"]))
            manifest_path = output.get("candidates_json")
            if not manifest_path:
                continue
            manifest = json.loads(
                Path(str(manifest_path)).read_text(encoding="utf-8")
            )
            for candidate in manifest.get("candidates", []):
                if str(candidate.get("market_id")) == market_id:
                    return str(candidate.get("competition") or "").strip().lower()
        except (OSError, ValueError):
            continue
    return ""


def _terminal_skip_league_fused(
    conn: sqlite3.Connection,
    operations: OperationsStorage,
    *,
    row: sqlite3.Row,
    finding: dict[str, object],
    now: datetime,
) -> None:
    """Issue #63 P1-1: terminal no-op skip for a fused/no-trade league.

    Marks the durable T-2 row ``completed`` with an explicit
    ``league_no_trade_skip`` reason — a terminal outcome that consumes no
    claim, runs no research, and opens no blocker (the league is fused in
    operator config; research would be pure budget burn). Idempotent via
    the status guard applied by the caller.
    """
    evidence = {
        "reason": "league_no_trade_skip",
        "competition": str(finding.get("competition") or ""),
        "required_action": "none",
        "status": "completed",
        "workflow_id": str(row["workflow_id"]),
    }
    conn.execute(
        """
        UPDATE automation_runs
        SET status = 'completed', completed_at = ?, finding_json = ?
        WHERE id = ? AND status IN ('scheduled', 'running')
        """,
        (_utc_stamp(now), _canonical_finding(evidence), str(row["id"])),
    )
    # A fused skip must not leave a network gate behind (#35 helper is
    # row-scoped and diagnostic-aware; no-op when no sidecar exists).
    # R2 review P1-5: no broad exception swallow — the helper already
    # no-ops cleanly when no sidecar row exists, and a real DB/integrity
    # failure must roll this transaction back instead of committing a
    # terminal row over stale retry/diagnostic state.
    from trader.net_recovery import (
        FAILURE_DOMAIN_PROXY,
        RETRY_KIND_T2_CANDIDATE,
        clear_network_retry,
    )

    clear_network_retry(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_T2_CANDIDATE,
        scope_key=str(row["id"]),
        now=now,
    )


def _mark_t2_missed(
    operations: OperationsStorage,
    conn: sqlite3.Connection,
    *,
    run_id: str,
    workflow_id: str,
    scheduled_for: datetime,
    finding: dict[str, object],
    now: datetime,
    reason: str,
) -> None:
    """Fail one durable T-2 row closed as missed with the normal blocker."""

    evidence = {
        "automation_run_id": run_id,
        "finding": finding,
        "reason": reason,
        "scheduled_for": _utc_stamp(scheduled_for),
        "status": "missed",
        "workflow_id": workflow_id,
    }
    conn.execute(
        """
        UPDATE automation_runs
        SET status = 'missed', completed_at = ?, finding_json = ?
        WHERE id = ? AND status != 'missed'
        """,
        (_utc_stamp(now), _canonical_finding(evidence), run_id),
    )
    # Issue #35 R4 (review P1-5): a terminal T-2 outcome clears its
    # retry-not-before gate through the diagnostic-aware helper —
    # atomically in this same transaction — so the gate can never
    # outlive the occurrence it protects, and the workflow-scoped
    # network diagnostic resolves only when no obligations remain.
    # This is the same cleanup record_automation_result_in_transaction
    # performs; _mark_t2_missed is the other authoritative terminal
    # path (reconcile/dispatcher cutoff) and must not bypass it.
    from trader.net_recovery import (
        FAILURE_DOMAIN_PROXY,
        RETRY_KIND_T2_CANDIDATE,
        clear_network_retry,
    )

    clear_network_retry(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_T2_CANDIDATE,
        scope_key=run_id,
        now=now,
    )
    operations.upsert_diagnostic_in_transaction(
        conn,
        code="t2_recheck_missing",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="automation_run",
        scope_id=run_id,
        approval_required=False,
        evidence=evidence,
        recommendation=(
            "Run the T-2 recheck manually before kickoff; execution remains "
            "blocked until a successful current recheck is recorded."
        ),
        now=now,
    )


def record_automation_result(
    operations: OperationsStorage,
    *,
    run_id: str,
    directive: AutomationDirective,
    status: Literal["scheduled", "running", "completed", "failed", "missed"],
    finding: dict[str, object],
    now: datetime,
) -> str:
    """Persist one logical occurrence and maintain the T-2 blocker."""

    with operations.storage.transaction() as conn:
        return record_automation_result_in_transaction(
            operations,
            conn,
            run_id=run_id,
            directive=directive,
            status=status,
            finding=finding,
            now=now,
        )


def record_automation_result_in_transaction(
    operations: OperationsStorage,
    conn: sqlite3.Connection,
    *,
    run_id: str,
    directive: AutomationDirective,
    status: Literal["scheduled", "running", "completed", "failed", "missed"],
    finding: dict[str, object],
    now: datetime,
) -> str:
    """Apply an occurrence and its exact T-2 diagnostic atomically."""

    if status not in AUTOMATION_STATUSES:
        raise ValueError(f"unsupported automation status: {status}")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if directive.kind is AutomationKind.T2 and directive.market_id is None:
        raise ValueError("T-2 automation requires a market_id")

    scope_key = directive.market_id or "base"
    terminal = status in {"completed", "failed", "missed"}
    stored_id, effective_status = operations.record_automation_run_in_transaction(
        conn,
        run_id,
        directive,
        scope_key=scope_key,
        status=status,
        finding=finding,
        started_at=now if status in {"running", "completed", "failed"} else None,
        completed_at=now if terminal else None,
    )
    # Issue #35: a terminal T-2 outcome clears the network retry-not-before
    # gate keyed by this run id — the gate can never outlive the occurrence
    # it protects (success or real missed/failed terminality).
    # Issue #35 R3 (review P1-5): use diagnostic-aware helper to properly
    # manage the workflow-scoped network diagnostic lifecycle.
    if directive.kind is AutomationKind.T2 and terminal:
        from trader.net_recovery import (
            FAILURE_DOMAIN_PROXY,
            RETRY_KIND_T2_CANDIDATE,
            clear_network_retry,
        )
        clear_network_retry(
            conn,
            failure_domain=FAILURE_DOMAIN_PROXY,
            retry_kind=RETRY_KIND_T2_CANDIDATE,
            scope_key=stored_id,
            now=now,
        )
    if directive.kind is not AutomationKind.T2:
        return stored_id

    if effective_status in {"failed", "missed"}:
        operations.upsert_diagnostic_in_transaction(
            conn,
            code="t2_recheck_missing",
            severity=DiagnosticSeverity.BLOCKER,
            scope_type="automation_run",
            scope_id=stored_id,
            approval_required=False,
            evidence={
                "automation_run_id": stored_id,
                "finding": finding,
                "scheduled_for": directive.scheduled_for.isoformat().replace(
                    "+00:00", "Z"
                ),
                "status": effective_status,
                "workflow_id": directive.workflow_id,
            },
            recommendation=(
                "Run the T-2 recheck manually before kickoff; execution remains "
                "blocked until a successful current recheck is recorded."
            ),
            now=now,
        )
    elif effective_status == "completed":
        diagnostic = conn.execute(
            """
            SELECT id FROM diagnostics
            WHERE code = 't2_recheck_missing' AND scope_type = 'automation_run'
              AND scope_id = ? AND status = 'open'
            """,
            (stored_id,),
        ).fetchone()
        if diagnostic is not None:
            operations.resolve_diagnostic_in_transaction(
                conn,
                int(diagnostic["id"]),
                evidence={
                    "automation_run_id": stored_id,
                    "finding": finding,
                    "status": effective_status,
                    "workflow_id": directive.workflow_id,
                },
                now=now,
            )
    return stored_id


# === Issue #63 P2-1: tick budget awareness (T-24 catch-up fail-fast) ===
# The dispatcher cron job runs with timeoutSeconds=900 (15 minutes).
TICK_BUDGET_SECONDS = 900
# One heavy research step (source ladder retrieval ~6 min + model
# inference ~6 min + padding) structurally cannot fit in less than
# this; starting one without this much remaining budget risks the cron
# timeout killing the Agent mid-research.
HEAVY_RESEARCH_MIN_SECONDS = 720
# Issue #63 R2 review P1-2: post-research completion headroom. Starting a
# heavy research step must leave room for writing the final checkpoint,
# rerunning the finalize/report ladder, and a durable defer/terminal
# transition — the 2026-08-16 incident showed a non-zero post-research
# finalize/report tail. 120s reserve chosen from that production trace.
HEAVY_RESEARCH_FINALIZE_RESERVE_SECONDS = 120
# The daily-run required actions that mean "the next step is a heavy
# research write" (T-24 catch-up research or the T-2 source ladder).
HEAVY_RESEARCH_REQUIRED_ACTIONS = frozenset({"research_t24", "research_t2"})


def validate_t2_claim_token(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
    claim_token: str | None,
) -> bool:
    """Issue #63 R4 review P0: handoff-token ownership pre-check.

    For dispatcher-owned candidate work (source=automation + market),
    the claim token handed to the worker at t2-dispatch claim time MUST
    still match the authoritative durable row (same run id, still
    ``running``, same ``claimed_at`` stamp) BEFORE any
    ``service.resume()`` / candidate workflow mutation happens. A
    stale worker replaying its original command after a newer
    dispatcher tick reclaimed the row fails this check and must stop
    with ``claim_ownership_lost`` — never touch the candidate, never
    adopt the newer worker's running status. Returns ``True`` only when
    the token matches the live claim.
    """
    if not claim_token:
        return False
    parts = claim_token.split(":", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return False
    run_id, claimed_at = parts
    row = operations.conn.execute(
        """
        SELECT id, status, claimed_at FROM automation_runs
        WHERE id = ? AND workflow_id = ? AND scope_key = ?
        """,
        (run_id, workflow_id, market_id),
    ).fetchone()
    if row is None:
        return False
    status = str(row["status"])
    if status == "running":
        return str(row["claimed_at"]) == claimed_at
    if status in T2_TERMINAL_STATUSES:
        # This worker already drove ITS OWN row to a terminal outcome;
        # replaying its own command to read the final payload is safe —
        # there is no live lease to steal and no newer claim can exist
        # on this terminal row id. Accept either the terminal transition
        # kept the worker's own claim stamp, or a later path cleared it.
        return row["claimed_at"] is None or str(row["claimed_at"]) == claimed_at
    # scheduled/requeued (a reconcile rearmed this row after the lease
    # expired — possibly awaiting a NEWER worker's claim): reject. The
    # stale worker must stop; the next fixed tick owns the reclaim.
    return False


def t2_fence_root_cause(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
    claim_token: str | None,
    now: datetime,
) -> dict[str, Any]:
    """Issue #197: classify WHY the #127 R4 ownership fence fired.

    The fence itself (:func:`validate_t2_claim_token` /
    :func:`t2_tail_allows_tokenless_finalize`) is unchanged and stays
    fail-closed — this helper only reads the authoritative durable row
    and produces a machine-readable root-cause diagnosis for the
    blocker payload, so monitoring/operators can distinguish the two
    incident classes the m015 post-mortem conflated:

    * ``orchestration_token_loss`` — a TOKENLESS call against a live,
      uncontested claim (still ``running``, original single claim,
      unexpired lease). The durable row is healthy; the orchestration
      layer (LLM worker rerun loop) dropped the handoff token. This is
      the ONLY class that gets a recovery recipe: the token is
      reconstructable verbatim from the authoritative row
      (``run_id:claimed_at``) because that row is provably still owned
      by exactly this one claim.
    * ``ownership_race`` — the row was reclaimed (``claim_count`` > 1),
      requeued, terminal, or its lease expired: a NEWER dispatcher tick
      (or the next one) owns recovery. No recipe is emitted; handing a
      reconstructed token to a stale worker would let it adopt the
      newer worker's identity and MUST NOT happen.

    The recovery payload is descriptive output only — nothing here
    executes, mutates, or relaxes the fence (tokenless authority for a
    ``running`` row with a claim stamp stays rejected, #127 R4 P0-6).
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    row = operations.conn.execute(
        """
        SELECT id, status, claimed_at, lease_expires_at, claim_count
        FROM automation_runs
        WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?
        """,
        (workflow_id, market_id),
    ).fetchone()
    if row is None:
        return {
            "fence_root_cause": "row_absent",
            "evidence": {"durable_row": False},
            "recovery": {
                "reconstructable": False,
                "reason": "no durable T-2 occurrence for this "
                "workflow/market — nothing to fence or recover",
            },
        }
    run_id = str(row["id"])
    status = str(row["status"])
    claimed_at = (
        None if row["claimed_at"] is None else str(row["claimed_at"])
    )
    claim_count = int(row["claim_count"] or 0)
    lease_expires_at = (
        None
        if row["lease_expires_at"] is None
        else str(row["lease_expires_at"])
    )
    evidence = {
        "durable_row": True,
        "automation_run_id": run_id,
        "status": status,
        "claim_count": claim_count,
        "claimed_at": claimed_at,
        "lease_expires_at": lease_expires_at,
    }
    lease_live = False
    if lease_expires_at is not None:
        try:
            lease_live = _parse_timestamp(lease_expires_at) > now.astimezone(
                UTC
            )
        except ValueError:
            lease_live = False
    if claim_token is None:
        uncontested = (
            status == "running"
            and claimed_at is not None
            and claim_count <= 1
            and lease_live
        )
        if not uncontested:
            terminal = status in T2_TERMINAL_STATUSES
            if terminal:
                reason = (
                    "tokenless call against a TERMINAL durable row — "
                    "the occurrence already reached a final outcome; "
                    "there is no live claim to recover and no "
                    "dispatcher tick will rearm it"
                )
            else:
                reason = (
                    "tokenless call, but the durable row was "
                    "reclaimed, requeued, or its lease expired — "
                    "recovery belongs to the next fixed dispatcher "
                    "tick, never to this worker"
                )
            return {
                "fence_root_cause": "ownership_race",
                "evidence": evidence,
                "recovery": {
                    "reconstructable": False,
                    "reason": reason,
                },
            }
        reconstructed = f"{run_id}:{claimed_at}"
        return {
            "fence_root_cause": "orchestration_token_loss",
            "evidence": evidence,
            "recovery": {
                "reconstructable": True,
                "claim_token": reconstructed,
                "steps": [
                    "python trader.py daily-run "
                    f"--workflow {workflow_id} --market {market_id} "
                    "--source automation --read-only --hours 48 --json "
                    f"--claim-token {reconstructed}",
                    "python trader.py daily-auto-execute "
                    f"--workflow {workflow_id} --market {market_id} "
                    f"--claim-token {reconstructed} --json",
                ],
                "recipe_flags_source": (
                    "mirrors the canonical T-2 dispatcher prompt "
                    "flags (--source automation --read-only --hours 48)"
                ),
                "note": "read-only recipe reconstructed from the "
                "authoritative automation_runs row (single live claim, "
                "unexpired lease): refresh the stale preflight via the "
                "read-only daily-run FIRST (a bare daily-auto-execute "
                "replay is rejected by 'automatic preflight is stale'), "
                "then auto-execute. Descriptive output only — never "
                "executed automatically; replay manually only after "
                "confirming this session is the sole dispatcher worker "
                "for this occurrence",
            },
        }
    # A token was presented but rejected. A malformed shape never
    # raced anything; everything else means the live row moved on.
    malformed = ":" not in claim_token
    return {
        "fence_root_cause": (
            "token_malformed" if malformed else "ownership_race"
        ),
        "evidence": evidence,
        "recovery": {
            "reconstructable": False,
            "reason": (
                "the presented --claim-token is malformed (expected "
                "<run_id>:<claimed_at>)"
                if malformed
                else "the presented claim token no longer matches the "
                "durable row's live claim — superseded by a newer "
                "dispatcher tick, released by a requeue, or the row is "
                "terminal. Stop; the next fixed tick owns the recovery"
            ),
        },
    }


def renew_t2_claim_lease(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
    claim_token: str | None,
    now: datetime,
    lease: timedelta | None = None,
) -> bool:
    """Issue #198: lease heartbeat renewal for a live dispatcher claim.

    A candidate-scoped ``daily-run`` (source=automation + market) invoked
    by the worker that still holds a matching claim token atomically
    extends ``lease_expires_at = now + lease`` via CAS — the UPDATE only
    lands when the durable row is still ``running`` under the EXACT
    ``claimed_at`` stamp carried by this worker's token. This keeps long
    multi-stage worker flows (research → rerun → auto-execute) inside
    their lease so ``reconcile_t2_occurrences`` never rearms a live row
    mid-flight (the #198 "claim ownership lost before auto execution"
    failure mode).

    Fail-closed semantics are unchanged: a missing/malformed token, a
    row reclaimed by a newer worker, a rearmed ``scheduled`` row, or a
    terminal row all fail the CAS and return ``False`` — the caller
    continues under the pre-existing (unrenewed) lease and the #127 R4
    fence (:func:`validate_t2_claim_token`) still rejects stale/stale-
    stamp tokens exactly as before. This helper NEVER changes row
    status, ``claimed_at``, or ``claim_count`` — it only touches
    ``lease_expires_at`` of a still-live claim it can prove it owns.
    """
    if not claim_token:
        return False
    parts = claim_token.split(":", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return False
    run_id, claimed_at = parts
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    lease = lease or timedelta(minutes=T2_DISPATCH_LEASE_MINUTES)
    with operations.storage.transaction() as conn:
        updated = conn.execute(
            """
            UPDATE automation_runs
            SET lease_expires_at = ?
            WHERE id = ? AND workflow_id = ? AND scope_key = ?
              AND status = 'running' AND claimed_at = ?
            """,
            (_utc_stamp(now + lease), run_id, workflow_id, market_id, claimed_at),
        ).rowcount
    return updated == 1


def t2_tail_allows_tokenless_finalize(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
) -> bool:
    """Issue #127 R4 review P0-6: tokenless authority must be judged
    against the EXACT durable occurrence row, never "is there a running
    row". Rules:

    * exact row absent — genuinely manual / non-T2 compatibility flow:
      tokenless allowed;
    * exact row ``running`` with NULL ``claimed_at`` — the resume-ladder
      legacy/unclaimed shape (armed without a dispatcher claim, no
      newer-owner race to fence): tokenless allowed;
    * anything else — ``scheduled`` (requeued, waiting for the next
      dispatcher claim), ``running`` WITH a claim stamp, or terminal:
      tokenless is NOT an execution authority; reject and wait for the
      dispatcher's claimed worker.
    """
    row = operations.conn.execute(
        """
        SELECT status, claimed_at FROM automation_runs
        WHERE workflow_id = ? AND scope_key = ?
        """,
        (workflow_id, market_id),
    ).fetchone()
    if row is None:
        return True
    return str(row["status"]) == "running" and row["claimed_at"] is None


def t2_tick_budget(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
    now: datetime,
) -> tuple[float, float, str, str] | None:
    """Issue #63 P2-1 (R1 review P0-1): real elapsed/remaining tick budget.

    The dispatcher claim stamps ``claimed_at`` on the authoritative
    T-2 row when the tick hands the candidate to the Agent worker —
    that existing timestamp IS the tick start for this candidate's
    processing session (no new durable state). Returns
    ``(elapsed_seconds, remaining_seconds)`` derived from it, or
    ``None`` when there is no running claimed row (nothing to gate).

    Returns ``(elapsed_seconds, remaining_seconds, run_id,
    claimed_at_stamp)`` — the claim identity travels with the reading so
    the budget-defer CAS can prove it still owns the row it measured
    (R2 review P0-1: a stale worker must never release a newer
    worker's live lease).
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    row = operations.conn.execute(
        """
        SELECT id, status, claimed_at FROM automation_runs
        WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?
        ORDER BY scheduled_for DESC, id DESC
        LIMIT 1
        """,
        (workflow_id, market_id),
    ).fetchone()
    if row is None or str(row["status"]) != "running" or row["claimed_at"] is None:
        return None
    claimed_at = _parse_timestamp(str(row["claimed_at"]))
    elapsed = max(0.0, (now - claimed_at).total_seconds())
    return (
        elapsed,
        max(0.0, TICK_BUDGET_SECONDS - elapsed),
        str(row["id"]),
        str(row["claimed_at"]),
    )


def requeue_budget_deferred_t2_occurrence(
    operations: OperationsStorage,
    *,
    workflow_id: str,
    market_id: str,
    now: datetime,
    run_id: str | None = None,
    claimed_at: str | None = None,
) -> str | None:
    """Issue #63 P2-1 (R1 review P0-3): durable budget defer.

    When the remaining tick budget cannot fit one heavy research step,
    the Agent must NOT start it: the claimed occurrence is atomically
    returned to ``scheduled`` with the claim lease released
    (``claimed_at`` / ``lease_expires_at`` cleared) while ``claim_count``
    is preserved, so the next fixed 15-minute dispatcher tick can
    reclaim it inside the bounded reclaim budget. Existing research
    checkpoints (``research/<candidate>.json``) stay intact — the next
    occurrence resumes from the durable checkpoint, never from scratch.

    Deliberately a small dedicated path on the existing
    ``automation_runs`` authority (not the #35 network-retry sidecar:
    this is a budget defer, not a transient network failure; no
    growing backoff, no same-tick hot-loop risk because the session
    signal is ``stop``).

    R2 review P0-1: ownership CAS. The caller carries the claim identity
    it measured the budget against (``run_id`` + ``claimed_at`` from
    :func:`t2_tick_budget`); the requeue only fires when the durable row
    STILL holds that exact claim (same row id, still ``running``, same
    ``claimed_at`` stamp). A stale worker whose lease expired and whose
    row was rearmed/reclaimed by a newer dispatcher tick therefore
    CANNOT release the new worker's live lease — the CAS misses, ``None``
    returns, and the caller re-derives the authoritative outcome.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if run_id is None or claimed_at is None:
        raise ValueError("budget-defer requeue requires the measured claim identity")
    now = now.astimezone(UTC)
    with operations.storage.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, status, finding_json FROM automation_runs
            WHERE id = ? AND status = 'running' AND claimed_at = ?
            """,
            (run_id, claimed_at),
        ).fetchone()
        if row is None:
            # Ownership lost (rearmed + reclaimed by a newer tick, or
            # already terminal): never touch the newer claim.
            return None
        finding = _finding(str(row["finding_json"]))
        finding["reason"] = "budget_deferred"
        finding["budget_deferred_at"] = now.isoformat().replace("+00:00", "Z")
        finding["tick_budget_seconds"] = TICK_BUDGET_SECONDS
        finding["heavy_research_min_seconds"] = HEAVY_RESEARCH_MIN_SECONDS
        finding["finalize_reserve_seconds"] = HEAVY_RESEARCH_FINALIZE_RESERVE_SECONDS
        updated = conn.execute(
            """
            UPDATE automation_runs
            SET status = 'scheduled', started_at = NULL,
                completed_at = NULL, claimed_at = NULL,
                lease_expires_at = NULL, finding_json = ?
            WHERE id = ? AND status = 'running' AND claimed_at = ?
            """,
            (_canonical_finding(finding), row["id"], claimed_at),
        ).rowcount
        if updated != 1:
            return None
        return str(row["id"])


def requeue_retryable_t2_occurrence(
    operations: OperationsStorage,
    *,
    run_id: str,
    directive: AutomationDirective,
    finding: dict[str, object],
    now: datetime,
) -> str:
    with operations.storage.transaction() as conn:
        return _requeue_retryable_t2_in_transaction(
            conn,
            operations,
            run_id=run_id,
            directive=directive,
            finding=finding,
            now=now,
        )


def _persist_t2_retry_gate(
    conn: sqlite3.Connection,
    *,
    directive: AutomationDirective,
    run_id: str,
    finding: dict[str, object],
    now: datetime,
) -> None:
    """Issue #35 gate arm shared by both requeue shapes (durable row and
    rowless manual occurrence). Keyed by the exact automation run id;
    T-2 pacing authority is #55's fixed 15-min dispatcher cadence plus
    its own bounded recovery threshold — the gate only enforces a
    minimal same-tick hot-loop spacing (5m), never the growing
    15/30/60m cross-occurrence backoff which would starve the
    pre-existing reclaim contract (test_issue55_... regression)."""
    from trader.net_recovery import persist_retry_later

    persist_retry_later(
        conn,
        failure_domain="polymarket_proxy",
        retry_kind="t2_candidate",
        scope_key=run_id,
        retry_reason=str(finding.get("last_error", "transient_network_failure")),
        now=now,
        workflow_id=directive.workflow_id,
        always_min_backoff=True,
        payload={
            # Issue #35 R3 (P0-3): the REAL kickoff (scheduled_for + 2h
            # via the shared helper), never the T-2 moment itself —
            # deadline-aware consumers apply kickoff − 60s.
            "kickoff": t2_directive_kickoff(directive).isoformat().replace(
                "+00:00", "Z"
            ),
            "run_id": run_id,
        },
    )


def _requeue_retryable_t2_in_transaction(
    conn: sqlite3.Connection,
    operations: OperationsStorage,
    *,
    run_id: str,
    directive: AutomationDirective,
    finding: dict[str, object],
    now: datetime,
    expected_claimed_at: str | None = None,
) -> str | None:
    """Re-queue one durable T-2 row whose occurrence ended retryable.

    Issue #55 R2 (review blocker 1): a T-2 occurrence whose workflow hit
    a #49 retry-later failure (transient public-data/network trouble)
    is retryable by design — a later dispatcher tick must be able to
    reclaim the same logical work. The durable row returns to
    ``scheduled`` with the claim lease released (``claimed_at`` and
    ``lease_expires_at`` cleared) while ``claim_count`` is preserved, so
    bounded reclaim accounting keeps working: every later claim still
    increments the budget and ``T2_DISPATCH_MAX_CLAIMS`` still fails the
    row closed as missed once recovery is exhausted. Deterministic /
    integrity failures never take this path (they stay terminal
    ``failed`` via :func:`record_automation_result`), and a row
    reconciliation already failed closed as ``missed`` is never
    resurrected by a stale occurrence result.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if directive.kind is not AutomationKind.T2 or directive.market_id is None:
        raise ValueError("retryable requeue requires a T-2 directive")
    now = now.astimezone(UTC)
    # Issue #127 R3 review P0-4: ownership CAS and missed check run
    # BEFORE any retry-gate side effect (network_retries write). A stale
    # worker whose CAS misses must leave the newer owner's row completely
    # untouched — no lease release, no retry-not-before gate.
    row = conn.execute(
        "SELECT id, status, claimed_at, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    if row is None:
        # The occurrence ran without a prior durable row (e.g. a manual
        # candidate-scoped run): arm the durable retry-not-before gate
        # FIRST (issue #35 contract: requeue always arms the gate keyed
        # by the run id), then create fresh retryable scheduled work.
        _persist_t2_retry_gate(conn, directive=directive, run_id=run_id, finding=finding, now=now)
        return record_automation_result_in_transaction(
            operations,
            conn,
            run_id=run_id,
            directive=directive,
            status="scheduled",
            finding=finding,
            now=now,
        )
    if str(row["status"]) == "missed":
        # Reconciliation already failed this occurrence closed (e.g.
        # the claim lease expired past the usable window); the
        # fail-closed decision of the durable authority stands.
        return str(row["id"])
    if (
        expected_claimed_at is not None
        and str(row["claimed_at"] or "") != expected_claimed_at
    ):
        return None
    # Issue #35: persist the durable retry-not-before gate keyed by the
    # exact automation run id — only AFTER the ownership CAS succeeded.
    # The fixed t2-dispatcher consults this gate atomically inside its
    # claim transaction; the next claim is only possible once the
    # cross-occurrence backoff window elapses.
    _persist_t2_retry_gate(conn, directive=directive, run_id=run_id, finding=finding, now=now)
    existing = _finding(str(row["finding_json"]))
    preserved = {
        key: existing[key]
        for key in ("kickoff", "prompt", "rrule", "source")
        if key in existing and key not in finding
    }
    conn.execute(
        """
        UPDATE automation_runs
        SET status = 'scheduled', started_at = NULL,
            completed_at = NULL, claimed_at = NULL,
            lease_expires_at = NULL,
            failure_count = COALESCE(failure_count, 0) + 1,
            finding_json = ?
        WHERE id = ?
        """,
        (_canonical_finding({**preserved, **finding}), run_id),
    )
    return str(row["id"])


def _cooperative_requeue_t2_in_transaction(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    directive: AutomationDirective,
    finding: dict[str, object],
    now: datetime,
    expected_claimed_at: str | None = None,
) -> str | None:
    """Issue #127 R5 review P0-8: cooperative tail requeue.

    The owned ``running`` occurrence returns to ``scheduled`` WITHOUT
    consuming the transient-network retry path: no ``network_retries``
    gate is armed and ``failure_count`` is preserved (a workflow that
    merely sits at a non-terminal required action like ``research_t2``
    must not eat the #55 failure/backoff budget). The claim lease is
    released (``claimed_at`` / ``lease_expires_at`` cleared) so the
    next fixed dispatcher tick can reclaim and continue the work — the
    obligation stays with the T-2 durable authority directly, never
    deferred to premature-completion reconciliation repair.
    """
    if directive.kind is not AutomationKind.T2 or directive.market_id is None:
        raise ValueError("cooperative requeue requires a T-2 directive")
    row = conn.execute(
        "SELECT id, status, claimed_at, finding_json FROM automation_runs "
        "WHERE id = ?",
        (run_id,),
    ).fetchone()
    if row is None:
        return None
    if str(row["status"]) != "running":
        # CAS miss / already-terminal: another lane owns the tail.
        return None
    if expected_claimed_at is None:
        if str(row["claimed_at"] or "") != "":
            return None
    elif str(row["claimed_at"] or "") != expected_claimed_at:
        return None
    existing = _finding(str(row["finding_json"]))
    preserved = {
        key: existing[key]
        for key in ("kickoff", "prompt", "rrule", "source")
        if key in existing and key not in finding
    }
    conn.execute(
        """
        UPDATE automation_runs
        SET status = 'scheduled', started_at = NULL,
            completed_at = NULL, claimed_at = NULL,
            lease_expires_at = NULL,
            failure_count = COALESCE(failure_count, 0),
            finding_json = ?
        WHERE id = ?
        """,
        (
            _canonical_finding(
                {**preserved, **finding, "cooperative_requeue": True}
            ),
            run_id,
        ),
    )
    return str(row["id"])


def finalize_auto_execute_t2_tail(
    operations: OperationsStorage,
    *,
    run_id: str,
    directive: AutomationDirective,
    outcome: Literal[
        "completed", "failed", "requeue_retryable", "requeue_cooperative"
    ],
    finding: dict[str, object],
    now: datetime,
    expected_claimed_at: str | None = None,
) -> str | None:
    """Issue #127 review P0-3 / R3 review P0-4: terminal authority for the
    auto-execute tail.

    With auto-execute enabled, the durable T-2 row stays non-terminal
    ``running`` when daily-run reaches the approval gate (see
    DailyOperationsService._record_background_occurrence); THIS helper is
    the tail's single terminal writer, called by daily-auto-execute on the
    exact occurrence:

    * ``completed``  — the remote submission succeeded (terminal);
    * ``failed``     — a deterministic rejection or a fail-closed
      remote-unknown / remote-confirmed-local-incomplete outcome (the
      Account Trust Gate is already open; the row must NOT be retried
      silently);
    * ``requeue_retryable`` — a PreSubmissionFailure: the remote side
      effect is provably zero, so the row returns to ``scheduled`` via the
      existing #55 retryable-requeue authority (retry-not-before gate +
      failure_count/backoff, claim lease released) and the next dispatcher
      tick can reclaim it.

    Ownership CAS (R3 review P0-4): ``expected_claimed_at`` is the claim
    stamp from the caller's ORIGINAL t2-dispatch claim token — never a
    stamp re-read from the live row inside this helper. Inside ONE
    BEGIN IMMEDIATE transaction the row is re-read and the update only
    fires while it is still the ``running`` occurrence carrying exactly
    that claim stamp (``WHERE id = ? AND status = 'running' AND
    claimed_at = ?`` semantics). A stale worker presenting an old token,
    a newer dispatcher tick that reclaimed the row, or an already-
    terminal row makes the finalize a no-op (returns ``None``) — never
    adopt the current stamp, never overwrite another lane's tail, never
    leave retry-gate side effects.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if directive.kind is not AutomationKind.T2 or directive.market_id is None:
        raise ValueError("auto-execute tail finalization requires a T-2 directive")
    now = now.astimezone(UTC)
    with operations.storage.transaction() as conn:
        row = conn.execute(
            "SELECT id, status, claimed_at FROM automation_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        if str(row["status"]) != "running":
            # CAS miss: another lane (stale worker replay, a newer
            # dispatcher reclaim, or an already-terminal row) owns the
            # tail now — never overwrite it.
            return None
        if expected_claimed_at is None:
            # R3 review P0-4: without the caller's original claim stamp
            # there is nothing to fence against a newer owner — refuse
            # to adopt the live row's current stamp as our own. EXCEPT
            # the unclaimed-legacy shape: a running row that was armed
            # by the resume ladder itself (never dispatcher-claimed)
            # carries no stamp, hence no newer-owner race to fence.
            if str(row["claimed_at"] or "") != "":
                return None
        elif str(row["claimed_at"] or "") != expected_claimed_at:
            # CAS miss: the live running row belongs to a NEWER claim
            # (a newer dispatcher tick reclaimed it after this worker's
            # lease expired) — this stale worker must not finalize it.
            return None
        if outcome == "requeue_retryable":
            return _requeue_retryable_t2_in_transaction(
                conn,
                operations,
                run_id=run_id,
                directive=directive,
                finding=finding,
                now=now,
                expected_claimed_at=expected_claimed_at,
            )
        if outcome == "requeue_cooperative":
            # R5 review P0-8: non-terminal required action — hand the
            # occurrence back to the dispatcher authority without
            # touching the failure budget or the retry gate.
            return _cooperative_requeue_t2_in_transaction(
                conn,
                run_id=run_id,
                directive=directive,
                finding=finding,
                now=now,
                expected_claimed_at=expected_claimed_at,
            )
        record_automation_result_in_transaction(
            operations,
            conn,
            run_id=run_id,
            directive=directive,
            status=outcome,
            finding=finding,
            now=now,
        )
        return run_id


def reconcile_t2_occurrences(
    operations: OperationsStorage,
    *,
    now: datetime,
    no_trade_competitions: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Repair premature T-2 completions and flag genuinely missed checks.

    Older schedulers could consume a date-less one-shot before its intended
    day.  Those runs returned ``wait_t2`` but were persisted as completed,
    which hid the later missed occurrence from diagnostics.  Future premature
    rows are re-armed as scheduled; overdue non-terminal rows fail closed as
    missed and open the normal T-2 blocker.

    Issue #55 dispatcher semantics: a row carrying an unexpired dispatcher
    claim (``lease_expires_at`` in the future) is an active occurrence and is
    left alone. An expired claim is bounded recovery: while fewer than
    ``T2_DISPATCH_MAX_CLAIMS`` claims were used the row is re-armed as
    ``scheduled`` for a later dispatcher tick; once the claim budget is
    exhausted it fails closed as missed, so recovery is bounded and can
    never loop. A never-claimed scheduled row stays claimable for its
    whole usable T-2 window (kickoff − 60s, issue #53 alignment — see
    :func:`t2_usable_until`) instead of a flat 30-minute grace: dispatcher
    lateness alone must never terminally consume still-usable work. Only
    past the real usable cutoff does the row fail closed as missed.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    repaired: list[str] = []
    with operations.storage.transaction() as conn:
        rows = conn.execute(
            """
            SELECT * FROM automation_runs
            WHERE kind = 't2' AND status IN ('scheduled','running','completed')
            ORDER BY scheduled_for, id
            """
        ).fetchall()
        for row in rows:
            scheduled_for = _parse_timestamp(str(row["scheduled_for"]))
            finding = _finding(str(row["finding_json"]))
            # Issue #130: a candidate that finalized no_trade inside its
            # window terminalized its own row (completed + explicit
            # terminal_no_trade reason). Reconcile must never re-arm or
            # miss-mark that correct fail-closed decision — belt and
            # suspenders on top of the terminal required_action="none"
            # finding the recorder writes.
            if (
                row["status"] == "completed"
                and str(finding.get("reason") or "") == "terminal_no_trade"
            ):
                continue
            # Issue #63 P1-1: a league that fused AFTER this durable row
            # was persisted short-circuits terminally here — completed
            # with an explicit league_no_trade_skip reason, BEFORE any
            # claim/lease/research: no claim budget consumed, no research
            # burned, no zombie row left for later ticks.
            #
            # R2 review P0-2: ONLY unowned ``scheduled`` rows are
            # fuse-skipped. A ``running`` row carrying an unexpired
            # dispatcher lease is ANOTHER WORKER's live occurrence —
            # reconcile must never steal or terminalize it (#55 lease
            # ownership semantics unchanged). An expired-lease running
            # row flows into the existing #55 bounded-recovery logic
            # below, which re-arms it to ``scheduled``; the NEXT tick's
            # reconcile then owns the fuse skip.
            if no_trade_competitions and row["status"] == "scheduled":
                row_competition = _resolve_row_competition(
                    conn, row=row, finding=finding
                )
                if row_competition and row_competition in no_trade_competitions:
                    _terminal_skip_league_fused(
                        conn, operations, row=row, finding=finding, now=now
                    )
                    repaired.append(str(row["id"]))
                    continue
            required_action = str(finding.get("required_action") or "")
            premature_completion = (
                row["status"] == "completed"
                and required_action in _NON_TERMINAL_T2_ACTIONS
            )
            if premature_completion and now < t2_usable_until(
                scheduled_for + _T2_KICKOFF_OFFSET
            ):
                # Issue #54 R4 (review 4945411142, blocker 1): re-arm a
                # falsely-completed row while it is still USABLE —
                # including when it is already due (scheduled_for <=
                # now < kickoff − 60s). The old pre-due-only branch
                # stranded the real production legacy shape (completed
                # + research_t24, claimed once, T-24 never finished):
                # not re-armed before due, not overdue past it, never
                # claimed again — the candidate silently lost its whole
                # remaining usable window. Clearing the terminal/lease
                # timestamps makes it ordinary claimable scheduled work;
                # claim_count is preserved so bounded-recovery limits
                # still apply. Past the usable cutoff the overdue path
                # below still fails the row closed as missed.
                conn.execute(
                    """
                    UPDATE automation_runs
                    SET status = 'scheduled', started_at = NULL,
                        completed_at = NULL, claimed_at = NULL,
                        lease_expires_at = NULL
                    WHERE id = ?
                    """,
                    (row["id"],),
                )
                repaired.append(str(row["id"]))
                continue

            claim_count = int(row["claim_count"] or 0)
            failure_count = int(row["failure_count"] or 0)
            overdue = False
            reason = "t2_window_passed"
            if premature_completion or row["status"] == "scheduled":
                # Issue #55 R2 (review blocker 2): every scheduled row —
                # never-claimed or re-armed after an expired claim — stays
                # claimable for its whole usable T-2 window. The old flat
                # 30-minute grace terminally consumed candidates that were
                # still ~89 minutes inside their usable window after a
                # dispatcher outage; only the real usable cutoff
                # (kickoff − 60s) fails a row closed now.
                overdue = now >= t2_usable_until(
                    scheduled_for + _T2_KICKOFF_OFFSET
                )
            elif row["status"] == "running":
                lease_expires_at = row["lease_expires_at"]
                if lease_expires_at is not None:
                    if now < _parse_timestamp(str(lease_expires_at)):
                        # Active dispatcher claim: never overdue mid-lease.
                        continue
                    if failure_count < T2_DISPATCH_MAX_FAILURES:
                        # Issue #102 P0-B: an expired lease means the owning
                        # worker died — a TRUE failure, so the re-arm also
                        # increments failure_count (bounded recovery is
                        # judged on failure_count now, not claim_count).
                        # R2 review 4967585970 P1-2: ownership is no longer
                        # live (lease expired), so BEFORE re-arming this
                        # legacy running row back to claimable scheduled,
                        # resolve its competition (backfilling pre-PR rows
                        # via the scanned manifest) and — if the league is
                        # fused — fuse-skip it terminally here instead of
                        # re-arming, so the SAME tick's claim pass can
                        # never re-claim it (no claim_count bump, no
                        # research burn on a fused league).
                        if no_trade_competitions:
                            resolved = _resolve_row_competition(
                                conn, row=row, finding=finding
                            )
                            if resolved and resolved in no_trade_competitions:
                                _terminal_skip_league_fused(
                                    conn,
                                    operations,
                                    row=row,
                                    finding=finding,
                                    now=now,
                                )
                                repaired.append(str(row["id"]))
                                continue
                        conn.execute(
                            """
                            UPDATE automation_runs
                            SET status = 'scheduled', started_at = NULL,
                                completed_at = NULL, claimed_at = NULL,
                                lease_expires_at = NULL,
                                failure_count = failure_count + 1
                            WHERE id = ? AND status = 'running'
                            """,
                            (row["id"],),
                        )
                        repaired.append(str(row["id"]))
                        continue
                    overdue = True
                    reason = "t2_failures_exhausted"
                else:
                    started_at = (
                        scheduled_for
                        if row["started_at"] is None
                        else _parse_timestamp(str(row["started_at"]))
                    )
                    overdue = now >= started_at + _T2_RUNNING_TIMEOUT
                    reason = "t2_running_timeout"
            if not overdue:
                continue

            _mark_t2_missed(
                operations,
                conn,
                run_id=str(row["id"]),
                workflow_id=str(row["workflow_id"]),
                scheduled_for=scheduled_for,
                finding=finding,
                now=now,
                reason=reason,
            )
            repaired.append(str(row["id"]))
        expired = conn.execute(
            """
            SELECT d.id, d.scope_id, a.scheduled_for
            FROM diagnostics AS d
            JOIN automation_runs AS a ON a.id = d.scope_id
            WHERE d.code = 't2_recheck_missing'
              AND d.scope_type = 'automation_run'
              AND d.status = 'open'
              AND a.status = 'missed'
            """
        ).fetchall()
        for diagnostic in expired:
            scheduled_for = _parse_timestamp(str(diagnostic["scheduled_for"]))
            if now < scheduled_for + _T2_EXPIRY_AFTER_SCHEDULE:
                continue
            operations.resolve_diagnostic_in_transaction(
                conn,
                int(diagnostic["id"]),
                evidence={
                    "automation_run_id": str(diagnostic["scope_id"]),
                    "expired_without_execution": True,
                    "scheduled_for": scheduled_for.isoformat().replace(
                        "+00:00", "Z"
                    ),
                },
                now=now,
            )
    return tuple(repaired)


def _finding(raw: str) -> dict[str, object]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
