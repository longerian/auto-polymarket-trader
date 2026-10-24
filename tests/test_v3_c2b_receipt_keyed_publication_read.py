"""V3-04V3f1a: the C2b receipt/output-keyed publication read
(``AgentPublicationRepository.get_by_receipt_output``).

Hermetic tmp_path coverage for the frozen Codex ADR
``docs/architecture/2026-10-24-v3-04v3f1a-c2b-receipt-keyed-publication-read-adr.md``,
following its acceptance matrix:

1. one exact ``(receipt_id, selected_output_ref)`` pair locates exactly
   one PREPARED and one COMMITTED record; the same receipt with
   multiple output refs resolves only the requested pair;
2. an absent pair, a valid foreign receipt, and a valid foreign output
   ref return no record; invalid key shapes reject with the fixed
   sanitized request error before any SQL runs;
3. a wrong root, tampered intent/receipt/commit rows, a decodable
   forged intent binding a foreign output set to a real receipt, an
   unknown record schema, duplicate matched pair rows, a missing
   receipt row, a decodable commit disagreeing with its intent, and
   injected SQL or transaction failures fail closed with the existing
   fixed classes and no value-bearing message, context, or cause;
4. one explicit ``BEGIN``/``COMMIT`` read snapshot: a concurrent
   writer committing between the lookup statements cannot produce a
   mixed PREPARED/COMMITTED view; a start/commit failure returns no
   record, leaves no transaction open, and rolls back only the
   transaction this method started;
5. read-only evidence: no database row, schema object, filesystem
   target, or output byte changes or is read; PREPARED is never
   promoted by lookup and COMMITTED asserts nothing about the target's
   present bytes;
6. existing ``publish``, ``recover``, and ``get(publication_id)``
   behavior is unchanged.

Every scene uses an explicit isolated V3 ``CandidateStore`` fixture
and a ``tmp_path`` publication root; the live V2 ``data/`` tree is
never opened, moved, or written.
"""

import json
import sqlite3
import threading
import traceback
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_v3_agent_publication import (
    OUT_1_REF,
    OUT_2_REF,
    SECRET,
    _accepted,
    _commits,
    _committed_store,
    _dump_tables,
    _InjectedError,
    _intents,
    _mutate,
    _request,
    _root,
    _scene,
)

from trader.persistence import AgentPublicationState, CandidateStore
from trader.persistence import publication_repository as publication_module
from trader.persistence.agent_publication import (
    AGENT_PUBLICATION_INTENT_SCHEMA_VERSION,
    AgentPublicationBoundSource,
    AgentPublicationIntent,
    decode_publication_intent,
    derive_agent_publication_id,
    derive_publication_target_identity,
    derive_publication_temp_paths,
    encode_publication_intent_payload,
    publication_intent_semantic_fingerprint,
)
from trader.persistence.errors import (
    AgentPublicationConflict,
    AgentPublicationCorruption,
    AgentPublicationReason,
    AgentPublicationRejection,
    AgentPublicationStage,
    AgentPublicationStoreError,
)
from trader.persistence.serialization import format_utc

_DURABLE_TABLES = (
    "agent_acceptance_receipts",
    "agent_publication_intents",
    "agent_publication_commits",
)


def _prepared_intent_id(store: CandidateStore, root: Path, receipt_id: str) -> str:
    """Leave one durable PREPARED intent for output-2 and return its id.

    The publication attempt is stopped after the prepare transaction
    commits, so the immutable intent row exists, no commit row does,
    and no target was ever created — exactly the durable PREPARED
    state the lookup must reconstruct from rows alone.
    """

    repo = store.publication_repository(root)

    def stopping_attempt(intent, loaded_receipt):
        raise _InjectedError(f"attempt stopped {SECRET}")

    repo._attempt_publication = stopping_attempt
    with pytest.raises(AgentPublicationStoreError):
        repo.publish(_request(receipt_id))
    row = store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
    assert row is not None
    return decode_publication_intent(row).publication_id


