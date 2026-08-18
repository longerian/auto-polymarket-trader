"""Issue #35: durable cross-occurrence retry-later state.

The scheduling authority is always durable SQLite state; the fixed
recurring recovery dispatcher is a stateless worker that consumes due
retry work (``next_retry_at <= now``) under an atomic claim/lease (the
#55 pattern). Retry later means a later scheduler occurrence, never a
same-session loop.

Cross-occurrence backoff for a continuing outage (scheduler delays,
never ``sleep()`` calls)::

    1st exhausted occurrence -> +5 min
    2nd                     -> +15 min
    3rd                     -> +30 min
    later                    -> +60 min cap

T-2 authority note: ``automation_runs`` + the fixed ``t2-dispatch``
remain the sole T-2 scheduling/claim authority. The ``network_retries``
row keyed by the exact automation run id is only a **retry-not-before
gate** consulted atomically by ``claim_due_t2_work``; past-cutoff
terminalization flows through the existing ``_mark_t2_missed`` path so
the authoritative row (and its diagnostics) reach a real durable
terminal state.

The durable circuit breaker is intentionally deferred from this PR
(review R2 option 1: land the end-to-end short-retry + durable
retry-later path first).

Network diagnostic lifecycle (#56 semantics): a ``network_retry_pending``
warning diagnostic opens when durable retry state is persisted and
resolves deterministically when the retry clears after recovery — it can
never become a permanent stale blocker.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

FAILURE_DOMAIN_PROXY = "polymarket_proxy"

RETRY_KIND_BASE_SCAN = "base_scan"
RETRY_KIND_T2_CANDIDATE = "t2_candidate"

#: Cross-occurrence backoff schedule (scheduler delays, not sleeps).
BACKOFF_SCHEDULE: tuple[timedelta, ...] = (
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(minutes=30),
)
BACKOFF_CAP = timedelta(minutes=60)

#: Cap for any server-provided Retry-After delay.
RETRY_AFTER_CAP = timedelta(minutes=10)

#: Recovery claim lease (same shape as the #55 T-2 dispatcher lease).
RECOVERY_LEASE = timedelta(minutes=15)

NETWORK_DIAGNOSTIC_CODE = "network_retry_pending"


def ensure_net_retry_tables(conn: sqlite3.Connection) -> None:
    """Create the durable retry table if absent (idempotent).

    Normal schema authority is ``trader/schema.sql`` + ``migrations.py``;
    this helper exists for tests and standalone tooling only.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS network_retries (
          id INTEGER PRIMARY KEY,
          failure_domain TEXT NOT NULL,
          retry_kind TEXT NOT NULL,
          scope_key TEXT NOT NULL,
          workflow_id TEXT,
          retry_reason TEXT NOT NULL,
          retry_count INTEGER NOT NULL DEFAULT 0,
          last_failure_at TEXT NOT NULL,
          next_retry_at TEXT NOT NULL,
          retry_after_source TEXT,
          payload_json TEXT NOT NULL DEFAULT '{}',
          lease_expires_at TEXT,
          UNIQUE(failure_domain, retry_kind, scope_key)
        )
        """
    )


def _stamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def compute_next_retry_at(
    *,
    retry_count: int,
    now: datetime | None = None,
    retry_after_seconds: float | None = None,
) -> datetime:
    """Scheduler delay for the next cross-occurrence retry.

    A server-provided ``Retry-After`` wins (capped); otherwise the
    documented backoff schedule ``5m -> 15m -> 30m -> 60m cap``.
    """
    base = (now or datetime.now(UTC)).astimezone(UTC)
    if retry_after_seconds is not None:
        delay = min(
            timedelta(seconds=max(0.0, float(retry_after_seconds))),
            RETRY_AFTER_CAP,
        )
        return base + delay
    if retry_count < len(BACKOFF_SCHEDULE):
        delay = BACKOFF_SCHEDULE[retry_count]
    else:
        delay = BACKOFF_CAP
    return base + delay


@dataclass(frozen=True)
class NetworkRetryRow:
    failure_domain: str
    retry_kind: str
    scope_key: str
    workflow_id: str | None
    retry_reason: str
    retry_count: int
    last_failure_at: str
    next_retry_at: str
    retry_after_source: str | None
    payload_json: str
    lease_expires_at: str | None


def persist_retry_later(
    conn: sqlite3.Connection,
    *,
    failure_domain: str,
    retry_kind: str,
    scope_key: str,
    retry_reason: str,
    now: datetime,
    workflow_id: str | None = None,
    retry_after_seconds: float | None = None,
    payload: dict[str, Any] | None = None,
    always_min_backoff: bool = False,
) -> NetworkRetryRow:
    """Persist/advance durable retry-later state after local exhaustion.

    Also opens (or re-reports) the ``network_retry_pending`` warning
    diagnostic scoped to the owning workflow when ``operations``-style
    diagnostic helpers are available on the connection. Must be called
    inside the caller's write transaction.
    """
    now = now.astimezone(UTC)
    row = conn.execute(
        """
        SELECT retry_count FROM network_retries
        WHERE failure_domain = ? AND retry_kind = ? AND scope_key = ?
        """,
        (failure_domain, retry_kind, scope_key),
    ).fetchone()
    retry_count = (int(row["retry_count"]) + 1) if row else 0
    next_retry_at = compute_next_retry_at(
        retry_count=0 if always_min_backoff else (retry_count if row else 0),
        now=now,
        retry_after_seconds=retry_after_seconds,
    )
    payload_json = json.dumps(payload or {})
    conn.execute(
        """
        INSERT INTO network_retries(
          failure_domain, retry_kind, scope_key, workflow_id, retry_reason,
          retry_count, last_failure_at, next_retry_at,
          retry_after_source, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(failure_domain, retry_kind, scope_key) DO UPDATE SET
          workflow_id = excluded.workflow_id,
          retry_reason = excluded.retry_reason,
          retry_count = excluded.retry_count,
          last_failure_at = excluded.last_failure_at,
          next_retry_at = excluded.next_retry_at,
          retry_after_source = excluded.retry_after_source,
          payload_json = excluded.payload_json,
          lease_expires_at = NULL
        """,
        (
            failure_domain,
            retry_kind,
            scope_key,
            workflow_id,
            retry_reason,
            retry_count,
            _stamp(now),
            _stamp(next_retry_at),
            "retry_after_header" if retry_after_seconds is not None else "backoff_schedule",
            payload_json,
        ),
    )
    if workflow_id is not None:
        open_network_diagnostic(conn, workflow_id=workflow_id, retry_reason=retry_reason, now=now)
    return load_network_retry(
        conn, failure_domain=failure_domain, retry_kind=retry_kind, scope_key=scope_key
    )


def load_network_retry(
    conn: sqlite3.Connection,
    *,
    failure_domain: str,
    retry_kind: str,
    scope_key: str,
) -> NetworkRetryRow:
    row = conn.execute(
        """
        SELECT * FROM network_retries
        WHERE failure_domain = ? AND retry_kind = ? AND scope_key = ?
        """,
        (failure_domain, retry_kind, scope_key),
    ).fetchone()
    if row is None:
        raise KeyError((failure_domain, retry_kind, scope_key))
    return _row_from(row)


def _row_from(r: sqlite3.Row) -> NetworkRetryRow:
    return NetworkRetryRow(
        failure_domain=str(r["failure_domain"]),
        retry_kind=str(r["retry_kind"]),
        scope_key=str(r["scope_key"]),
        workflow_id=str(r["workflow_id"]) if r["workflow_id"] else None,
        retry_reason=str(r["retry_reason"]),
        retry_count=int(r["retry_count"]),
        last_failure_at=str(r["last_failure_at"]),
        next_retry_at=str(r["next_retry_at"]),
        retry_after_source=str(r["retry_after_source"]) if r["retry_after_source"] else None,
        payload_json=str(r["payload_json"]),
        lease_expires_at=str(r["lease_expires_at"]) if r["lease_expires_at"] else None,
    )


def due_network_retries(
    conn: sqlite3.Connection,
    *,
    now: datetime,
    retry_kinds: tuple[str, ...] | None = None,
) -> list[NetworkRetryRow]:
    """All durable retry-later rows whose ``next_retry_at <= now``.

    Read-only view; execution requires :func:`claim_due_network_retries_atomic`.
    ``retry_kinds`` restricts the view (Issue #35 R5 review P1-4: the
    recovery worker's due/inspect surface is base_scan-only so a due
    T-2 passive gate can never surface as recovery work); ``None`` lists
    every kind (diagnostic use).
    """
    now = now.astimezone(UTC)
    if retry_kinds is None:
        rows = conn.execute(
            """
            SELECT * FROM network_retries
            WHERE next_retry_at <= ?
              AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
            ORDER BY next_retry_at
            """,
            (_stamp(now), _stamp(now)),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM network_retries
            WHERE next_retry_at <= ?
              AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
              AND retry_kind IN (%s)
            ORDER BY next_retry_at
            """
            % ",".join("?" for _ in retry_kinds),
            (_stamp(now), _stamp(now), *retry_kinds),
        ).fetchall()
    return [_row_from(r) for r in rows]


