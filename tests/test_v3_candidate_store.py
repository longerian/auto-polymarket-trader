"""V3-01B: isolated Candidate truth persistence (trader/persistence/).

Hermetic tmp_path coverage for the isolated V3 candidate store: schema
identity/reopen, live-path and symlink rejection in every mode,
V2/foreign/mixed/malformed/newer store rejection, native create/replay/
conflicts, projection+event atomicity, idempotent replay after later
advancement, semantic conflicts, stale CAS across two connections,
rollback, event rehydration, invalid legacy identity/state proof
classification with durable unresolved replay, legacy resolved/unresolved
branches, deterministic ids, audit JSON/hash, duplicate/conflicting
exports, the permanent no-trade-authority rule for imported lineages,
and fail-closed repository construction when the private capability
token is imported against arbitrary, non-V3, or foreign-key-disabled
connections.

The live V2 ``data/trader.db`` is never opened, moved, or written.
"""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.persistence
from trader.dbpaths import live_db_path, repo_root
from trader.domain import (
    CandidateIdentity,
    CandidateState,
    CandidateTransition,
    EvidenceRef,
    InvalidCandidateTransition,
    TerminalReason,
)
from trader.domain.transitions import CandidateVersionConflict
from trader.persistence import (
    IMPORT_FORBIDDEN_TARGET_STATES,
    V3_APPLICATION_ID,
    V3_SCHEMA_VERSION,
    CandidateIdempotencyConflict,
    CandidateIdentityConflict,
    CandidateStore,
    ImportedCandidateTradeForbidden,
    LegacyCandidateExport,
    LegacyExportConflict,
    derive_candidate_id,
    legacy_semantic_fingerprint,
    transition_semantic_fingerprint,
)
from trader.persistence.errors import V3StoreIdentityError, V3StorePathError
from trader.persistence.legacy_import import (
    legacy_identity_problem,
    legacy_state_problem,
)
from trader.persistence.repository import (
    _REPOSITORY_CAPABILITY,
    CandidateRepository,
)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
NOW = datetime(2026, 9, 4, 1, 0, tzinfo=UTC)


def _identity(
    candidate_key: str = "m001",
    *,
    candidate_id: str | None = None,
    workflow_id: str = "workflow-1",
) -> CandidateIdentity:
    return CandidateIdentity(
        candidate_id=candidate_id or f"cand-{candidate_key}",
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id="event-1",
    )


def _command(
    target: CandidateState,
    *,
    expected_version: int = 0,
    idempotency_key: str = "k1",
    step: int = 1,
    input_fingerprint: str = SHA_A,
    evidence_ref: str | None = None,
    actor: str = "test-kernel",
    attempt: int = 1,
    job_id: str = "job-1",
    occurrence_id: str = "occurrence-1",
    terminal_reason: TerminalReason | None = None,
    strategy_id: str | None = None,
    approval_fingerprint: str | None = None,
) -> CandidateTransition:
    return CandidateTransition(
        target_state=target,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
        input_fingerprint=input_fingerprint,
        evidence=(
            EvidenceRef(
                ref=evidence_ref or f"artifact://step-{step}", sha256=SHA_B
            ),
        ),
        occurred_at=NOW + timedelta(minutes=step),
        actor=actor,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        originating_job_id=job_id,
        originating_attempt=attempt,
        occurrence_id=occurrence_id,
    )


