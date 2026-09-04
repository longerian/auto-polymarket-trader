"""Candidate repository over the isolated V3 SQLite store.

The repository owns the persistence concerns the pure domain package
deliberately leaves open: compare-and-swap of the expected version,
idempotent replay, atomic projection+event writes, and fail-closed
legacy import. Domain transition rules stay in ``trader.domain``; this
module never invents new edges or prerequisites.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from trader.domain.candidate import (
    Candidate,
    CandidateIdentity,
    CandidateState,
    TerminalReason,
)
from trader.domain.candidate_events import (
    CandidateTransition,
    CandidateTransitionEvent,
)
from trader.domain.transitions import (
    CandidateVersionConflict,
    TransitionResult,
    apply_candidate_transition,
)
from trader.persistence.errors import (
    CandidateIdempotencyConflict,
    CandidateIdentityConflict,
    CandidateNotFound,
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
    legacy_record_json,
    legacy_semantic_fingerprint,
)
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import (
    canonical_json,
    evidence_from_json,
    evidence_payload,
    format_utc,
    parse_utc,
    require_hex64,
    require_utc,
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
        return None if row is None else self._to_candidate(row)

    def get_by_legacy_key(
        self, workflow_id: str, candidate_key: str
    ) -> Candidate | None:
        row = self._conn.execute(
            "SELECT * FROM candidates WHERE workflow_id = ? "
            "AND candidate_key = ?",
            (workflow_id, candidate_key),
        ).fetchone()
        return None if row is None else self._to_candidate(row)

    def origin_kind(self, candidate_id: str) -> str | None:
        row = self._candidate_row(candidate_id)
        return None if row is None else str(row["origin_kind"])

    def events(
        self, candidate_id: str
    ) -> tuple[CandidateTransitionEvent, ...]:
        rows = self._conn.execute(
            "SELECT * FROM candidate_events WHERE candidate_id = ? "
            "ORDER BY result_version",
            (candidate_id,),
        ).fetchall()
        return tuple(self._to_event(row) for row in rows)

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
                    existing = self._to_candidate(by_id)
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
            current = self._to_candidate(row)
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

            problem = _import_problem(record, fingerprint)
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
        candidate = Candidate(
            identity=self._identity_from_row(row),
            state=CandidateState(event_row["result_state"]),
            version=int(event_row["result_version"]),
            created_at=parse_utc(row["created_at"]),
            updated_at=parse_utc(event_row["occurred_at"]),
            terminal_reason=_terminal_reason_from_row(event_row),
            strategy_id=event_row["strategy_id"],
            approval_fingerprint=event_row["approval_fingerprint"],
        )
        return TransitionResult(
            candidate=candidate, event=self._to_event(event_row)
        )

    def _to_candidate(self, row: sqlite3.Row) -> Candidate:
        return Candidate(
            identity=self._identity_from_row(row),
            state=CandidateState(row["state"]),
            version=int(row["version"]),
            created_at=parse_utc(row["created_at"]),
            updated_at=parse_utc(row["updated_at"]),
            terminal_reason=_terminal_reason_from_row(row),
            strategy_id=row["strategy_id"],
            approval_fingerprint=row["approval_fingerprint"],
        )

    def _identity_from_row(self, row: sqlite3.Row) -> CandidateIdentity:
        return CandidateIdentity(
            candidate_id=str(row["candidate_id"]),
            workflow_id=str(row["workflow_id"]),
            candidate_key=str(row["candidate_key"]),
            market_id=str(row["market_id"]),
            event_id=row["event_id"],
        )

    def _to_event(self, row: sqlite3.Row) -> CandidateTransitionEvent:
        attempt = row["originating_attempt"]
        return CandidateTransitionEvent(
            schema_version=int(row["schema_version"]),
            candidate_id=str(row["candidate_id"]),
            prior_state=CandidateState(row["prior_state"]),
            result_state=CandidateState(row["result_state"]),
            prior_version=int(row["prior_version"]),
            result_version=int(row["result_version"]),
            idempotency_key=str(row["idempotency_key"]),
            input_fingerprint=str(row["input_fingerprint"]),
            evidence=evidence_from_json(str(row["evidence_json"])),
            occurred_at=parse_utc(row["occurred_at"]),
            actor=str(row["actor"]),
            terminal_reason=_terminal_reason_from_row(row),
            strategy_id=row["strategy_id"],
            approval_fingerprint=row["approval_fingerprint"],
            originating_job_id=row["originating_job_id"],
            originating_attempt=(
                int(attempt) if attempt is not None else None
            ),
            occurrence_id=row["occurrence_id"],
        )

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


def _terminal_reason_from_row(row: sqlite3.Row) -> TerminalReason | None:
    if row["terminal_reason_code"] is None:
        return None
    return TerminalReason(
        code=str(row["terminal_reason_code"]),
        detail=row["terminal_reason_detail"],
    )


def _row_identity_matches(
    row: sqlite3.Row, identity: CandidateIdentity
) -> bool:
    return (
        str(row["workflow_id"]) == identity.workflow_id
        and str(row["candidate_key"]) == identity.candidate_key
        and str(row["market_id"]) == identity.market_id
        and row["event_id"] == identity.event_id
    )


def _import_problem(
    record: LegacyCandidateExport, fingerprint: str
) -> str | None:
    """Return the unresolved reason, or None when the import is provable.

    Trade authority is refused first and unconditionally. The snapshot
    hash precedes identity/state so the existing precedence of resolved
    imports is unchanged. Incomplete or invalid identity/state data —
    representable in the typed export — is classified deterministically
    here, never inferred or repaired, and never becomes a candidate.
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
    if _identity_problem(record) is not None:
        return "invalid_identity"
    if _state_shape_problem(record) is not None:
        return "invalid_state_proof"
    try:
        Candidate(
            identity=CandidateIdentity(
                candidate_id=derive_candidate_id(
                    record.workflow_id, record.candidate_key
                ),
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
    except ValueError:
        return "invalid_state_proof"
    return None


def _identity_problem(record: LegacyCandidateExport) -> str | None:
    for name, value in (
        ("workflow_id", record.workflow_id),
        ("candidate_key", record.candidate_key),
        ("market_id", record.market_id),
    ):
        if not _is_text(value):
            return "invalid_identity"
    if record.event_id is not None and not _is_text(record.event_id):
        return "invalid_identity"
    return None


def _state_shape_problem(record: LegacyCandidateExport) -> str | None:
    if not isinstance(record.state, CandidateState):
        return "invalid_state_proof"
    if isinstance(record.version, bool) or not isinstance(
        record.version, int
    ):
        return "invalid_state_proof"
    if record.version < 0:
        return "invalid_state_proof"
    for name, value in (
        ("legacy created_at", record.created_at),
        ("legacy updated_at", record.updated_at),
    ):
        if not _is_utc_moment(value):
            return "invalid_state_proof"
    if record.updated_at < record.created_at:
        return "invalid_state_proof"
    if record.terminal_reason is not None and not isinstance(
        record.terminal_reason, TerminalReason
    ):
        return "invalid_state_proof"
    if record.strategy_id is not None and not _is_text(record.strategy_id):
        return "invalid_state_proof"
    if record.approval_fingerprint is not None and not _is_hex64(
        record.approval_fingerprint
    ):
        return "invalid_state_proof"
    return None


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_utc_moment(value: object) -> bool:
    if not isinstance(value, datetime):
        return False
    try:
        require_utc("moment", value)
    except ValueError:
        return False
    return True


def _is_hex64(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        require_hex64("digest", value)
    except ValueError:
        return False
    return True