def claim_due_network_retries_atomic(
    conn: sqlite3.Connection,
    *,
    now: datetime,
    limit: int = 8,
    retry_kinds: tuple[str, ...] | None = None,
) -> list[NetworkRetryRow]:
    """Atomically claim due retry rows under a #55-style lease.

    ``retry_kinds`` restricts the claim to specific kinds. Issue #35 R4
    (review P0-3): the recovery dispatcher claims ``base_scan`` rows
    ONLY — ``t2_candidate`` sidecars are passive gates that must never
    be claimed here (t2-dispatch/``claim_due_t2_work()`` owns all T-2
    claims); ``None`` claims every kind (diagnostic use only).

    Executes in an explicit ``BEGIN IMMEDIATE`` transaction to prevent
    overlapping recovery ticks from double-executing. Claims rows whose
    ``next_retry_at <= now`` by setting ``lease_expires_at = now +
    RECOVERY_LEASE`` via CAS. Returns the claimed rows; the transaction
    commits before the caller performs any worker work, avoiding the
    nested transaction problem with ``Storage.transaction()``.

    Issue #35 R3 P0-2: the claim phase must be an independent transaction
    that commits before the resume/finalize phases (which each open their
    own transactions).
    """
    now = now.astimezone(UTC)
    lease_until = _stamp(now + RECOVERY_LEASE)
    conn.execute("BEGIN IMMEDIATE")
    claimed: list[NetworkRetryRow] = []
    try:
        # Select candidate IDs first (SELECT+UPDATE in same transaction).
        if retry_kinds is None:
            candidates = conn.execute(
                """
                SELECT id FROM network_retries
                WHERE next_retry_at <= ?
                  AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                ORDER BY next_retry_at
                LIMIT ?
                """,
                (_stamp(now), _stamp(now), limit),
            ).fetchall()
        else:
            candidates = conn.execute(
                """
                SELECT id FROM network_retries
                WHERE next_retry_at <= ?
                  AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                  AND retry_kind IN (%s)
                ORDER BY next_retry_at
                LIMIT ?
                """
                % ",".join("?" for _ in retry_kinds),
                (_stamp(now), _stamp(now), *retry_kinds, limit),
            ).fetchall()
        for row in candidates:
            rid = int(row["id"])
            updated = conn.execute(
                """
                UPDATE network_retries
                SET lease_expires_at = ?
                WHERE id = ? AND next_retry_at <= ?
                  AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                """,
                (lease_until, rid, _stamp(now), _stamp(now)),
            )
            if updated.rowcount == 1:
                full = conn.execute(
                    "SELECT * FROM network_retries WHERE id = ?", (rid,)
                ).fetchone()
                claimed.append(_row_from(full))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return claimed