def _open(tmp_path: Path, name: str = "v3-candidates.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _create(tmp_path: Path) -> tuple[CandidateStore, str]:
    store = _open(tmp_path)
    candidate = store.repository().create(_identity(), occurred_at=NOW)
    return store, candidate.identity.candidate_id


def _init_v3(path: Path) -> None:
    CandidateStore.open(path).close()


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _export(
    *,
    source_ref: str = "export://20260902/m001",
    source_hash: str = SHA_C,
    workflow_id: str = "workflow-1",
    candidate_key: str = "m001",
    state: CandidateState = CandidateState.NO_TRADE,
    version: int = 7,
    terminal_reason: TerminalReason | None = TerminalReason(
        "legacy_no_trade"
    ),
    strategy_id: str | None = None,
    approval_fingerprint: str | None = None,
    snapshot_hash: str | None = None,
) -> LegacyCandidateExport:
    record = LegacyCandidateExport(
        source_ref=source_ref,
        source_hash=source_hash,
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id="event-1",
        state=state,
        version=version,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        created_at=NOW,
        updated_at=NOW,
        snapshot_hash=snapshot_hash or SHA_A,
    )
    if snapshot_hash is None:
        record = replace(
            record, snapshot_hash=legacy_semantic_fingerprint(record)
        )
    return record


def _mutated_export(**changes) -> LegacyCandidateExport:
    """Apply one invalid-field mutation and re-prove the snapshot.

    Mirrors an exporter signing whatever it actually archived: the
    snapshot hash is recomputed over the mutated record, so the import
    is classified on its own merits instead of failing the hash check.
    """
    record = replace(_export(), **changes)
    return replace(record, snapshot_hash=legacy_semantic_fingerprint(record))


# -- schema identity and reopen -----------------------------------------


def test_fresh_store_initializes_v3_identity_and_ledger(tmp_path):
    path = tmp_path / "v3.db"
    with CandidateStore.open(path) as store:
        app_id = store.conn.execute("PRAGMA application_id").fetchone()[0]
        assert app_id == V3_APPLICATION_ID == 0x56334331
        ledger = store.conn.execute(
            "SELECT version, name FROM v3_schema_migrations"
        ).fetchall()
        # V3-02C1 added the cumulative v2 job-store ledger entry,
        # V3-02C2 the v3 event-ledger entry, V3-02C3a the v4
        # lease-renewal capability marker, V3-02C3b the v5
        # expired-lease-reclaim capability marker, V3-02C3c the v6
        # deadline/due selection ledger, V3-03C2a the v7
        # agent-acceptance receipt ledger, V3-03C2b the v8
        # immutable-publication pair, V3-04V1 the v9
        # daily-review sidecar pair, V3-04V3c1 the v10 prepare-manifest
        # entry, V3-04V3c4b1 the v11 spawn-attempt-request entry,
        # V3-04V3c4b2 the v12 spawn-provider outcome pair, V3-04V3c4b3a
        # the v13 reconciliation observation entry, and V3-04V3d3a the
        # v14 child-job binding entry; the v1 candidate-store row stays
        # first.
        assert [(row[0], row[1]) for row in ledger] == [
            (1, "candidate-store-v1"),
            (2, "job-store-v1"),
            (3, "job-transition-events-v1"),
            (4, "job-lease-renewal-v1"),
            (5, "job-expired-lease-reclaim-v1"),
            (6, "job-deadline-due-selection-v1"),
            (7, "agent-acceptance-receipts-v1"),
            (8, "agent-artifact-publications-v1"),
            (9, "daily-review-sidecar-checkpoints-v1"),
            (10, "daily-review-sidecar-prepare-manifests-v1"),
            (11, "daily-review-sidecar-spawn-attempt-requests-v1"),
            (12, "daily-review-sidecar-spawn-provider-outcomes-v1"),
            (13, "daily-review-sidecar-spawn-provider-reconciliations-v1"),
            (14, "daily-review-sidecar-child-job-bindings-v1"),
            (
                V3_SCHEMA_VERSION,
                "daily-review-sidecar-prepare-task-binding-evidence-v1",
            ),
        ]
        assert store.path == path


def test_store_reopens_and_validates_existing_schema(tmp_path):
    store, candidate_id = _create(tmp_path)
    store.close()

    with _open(tmp_path) as reopened:
        candidate = reopened.repository().get(candidate_id)
        assert candidate is not None
        assert candidate.state is CandidateState.DISCOVERED
        assert candidate.version == 0
        assert reopened.repository().origin_kind(candidate_id) == "native"


def test_open_requires_explicit_path_and_ignores_env_override(
    tmp_path, monkeypatch
):
    with pytest.raises(TypeError):
        CandidateStore.open()
    env_path = tmp_path / "env.db"
    monkeypatch.setenv("AUTO_POLYMARKET_DB_PATH", str(env_path))
    explicit = tmp_path / "explicit.db"
    with CandidateStore.open(explicit) as store:
        assert store.path == explicit
    assert not env_path.exists()
    assert explicit.exists()


# -- live V2 path rejection, in every mode -------------------------------


def test_live_v2_absolute_path_rejected_in_every_mode(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    with pytest.raises(V3StorePathError, match="live V2 runtime database"):
        CandidateStore.open(live_db_path())
    assert list(tmp_path.iterdir()) == []


def test_live_v2_relative_path_rejected(tmp_path, monkeypatch):
    monkeypatch.chdir(repo_root())
    with pytest.raises(V3StorePathError):
        CandidateStore.open(Path("data") / "trader.db")


def test_symlink_alias_to_live_v2_path_rejected(tmp_path):
    alias = tmp_path / "sneaky-alias.db"
    try:
        alias.symlink_to(live_db_path())
    except OSError as exc:  # pragma: no cover - platform without symlinks
        pytest.skip(f"symlink creation unavailable: {exc}")
    with pytest.raises(V3StorePathError, match="live V2 runtime database"):
        CandidateStore.open(alias)


def test_tmp_path_named_trader_db_is_allowed(tmp_path):
    lookalike = tmp_path / "data" / "trader.db"
    with CandidateStore.open(lookalike) as store:
        store.repository().create(_identity(), occurred_at=NOW)
    assert lookalike.exists()


# -- foreign store rejection ---------------------------------------------


def test_v2_shaped_store_rejected(tmp_path):
    path = tmp_path / "v2.db"
    _mutate(
        path,
        """
        CREATE TABLE schema_migrations (
          version INTEGER PRIMARY KEY, name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY)",
        "CREATE TABLE strategies (id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError, match="V2-shaped") as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "v2_store"


def test_foreign_application_id_rejected(tmp_path):
    path = tmp_path / "foreign.db"
    _mutate(path, "PRAGMA application_id = 987654321", "CREATE TABLE t (x)")
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "foreign_application_id"


def test_unmarked_nonempty_store_rejected(tmp_path):
    path = tmp_path / "plain.db"
    _mutate(path, "CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "foreign_application_id"


def test_mixed_v2_v3_marker_store_rejected(tmp_path):
    path = tmp_path / "mixed.db"
    _init_v3(path)
    _mutate(
        path,
        """
        CREATE TABLE schema_migrations (
          version INTEGER PRIMARY KEY, name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError, match="mixed") as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "mixed_marker"


def test_malformed_store_missing_required_table_rejected(tmp_path):
    path = tmp_path / "missing-table.db"
    _init_v3(path)
    _mutate(path, "DROP TABLE candidate_events")
    with pytest.raises(
        V3StoreIdentityError, match="candidate_events"
    ) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_malformed_store_missing_column_rejected(tmp_path):
    path = tmp_path / "missing-column.db"
    _init_v3(path)
    _mutate(path, "DROP TABLE legacy_import_quarantine")
    # Recreate the table without two required columns.
    _mutate(
        path,
        """
        CREATE TABLE legacy_import_quarantine (
          id INTEGER PRIMARY KEY,
          source_ref TEXT NOT NULL,
          quarantined_at TEXT NOT NULL
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_missing_unique_key_shape_rejected(tmp_path):
    path = tmp_path / "no-unique.db"
    _init_v3(path)
    _mutate(path, "DROP TABLE candidates")
    # Recreate candidates without UNIQUE (workflow_id, candidate_key).
    _mutate(
        path,
        """
        CREATE TABLE candidates (
          candidate_id TEXT PRIMARY KEY,
          workflow_id TEXT NOT NULL,
          candidate_key TEXT NOT NULL,
          market_id TEXT NOT NULL,
          event_id TEXT,
          state TEXT NOT NULL,
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          version INTEGER NOT NULL,
          strategy_id TEXT,
          approval_fingerprint TEXT,
          origin_kind TEXT NOT NULL,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_missing_candidate_primary_key_rejected(tmp_path):
    path = tmp_path / "no-candidate-pk.db"
    _init_v3(path)
    _mutate(path, "DROP TABLE candidates")
    # Recreate candidates with the exact columns and the unique legacy
    # key, but without the candidate_id primary key.
    _mutate(
        path,
        """
        CREATE TABLE candidates (
          candidate_id TEXT NOT NULL,
          workflow_id TEXT NOT NULL,
          candidate_key TEXT NOT NULL,
          market_id TEXT NOT NULL,
          event_id TEXT,
          state TEXT NOT NULL,
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          version INTEGER NOT NULL,
          strategy_id TEXT,
          approval_fingerprint TEXT,
          origin_kind TEXT NOT NULL,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE (workflow_id, candidate_key)
        )
        """,
    )
    with pytest.raises(
        V3StoreIdentityError, match="PRIMARY KEY"
    ) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_missing_candidate_events_foreign_key_rejected(tmp_path):
    path = tmp_path / "no-events-fk.db"
    _init_v3(path)
    _mutate(path, "DROP TABLE candidate_events")
    # Recreate candidate_events with the exact columns and both required
    # unique keys, but without the candidates(candidate_id) reference.
    _mutate(
        path,
        """
        CREATE TABLE candidate_events (
          id INTEGER PRIMARY KEY,
          schema_version INTEGER NOT NULL,
          candidate_id TEXT NOT NULL,
          prior_state TEXT NOT NULL,
          result_state TEXT NOT NULL,
          prior_version INTEGER NOT NULL,
          result_version INTEGER NOT NULL,
          idempotency_key TEXT NOT NULL,
          semantic_fingerprint TEXT NOT NULL,
          input_fingerprint TEXT NOT NULL,
          evidence_json TEXT NOT NULL,
          occurred_at TEXT NOT NULL,
          actor TEXT NOT NULL,
          terminal_reason_code TEXT,
          terminal_reason_detail TEXT,
          strategy_id TEXT,
          approval_fingerprint TEXT,
          originating_job_id TEXT,
          originating_attempt INTEGER,
          occurrence_id TEXT,
          recorded_at TEXT NOT NULL,
          UNIQUE (candidate_id, idempotency_key),
          UNIQUE (candidate_id, result_version)
        )
        """,
    )
    with pytest.raises(V3StoreIdentityError, match="foreign key") as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"


def test_garbage_file_rejected(tmp_path):
    path = tmp_path / "garbage.db"
    path.write_bytes(b"this is definitely not a sqlite database" * 4)
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "not_sqlite"


def test_newer_v3_schema_version_rejected(tmp_path):
    path = tmp_path / "newer.db"
    _init_v3(path)
    _mutate(
        path,
        "INSERT INTO v3_schema_migrations(version, name, applied_at) "
        "VALUES (99, 'future', '2027-01-01T00:00:00Z')",
    )
    with pytest.raises(V3StoreIdentityError, match="newer") as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "newer_schema"


def test_extra_future_tables_are_not_rejected(tmp_path):
    # A valid V3 application_id permits future V3 financial tables; the
    # store must not classify files by generic table names alone.
    path = tmp_path / "future-tables.db"
    _init_v3(path)
    _mutate(path, "CREATE TABLE orders (id INTEGER PRIMARY KEY)")
    with CandidateStore.open(path):
        pass


# -- repository construction is private ------------------------------------


def test_repository_direct_construction_refused_and_not_public():
    conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError, match="constructed only through"):
            CandidateRepository(conn)
        with pytest.raises(TypeError):
            CandidateRepository(conn, None)
    finally:
        conn.close()
    # The package public API never exposes the repository class.
    assert "CandidateRepository" not in trader.persistence.__all__
    assert not hasattr(trader.persistence, "CandidateRepository")


def test_imported_capability_token_rejects_arbitrary_connection():
    # The capability token is only a naming convention and can be
    # imported; construction must still fail closed on its own before
    # the unvalidated connection is ever stored.
    conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateRepository(conn, _REPOSITORY_CAPABILITY)
        assert excinfo.value.reason == "foreign_application_id"
    finally:
        conn.close()


def test_imported_capability_token_rejects_non_v3_connections(tmp_path):
    # Foreign-key enforcement is enabled for every connection here, so
    # each rejection proves the schema validator, not the FK gate.
    v2_path = tmp_path / "v2.db"
    _mutate(
        v2_path,
        """
        CREATE TABLE schema_migrations (
          version INTEGER PRIMARY KEY, name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY)",
    )
    foreign_path = tmp_path / "foreign.db"
    _mutate(
        foreign_path, "PRAGMA application_id = 987654321", "CREATE TABLE t (x)"
    )
    mixed_path = tmp_path / "mixed.db"
    _init_v3(mixed_path)
    _mutate(
        mixed_path,
        """
        CREATE TABLE schema_migrations (
          version INTEGER PRIMARY KEY, name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """,
    )
    malformed_path = tmp_path / "malformed.db"
    _init_v3(malformed_path)
    _mutate(malformed_path, "DROP TABLE candidate_events")
    cases = [
        (v2_path, "v2_store"),
        (foreign_path, "foreign_application_id"),
        (mixed_path, "mixed_marker"),
        (malformed_path, "malformed_schema"),
    ]
    for path, reason in cases:
        conn = sqlite3.connect(str(path), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            with pytest.raises(V3StoreIdentityError) as excinfo:
                CandidateRepository(conn, _REPOSITORY_CAPABILITY)
            assert excinfo.value.reason == reason
        finally:
            conn.close()


def test_imported_capability_token_rejects_v3_connection_with_fk_off(
    tmp_path,
):
    path = tmp_path / "fk-off.db"
    _init_v3(path)
    conn = sqlite3.connect(str(path))
    try:
        # A raw connection to a valid V3 store defaults to FK disabled;
        # the schema itself is valid, so only the constructor's own
        # fail-closed check can refuse it.
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 0
        with pytest.raises(
            V3StoreIdentityError, match="foreign_keys"
        ) as excinfo:
            CandidateRepository(conn, _REPOSITORY_CAPABILITY)
        assert excinfo.value.reason == "foreign_keys_disabled"
        # The same connection constructs only once enforcement is on.
        conn.execute("PRAGMA foreign_keys = ON")
        repo = CandidateRepository(conn, _REPOSITORY_CAPABILITY)
        assert repo.get("no-such-candidate") is None
    finally:
        conn.close()


# -- native create --------------------------------------------------------


def test_native_create_discovers_version_zero_and_replays(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        first = repo.create(_identity(), occurred_at=NOW)
        assert first.state is CandidateState.DISCOVERED
        assert first.version == 0

        replay = repo.create(_identity(), occurred_at=NOW)
        assert replay == first

        repo.apply_transition(
            first.identity.candidate_id,
            _command(CandidateState.T24_RESEARCH_PENDING),
        )
        # Discovery replay after advancement still resolves the same
        # aggregate instead of duplicating or conflicting.
        after = repo.create(_identity(), occurred_at=NOW)
        assert after.identity.candidate_id == first.identity.candidate_id
        assert after.version == 1


def test_native_create_identity_conflicts(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        repo.create(_identity(), occurred_at=NOW)

        same_id_other_market = replace(_identity(), market_id="market-other")
        with pytest.raises(CandidateIdentityConflict, match="candidate_id"):
            repo.create(same_id_other_market, occurred_at=NOW)

        same_key_other_id = _identity(candidate_id="cand-other")
        with pytest.raises(CandidateIdentityConflict, match="legacy key"):
            repo.create(same_key_other_id, occurred_at=NOW)


# -- transitions: atomicity, CAS, idempotency -----------------------------


def test_transition_persists_projection_and_event_atomically(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_identity(), occurred_at=NOW)
        result = repo.apply_transition(
            candidate.identity.candidate_id,
            _command(CandidateState.T24_RESEARCH_PENDING),
        )

        stored = repo.get(candidate.identity.candidate_id)
        assert stored == result.candidate
        assert stored.version == 1
        assert stored.state is CandidateState.T24_RESEARCH_PENDING

        events = repo.events(candidate.identity.candidate_id)
        assert len(events) == 1
        assert events[0] == result.event


def test_invalid_transition_rolls_back_projection_and_events(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_identity(), occurred_at=NOW)

        with pytest.raises(InvalidCandidateTransition):
            repo.apply_transition(
                candidate.identity.candidate_id,
                _command(CandidateState.TRADE_ELIGIBLE, strategy_id="s1"),
            )

        assert repo.get(candidate.identity.candidate_id) == candidate
        assert repo.events(candidate.identity.candidate_id) == ()


def test_idempotent_replay_returns_original_result_after_advancement(
    tmp_path,
):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_identity(), occurred_at=NOW)
        first = repo.apply_transition(
            candidate.identity.candidate_id,
            _command(
                CandidateState.T24_RESEARCH_PENDING,
                idempotency_key="k1",
                step=1,
            ),
        )
        repo.apply_transition(
            candidate.identity.candidate_id,
            _command(
                CandidateState.T24_RESEARCH_VALID,
                expected_version=1,
                idempotency_key="k2",
                step=2,
            ),
        )

        # Same key, same semantic input; actor/time/attempt and the
        # now-stale expected_version all differ on retry.
        replay = repo.apply_transition(
            candidate.identity.candidate_id,
            _command(
                CandidateState.T24_RESEARCH_PENDING,
                expected_version=0,
                idempotency_key="k1",
                step=99,
                evidence_ref="artifact://step-1",
                actor="retry-worker",
                attempt=3,
            ),
        )
        assert replay.candidate.version == 1
        assert replay.candidate.state is CandidateState.T24_RESEARCH_PENDING
        assert replay.event == first.event
        assert len(repo.events(candidate.identity.candidate_id)) == 2
        assert repo.get(candidate.identity.candidate_id).version == 2


def test_same_key_different_semantic_input_conflicts(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_identity(), occurred_at=NOW)
        repo.apply_transition(
            candidate.identity.candidate_id,
            _command(
                CandidateState.T24_RESEARCH_PENDING,
                idempotency_key="k1",
            ),
        )

        with pytest.raises(
            CandidateIdempotencyConflict, match="different semantic"
        ):
            repo.apply_transition(
                candidate.identity.candidate_id,
                _command(
                    CandidateState.T24_RESEARCH_PENDING,
                    idempotency_key="k1",
                    input_fingerprint=SHA_C,
                ),
            )
        assert len(repo.events(candidate.identity.candidate_id)) == 1


def test_same_key_changed_lineage_conflicts_but_retry_metadata_replays(
    tmp_path,
):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_identity(), occurred_at=NOW)
        candidate_id = candidate.identity.candidate_id
        repo.apply_transition(
            candidate_id,
            _command(
                CandidateState.T24_RESEARCH_PENDING, idempotency_key="k1"
            ),
        )

        # Actor, time, attempt, and expected_version are retry metadata:
        # the same key re-issued with all of them different still replays
        # the originally recorded result.
        replay = repo.apply_transition(
            candidate_id,
            _command(
                CandidateState.T24_RESEARCH_PENDING,
                expected_version=0,
                idempotency_key="k1",
                step=7,
                evidence_ref="artifact://step-1",
                actor="retry-worker",
                attempt=4,
            ),
        )
        assert replay.candidate.version == 1
        assert replay.candidate.state is CandidateState.T24_RESEARCH_PENDING

        # originating_job_id and occurrence_id are lineage semantics, not
        # retry metadata: the same key re-issued from a different job or
        # occurrence conflicts exactly like changed input or evidence.
        with pytest.raises(CandidateIdempotencyConflict):
            repo.apply_transition(
                candidate_id,
                _command(
                    CandidateState.T24_RESEARCH_PENDING,
                    idempotency_key="k1",
                    job_id="job-2",
                ),
            )
        with pytest.raises(CandidateIdempotencyConflict):
            repo.apply_transition(
                candidate_id,
                _command(
                    CandidateState.T24_RESEARCH_PENDING,
                    idempotency_key="k1",
                    occurrence_id="occurrence-2",
                ),
            )
        # The conflicting replays recorded nothing.
        assert len(repo.events(candidate_id)) == 1
        assert repo.get(candidate_id).version == 1


def test_distinct_stale_command_conflicts_and_changes_nothing(tmp_path):
    path = tmp_path / "cas.db"
    store_a = CandidateStore.open(path)
    store_b = CandidateStore.open(path)
    try:
        repo_a = store_a.repository()
        repo_b = store_b.repository()
        candidate = repo_a.create(_identity(), occurred_at=NOW)

        repo_b.apply_transition(
            candidate.identity.candidate_id,
            _command(
                CandidateState.T24_RESEARCH_PENDING, idempotency_key="b1"
            ),
        )

        # A's command is distinct (new key) and stale: it must conflict
        # and leave both projection and event log unchanged.
        with pytest.raises(CandidateVersionConflict):
            repo_a.apply_transition(
                candidate.identity.candidate_id,
                _command(
                    CandidateState.T24_RESEARCH_PENDING,
                    idempotency_key="a1",
                ),
            )
        assert repo_a.get(candidate.identity.candidate_id).version == 1
        assert len(repo_a.events(candidate.identity.candidate_id)) == 1
        assert repo_b.get(candidate.identity.candidate_id).version == 1
    finally:
        store_a.close()
        store_b.close()


def test_event_rehydration_returns_every_recorded_field(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        candidate = repo.create(_identity(), occurred_at=NOW)
        candidate_id = candidate.identity.candidate_id
        expected_semantics = transition_semantic_fingerprint(
            _command(CandidateState.T24_RESEARCH_PENDING)
        )
        recorded = repo.apply_transition(
            candidate_id,
            _command(CandidateState.T24_RESEARCH_PENDING, idempotency_key="k1"),
        )
        repo.apply_transition(
            candidate_id,
            _command(
                CandidateState.T24_RESEARCH_VALID,
                expected_version=1,
                idempotency_key="k2",
                step=2,
            ),
        )

        events = repo.events(candidate_id)
        assert len(events) == 2
        first = events[0]
        assert first == recorded.event
        assert first.schema_version == 1
        assert first.prior_state is CandidateState.DISCOVERED
        assert first.result_state is CandidateState.T24_RESEARCH_PENDING
        assert first.prior_version == 0
        assert first.result_version == 1
        assert first.idempotency_key == "k1"
        assert first.input_fingerprint == SHA_A
        assert first.evidence == (
            EvidenceRef(ref="artifact://step-1", sha256=SHA_B),
        )
        assert first.occurred_at == NOW + timedelta(minutes=1)
        assert first.actor == "test-kernel"
        assert first.originating_job_id == "job-1"
        assert first.originating_attempt == 1
        assert first.occurrence_id == "occurrence-1"

        row = store.conn.execute(
            "SELECT semantic_fingerprint FROM candidate_events "
            "WHERE candidate_id = ? AND idempotency_key = ?",
            (candidate_id, "k1"),
        ).fetchone()
        assert row[0] == expected_semantics


# -- deterministic candidate ids ------------------------------------------


def test_derive_candidate_id_is_deterministic_and_collision_safe():
    first = derive_candidate_id("workflow-1", "m001")
    assert first == derive_candidate_id("workflow-1", "m001")
    assert first.startswith("cand_")
    assert len(first) == len("cand_") + 64

    # Delimiter concatenation would collide on these two keys.
    assert derive_candidate_id("a:b", "c") != derive_candidate_id("a", "b:c")
    assert derive_candidate_id("workflow-1", "m001") != derive_candidate_id(
        "workflow-2", "m001"
    )


# -- legacy import ---------------------------------------------------------


def test_resolved_legacy_import_creates_candidate_and_audit_row(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        outcome = repo.import_legacy(_export())
        assert outcome.linked
        expected_id = derive_candidate_id("workflow-1", "m001")
        assert outcome.candidate_id == expected_id

        candidate = repo.get(expected_id)
        assert candidate is not None
        assert candidate.state is CandidateState.NO_TRADE
        assert candidate.version == 7
        assert candidate.terminal_reason == TerminalReason("legacy_no_trade")
        assert repo.origin_kind(expected_id) == "legacy_import"

        rows = repo.legacy_imports(expected_id)
        assert len(rows) == 1
        assert rows[0]["source_ref"] == "export://20260902/m001"
        assert rows[0]["source_hash"] == SHA_C
        assert rows[0]["status"] == "linked"
        assert rows[0]["semantic_fingerprint"] == outcome.semantic_fingerprint
        record_json = rows[0]["record_json"]
        assert '"source_ref":"export://20260902/m001"' in record_json
        assert '"state":"no_trade"' in record_json
        assert '"version":7' in record_json


def test_exact_source_replay_is_safe(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        first = repo.import_legacy(_export())
        second = repo.import_legacy(_export())

        assert second == first
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM legacy_imports"
            ).fetchone()[0]
            == 1
        )


def test_second_export_proving_same_snapshot_links_one_candidate(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        first = repo.import_legacy(_export())
        second = repo.import_legacy(
            _export(source_ref="export://20260903/m001", source_hash=SHA_A)
        )
        assert second.linked
        assert second.candidate_id == first.candidate_id
        assert len(repo.legacy_imports(first.candidate_id)) == 2
        assert repo.get(first.candidate_id).version == 7


def test_same_source_ref_with_changed_hash_conflicts_and_quarantines(
    tmp_path,
):
    with _open(tmp_path) as store:
        repo = store.repository()
        repo.import_legacy(_export())

        changed_hash = replace(_export(), source_hash=SHA_A)
        with pytest.raises(LegacyExportConflict, match="hash"):
            repo.import_legacy(changed_hash)

        quarantined = store.conn.execute(
            "SELECT source_ref, reason FROM legacy_import_quarantine"
        ).fetchall()
        assert [(row[0], row[1]) for row in quarantined] == [
            ("export://20260902/m001", "source_hash_conflict")
        ]
        # The original import is untouched.
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM legacy_imports"
            ).fetchone()[0]
            == 1
        )


def test_same_source_ref_with_changed_semantics_conflicts(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        repo.import_legacy(_export())

        changed = replace(_export(), version=8)
        changed = replace(
            changed, snapshot_hash=legacy_semantic_fingerprint(changed)
        )
        with pytest.raises(LegacyExportConflict, match="semantic"):
            repo.import_legacy(changed)


def test_imported_trade_authority_claims_become_unresolved(tmp_path):
    for forbidden in sorted(IMPORT_FORBIDDEN_TARGET_STATES, key=str):
        with _open(tmp_path, f"forbidden-{forbidden.value}.db") as store:
            repo = store.repository()
            outcome = repo.import_legacy(
                _export(
                    state=forbidden,
                    version=6,
                    terminal_reason=None,
                    strategy_id="strategy-1",
                    approval_fingerprint=(
                        SHA_A
                        if forbidden is CandidateState.EXECUTION_PENDING
                        else None
                    ),
                )
            )
            assert not outcome.linked
            assert outcome.outcome == "legacy_unresolved"
            assert outcome.reason == "imported_trade_authority_forbidden"
            assert outcome.candidate_id is None
            assert (
                store.conn.execute(
                    "SELECT COUNT(*) FROM candidates"
                ).fetchone()[0]
                == 0
            )


def test_invalid_snapshot_hash_becomes_unresolved(tmp_path):
    with _open(tmp_path) as store:
        outcome = store.repository().import_legacy(
            _export(snapshot_hash=SHA_A)
        )
        assert not outcome.linked
        assert outcome.reason == "invalid_snapshot_hash"
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM candidates"
            ).fetchone()[0]
            == 0
        )


def test_incomplete_state_proof_becomes_unresolved(tmp_path):
    with _open(tmp_path) as store:
        # NO_TRADE without a terminal reason cannot prove its state.
        outcome = store.repository().import_legacy(
            _export(terminal_reason=None)
        )
        assert not outcome.linked
        assert outcome.reason == "invalid_state_proof"
        assert (
            store.conn.execute(
                "SELECT COUNT(*) FROM candidates"
            ).fetchone()[0]
            == 0
        )


def test_missing_or_blank_identity_imports_as_durable_invalid_identity(
    tmp_path,
):
    # None and blank are equally unprovable: each variant must stay
    # importable and land as one durable legacy_unresolved row, never
    # as an authoritative candidate.
    cases = [
        ("workflow_id", None),
        ("workflow_id", ""),
        ("workflow_id", "   "),
        ("candidate_key", None),
        ("candidate_key", ""),
        ("candidate_key", "   "),
        ("market_id", None),
        ("market_id", ""),
        ("market_id", "   "),
    ]
    for index, (field, value) in enumerate(cases):
        with _open(tmp_path, f"identity-{index}.db") as store:
            repo = store.repository()
            record = _mutated_export(**{field: value})
            outcome = repo.import_legacy(record)
            assert not outcome.linked
            assert outcome.outcome == "legacy_unresolved"
            assert outcome.reason == "invalid_identity"
            assert outcome.candidate_id is None
            assert (
                store.conn.execute(
                    "SELECT COUNT(*) FROM candidates"
                ).fetchone()[0]
                == 0
            )

            row = store.conn.execute(
                "SELECT status, reason, candidate_id FROM legacy_imports "
                "WHERE source_ref = ?",
                (record.source_ref,),
            ).fetchone()
            assert tuple(row) == (
                "legacy_unresolved",
                "invalid_identity",
                None,
            )

            # Exact replay is identical and durably one row.
            assert repo.import_legacy(record) == outcome
            assert (
                store.conn.execute(
                    "SELECT COUNT(*) FROM legacy_imports"
                ).fetchone()[0]
                == 1
            )


def test_none_or_mistyped_state_imports_as_invalid_state_proof(tmp_path):
    # A string naming a forbidden member is not that member, and an
    # unhashable value must not crash the membership test: every
    # non-enum state is simply unprovable.
    for index, state in enumerate(
        [None, "no_trade", "trade_eligible", ["trade_eligible"]]
    ):
        with _open(tmp_path, f"state-{index}.db") as store:
            outcome = store.repository().import_legacy(
                _mutated_export(state=state)
            )
            assert not outcome.linked
            assert outcome.outcome == "legacy_unresolved"
            assert outcome.reason == "invalid_state_proof"
            assert outcome.candidate_id is None
            assert (
                store.conn.execute(
                    "SELECT COUNT(*) FROM candidates"
                ).fetchone()[0]
                == 0
            )


def test_invalid_version_imports_as_invalid_state_proof(tmp_path):
    for index, version in enumerate([None, True, False, -1]):
        with _open(tmp_path, f"version-{index}.db") as store:
            outcome = store.repository().import_legacy(
                _mutated_export(version=version)
            )
            assert not outcome.linked
            assert outcome.outcome == "legacy_unresolved"
            assert outcome.reason == "invalid_state_proof"
            assert outcome.candidate_id is None
            assert (
                store.conn.execute(
                    "SELECT COUNT(*) FROM candidates"
                ).fetchone()[0]
                == 0
            )


def test_invalid_or_inverted_timestamps_import_as_invalid_state_proof(
    tmp_path,
):
    naive = datetime(2026, 9, 4, 1, 0)
    cases = [
        ("created_at", None),
        ("updated_at", None),
        ("created_at", naive),
        ("updated_at", naive),
        ("updated_at", NOW - timedelta(seconds=1)),
    ]
    for index, (field, value) in enumerate(cases):
        with _open(tmp_path, f"time-{index}.db") as store:
            outcome = store.repository().import_legacy(
                _mutated_export(**{field: value})
            )
            assert not outcome.linked
            assert outcome.outcome == "legacy_unresolved"
            assert outcome.reason == "invalid_state_proof"
            assert outcome.candidate_id is None
            assert (
                store.conn.execute(
                    "SELECT COUNT(*) FROM candidates"
                ).fetchone()[0]
                == 0
            )


def test_repository_import_classification_delegates_to_shared_proof(tmp_path):
    # The pure legacy_import validators are the single source of truth for
    # legacy identity/state proof — the same rules the compat comparison
    # (V3-01E2b) reuses — and repository import classification is exactly
    # trade authority, then the snapshot hash, then those two proofs in
    # order, so the two boundaries can never diverge again.
    identity_cases = [
        {"workflow_id": None},
        {"workflow_id": "  "},
        {"candidate_key": ""},
        {"market_id": None},
        {"market_id": "   "},
        {"event_id": 7},
    ]
    state_cases = [
        {"state": None},
        {"state": "no_trade"},
        {"version": None},
        {"version": True},
        {"created_at": datetime(2026, 9, 4, 1, 0)},
        {"updated_at": NOW - timedelta(seconds=1)},
        # NO_TRADE without a terminal reason has a superficially valid
        # shape but cannot be a Candidate snapshot.
        {"terminal_reason": None},
    ]
    with _open(tmp_path, "shared-proof.db") as store:
        repo = store.repository()
        for index, changes in enumerate(identity_cases):
            record = _mutated_export(
                source_ref=f"export://20260902/identity-{index}", **changes
            )
            assert legacy_identity_problem(record) == "invalid_identity"
            outcome = repo.import_legacy(record)
            assert not outcome.linked
            assert (outcome.outcome, outcome.reason) == (
                "legacy_unresolved",
                "invalid_identity",
            )
        for index, changes in enumerate(state_cases):
            record = _mutated_export(
                source_ref=f"export://20260902/state-{index}", **changes
            )
            assert legacy_identity_problem(record) is None
            assert legacy_state_problem(record) == "invalid_state_proof"
            outcome = repo.import_legacy(record)
            assert not outcome.linked
            assert (outcome.outcome, outcome.reason) == (
                "legacy_unresolved",
                "invalid_state_proof",
            )

        # Trade authority and the snapshot hash keep their exact
        # precedence ahead of both shared proofs: a fully proven
        # TRADE_ELIGIBLE claim is still refused first.
        authority = _export(
            source_ref="export://20260902/authority",
            state=CandidateState.TRADE_ELIGIBLE,
            terminal_reason=None,
            strategy_id="strategy-1",
        )
        assert legacy_identity_problem(authority) is None
        assert legacy_state_problem(authority) is None
        assert (
            repo.import_legacy(authority).reason
            == "imported_trade_authority_forbidden"
        )
        assert (
            repo.import_legacy(
                _export(
                    source_ref="export://20260902/tampered",
                    snapshot_hash=SHA_A,
                )
            ).reason
            == "invalid_snapshot_hash"
        )

        # A fully proven record passes both proofs and links.
        assert legacy_identity_problem(_export()) is None
        assert legacy_state_problem(_export()) is None
        assert repo.import_legacy(
            _export(source_ref="export://20260902/proven")
        ).linked


def test_unresolved_record_json_preserves_original_invalid_values(tmp_path):
    # The audit JSON records what the exporter actually sent — nulls,
    # blanks, and mistyped values included — never a repaired copy.
    naive = datetime(2026, 9, 4, 1, 0)
    cases = [
        ("workflow_id", None, '"workflow_id":null'),
        ("candidate_key", "  ", '"candidate_key":"  "'),
        ("market_id", None, '"market_id":null'),
        ("state", "trade_eligible", '"state":"trade_eligible"'),
        ("version", None, '"version":null'),
        ("version", True, '"version":true'),
        ("created_at", naive, f'"created_at":"{naive}"'),
    ]
    with _open(tmp_path) as store:
        repo = store.repository()
        for index, (field, value, fragment) in enumerate(cases):
            record = _mutated_export(
                source_ref=f"export://20260902/invalid-{index}",
                **{field: value},
            )
            assert not repo.import_legacy(record).linked
            record_json = store.conn.execute(
                "SELECT record_json FROM legacy_imports "
                "WHERE source_ref = ?",
                (record.source_ref,),
            ).fetchone()[0]
            assert fragment in record_json


def test_conflicting_lineage_becomes_unresolved_without_mutation(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        first = repo.import_legacy(_export())
        conflicting = _export(
            source_ref="export://20260903/m001",
            source_hash=SHA_A,
            version=9,
        )
        outcome = repo.import_legacy(conflicting)
        assert not outcome.linked
        assert outcome.reason == "conflicting_lineage"

        candidate = repo.get(first.candidate_id)
        assert candidate.version == 7
        assert candidate.state is CandidateState.NO_TRADE
        # The conflicting export is retained as quarantined evidence.
        unresolved = store.conn.execute(
            "SELECT status, reason FROM legacy_imports WHERE source_ref = ?",
            ("export://20260903/m001",),
        ).fetchone()
        assert unresolved[0] == "legacy_unresolved"
        assert unresolved[1] == "conflicting_lineage"


def test_native_lineage_conflict_becomes_unresolved(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        repo.create(_identity(), occurred_at=NOW)
        outcome = repo.import_legacy(_export())
        assert not outcome.linked
        assert outcome.reason == "native_lineage_conflict"
        # The native candidate is untouched.
        native = repo.get_by_legacy_key("workflow-1", "m001")
        assert native.state is CandidateState.DISCOVERED
        assert native.version == 0
        assert repo.origin_kind(native.identity.candidate_id) == "native"


def test_resolved_import_supports_financial_settlement_state(tmp_path):
    with _open(tmp_path) as store:
        repo = store.repository()
        outcome = repo.import_legacy(
            _export(
                state=CandidateState.EXECUTED,
                terminal_reason=None,
                strategy_id="strategy-1",
                approval_fingerprint=SHA_A,
            )
        )
        assert outcome.linked
        candidate = repo.get(outcome.candidate_id)
        assert candidate.state is CandidateState.EXECUTED
        assert candidate.strategy_id == "strategy-1"
        assert candidate.approval_fingerprint == SHA_A


def test_imported_lineage_permanently_forbidden_from_trade_authority(
    tmp_path,
):
    with _open(tmp_path, "imported.db") as store:
        repo = store.repository()
        outcome = repo.import_legacy(
            _export(
                state=CandidateState.T2_FINALIZED,
                version=6,
                terminal_reason=None,
            )
        )
        candidate_id = outcome.candidate_id

        # The domain edge itself is legal; the repository must still
        # refuse to grant trade authority to an imported lineage.
        with pytest.raises(ImportedCandidateTradeForbidden) as excinfo:
            repo.apply_transition(
                candidate_id,
                _command(
                    CandidateState.TRADE_ELIGIBLE,
                    expected_version=6,
                    idempotency_key="trade-1",
                    step=10,
                    strategy_id="strategy-1",
                ),
            )
        assert "native lineage" in str(excinfo.value)

        with pytest.raises(ImportedCandidateTradeForbidden):
            repo.apply_transition(
                candidate_id,
                _command(
                    CandidateState.EXECUTION_PENDING,
                    expected_version=6,
                    idempotency_key="trade-2",
                    step=10,
                    strategy_id="strategy-1",
                    approval_fingerprint=SHA_A,
                ),
            )

        # Nothing was written by the forbidden attempts.
        assert repo.events(candidate_id) == ()
        assert repo.get(candidate_id).state is CandidateState.T2_FINALIZED

        # Audit/progression is still allowed: terminal no-trade, review.
        repo.apply_transition(
            candidate_id,
            _command(
                CandidateState.NO_TRADE,
                expected_version=6,
                idempotency_key="close-1",
                step=11,
                terminal_reason=TerminalReason("legacy_progression"),
            ),
        )
        repo.apply_transition(
            candidate_id,
            _command(
                CandidateState.REVIEWED,
                expected_version=7,
                idempotency_key="review-1",
                step=12,
            ),
        )
        reviewed = repo.get(candidate_id)
        assert reviewed.state is CandidateState.REVIEWED
        assert reviewed.version == 8
        assert reviewed.terminal_reason == TerminalReason(
            "legacy_progression"
        )

        # Forbidden from every later state, forever.
        with pytest.raises(ImportedCandidateTradeForbidden):
            repo.apply_transition(
                candidate_id,
                _command(
                    CandidateState.TRADE_ELIGIBLE,
                    expected_version=8,
                    idempotency_key="trade-3",
                    step=13,
                    strategy_id="strategy-1",
                ),
            )
