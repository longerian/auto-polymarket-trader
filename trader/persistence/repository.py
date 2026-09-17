"""Candidate repository over the isolated V3 SQLite store.

The repository owns the persistence concerns the pure domain package
deliberately leaves open: compare-and-swap of the expected version,
idempotent replay, atomic projection+event writes, and fail-closed
legacy import. Domain transition rules stay in ``trader.domain``; this
module never invents new edges or prerequisites.

It also owns the strict row decoders of the candidate tables —
:func:`decode_candidate_projection` and
:func:`decode_candidate_transition_event` — the single decode truth
shared with the V3-04B product-control store adapter. Every repository
read decodes through them, so a corrupt row fails closed with one
fixed secret-safe typed corruption instead of being coerced back into
a plausible value, and no second decoder can drift from the writer.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from trader.domain.candidate import (
    Candidate,
    CandidateIdentity,
    CandidateState,
    TerminalReason,
)
from trader.domain.candidate_events import (
    CandidateTransition,
    CandidateTransitionEvent,
    EvidenceRef,
)
from trader.domain.transitions import (
    CandidateVersionConflict,
    TransitionResult,
    apply_candidate_transition,
)
from trader.persistence.errors import (
    CandidateEventCorruption,
    CandidateIdempotencyConflict,
    CandidateIdentityConflict,
    CandidateNotFound,
    CandidateSnapshotCorruption,
    ImportedCandidateTradeForbidden,
    LegacyExportConflict,
    V3StoreIdentityError,
)
from trader.persistence.identity import derive_candidate_id
from trader.persistence.legacy_import import (
    OUTCOME_LEGACY_UNRESOLVED,
    OUTCOME_LINKED,
    LegacyCandidateExport,
    LegacyImportOutcome,
    legacy_identity_problem,
    legacy_record_json,
    legacy_semantic_fingerprint,
    legacy_state_problem,
)
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import (
    canonical_json,
    evidence_payload,
    format_utc,
    parse_utc,
    transition_semantic_fingerprint,
)

ORIGIN_NATIVE = "native"
ORIGIN_LEGACY_IMPORT = "legacy_import"

#: An imported lineage permanently lacks trade authority: it may support
#: audit/progression, remote reconciliation, settlement, and review, but
#: only a fresh native lineage can reach the trade-authority states.
IMPORT_FORBIDDEN_TARGET_STATES = frozenset(
    {CandidateState.TRADE_ELIGIBLE, CandidateState.EXECUTION_PENDING}
)


class _RepositoryCapability:
    """Private construction token held only by :meth:`CandidateStore.open`."""

    __slots__ = ()


_REPOSITORY_CAPABILITY = _RepositoryCapability()


class CandidateRepository:
    """Transactional persistence for the V3 Candidate aggregate.

    Constructed only by :meth:`CandidateStore.open`, which first validates
    store identity and schema. The private capability token is a naming
    convention that can be imported, so construction itself fails closed
    as well: the connection is revalidated as a supported V3 store and
    foreign-key enforcement must already be enabled. A V2, foreign,
    mixed, malformed, or foreign-key-disabled ``sqlite3.Connection`` can
    never be stored or mutated through this class, and the repository is
    not exported from the package public API.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _RepositoryCapability | None = None,
    ) -> None:
        if capability is not _REPOSITORY_CAPABILITY:
            raise TypeError(
                "CandidateRepository is constructed only through "
                "CandidateStore.open, which validates store identity and "
                "schema before any repository use"
            )
        # The token is only a naming convention and can be imported, so
        # the constructor fails closed on its own before the connection
        # is ever stored.
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "CandidateRepository requires PRAGMA foreign_keys to "
                "already be enabled on the connection; construct it "
                "through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    # -- reads ----------------------------------------------------------

    def get(self, candidate_id: str) -> Candidate | None:
        row = self._candidate_row(candidate_id)
        return None if row is None else decode_candidate_projection(row).candidate

    def get_by_legacy_key(
        self, workflow_id: str, candidate_key: str
    ) -> Candidate | None:
        row = self._conn.execute(
            "SELECT * FROM candidates WHERE workflow_id = ? "
            "AND candidate_key = ?",
            (workflow_id, candidate_key),
        ).fetchone()
        if row is None:
            return None
        return decode_candidate_projection(row).candidate

    def origin_kind(self, candidate_id: str) -> str | None:
        row = self._candidate_row(candidate_id)
        return None if row is None else decode_candidate_projection(row).origin_kind

    def events(
        self, candidate_id: str
    ) -> tuple[CandidateTransitionEvent, ...]:
        rows = self._conn.execute(
            "SELECT * FROM candidate_events WHERE candidate_id = ? "
            "ORDER BY result_version",
            (candidate_id,),
        ).fetchall()
        return tuple(
            decode_candidate_transition_event(row).event for row in rows
        )

    def legacy_imports(self, candidate_id: str) -> tuple[sqlite3.Row, ...]:
        return tuple(
            self._conn.execute(
                "SELECT * FROM legacy_imports WHERE candidate_id = ? "
                "ORDER BY id",
                (candidate_id,),
            ).fetchall()
        )

    # -- native lifecycle ------------------------------------------------

    def create(
        self, identity: CandidateIdentity, *, occurred_at: datetime
    ) -> Candidate:
        """Discover a native candidate at version 0 in DISCOVERED.

        Replaying the exact same identity is safe and returns the stored
        snapshot; a candidate_id or legacy-key identity mismatch is a
        typed conflict.
        """
        candidate = Candidate.discovered(identity, occurred_at=occurred_at)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            by_id = self._candidate_row(identity.candidate_id)
            by_key = self._conn.execute(
                "SELECT * FROM candidates WHERE workflow_id = ? "
                "AND candidate_key = ?",
                (identity.workflow_id, identity.candidate_key),
            ).fetchone()
            if by_id is not None:
                if _row_identity_matches(by_id, identity):
                    existing = decode_candidate_projection(by_id).candidate
                    conn.execute("COMMIT")
                    return existing
                raise CandidateIdentityConflict(
                    f"candidate_id {identity.candidate_id!r} already "
                    "exists with a different (workflow_id, candidate_key, "
                    "market_id, event_id) identity"
                )
            if by_key is not None:
                raise CandidateIdentityConflict(
                    f"legacy key ({identity.workflow_id!r}, "
                    f"{identity.candidate_key!r}) already exists as "
                    f"candidate {by_key['candidate_id']!r}"
                )
            self._insert_candidate(candidate, ORIGIN_NATIVE)
            conn.execute("COMMIT")
            return candidate
        except BaseException:
            self._rollback()
            raise

    def apply_transition(
        self, candidate_id: str, command: CandidateTransition
    ) -> TransitionResult:
        """Apply one transition atomically under BEGIN IMMEDIATE.

        The current state is re-read inside the transaction, the domain
        rules validate the edge, the projection is compare-and-swapped
        on the expected version, and the event is appended in the same
        commit. A recorded idempotency key with the same semantic input
        replays the originally recorded result — even if actor, time,
        attempt, or expected_version differ on retry or the aggregate
        has since advanced; the same key with different semantics is a
        typed conflict.
        """
        fingerprint = transition_semantic_fingerprint(command)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._candidate_row(candidate_id)
            if row is None:
                raise CandidateNotFound(
                    f"no candidate {candidate_id!r} in this store"
                )
            replay = self._conn.execute(
                "SELECT * FROM candidate_events WHERE candidate_id = ? "
                "AND idempotency_key = ?",
                (candidate_id, command.idempotency_key),
            ).fetchone()
            if replay is not None:
                if replay["semantic_fingerprint"] != fingerprint:
                    raise CandidateIdempotencyConflict(
                        f"idempotency key {command.idempotency_key!r} was "
                        "already recorded with different semantic input "
                        f"for candidate {candidate_id!r}"
                    )
                result = self._replay_result(row, replay)
                conn.execute("COMMIT")
                return result
            if (
                row["origin_kind"] == ORIGIN_LEGACY_IMPORT
                and command.target_state in IMPORT_FORBIDDEN_TARGET_STATES
            ):
                raise ImportedCandidateTradeForbidden(
                    f"candidate {candidate_id!r} is an imported lineage "
                    "and can never transition into "
                    f"{command.target_state.value}; a fresh native "
                    "lineage is required"
                )
            current = decode_candidate_projection(row).candidate
            result = apply_candidate_transition(current, command)
            self._cas_update(current, result)
            self._insert_event(result.event, fingerprint)
            conn.execute("COMMIT")
            return result
        except BaseException:
            self._rollback()
            raise

    # -- legacy import ----------------------------------------------------

    def import_legacy(
        self, record: LegacyCandidateExport
    ) -> LegacyImportOutcome:
        """Import one typed, content-addressed V2 export row.

        Never opens or reads a V2 database. Exact replay of the same
        source ref and content is safe; the same ref with changed hash
        or semantics is a typed conflict whose export is quarantined.
        Unprovable imports become ``legacy_unresolved`` without creating
        an authoritative candidate.
        """
        record_json = legacy_record_json(record)
        fingerprint = legacy_semantic_fingerprint(record)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            prior = conn.execute(
                "SELECT * FROM legacy_imports WHERE source_ref = ?",
                (record.source_ref,),
            ).fetchone()
            if prior is not None:
                if prior["source_hash"] != record.source_hash:
                    self._quarantine(
                        record, record_json, fingerprint, "source_hash_conflict"
                    )
                    conn.execute("COMMIT")
                    raise LegacyExportConflict(
                        f"legacy source ref {record.source_ref!r} was "
                        "already imported with hash "
                        f"{prior['source_hash']} (got "
                        f"{record.source_hash})"
                    )
                if prior["semantic_fingerprint"] != fingerprint:
                    self._quarantine(
                        record,
                        record_json,
                        fingerprint,
                        "semantic_record_conflict",
                    )
                    conn.execute("COMMIT")
                    raise LegacyExportConflict(
                        f"legacy source ref {record.source_ref!r} was "
                        "already imported with different semantic record "
                        "content"
                    )
                outcome = LegacyImportOutcome(
                    outcome=str(prior["status"]),
                    reason=prior["reason"],
                    candidate_id=prior["candidate_id"],
                    semantic_fingerprint=fingerprint,
                )
                conn.execute("COMMIT")
                return outcome

            problem = legacy_import_problem(record, fingerprint)
            if problem is not None:
                self._record_unresolved(
                    record, record_json, fingerprint, problem
                )
                conn.execute("COMMIT")
                return LegacyImportOutcome(
                    outcome=OUTCOME_LEGACY_UNRESOLVED,
                    reason=problem,
                    candidate_id=None,
                    semantic_fingerprint=fingerprint,
                )

            existing = conn.execute(
                "SELECT * FROM candidates WHERE workflow_id = ? "
                "AND candidate_key = ?",
                (record.workflow_id, record.candidate_key),
            ).fetchone()
            if existing is None:
                candidate_id = derive_candidate_id(
                    record.workflow_id, record.candidate_key
                )
                candidate = Candidate(
                    identity=CandidateIdentity(
                        candidate_id=candidate_id,
                        workflow_id=record.workflow_id,
                        candidate_key=record.candidate_key,
                        market_id=record.market_id,
                        event_id=record.event_id,
                    ),
                    state=record.state,
                    version=record.version,
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                    terminal_reason=record.terminal_reason,
                    strategy_id=record.strategy_id,
                    approval_fingerprint=record.approval_fingerprint,
                )
                try:
                    self._insert_candidate(candidate, ORIGIN_LEGACY_IMPORT)
                except sqlite3.IntegrityError:
                    # The deterministic id is already taken by another
                    # lineage: the export cannot prove this snapshot.
                    self._record_unresolved(
                        record, record_json, fingerprint, "conflicting_lineage"
                    )
                    conn.execute("COMMIT")
                    return LegacyImportOutcome(
                        outcome=OUTCOME_LEGACY_UNRESOLVED,
                        reason="conflicting_lineage",
                        candidate_id=None,
                        semantic_fingerprint=fingerprint,
                    )
                self._record_linked(
                    record, record_json, fingerprint, candidate_id
                )
                conn.execute("COMMIT")
                return LegacyImportOutcome(
                    outcome=OUTCOME_LINKED,
                    reason=None,
                    candidate_id=candidate_id,
                    semantic_fingerprint=fingerprint,
                )

            # A candidate already exists for this legacy key.
            linked = conn.execute(
                "SELECT semantic_fingerprint FROM legacy_imports "
                "WHERE candidate_id = ? AND status = ? LIMIT 1",
                (existing["candidate_id"], OUTCOME_LINKED),
            ).fetchone()
            if (
                existing["origin_kind"] != ORIGIN_LEGACY_IMPORT
                or linked is None
                or linked["semantic_fingerprint"] != fingerprint
            ):
                reason = (
                    "native_lineage_conflict"
                    if existing["origin_kind"] != ORIGIN_LEGACY_IMPORT
                    else "conflicting_lineage"
                )
                self._record_unresolved(
                    record, record_json, fingerprint, reason
                )
                conn.execute("COMMIT")
                return LegacyImportOutcome(
                    outcome=OUTCOME_LEGACY_UNRESOLVED,
                    reason=reason,
                    candidate_id=None,
                    semantic_fingerprint=fingerprint,
                )

            # A different export proving the same snapshot: link it to
            # the one authoritative candidate.
            self._record_linked(
                record, record_json, fingerprint, str(existing["candidate_id"])
            )
            conn.execute("COMMIT")
            return LegacyImportOutcome(
                outcome=OUTCOME_LINKED,
                reason=None,
                candidate_id=str(existing["candidate_id"]),
                semantic_fingerprint=fingerprint,
            )
        except BaseException:
            self._rollback()
            raise

    # -- internals ---------------------------------------------------------

    def _rollback(self) -> None:
        if self._conn.in_transaction:
            self._conn.execute("ROLLBACK")

    def _candidate_row(self, candidate_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM candidates WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()

    def _insert_candidate(self, candidate: Candidate, origin: str) -> None:
        reason = candidate.terminal_reason
        self._conn.execute(
            """
            INSERT INTO candidates (
              candidate_id, workflow_id, candidate_key, market_id,
              event_id, state, terminal_reason_code,
              terminal_reason_detail, version, strategy_id,
              approval_fingerprint, origin_kind, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate.identity.candidate_id,
                candidate.identity.workflow_id,
                candidate.identity.candidate_key,
                candidate.identity.market_id,
                candidate.identity.event_id,
                candidate.state.value,
                reason.code if reason is not None else None,
                reason.detail if reason is not None else None,
                candidate.version,
                candidate.strategy_id,
                candidate.approval_fingerprint,
                origin,
                format_utc(candidate.created_at),
                format_utc(candidate.updated_at),
            ),
        )

    def _cas_update(
        self, current: Candidate, result: TransitionResult
    ) -> None:
        candidate = result.candidate
        reason = candidate.terminal_reason
        cursor = self._conn.execute(
            """
            UPDATE candidates
            SET state = ?, terminal_reason_code = ?,
                terminal_reason_detail = ?, version = ?,
                strategy_id = ?, approval_fingerprint = ?,
                updated_at = ?
            WHERE candidate_id = ? AND version = ?
            """,
            (
                candidate.state.value,
                reason.code if reason is not None else None,
                reason.detail if reason is not None else None,
                candidate.version,
                candidate.strategy_id,
                candidate.approval_fingerprint,
                format_utc(candidate.updated_at),
                current.identity.candidate_id,
                current.version,
            ),
        )
        if cursor.rowcount != 1:
            raise CandidateVersionConflict(
                "candidate version conflict: expected "
                f"{current.version} was superseded for candidate "
                f"{current.identity.candidate_id!r}"
            )

    def _insert_event(
        self, event: CandidateTransitionEvent, fingerprint: str
    ) -> None:
        reason = event.terminal_reason
        self._conn.execute(
            """
            INSERT INTO candidate_events (
              schema_version, candidate_id, prior_state, result_state,
              prior_version, result_version, idempotency_key,
              semantic_fingerprint, input_fingerprint, evidence_json,
              occurred_at, actor, terminal_reason_code,
              terminal_reason_detail, strategy_id, approval_fingerprint,
              originating_job_id, originating_attempt, occurrence_id,
              recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.schema_version,
                event.candidate_id,
                event.prior_state.value,
                event.result_state.value,
                event.prior_version,
                event.result_version,
                event.idempotency_key,
                fingerprint,
                event.input_fingerprint,
                canonical_json(evidence_payload(event.evidence)),
                format_utc(event.occurred_at),
                event.actor,
                reason.code if reason is not None else None,
                reason.detail if reason is not None else None,
                event.strategy_id,
                event.approval_fingerprint,
                event.originating_job_id,
                event.originating_attempt,
                event.occurrence_id,
                format_utc(datetime.now(UTC)),
            ),
        )

    def _replay_result(
        self, row: sqlite3.Row, event_row: sqlite3.Row
    ) -> TransitionResult:
        """Rebuild the originally recorded result of a replayed event."""
        projection = decode_candidate_projection(row)
        record = decode_candidate_transition_event(event_row)
        event = record.event
        candidate = Candidate(
            identity=projection.candidate.identity,
            state=event.result_state,
            version=event.result_version,
            created_at=projection.candidate.created_at,
            updated_at=event.occurred_at,
            terminal_reason=event.terminal_reason,
            strategy_id=event.strategy_id,
            approval_fingerprint=event.approval_fingerprint,
        )
        return TransitionResult(candidate=candidate, event=event)

    def _quarantine(
        self,
        record: LegacyCandidateExport,
        record_json: str,
        fingerprint: str,
        reason: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO legacy_import_quarantine (
              source_ref, source_hash, reason, semantic_fingerprint,
              record_json, quarantined_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                record.source_ref,
                record.source_hash,
                reason,
                fingerprint,
                record_json,
                format_utc(datetime.now(UTC)),
            ),
        )

    def _record_linked(
        self,
        record: LegacyCandidateExport,
        record_json: str,
        fingerprint: str,
        candidate_id: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO legacy_imports (
              source_ref, source_hash, status, candidate_id,
              snapshot_hash, semantic_fingerprint, record_json,
              reason, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.source_ref,
                record.source_hash,
                OUTCOME_LINKED,
                candidate_id,
                record.snapshot_hash,
                fingerprint,
                record_json,
                None,
                format_utc(datetime.now(UTC)),
            ),
        )

    def _record_unresolved(
        self,
        record: LegacyCandidateExport,
        record_json: str,
        fingerprint: str,
        reason: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO legacy_imports (
              source_ref, source_hash, status, candidate_id,
              snapshot_hash, semantic_fingerprint, record_json,
              reason, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.source_ref,
                record.source_hash,
                OUTCOME_LEGACY_UNRESOLVED,
                None,
                record.snapshot_hash,
                fingerprint,
                record_json,
                reason,
                format_utc(datetime.now(UTC)),
            ),
        )


#: Fixed secret-safe text of every candidate projection-row rejection.
_CANDIDATE_ROW_CORRUPTION_TEXT = (
    "a persisted candidate projection row does not reconstruct as a "
    "canonical candidate snapshot; corrupt rows are never normalized "
    "or repaired"
)

#: Fixed secret-safe text of every candidate event-row rejection.
_CANDIDATE_EVENT_CORRUPTION_TEXT = (
    "a persisted candidate transition event row does not reconstruct "
    "as a canonical event of a provable transition; corrupt events are "
    "never normalized or repaired"
)

#: The one lowercase hex alphabet every stored digest must use exactly.
_HEX64_DIGITS = frozenset("0123456789abcdef")

#: The ordinary failures one corrupt row can raise from a strict
#: value parser, an enum lookup, or a value constructor.
_ROW_DECODE_FAILURES = (
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
)


@dataclass(frozen=True, slots=True)
class CandidateProjectionRecord:
    """One strictly decoded ``candidates`` row.

    Binds the exact projected :class:`Candidate` snapshot together with
    its validated ``origin_kind`` — exactly ``native`` or
    ``legacy_import``, never a coerced or echoed value. Construction
    adds no validation; the strict decoder is the single source of
    truth shared by the repository reads and the V3-04B store adapter.
    """

    candidate: Candidate
    origin_kind: str


@dataclass(frozen=True, slots=True)
class CandidateTransitionEventRecord:
    """One strictly decoded ``candidate_events`` row.

    Binds the exact :class:`CandidateTransitionEvent`, the stored
    lowercase SHA-256 ``semantic_fingerprint`` of the command that
    produced it, the canonical UTC ``recorded_at`` recording timestamp,
    and the exact integer row ``id`` — everything a strict lineage
    reconstruction needs, with no coerced or echoed stored value.
    """

    event: CandidateTransitionEvent
    semantic_fingerprint: str
    recorded_at: datetime
    row_id: int


def decode_candidate_projection(row: Any) -> CandidateProjectionRecord:
    """Strictly decode one persisted candidate projection row.

    Fail closed on anything the repository would not have written: a
    non-text or blank identity/origin column, a bool or non-int
    version, an unknown state, a noncanonical stored UTC timestamp (the
    exact ``format_utc`` spelling, never a folded offset), a malformed
    digest, a reason shape the constructor refuses, or a snapshot the
    domain validator rejects. Values are never coerced with ``str()``
    or ``int()``; the typed rejection is raised only after the
    value-bearing failure has been fully handled, so neither
    ``__cause__`` nor ``__context__`` can chain a stored value into any
    traceback rendering.
    """

    try:
        return _decode_projection(row)
    except _ROW_DECODE_FAILURES:
        pass
    raise CandidateSnapshotCorruption(_CANDIDATE_ROW_CORRUPTION_TEXT)


def decode_candidate_transition_event(
    row: Any,
) -> CandidateTransitionEventRecord:
    """Strictly decode one persisted candidate transition event row.

    Fail closed on anything ``_insert_event`` would not have written:
    bool or non-int counters and ids, a non-enum state, a noncanonical
    or malformed digest, noncanonical stored UTC timestamps (including
    ``recorded_at``), a noncanonical ``evidence_json`` spelling (the
    exact canonical re-encoding must equal the stored text), or any
    event shape the immutable constructor refuses. Values are never
    coerced; the typed rejection carries only fixed secret-safe text.
    """

    try:
        return _decode_event(row)
    except _ROW_DECODE_FAILURES:
        pass
    raise CandidateEventCorruption(_CANDIDATE_EVENT_CORRUPTION_TEXT)


def _decode_projection(row: Any) -> CandidateProjectionRecord:
    origin_kind = _row_text(row, "origin_kind")
    if origin_kind not in (ORIGIN_NATIVE, ORIGIN_LEGACY_IMPORT):
        raise ValueError("origin_kind must be an exact recorded origin")
    candidate = Candidate(
        identity=CandidateIdentity(
            candidate_id=_row_text(row, "candidate_id"),
            workflow_id=_row_text(row, "workflow_id"),
            candidate_key=_row_text(row, "candidate_key"),
            market_id=_row_text(row, "market_id"),
            event_id=_row_optional_text(row, "event_id"),
        ),
        state=_row_state(row, "state"),
        version=_row_int(row, "version"),
        created_at=_row_utc(row, "created_at"),
        updated_at=_row_utc(row, "updated_at"),
        terminal_reason=_row_terminal_reason(row),
        strategy_id=_row_optional_text(row, "strategy_id"),
        approval_fingerprint=_row_optional_hex64(row, "approval_fingerprint"),
    )
    return CandidateProjectionRecord(
        candidate=candidate, origin_kind=origin_kind
    )


def _decode_event(row: Any) -> CandidateTransitionEventRecord:
    attempt = _row_optional_positive_int(row, "originating_attempt")
    event = CandidateTransitionEvent(
        schema_version=_row_int(row, "schema_version"),
        candidate_id=_row_text(row, "candidate_id"),
        prior_state=_row_state(row, "prior_state"),
        result_state=_row_state(row, "result_state"),
        prior_version=_row_int(row, "prior_version"),
        result_version=_row_int(row, "result_version"),
        idempotency_key=_row_text(row, "idempotency_key"),
        input_fingerprint=_row_hex64(row, "input_fingerprint"),
        evidence=_decode_evidence(_row_text(row, "evidence_json")),
        occurred_at=_row_utc(row, "occurred_at"),
        actor=_row_text(row, "actor"),
        terminal_reason=_row_terminal_reason(row),
        strategy_id=_row_optional_text(row, "strategy_id"),
        approval_fingerprint=_row_optional_hex64(row, "approval_fingerprint"),
        originating_job_id=_row_optional_text(row, "originating_job_id"),
        originating_attempt=attempt,
        occurrence_id=_row_optional_text(row, "occurrence_id"),
    )
    return CandidateTransitionEventRecord(
        event=event,
        semantic_fingerprint=_row_hex64(row, "semantic_fingerprint"),
        recorded_at=_row_utc(row, "recorded_at"),
        row_id=_row_int(row, "id"),
    )


def _decode_evidence(raw: str) -> tuple[EvidenceRef, ...]:
    """Decode one stored evidence text strictly and canonically.

    The stored text must be exactly the canonical JSON the writer
    produced: re-encoding the decoded evidence must return the exact
    stored text, so reordered or duplicated keys, whitespace, extra
    fields, escaped unicode, and any noncanonical spelling fail closed.
    """

    items = json.loads(raw)
    if not isinstance(items, list) or not items:
        raise ValueError("stored evidence must be a non-empty list")
    evidence = tuple(
        EvidenceRef(ref=item["ref"], sha256=item["sha256"])
        for item in items
    )
    if canonical_json(evidence_payload(evidence)) != raw:
        raise ValueError("stored evidence must be the canonical spelling")
    return evidence


def _row_text(row: Any, column: str) -> str:
    value = row[column]
    if type(value) is not str or not value.strip():
        raise ValueError(f"stored {column} must be non-empty text")
    return value


def _row_optional_text(row: Any, column: str) -> str | None:
    value = row[column]
    if value is None:
        return None
    if type(value) is not str or not value.strip():
        raise ValueError(f"stored {column} must be non-empty text or null")
    return value


def _row_int(row: Any, column: str) -> int:
    value = row[column]
    if type(value) is not int:
        raise ValueError(f"stored {column} must be an exact integer")
    return value


def _row_optional_positive_int(row: Any, column: str) -> int | None:
    value = row[column]
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise ValueError(f"stored {column} must be a positive integer or null")
    return value


def _row_state(row: Any, column: str) -> CandidateState:
    return CandidateState(_row_text(row, column))


def _row_utc(row: Any, column: str) -> datetime:
    """Decode one stored timestamp strictly as its canonical spelling.

    The text must be timezone-aware and re-encode to the exact stored
    spelling: a non-zero or ``+00:00`` offset, a naive timestamp, or
    any other noncanonical form the writer would not have produced is
    never folded into an equivalent UTC datetime.
    """

    value = row[column]
    if type(value) is not str:
        raise ValueError(f"stored {column} must be a UTC timestamp text")
    moment = parse_utc(value)
    if format_utc(moment) != value:
        raise ValueError(f"stored {column} must be the canonical UTC spelling")
    return moment


def _row_hex64(row: Any, column: str) -> str:
    value = row[column]
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX64_DIGITS for char in value)
    ):
        raise ValueError(f"stored {column} must be a lowercase hex digest")
    return value