def release_network_retry_lease(
    conn: sqlite3.Connection, *, row: NetworkRetryRow
) -> None:
    conn.execute(
        "UPDATE network_retries SET lease_expires_at = NULL WHERE id = "
        "(SELECT id FROM network_retries WHERE failure_domain = ? AND retry_kind = ? AND scope_key = ?)",
        (row.failure_domain, row.retry_kind, row.scope_key),
    )


# ---------- Issue #35 R3 (review P0-2): ownership-validated finalize ----------
#
# The two-phase #55 pattern: (1) the claim transaction above COMMITS the
# lease before any worker work starts; (2) the resume runs OUTSIDE any
# transaction (production resumes open their own
# ``Storage.transaction()`` blocks, which reject nesting); (3) each
# claimed row is finalized in a SHORT transaction that first CAS-checks
# the lease is still ours — a second worker whose lease superseded ours
# (ours expired, it re-claimed and already finalized the row) must be
# skipped silently, never double-executed.


def finalize_network_retry(
    conn: sqlite3.Connection,
    *,
    row: NetworkRetryRow,
    action: str,
    now: datetime,
    retry_after_seconds: float | None = None,
) -> bool:
    """Finalize one claimed row in a short ownership-checked transaction.

    ``action`` selects the outcome:

    * ``"clear"`` — recovery succeeded (or the failure was
      deterministic): delete the durable row and resolve its network
      diagnostic.
    * ``"advance"`` — the outage continues: persist the next
      cross-occurrence backoff (server ``Retry-After`` wins when given),
      releasing the lease for the next tick.

    The whole finalize runs inside one ``BEGIN IMMEDIATE`` transaction
    guarded by an ownership CAS on ``lease_expires_at`` matching the
    claim's lease stamp recorded on ``row``; if ownership was lost
    (lease expired and another worker re-claimed, or the row was already
    finalized and deleted), the transaction is a no-op returning
    ``False`` — the other owner's outcome stands. Commits before
    returning.
    """
    if action not in ("clear", "advance"):
        raise ValueError(f"unsupported finalize action: {action!r}")
    if row.lease_expires_at is None:
        raise ValueError("finalize requires a claimed row carrying a lease")
    now = now.astimezone(UTC)
    conn.execute("BEGIN IMMEDIATE")
    try:
        owned = conn.execute(
            """
            SELECT id FROM network_retries
            WHERE failure_domain = ? AND retry_kind = ? AND scope_key = ?
              AND lease_expires_at = ?
            """,
            (
                row.failure_domain,
                row.retry_kind,
                row.scope_key,
                row.lease_expires_at,
            ),
        ).fetchone()
        if owned is None:
            # Ownership lost: never clear/advance/release another
            # worker's row. Roll back and skip silently.
            conn.rollback()
            return False
        if action == "clear":
            clear_network_retry(
                conn,
                failure_domain=row.failure_domain,
                retry_kind=row.retry_kind,
                scope_key=row.scope_key,
                now=now,
            )
        else:
            persist_retry_later(
                conn,
                failure_domain=row.failure_domain,
                retry_kind=row.retry_kind,
                scope_key=row.scope_key,
                retry_reason=row.retry_reason,
                now=now,
                workflow_id=row.workflow_id,
                retry_after_seconds=retry_after_seconds,
                payload=json.loads(row.payload_json) if row.payload_json else None,
            )
        conn.commit()
        return True
    except BaseException:
        conn.rollback()
        raise