# ---------------------------------------------------------------------- --
# Matrix 1/2: exact-pair location, multiple refs, absent and foreign keys.
# ---------------------------------------------------------------------- --


def test_exact_pair_returns_one_prepared_then_one_committed_record(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="exact.db")
    with CandidateStore.open(path) as store:
        prepared_id = _prepared_intent_id(store, root, receipt.receipt_id)
        reader = store.publication_repository(root)
        prepared = reader.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert prepared is not None
        assert prepared.publication_id == prepared_id
        assert prepared.state is AgentPublicationState.PREPARED
        assert prepared.commit is None
        assert prepared.intent.receipt_id == receipt.receipt_id
        assert prepared.intent.selected_output_ref == OUT_2_REF
        # PREPARED is never promoted by the lookup.
        assert _commits(store) == []
        # Completing the publication makes the same pair COMMITTED.
        committed_by_recover = reader.recover(prepared_id)
        assert committed_by_recover.state is AgentPublicationState.COMMITTED
        committed = reader.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert committed is not None
        assert committed.state is AgentPublicationState.COMMITTED
        assert committed.publication_id == prepared_id
        assert committed.commit is not None
        assert committed == committed_by_recover
        assert committed == reader.get(prepared_id)


def test_same_receipt_with_multiple_refs_resolves_only_the_requested_pair(
    tmp_path,
):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="multi.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        second = repo.publish(
            _request(
                receipt.receipt_id,
                idempotency_key="pub-2",
                selected_output_ref=OUT_1_REF,
                target_path="published/run-42/out-1.json",
            )
        )
        first = repo.publish(_request(receipt.receipt_id))
        by_output_2 = repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        by_output_1 = repo.get_by_receipt_output(receipt.receipt_id, OUT_1_REF)
        assert by_output_2 == first
        assert by_output_1 == second
        assert by_output_2.publication_id != by_output_1.publication_id
        assert by_output_2.intent.selected_output_ref == OUT_2_REF
        assert by_output_1.intent.selected_output_ref == OUT_1_REF
        assert by_output_2.intent.target_path != by_output_1.intent.target_path


def test_absent_pair_foreign_receipt_and_foreign_ref_return_no_record(tmp_path):
    root = _root(tmp_path)
    path = tmp_path / "absent.db"
    scene = _scene()
    with CandidateStore.open(path) as store:
        receipt = store.acceptance_repository().accept("key-1", _accepted(scene))
        other = store.acceptance_repository().accept(
            "key-2", _accepted(_scene(task_id="task-2"))
        )
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        # The receipt's other, never-published output ref.
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_1_REF) is None
        # A genuine committed receipt with no publication at all.
        assert repo.get_by_receipt_output(other.receipt_id, OUT_2_REF) is None
        # Well-formed identifiers no committed row carries.
        assert repo.get_by_receipt_output("agrec_" + "9" * 64, OUT_2_REF) is None
        assert repo.get_by_receipt_output(receipt.receipt_id, "run-42-output-9") is None
        # A full-length but unclaimed ref shape is absence, not error.
        assert repo.get_by_receipt_output(receipt.receipt_id, "r" * 256) is None
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == (published)


# ---------------------------------------------------------------------- --
# Matrix 2: malformed keys reject before any SQL.
# ---------------------------------------------------------------------- --


def test_invalid_key_shapes_reject_before_any_sql(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="shapes.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        statements: list[str] = []
        store.conn.set_trace_callback(statements.append)
        try:
            for bad_receipt_id in (
                "",
                "agrec_" + "0" * 63,
                "agrec_" + "0" * 65,
                "agrec_" + "g" * 64,
                "AGREC_" + "0" * 64,
                "agpub_" + "0" * 64,
                5,
                None,
            ):
                with pytest.raises(AgentPublicationRejection) as excinfo:
                    repo.get_by_receipt_output(bad_receipt_id, OUT_2_REF)
                assert excinfo.value.reason is AgentPublicationReason.REQUEST, repr(
                    bad_receipt_id
                )
                assert excinfo.value.stage is AgentPublicationStage.REQUEST
            for bad_ref in ("", "x" * 257, "run\x1foutput", "run\x7foutput", 7, None):
                with pytest.raises(AgentPublicationRejection) as excinfo:
                    repo.get_by_receipt_output(receipt.receipt_id, bad_ref)
                assert excinfo.value.reason is AgentPublicationReason.REQUEST
                assert excinfo.value.stage is AgentPublicationStage.REQUEST
        finally:
            store.conn.set_trace_callback(None)
        assert statements == []
        assert not store.conn.in_transaction
        # A well-formed absent key still reads and returns no record.
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_1_REF) is None