def _row_optional_hex64(row: Any, column: str) -> str | None:
    value = row[column]
    if value is None:
        return None
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX64_DIGITS for char in value)
    ):
        raise ValueError(
            f"stored {column} must be a lowercase hex digest or null"
        )
    return value


def _row_terminal_reason(row: Any) -> TerminalReason | None:
    code = row["terminal_reason_code"]
    detail = row["terminal_reason_detail"]
    if code is None:
        if detail is not None:
            raise ValueError(
                "stored terminal reason detail requires a code"
            )
        return None
    if type(code) is not str or not code.strip():
        raise ValueError("stored terminal reason code must be non-empty text")
    if detail is not None and (type(detail) is not str or not detail.strip()):
        raise ValueError(
            "stored terminal reason detail must be non-empty text or null"
        )
    return TerminalReason(code=code, detail=detail)


def _row_identity_matches(
    row: sqlite3.Row, identity: CandidateIdentity
) -> bool:
    return (
        str(row["workflow_id"]) == identity.workflow_id
        and str(row["candidate_key"]) == identity.candidate_key
        and str(row["market_id"]) == identity.market_id
        and row["event_id"] == identity.event_id
    )


def legacy_import_problem(
    record: LegacyCandidateExport, fingerprint: str
) -> str | None:
    """Return the unresolved reason, or None when the import is provable.

    The single source of truth for import classification, shared by the
    repository write path and the V3-04B read reconstruction. Trade
    authority is refused first and unconditionally. The snapshot hash
    precedes identity/state so the existing precedence of resolved
    imports is unchanged. Identity and state-snapshot proof delegate to
    the shared pure validators in ``trader.persistence.legacy_import``
    — the same single source of truth the compat comparison reuses —
    so incomplete or invalid identity/state data is classified
    deterministically, never inferred or repaired, and never becomes a
    candidate.
    """
    # A non-enum or unhashable state can never be a member: testing it
    # for membership directly would crash on unhashable values, and a
    # string naming a forbidden member would be mistaken for the member.
    if (
        isinstance(record.state, CandidateState)
        and record.state in IMPORT_FORBIDDEN_TARGET_STATES
    ):
        return "imported_trade_authority_forbidden"
    if record.snapshot_hash != fingerprint:
        return "invalid_snapshot_hash"
    identity = legacy_identity_problem(record)
    if identity is not None:
        return identity
    return legacy_state_problem(record)
