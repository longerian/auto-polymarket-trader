"""Issue #35: fixed recurring recovery dispatcher over durable retry state.

A stateless worker tick over durable ``network_retries`` rows. It never
creates dynamic one-shot cron jobs; scheduling authority is SQLite plus
the existing #54/#55 durable scheduler.

Authority split (review R3 P0-3):

* **Base scan retries** — this dispatcher claims due ``base_scan`` rows
  atomically (a real ``BEGIN IMMEDIATE`` claim transaction that commits
  the lease before any worker work, the #55 pattern) and resumes the
  exact original workflow/checkpoint via the injected resume runner
  (production wiring: the existing ``daily_run(workflow_id=...)``
  continuation, which runs OUTSIDE the claim transaction — production
  resumes open their own ``Storage.transaction()`` blocks and those
  reject nesting). Each claimed row is then finalized in a SHORT
  transaction whose ownership CAS on the lease stamp is verified before
  anything is cleared/advanced. Success clears the row and resolves the
  network diagnostic; transient failure advances the backoff;
  deterministic failure clears the gate and leaves the workflow to
  normal semantics.
* **T-2 retries** — this dispatcher does NOT claim, advance, or
  terminalize ``t2_candidate`` sidecars. ``t2_candidate`` rows are
  passive retry-not-before gates consulted exclusively by
  ``claim_due_t2_work()``. All T-2 pacing (retry timing), claims, and
  cutoff/missed terminalization are owned by ``t2-dispatch`` and
  ``reconcile_t2_occurrences()`` under the existing #55 lease semantics.
  The recovery dispatcher ONLY claims and processes Base retry rows.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from trader.net_recovery import (
    RETRY_KIND_BASE_SCAN,
    RETRY_KIND_T2_CANDIDATE,
    NetworkRetryRow,
    claim_due_network_retries_atomic,
    due_network_retries,
    finalize_network_retry,
    load_network_retry,
    release_network_retry_lease,
)
from trader.operations import extract_retry_after_seconds

#: Usable cutoff margin identical to #53/#55 (kickoff - 60s).
USABLE_WINDOW_MARGIN = timedelta(seconds=60)

#: Outcome contract of a resume runner for one claimed base retry row.
#: Returns (succeeded, transient) — deterministic failures surface as
#: ``(False, False)`` and never loop through network retry again.
ResumeRunner = Callable[[NetworkRetryRow], tuple[bool, bool]]


@dataclass(frozen=True)
class RecoveryDispatchReport:
    """One recovery tick outcome."""

    now: datetime
    # Base-only worker view (issue #35 R5 review P1-4): a due T-2
    # sidecar must never make this dispatcher report due > 0 — its due/
    # inspect surface is base_scan-filtered, mirroring the claim filter.
    due: tuple[NetworkRetryRow, ...]
    claimed: tuple[NetworkRetryRow, ...]
    resumed_ok: tuple[NetworkRetryRow, ...]  # transient: recovered + cleared
    advanced: tuple[NetworkRetryRow, ...]  # transient: backoff advanced
    failed_terminal: tuple[NetworkRetryRow, ...]  # deterministic: cleared
    terminalized: tuple[NetworkRetryRow, ...]  # T-2 past cutoff: missed
    gated_t2: tuple[NetworkRetryRow, ...]  # T-2 live: left to t2-dispatch


def _parse_kickoff(payload_json: str) -> datetime | None:
    import json

    try:
        payload = json.loads(payload_json)
    except (ValueError, TypeError):
        return None
    kickoff = payload.get("kickoff")
    if not kickoff:
        return None
    try:
        return datetime.fromisoformat(str(kickoff).replace("Z", "+00:00")).astimezone(
            UTC
        )
    except ValueError:
        return None


def recovery_dispatch_tick(
    conn,
    *,
    now: datetime,
    resume_runner: ResumeRunner,
) -> RecoveryDispatchReport:
    """One recovery tick: claim due Base rows, resume base work.

    Issue #35 R5 (review P1-4): the due/inspect surface is
    base_scan-filtered — a due T-2 sidecar must never make recovery
    output ``due > 0`` (T-2 pacing/claims are t2-dispatch authority and
    would otherwise break the empty-tick NO_REPLY delivery contract).

    Issue #35 R3 (review P0-2 + P0-3) two-phase flow, the #55 pattern:

    1. **Claim** — ``claim_due_network_retries_atomic`` opens a real
       ``BEGIN IMMEDIATE`` transaction, CAS-claims due rows with a lease,
       and COMMITS before returning. Overlapping ticks can never
       double-claim one row.

       Review P0-3: this dispatcher only claims ``base_scan`` retry rows.
       ``t2_candidate`` sidecars are passive gates consumed exclusively by
       ``claim_due_t2_work()``; all T-2 pacing, claims, and terminalization
       are owned by ``t2-dispatch`` and ``reconcile_t2_occurrences()``.

    2. **Resume** — ``resume_runner(row) -> (succeeded, transient)``
       performs the actual safe Base resume through the existing
       workflow entry point OUTSIDE any transaction. Production resumes
       call ``daily_run(...)`` whose operations path opens normal
       ``Storage.transaction()`` blocks; those raise on nesting, so the
       resume must never run inside the claim transaction.

    3. **Finalize** — each claimed row is cleared/advanced in a SHORT
       transaction guarded by an ownership CAS on the lease stamp the
       claim recorded. If ownership was lost (lease expired and another
       worker re-claimed), the row is skipped silently — the other
       owner's outcome stands.
    """
    now = now.astimezone(UTC)
    # Issue #35 R5 (review P1-4): the worker-facing due/inspect view is
    # base_scan-only — a due T-2 passive gate is recovery chatter about
    # work this dispatcher does not own (and would defeat the empty-tick
    # NO_REPLY delivery contract).
    due = tuple(
        due_network_retries(
            conn, now=now, retry_kinds=(RETRY_KIND_BASE_SCAN,)
        )
    )
    # Issue #35 R4 (review P0-3): claim Base retry rows ONLY. T-2
    # candidate sidecars are never claimed here — not even transiently —
    # so the recovery poll can never perturb T-2 pacing, claims, or
    # terminalization owned by t2-dispatch/reconcile_t2_occurrences().
    claimed = claim_due_network_retries_atomic(
        conn, now=now, retry_kinds=(RETRY_KIND_BASE_SCAN,)
    )

    resumed_ok: list[NetworkRetryRow] = []
    advanced: list[NetworkRetryRow] = []
    failed_terminal: list[NetworkRetryRow] = []
    gated_t2: list[NetworkRetryRow] = []

    for row in claimed:
        # Issue #35 R3 (review P0-3): recovery dispatcher only processes
        # Base scan retry rows. T-2 candidate sidecars are passive gates
        # owned exclusively by t2-dispatch/reconcile_t2_occurrences.
        if row.retry_kind == RETRY_KIND_T2_CANDIDATE:
            # Release the lease without mutating the row — t2-dispatch owns
            # all T-2 pacing and terminalization.
            release_network_retry_lease(conn, row=row)
            gated_t2.append(row)
            continue

        # Base scan retry: perform the real resume OUTSIDE any
        # transaction (see the docstring), then finalize under ownership.
        succeeded, transient = resume_runner(row)
        if succeeded:
            finalize_network_retry(conn, row=row, action="clear", now=now)
            resumed_ok.append(row)
        elif transient:
            # Continuing outage: advance the cross-occurrence backoff and
            # stop this occurrence (scheduler delay, never a sleep). A
            # fresh bounded Retry-After embedded in the row's reason (the
            # resume re-exhausted against the venue's header) wins over
            # the schedule, exactly like the first exhaustion.
            #
            # Issue #35 R6 (review 4960319136 P1-1): the production resume
            # usually re-arms the row itself (persist_base_scan_retry_later
            # under the #49 path advances backoff and clears our lease), so
            # the finalize CAS loses ownership on purpose. The reported
            # outcome must then come from the CURRENT durable row — the
            # stale claimed snapshot's next_retry_at is already past. If
            # the row vanished entirely (another owner cleared it), report
            # nothing for this worker: we no longer own the outcome.
            # Issue #35 R7 (review 4961939903 P1): report the
            # post-finalize AUTHORITATIVE durable row on BOTH paths.
            # The owned path previously appended the immutable claimed
            # snapshot whose next_retry_at <= now (already past), while
            # SQLite held the correct future retry time; the lost-CAS
            # path keeps the R6 self-rearm reload, but if the current
            # row carries a DIFFERENT live lease another worker owns
            # the outcome — conservatively omit it from this worker's
            # advanced report.
            owned_advance = finalize_network_retry(
                conn,
                row=row,
                action="advance",
                now=now,
                retry_after_seconds=extract_retry_after_seconds(row.retry_reason),
            )
            try:
                current = load_network_retry(
                    conn,
                    failure_domain=row.failure_domain,
                    retry_kind=row.retry_kind,
                    scope_key=row.scope_key,
                )
            except KeyError:
                current = None
            if owned_advance:
                # Owned finalize committed: report the post-finalize
                # durable row (fresh next_retry_at/retry_count), never
                # the stale pre-finalize claimed snapshot.
                if current is not None:
                    advanced.append(current)
            else:
                # Lost ownership. Production self-rearm (lease released,
                # backoff advanced by the #49 path) is still this
                # workflow's continuing outage — report the authoritative
                # row. But a DIFFERENT live lease means another worker
                # owns the outcome now: do not claim it.
                if (
                    current is not None
                    and current.lease_expires_at is not None
                    and current.lease_expires_at
                    != row.lease_expires_at
                ):
                    pass  # superseded by another worker: omit
                elif current is not None:
                    advanced.append(current)
                # Row gone: conservatively report no outcome this worker
                # no longer owns.
        else:
            # Deterministic failure: never loop through network retry; the
            # workflow's own semantics own the terminal state. Clear the
            # gate so recovery stops resurrecting it.
            finalize_network_retry(conn, row=row, action="clear", now=now)
            failed_terminal.append(row)

    return RecoveryDispatchReport(
        now=now,
        due=due,
        claimed=tuple(claimed),
        resumed_ok=tuple(resumed_ok),
        advanced=tuple(advanced),
        failed_terminal=tuple(failed_terminal),
        terminalized=(),  # No T-2 terminalization from recovery dispatcher
        gated_t2=tuple(gated_t2),  # T-2 rows left for t2-dispatch (leases released)
    )