# ---------------------------------------------------------------------- --
# Matrix 3: wrong root, tampered rows, unknown schema, duplicates.
# ---------------------------------------------------------------------- --


def test_wrong_root_fails_closed_with_the_existing_root_conflict(tmp_path):
    root = _root(tmp_path, name="root-a")
    other = _root(tmp_path, name="root-b")
    path, receipt, scene = _committed_store(tmp_path, name="roots.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        foreign = store.publication_repository(other)
        with pytest.raises(AgentPublicationConflict) as excinfo:
            foreign.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.reason is AgentPublicationReason.ROOT
        assert excinfo.value.stage is AgentPublicationStage.LOOKUP
        assert excinfo.value.__cause__ is None
        assert not store.conn.in_transaction
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == (published)


def _rewrite_payload(path: Path, table: str, mutation) -> None:
    """Rewrite the one row's canonical payload consistently in place."""
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(f"SELECT payload_json FROM {table}").fetchone()
        payload = json.loads(row[0])
        mutation(payload)
        text = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        conn.execute(f"UPDATE {table} SET payload_json = ?", (text,))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE agent_publication_intents SET payload_json = 'not json'",
        "UPDATE agent_publication_intents SET receipt_fingerprint = '" + "e" * 64 + "'",
    ],
)
def test_tampered_intent_rows_fail_closed(tmp_path, statement):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="tamper-intent.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))
    _mutate(path, statement)
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.__cause__ is None
        assert not store.conn.in_transaction
    finally:
        store.close()


def test_unknown_intent_record_schema_fails_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="schema.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))

    def unknown_schema(payload):
        payload["$schema"] = "v3.agent-publication.intent.v2"

    _rewrite_payload(path, "agent_publication_intents", unknown_schema)
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert SECRET not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
    finally:
        store.close()