def clear_network_retry(
    conn: sqlite3.Connection,
    *,
    failure_domain: str,
    retry_kind: str,
    scope_key: str,
    now: datetime | None = None,
) -> None:
    """Remove durable retry state after successful recovery.

    Also resolves the open ``network_retry_pending`` diagnostic for the
    owning workflow so the network evidence never outlives the outage.

    Issue #35 R3 (review P1-5): network diagnostic is workflow-scoped, not
    row-scoped. Only resolve the diagnostic when NO network_retries rows
    remain for that workflow. If other obligations (rows) exist for the same
    workflow, the diagnostic stays open.
    """
    row = conn.execute(
        """
        SELECT workflow_id FROM network_retries
        WHERE failure_domain = ? AND retry_kind = ? AND scope_key = ?
        """,
        (failure_domain, retry_kind, scope_key),
    ).fetchone()
    workflow_id = str(row["workflow_id"]) if row and row["workflow_id"] else None
    conn.execute(
        """
        DELETE FROM network_retries
        WHERE failure_domain = ? AND retry_kind = ? AND scope_key = ?
        """,
        (failure_domain, retry_kind, scope_key),
    )
    if workflow_id:
        # Issue #35 R3 (review P1-5): only resolve the workflow diagnostic when
        # no network_retries rows remain for this workflow.
        remaining = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM network_retries WHERE workflow_id = ?
            """,
            (workflow_id,),
        ).fetchone()
        if int(remaining["cnt"]) == 0:
            resolve_network_diagnostic(
                conn,
                workflow_id=workflow_id,
                now=now or datetime.now(UTC),
            )


# ---------- network diagnostic lifecycle (#56 semantics) ----------


def open_network_diagnostic(
    conn: sqlite3.Connection,
    *,
    workflow_id: str,
    retry_reason: str,
    now: datetime,
) -> None:
    """Open/repeat the network_retry_pending warning diagnostic.

    Warning severity (not blocker): an active outage should surface in
    health without hard-stopping unrelated work. It resolves
    deterministically on recovery via :func:`resolve_network_diagnostic`.
    """
    existing = conn.execute(
        """
        SELECT id, occurrence_count FROM diagnostics
        WHERE code = ? AND scope_type = 'workflow' AND scope_id = ?
          AND status = 'open'
        """,
        (NETWORK_DIAGNOSTIC_CODE, workflow_id),
    ).fetchone()
    stamp = _stamp(now)
    if existing is None:
        # A previously resolved diagnostic is re-opened (status flip) rather
        # than re-INSERTed — the UNIQUE(code, scope_type, scope_id) key owns
        # one row per workflow for the whole lifecycle.
        resolved = conn.execute(
            """
            SELECT id, occurrence_count FROM diagnostics
            WHERE code = ? AND scope_type = 'workflow' AND scope_id = ?
              AND status = 'resolved'
            """,
            (NETWORK_DIAGNOSTIC_CODE, workflow_id),
        ).fetchone()
        if resolved is not None:
            conn.execute(
                "UPDATE diagnostics SET status = 'open', last_seen_at = ?, "
                "occurrence_count = ?, resolved_at = NULL WHERE id = ?",
                (stamp, int(resolved["occurrence_count"]) + 1, int(resolved["id"])),
            )
            conn.execute(
                """
                INSERT INTO diagnostic_events(
                  diagnostic_id, occurred_at, event_type, prior_state_json,
                  evidence_json, new_state_json
                ) VALUES (?, ?, 'repeated', 'resolved', ?, NULL)
                """,
                (int(resolved["id"]), stamp, json.dumps({"retry_reason": retry_reason})),
            )
            return
        conn.execute(
            """
            INSERT INTO diagnostics(
              code, severity, scope_type, scope_id, status,
              approval_required, evidence_json, recommendation,
              first_seen_at, last_seen_at, occurrence_count, resolved_at
            ) VALUES (?, 'warning', 'workflow', ?, 'open', 0, ?, ?,
                      ?, ?, 1, NULL)
            """,
            (
                NETWORK_DIAGNOSTIC_CODE,
                workflow_id,
                json.dumps({"workflow_id": workflow_id, "retry_reason": retry_reason}),
                "Network outage: durable retry-later scheduled; recovery dispatcher will resume.",
                stamp,
                stamp,
            ),
        )
        diag_id = conn.execute(
            "SELECT id FROM diagnostics WHERE code = ? AND scope_type = 'workflow' "
            "AND scope_id = ? AND status = 'open'",
            (NETWORK_DIAGNOSTIC_CODE, workflow_id),
        ).fetchone()["id"]
        conn.execute(
            """
            INSERT INTO diagnostic_events(
              diagnostic_id, occurred_at, event_type, prior_state_json,
              evidence_json, new_state_json
            ) VALUES (?, ?, 'opened', NULL, ?, NULL)
            """,
            (diag_id, stamp, json.dumps({"retry_reason": retry_reason})),
        )
    else:
        count = int(existing["occurrence_count"]) + 1
        conn.execute(
            "UPDATE diagnostics SET last_seen_at = ?, occurrence_count = ? WHERE id = ?",
            (stamp, count, int(existing["id"])),
        )


def resolve_network_diagnostic(
    conn: sqlite3.Connection,
    *,
    workflow_id: str,
    now: datetime,
    evidence: dict[str, Any] | None = None,
) -> None:
    """Resolve the open network diagnostic after recovery (idempotent)."""
    row = conn.execute(
        """
        SELECT id FROM diagnostics
        WHERE code = ? AND scope_type = 'workflow' AND scope_id = ?
          AND status = 'open'
        """,
        (NETWORK_DIAGNOSTIC_CODE, workflow_id),
    ).fetchone()
    if row is None:
        return
    stamp = _stamp(now)
    payload = json.dumps(evidence or {"reason": "network_recovered"})
    conn.execute(
        """
        UPDATE diagnostics
        SET status = 'resolved', last_seen_at = ?, resolved_at = ?
        WHERE id = ?
        """,
        (stamp, stamp, int(row["id"])),
    )
    conn.execute(
        """
        INSERT INTO diagnostic_events(
          diagnostic_id, occurred_at, event_type, prior_state_json,
          evidence_json, new_state_json
        ) VALUES (?, ?, 'resolved', NULL, ?, NULL)
        """,
        (int(row["id"]), stamp, payload),
    )