def test_tampered_receipt_fails_closed_through_the_c2a_decoder(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="tamper-receipt.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))
    _mutate(
        path,
        "UPDATE agent_acceptance_receipts SET semantic_fingerprint = '"
        + "e" * 64
        + "'",
    )
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        # The C2a decoder's own fixed corruption is re-classified onto
        # the closed C2b error taxonomy: the receipt-flavored C2b
        # corruption surfaces, never a foreign exception class, and no
        # value, cause, or context rides the rendered traceback.
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.reason is AgentPublicationReason.RECEIPT
        assert excinfo.value.stage is AgentPublicationStage.RECEIPT
        assert str(excinfo.value) == AgentPublicationCorruption.CORRUPTION_TEXT
        rendered = "\n".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert SECRET not in str(excinfo.value)
        assert SECRET not in repr(excinfo.value)
        assert SECRET not in rendered
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None or excinfo.value.__suppress_context__
        assert not store.conn.in_transaction
    finally:
        store.close()


def test_forged_decodable_intent_binding_a_foreign_output_fails_closed(tmp_path):
    """A canonical intent whose source set the receipt never held.

    The forged row is decodable everywhere the strict codec looks: the
    payload re-encodes canonically, the semantic fingerprint and the
    derived publication id are coherently recomputed over the forged
    semantics, every duplicated column agrees, and it carries the real
    receipt id/fingerprint plus the real root binding. Only its bound
    source set names an output the receipt never had — exact
    receipt/output semantics refuse the pair, and nothing is adopted,
    changed, or echoed.
    """

    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="forged.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        real = published.intent
        foreign_ref = "run-42-output-forged"
        foreign_sha = "f" * 64
        sources = (
            AgentPublicationBoundSource(
                foreign_ref, foreign_sha, "staging/run-42/forged.json"
            ),
        )
        fingerprint = publication_intent_semantic_fingerprint(
            receipt_id=receipt.receipt_id,
            receipt_fingerprint=receipt.semantic_fingerprint,
            sources=sources,
            selected_index=0,
            selected_output_ref=foreign_ref,
            selected_output_sha256=foreign_sha,
            root_identity=real.root_identity,
            root_device=real.root_device,
            root_inode=real.root_inode,
            target_path="published/run-42/forged.json",
        )
        publication_id = derive_agent_publication_id("forged-key-1", fingerprint)
        nonce = "1" * 32
        marker_path, snapshot_path = derive_publication_temp_paths(
            publication_id, nonce
        )
        forged = AgentPublicationIntent(
            intent_schema_version=AGENT_PUBLICATION_INTENT_SCHEMA_VERSION,
            publication_id=publication_id,
            idempotency_key="forged-key-1",
            semantic_fingerprint=fingerprint,
            receipt_id=receipt.receipt_id,
            receipt_fingerprint=receipt.semantic_fingerprint,
            sources=sources,
            selected_index=0,
            selected_output_ref=foreign_ref,
            selected_output_sha256=foreign_sha,
            root_identity=real.root_identity,
            resolved_root=real.resolved_root,
            root_device=real.root_device,
            root_inode=real.root_inode,
            target_path="published/run-42/forged.json",
            marker_path=marker_path,
            snapshot_path=snapshot_path,
            nonce=nonce,
            prepared_at=datetime(2026, 10, 24, 12, 0, tzinfo=UTC),
        )
        # Constructing the value is itself the decodability proof:
        # every derivation and cross-field rule of the strict codec
        # holds for the forged semantics.
        before = _dump_tables(path, _DURABLE_TABLES)
        conn = sqlite3.connect(str(path))
        try:
            conn.execute(
                """
                INSERT INTO agent_publication_intents (
                  publication_id, idempotency_key, semantic_fingerprint,
                  receipt_id, receipt_fingerprint, intent_schema_version,
                  selected_output_ref, selected_output_sha256, root_identity,
                  resolved_root, root_device, root_inode, target_identity,
                  nonce, prepared_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    forged.publication_id,
                    forged.idempotency_key,
                    forged.semantic_fingerprint,
                    forged.receipt_id,
                    forged.receipt_fingerprint,
                    forged.intent_schema_version,
                    forged.selected_output_ref,
                    forged.selected_output_sha256,
                    forged.root_identity,
                    forged.resolved_root,
                    format(forged.root_device, "x"),
                    format(forged.root_inode, "x"),
                    derive_publication_target_identity(
                        forged.root_identity, forged.target_path
                    ),
                    forged.nonce,
                    format_utc(forged.prepared_at),
                    encode_publication_intent_payload(forged),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, foreign_ref)
        assert excinfo.value.reason is AgentPublicationReason.RECEIPT
        assert excinfo.value.stage is AgentPublicationStage.RECEIPT
        assert str(excinfo.value) == AgentPublicationCorruption.CORRUPTION_TEXT
        rendered = "\n".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert SECRET not in str(excinfo.value)
        assert SECRET not in repr(excinfo.value)
        assert SECRET not in rendered
        assert excinfo.value.__cause__ is None
        # The refusal is observation only: the genuine pair keeps its
        # record, the forged row stays exactly as inserted, and no
        # transaction is left open.
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == published
        after = _dump_tables(path, _DURABLE_TABLES)
        assert after["agent_acceptance_receipts"] == before["agent_acceptance_receipts"]
        assert after["agent_publication_commits"] == before["agent_publication_commits"]
        intents_before = before["agent_publication_intents"]
        assert after["agent_publication_intents"][: len(intents_before)] == (
            intents_before
        )
        assert len(after["agent_publication_intents"]) == len(intents_before) + 1
        assert not store.conn.in_transaction
    finally:
        store.close()


def test_missing_receipt_row_fails_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="gone-receipt.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))
    # A raw connection carries no foreign_keys enforcement, so the
    # corrupt fixture the schema's foreign key should make impossible
    # is still constructible here.
    _mutate(path, "DELETE FROM agent_acceptance_receipts")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.reason is AgentPublicationReason.RECEIPT
        assert excinfo.value.stage is AgentPublicationStage.RECEIPT
        assert excinfo.value.__cause__ is None
        assert not store.conn.in_transaction
    finally:
        store.close()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE agent_publication_commits SET target_bytes = target_bytes + 1",
        "UPDATE agent_publication_commits SET selected_output_sha256 = '"
        + "e" * 64
        + "'",
    ],
)
def test_tampered_commit_rows_fail_closed(tmp_path, statement):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="tamper-commit.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))
    _mutate(path, statement)
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.__cause__ is None
        assert not store.conn.in_transaction
    finally:
        store.close()


def test_decodable_commit_disagreeing_with_its_intent_fails_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-commit.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))

    def swapped_fingerprint(payload):
        payload["receipt_fingerprint"] = "e" * 64
        # The duplicated column must agree for the row to still decode.

    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT payload_json FROM agent_publication_commits"
        ).fetchone()
        payload = json.loads(row[0])
        swapped_fingerprint(payload)
        text = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        conn.execute(
            "UPDATE agent_publication_commits SET payload_json = ?, "
            "receipt_fingerprint = ?",
            (text, payload["receipt_fingerprint"]),
        )
        conn.commit()
    finally:
        conn.close()
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert SECRET not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        # The fail-closed read changed nothing; the corrupt row stays.
        assert len(_commits(store)) == 1
        assert not store.conn.in_transaction
    finally:
        store.close()


class _DuplicatedRows:
    """A fetchall-only result holding the doubled matched rows."""

    def __init__(self, rows: list) -> None:
        self._rows = rows

    def fetchall(self) -> list:
        return list(self._rows)


class _DuplicatingPairConnection:
    """Delegating wrapper doubling the matched pair-select rows.

    Stands in for the duplicate/corrupt fixture the schema's unique
    ``(receipt_id, selected_output_ref)`` edge can never actually hold.
    """

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        result = self._conn.execute(statement, *args)
        if (
            "FROM agent_publication_intents" in statement
            and "WHERE receipt_id" in statement
        ):
            rows = result.fetchall()
            if rows:
                return _DuplicatedRows(rows + rows)
        return result

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_duplicate_matched_pair_rows_fail_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="dup.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        repo._conn = _DuplicatingPairConnection(store.conn)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert SECRET not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        repo._conn = store.conn
        assert not store.conn.in_transaction
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == (published)
    finally:
        store.close()


# ---------------------------------------------------------------------- --
# Matrix 3/4: injected SQL and transaction failures.
# ---------------------------------------------------------------------- --


class _RefusingConnection:
    """Delegating wrapper failing one exact statement."""

    def __init__(self, conn, refused: str) -> None:
        self._conn = conn
        self._refused = refused

    def execute(self, statement: str, *args):
        if statement.strip().upper() == self._refused:
            raise RuntimeError(f"refused {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


class _FailingReceiptSelectConnection:
    """Delegating wrapper failing the in-snapshot receipt select."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        if "FROM agent_acceptance_receipts" in statement:
            raise RuntimeError(f"receipt select {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_injected_sql_failure_inside_the_snapshot_fails_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="sqlfail.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        repo._conn = _FailingReceiptSelectConnection(store.conn)
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.stage is AgentPublicationStage.LOOKUP
        assert SECRET not in str(excinfo.value)
        assert SECRET not in repr(excinfo.value)
        assert excinfo.value.__cause__ is None
        repo._conn = store.conn
        assert not store.conn.in_transaction
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == (published)
    finally:
        store.close()


def test_start_failure_preserves_a_foreign_open_transaction(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="txstart.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        # A foreign transaction already owns the connection: the read
        # must fail closed without rolling back someone else's work.
        store.conn.execute("BEGIN")
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.stage is AgentPublicationStage.LOOKUP
        assert excinfo.value.__cause__ is None
        assert store.conn.in_transaction
        store.conn.execute("ROLLBACK")
        # An injected begin failure behaves identically.
        repo._conn = _RefusingConnection(store.conn, "BEGIN")
        with pytest.raises(AgentPublicationStoreError):
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        repo._conn = store.conn
        assert not store.conn.in_transaction
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == (published)
    finally:
        store.close()


def test_commit_failure_returns_no_record_and_rolls_back(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="txcommit.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        before = _dump_tables(path, _DURABLE_TABLES)
        repo._conn = _RefusingConnection(store.conn, "COMMIT")
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert excinfo.value.stage is AgentPublicationStage.LOOKUP
        assert SECRET not in str(excinfo.value)
        assert SECRET not in repr(excinfo.value)
        assert excinfo.value.__cause__ is None
        repo._conn = store.conn
        # The method's own read transaction was rolled back, not left
        # open, and nothing durable changed.
        assert not store.conn.in_transaction
        assert _dump_tables(path, _DURABLE_TABLES) == before
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == (published)
    finally:
        store.close()


# ---------------------------------------------------------------------- --
# Matrix 4: one snapshot against a concurrent writer.
# ---------------------------------------------------------------------- --


class _PausingCommitSelectConnection:
    """Delegating wrapper parking the read snapshot mid-lookup.

    When the commit-table select is requested, the wrapper announces
    the pause and waits until the concurrent writer has inserted its
    commit row, then delegates: the lookup's remaining statements run
    while the writer's commit is in flight.
    """

    def __init__(self, conn, paused, gate, overlapped) -> None:
        self._conn = conn
        self._paused = paused
        self._gate = gate
        self._overlapped = overlapped

    def execute(self, statement: str, *args):
        if "FROM agent_publication_commits" in statement:
            self._paused.set()
            if not self._gate.wait(timeout=30):
                raise AssertionError(
                    "the concurrent writer never inserted its commit row"
                )
            self._overlapped.set()
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_concurrent_commit_between_statements_yields_one_consistent_view(
    tmp_path,
):
    root = _root(tmp_path, name="race-root")
    path, receipt, scene = _committed_store(tmp_path, name="race-read.db")
    with CandidateStore.open(path) as store:
        prepared_id = _prepared_intent_id(store, root, receipt.receipt_id)

    reader_paused = threading.Event()
    writer_inserted = threading.Event()
    overlap_proven = threading.Event()
    writer_result: dict[str, object] = {}

    def writer() -> None:
        store = CandidateStore.open(path)
        try:
            if not reader_paused.wait(timeout=30):
                raise AssertionError("the reader never paused mid-lookup")

            def on_statement(statement: str) -> None:
                # The insert statement is spelled multi-line: match on
                # the stripped spelling, never the first raw line.
                if (
                    statement.strip()
                    .upper()
                    .startswith("INSERT INTO AGENT_PUBLICATION_COMMITS")
                ):
                    writer_inserted.set()

            store.conn.set_trace_callback(on_statement)
            try:
                writer_result["record"] = store.publication_repository(root).recover(
                    prepared_id
                )
            finally:
                store.conn.set_trace_callback(None)
        except BaseException as error:  # noqa: BLE001
            writer_result["error"] = error
        finally:
            store.close()

    reader_store = CandidateStore.open(path)
    try:
        reader_repo = reader_store.publication_repository(root)
        reader_repo._conn = _PausingCommitSelectConnection(
            reader_store.conn, reader_paused, writer_inserted, overlap_proven
        )
        thread = threading.Thread(target=writer, name="recover-writer", daemon=True)
        thread.start()
        record = reader_repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        thread.join(timeout=60)
        assert not thread.is_alive()
        assert not reader_store.conn.in_transaction
    finally:
        reader_store.close()
    assert overlap_proven.is_set()
    assert "error" not in writer_result, repr(writer_result.get("error"))
    assert writer_result["record"].state is AgentPublicationState.COMMITTED
    # One snapshot, one internally consistent state: the reader held
    # the PREPARED view it started with — never a mixed record whose
    # intent says PREPARED but whose commit row leaked in, or vice
    # versa.
    assert record.publication_id == prepared_id
    assert record.state is AgentPublicationState.PREPARED
    assert record.commit is None
    with CandidateStore.open(path) as store:
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 1
        fresh = store.publication_repository(root).get_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        )
    assert fresh.state is AgentPublicationState.COMMITTED
    assert fresh.commit is not None


# ---------------------------------------------------------------------- --
# Matrix 5: read-only evidence.
# ---------------------------------------------------------------------- --


def _master_objects(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
            )
        ]
    finally:
        conn.close()


def test_lookup_runs_only_the_fixed_read_statements_and_changes_nothing(
    tmp_path,
):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="readonly.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        rows_before = _dump_tables(path, _DURABLE_TABLES)
        master_before = _master_objects(path)
        statements: list[str] = []
        assert not store.conn.in_transaction
        store.conn.set_trace_callback(statements.append)
        try:
            record = repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
            absent = repo.get_by_receipt_output(receipt.receipt_id, OUT_1_REF)
        finally:
            store.conn.set_trace_callback(None)
        assert record == published
        assert absent is None
        assert not store.conn.in_transaction
        # Exactly the fixed read protocol, one scoped snapshot per
        # lookup: BEGIN, the pair select, then — only for a present
        # pair — the receipt select and the commit select, and one
        # COMMIT; the absent pair needs only the pair select inside
        # its own BEGIN/COMMIT snapshot.
        assert len(statements) == 8
        present = statements[:5]
        empty = statements[5:]
        assert present[0].strip() == "BEGIN"
        assert present[1].startswith("SELECT * FROM agent_publication_intents")
        assert present[2].startswith("SELECT * FROM agent_acceptance_receipts")
        assert present[3].startswith("SELECT * FROM agent_publication_commits")
        assert present[4].strip() == "COMMIT"
        assert empty[0].strip() == "BEGIN"
        assert empty[1].startswith("SELECT * FROM agent_publication_intents")
        assert empty[2].strip() == "COMMIT"
        for statement in statements:
            upper = statement.upper()
            for verb in (
                "INSERT",
                "UPDATE",
                "DELETE",
                "CREATE",
                "DROP",
                "ALTER",
                "PRAGMA",
                "ATTACH",
                "DETACH",
                "VACUUM",
                "REPLACE INTO",
            ):
                assert verb not in upper, (verb, statement)
        # Durable rows and schema objects are byte-identical.
        assert _dump_tables(path, _DURABLE_TABLES) == rows_before
        assert _master_objects(path) == master_before
        assert len(_commits(store)) == 1


def test_lookup_touches_no_filesystem_and_reads_no_output_bytes(tmp_path, monkeypatch):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="noio.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        # The PREPARED pair is output-2; output-1 publishes COMMITTED.
        prepared_id = _prepared_intent_id(store, root, receipt.receipt_id)
        committed = repo.publish(
            _request(
                receipt.receipt_id,
                idempotency_key="pub-2",
                selected_output_ref=OUT_1_REF,
                target_path="published/run-42/out-1.json",
            )
        )
        # Remove every byte the protocol could otherwise read: staged
        # sources and both targets alike.
        (root / "staging" / "run-42" / "out-1.json").unlink()
        (root / "staging" / "run-42" / "out-2.json").unlink()
        (root / "published" / "run-42" / "out-1.json").unlink()
        (root / "published" / "run-42" / "out-2.json").unlink(missing_ok=True)

        def poisoned(name):
            def fail(*args, **kwargs):
                raise AssertionError(
                    f"the lookup must not touch the filesystem via os.{name}"
                )

            return fail

        for name in (
            "open",
            "lstat",
            "stat",
            "read",
            "link",
            "unlink",
            "fsync",
            "write",
        ):
            monkeypatch.setattr(publication_module.os, name, poisoned(name))
        prepared = repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert prepared is not None
        assert prepared.publication_id == prepared_id
        assert prepared.state is AgentPublicationState.PREPARED
        # COMMITTED asserts nothing about the target's present contents:
        # the durable record still returns with its commit evidence.
        still = repo.get_by_receipt_output(receipt.receipt_id, OUT_1_REF)
        assert still == committed
        assert still.commit is not None
        monkeypatch.undo()
        # recover(), unchanged, still re-verifies the current target.
        with pytest.raises(AgentPublicationCorruption):
            repo.recover(committed.publication_id)
    finally:
        store.close()


# ---------------------------------------------------------------------- --
# Matrix 3: the value-free error surface.
# ---------------------------------------------------------------------- --


def test_error_surface_is_value_free_with_no_cause_or_context(tmp_path):
    root_a = _root(tmp_path, name="surface-a")
    root_b = _root(tmp_path, name="surface-b")
    path, receipt, scene = _committed_store(tmp_path, name="surface.db")
    store = CandidateStore.open(path)
    failures: list[BaseException] = []
    try:
        repo = store.publication_repository(root_a)
        repo.publish(_request(receipt.receipt_id))
        with pytest.raises(AgentPublicationRejection) as rejected:
            repo.get_by_receipt_output(receipt.receipt_id, "x" * 257)
        failures.append(rejected.value)
        repo._conn = _RefusingConnection(store.conn, "COMMIT")
        with pytest.raises(AgentPublicationStoreError) as store_error:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        failures.append(store_error.value)
        repo._conn = store.conn
        foreign = store.publication_repository(root_b)
        with pytest.raises(AgentPublicationConflict) as conflict:
            foreign.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        failures.append(conflict.value)
        _mutate(
            path,
            "UPDATE agent_publication_intents SET payload_json = 'not json'",
        )
        with pytest.raises(AgentPublicationCorruption) as corrupt:
            repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        failures.append(corrupt.value)
        # The failures were observations only: the commit evidence row
        # is intact and no transaction was left open.
        assert not store.conn.in_transaction
        assert len(_commits(store)) == 1
    finally:
        store.close()
    fixed_texts = {
        AgentPublicationRejection.REJECTION_TEXT,
        AgentPublicationCorruption.CORRUPTION_TEXT,
        AgentPublicationStoreError.STORE_TEXT,
        AgentPublicationConflict.CONFLICT_TEXT,
    }
    for error in failures:
        rendered = "\n".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )
        assert str(error) in fixed_texts
        assert SECRET not in str(error)
        assert SECRET not in repr(error)
        assert SECRET not in rendered
        assert error.__cause__ is None
    assert {type(error) for error in failures} == {
        AgentPublicationRejection,
        AgentPublicationCorruption,
        AgentPublicationStoreError,
        AgentPublicationConflict,
    }


# ---------------------------------------------------------------------- --
# Matrix 6: publish, recover, and get stay unchanged.
# ---------------------------------------------------------------------- --


def test_publish_recover_and_get_behavior_is_unchanged(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="legacy.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        first = repo.publish(_request(receipt.receipt_id))
        assert repo.publish(_request(receipt.receipt_id)) == first
        assert repo.get(first.publication_id) == first
        assert repo.recover(first.publication_id) == first
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == first
        assert repo.recover("agpub_" + "1" * 64) is None
        assert repo.get("agpub_" + "1" * 64) is None
        # recover() still re-verifies the current target bytes; the
        # receipt/output lookup stays a pure durable-record read.
        target = root / "published" / "run-42" / "out-2.json"
        target.write_bytes(b"tampered")
        with pytest.raises(AgentPublicationCorruption):
            repo.recover(first.publication_id)
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == first
