"""V3-04V3f1b2: the C2b current-target read-only inspection
(``AgentPublicationRepository.inspect_current_target_by_receipt_output``).

Hermetic tmp_path coverage for the frozen Codex ADR
``docs/architecture/2026-10-24-v3-04v3f1b2-c2b-current-target-inspection-adr.md``,
following its acceptance matrix:

1. exact receipt/output selection: a genuine matching COMMITTED record
   with an unchanged target returns ``True``; an absent pair, a
   PREPARED record, foreign receipt/ref keys, and a root mismatch
   return ``False`` and never ``True``;
2. the strict receipt, intent/root binding, and commit reconstruction
   happen entirely inside the reused f1a one-snapshot read, that
   snapshot is closed before any filesystem operation, no write,
   recovery, publication, cleanup, or output materialization occurs,
   and deterministic interleavings document that the database and the
   later filesystem observations are non-atomic in both directions;
3. root replacement, target/parent swap, symlink substitution,
   same-byte different-inode replacement, foreign hardlink, a missing
   or corrupted target, read/IO failure, and any ambiguous identity
   return ``False``, while the legitimate stable hardlink state of the
   committed inode stays ``True``;
4. the read bound is exactly the decoded commit's ``target_bytes``:
   the cumulative requested and read bytes never exceed it, an
   already wrong-sized target is rejected before a single byte is
   read, and growth, shrink, or mutation during the read returns
   ``False``;
5. every non-positive outcome is the fixed boolean ``False`` alone —
   no path, id, ref, hash, byte count, exception detail, cause,
   context, or log record ever accompanies it;
6. the existing ``publish``, ``recover``, ``get``, and
   ``get_by_receipt_output`` contracts and fixed error behavior are
   unchanged.

Every scene uses an explicit isolated V3 ``CandidateStore`` fixture
and a ``tmp_path`` publication root; the live V2 ``data/`` tree is
never opened, moved, or written.
"""

import logging
import os
import sqlite3
from pathlib import Path

import pytest
from test_v3_agent_publication import (
    OUT_1_BYTES,
    OUT_1_REF,
    OUT_2_BYTES,
    OUT_2_REF,
    SECRET,
    _commits,
    _committed_store,
    _dump_tables,
    _InjectedError,
    _intents,
    _mutate,
    _request,
    _require_symlink_capability,
    _root,
    _tmp_names,
)

from trader.persistence import AgentPublicationState, CandidateStore
from trader.persistence import publication_repository as publication_module
from trader.persistence.agent_publication import decode_publication_intent
from trader.persistence.errors import (
    AgentPublicationConflict,
    AgentPublicationCorruption,
    AgentPublicationRejection,
    AgentPublicationStoreError,
)

_DURABLE_TABLES = (
    "agent_acceptance_receipts",
    "agent_publication_intents",
    "agent_publication_commits",
)

#: Same length as ``OUT_2_BYTES`` with different content: only the
#: digest proof can refuse it.
_FOREIGN_SAME_LENGTH = b'{"subject_id":"cand-9","ranking":{"home":3}}'


def _target(root: Path) -> Path:
    return root / "published" / "run-42" / "out-2.json"


def _prepared_intent_id(store: CandidateStore, root: Path, receipt_id: str) -> str:
    """Leave one durable PREPARED intent for output-2 and return its id."""

    repo = store.publication_repository(root)

    def stopping_attempt(intent, loaded_receipt):
        raise _InjectedError(f"attempt stopped {SECRET}")

    repo._attempt_publication = stopping_attempt
    with pytest.raises(AgentPublicationStoreError):
        repo.publish(_request(receipt_id))
    row = store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
    assert row is not None
    return decode_publication_intent(row).publication_id


def _published(tmp_path: Path, *, name: str = "inspect.db", key: str = "key-1"):
    """One committed publication and its exact observation inputs."""

    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name=name, key=key)
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    return root, path, receipt, record


class _AfterSnapshotConnection:
    """Delegating wrapper running one action after the read COMMIT.

    The action fires exactly once, after the delegated ``COMMIT`` has
    closed the lookup's read snapshot and before control returns to
    the lookup — the deterministic interleaving point between the
    database observation and every later filesystem fact.
    """

    def __init__(self, conn, action) -> None:
        self._conn = conn
        self._action = action
        self.fired = False

    def execute(self, statement: str, *args):
        result = self._conn.execute(statement, *args)
        if statement.strip().upper() == "COMMIT" and not self.fired:
            self.fired = True
            self._action()
        return result

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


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


class _DuplicatedRows:
    def __init__(self, rows: list) -> None:
        self._rows = rows

    def fetchall(self) -> list:
        return list(self._rows)


class _DuplicatingPairConnection:
    """Delegating wrapper doubling the matched pair-select rows."""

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


# ---------------------------------------------------------------------- --
# Matrix 1: exact selection — True only for the genuine committed pair.
# ---------------------------------------------------------------------- --


def test_exact_committed_pair_with_unchanged_target_is_true(tmp_path):
    root, path, receipt, record = _published(tmp_path, name="exact-true.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        before_rows = _dump_tables(path, _DURABLE_TABLES)
        before_tmp = _tmp_names(root)
        before_target = _target(root).read_bytes()
        # The one fixed positive observation, stable across repeats.
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        # The observation changed nothing anywhere.
        assert _dump_tables(path, _DURABLE_TABLES) == before_rows
        assert _tmp_names(root) == before_tmp
        assert _target(root).read_bytes() == before_target
        # The same receipt's never-published output ref is absent.
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_1_REF
        ) is False
        # A foreign receipt with no publication at all.
        assert repo.inspect_current_target_by_receipt_output(
            "agrec_" + "9" * 64, OUT_2_REF
        ) is False
        # The durable record read is untouched and still exact.
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record


def test_absent_and_prepared_pairs_are_false_without_filesystem_work(
    tmp_path, monkeypatch
):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="no-fs.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        _prepared_intent_id(store, root, receipt.receipt_id)
        assert repo.get_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ).state is AgentPublicationState.PREPARED

        def poisoned(name):
            def fail(*args, **kwargs):
                raise AssertionError(
                    f"the observation must not touch the filesystem via os.{name}"
                )

            return fail

        for name in ("open", "lstat", "stat", "read", "link", "unlink", "fsync"):
            monkeypatch.setattr(publication_module.os, name, poisoned(name))
        # A PREPARED pair and absent pairs never reach the filesystem.
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_1_REF
        ) is False
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, "run-42-output-9"
        ) is False
        monkeypatch.undo()
        assert len(_intents(store)) == 1
        assert _commits(store) == []
    finally:
        store.close()


# ---------------------------------------------------------------------- --
# Matrix 2: one closed snapshot, then — only for COMMITTED — the
# filesystem proof; deterministic DB/FS non-atomicity.
# ---------------------------------------------------------------------- --


def test_snapshot_is_closed_before_any_filesystem_operation(tmp_path, monkeypatch):
    root, path, receipt, record = _published(tmp_path, name="ordering.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        before_rows = _dump_tables(path, _DURABLE_TABLES)
        events: list[tuple[str, str]] = []
        store.conn.set_trace_callback(
            lambda statement: events.append(("sql", statement))
        )
        original_open = publication_module.os.open
        original_lstat = publication_module.os.lstat

        def recording_open(*args, **kwargs):
            events.append(("fs", "open"))
            return original_open(*args, **kwargs)

        def recording_lstat(*args, **kwargs):
            events.append(("fs", "lstat"))
            return original_lstat(*args, **kwargs)

        monkeypatch.setattr(publication_module.os, "open", recording_open)
        monkeypatch.setattr(publication_module.os, "lstat", recording_lstat)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        monkeypatch.undo()
        store.conn.set_trace_callback(None)
        statements = [text for kind, text in events if kind == "sql"]
        # Exactly the f1a read protocol, nothing added: BEGIN, the pair
        # select, the receipt select, the commit select, COMMIT.
        assert len(statements) == 5
        assert statements[0].strip() == "BEGIN"
        assert statements[1].startswith("SELECT * FROM agent_publication_intents")
        assert statements[2].startswith("SELECT * FROM agent_acceptance_receipts")
        assert statements[3].startswith("SELECT * FROM agent_publication_commits")
        assert statements[4].strip() == "COMMIT"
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
        # Every filesystem fact was observed strictly after the read
        # snapshot's COMMIT closed it.
        commit_index = max(
            index
            for index, (kind, text) in enumerate(events)
            if kind == "sql" and text.strip().upper() == "COMMIT"
        )
        first_fs = next(
            index for index, (kind, _) in enumerate(events) if kind == "fs"
        )
        assert commit_index < first_fs
        assert not store.conn.in_transaction
        assert _dump_tables(path, _DURABLE_TABLES) == before_rows
        assert _tmp_names(root) == []
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record
    finally:
        store.close()


def test_database_change_after_the_closed_snapshot_does_not_rewrite_true(tmp_path):
    # Non-atomicity, database direction: the pair read's COMMIT has
    # closed the snapshot when the commit row is deleted by another
    # connection. The bounded target proof still runs against the
    # unchanged target, so the observation stands — pinned to the
    # snapshot that saw COMMITTED — and the very next observation of
    # the now-PREPARED pair is False.
    root, path, receipt, record = _published(tmp_path, name="db-after.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)

        def delete_commit_row() -> None:
            other = sqlite3.connect(str(path))
            try:
                other.execute("DELETE FROM agent_publication_commits")
                other.commit()
            finally:
                other.close()

        repo._conn = _AfterSnapshotConnection(store.conn, delete_commit_row)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        assert repo._conn.fired is True
        repo._conn = store.conn
        assert not store.conn.in_transaction
        assert len(_intents(store)) == 1
        assert _commits(store) == []
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        assert _target(root).read_bytes() == OUT_2_BYTES
    finally:
        store.close()


def test_target_change_after_the_closed_snapshot_is_false(tmp_path):
    # Non-atomicity, filesystem direction: the snapshot proved the
    # record COMMITTED, and the target is then corrupted — same size,
    # different bytes — after that snapshot closed but before the
    # bounded read opens the target. The later observation is the only
    # one that names the bytes, and it fails closed.
    root, path, receipt, record = _published(tmp_path, name="fs-after.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)

        def corrupt_target() -> None:
            _target(root).write_bytes(_FOREIGN_SAME_LENGTH)

        repo._conn = _AfterSnapshotConnection(store.conn, corrupt_target)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        repo._conn = store.conn
        # The durable record and the corrupted bytes both stand.
        assert len(_commits(store)) == 1
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record
        assert _target(root).read_bytes() == _FOREIGN_SAME_LENGTH
    finally:
        store.close()


# ---------------------------------------------------------------------- --
# Matrix 3: root and target identity fences.
# ---------------------------------------------------------------------- --


def test_replaced_root_directory_at_the_same_path_is_false(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="root-swap.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        repo.publish(_request(receipt.receipt_id))
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        # A fully valid replacement root carrying the exact committed
        # bytes at the exact canonical target path: the only wrong fact
        # is the root directory's own filesystem identity.
        replacement = tmp_path / "replacement-root"
        for sub in ("staging", "published", ".publication-tmp"):
            (replacement / sub).mkdir(parents=True)
        (replacement / "staging" / "run-42").mkdir()
        (replacement / "published" / "run-42").mkdir()
        (replacement / "staging" / "run-42" / "out-1.json").write_bytes(OUT_1_BYTES)
        (replacement / "staging" / "run-42" / "out-2.json").write_bytes(OUT_2_BYTES)
        (replacement / "published" / "run-42" / "out-2.json").write_bytes(OUT_2_BYTES)
        os.rename(root, tmp_path / "swapped-away-root")
        os.rename(replacement, root)
        # The pre-swap repository holds the original captured root
        # identity: the post-snapshot revalidation of that identity is
        # the fact that fails closed.
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        # A repository freshly constructed on the replacement root is
        # a foreign root for the persisted intent inside the pair read
        # itself: still never True.
        fresh = store.publication_repository(root)
        assert fresh.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        # The observation deleted and repaired nothing: the exact-byte
        # target of the replacement root stands exactly as planted, and
        # the durable commit row is untouched.
        assert _target(root).read_bytes() == OUT_2_BYTES
        assert len(_commits(store)) == 1
    finally:
        store.close()


def test_root_replaced_during_the_target_proof_is_false(tmp_path):
    # The R1 fence: the root path is replaced after the post-snapshot
    # root revalidation has already passed but before the verifier
    # binds or names the leaf — the deterministic interleaving point
    # inside the observation itself. The replacement is a fully valid
    # tree whose canonical target path carries a hard link to the
    # exact committed inode, so every per-leaf check the parent-pinned
    # verifier makes would pass; the closing root revalidation is the
    # only fence that can refuse the verdict.
    root, path, receipt, record = _published(
        tmp_path, name="mid-proof-root-swap.db"
    )
    committed = _target(root)
    replacement = tmp_path / "mid-proof-replacement-root"
    for sub in ("staging", "published", ".publication-tmp"):
        (replacement / sub).mkdir(parents=True)
    (replacement / "staging" / "run-42").mkdir()
    (replacement / "published" / "run-42").mkdir()
    (replacement / "staging" / "run-42" / "out-1.json").write_bytes(OUT_1_BYTES)
    (replacement / "staging" / "run-42" / "out-2.json").write_bytes(OUT_2_BYTES)
    os.link(str(committed), str(_target(replacement)))
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        before_rows = _dump_tables(path, _DURABLE_TABLES)
        original_verify = repo._verify_committed_target
        proof: list[str] = []

        def swapping_verify(intent, commit):
            proof.append("swapped")
            os.rename(root, tmp_path / "mid-proof-swapped-away-root")
            os.rename(replacement, root)
            original_verify(intent, commit)
            proof.append("verified")

        repo._verify_committed_target = swapping_verify
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        # The unmodified parent-pinned verifier really did pass on the
        # replacement tree: the False verdict came from the closing
        # root revalidation, not from a failed leaf proof.
        assert proof == ["swapped", "verified"]
        # Nothing was repaired, deleted, or mutated: the planted leaf
        # is still the exact committed inode with its exact bytes ...
        planted = _target(root)
        planted_info = planted.stat()
        assert record.commit is not None
        assert (planted_info.st_dev, planted_info.st_ino) == (
            record.commit.target_device,
            record.commit.target_inode,
        )
        assert planted.read_bytes() == OUT_2_BYTES
        # ... the swapped-away original tree still stands beside it as
        # the committed inode's second link ...
        swapped_away = (
            tmp_path
            / "mid-proof-swapped-away-root"
            / "published"
            / "run-42"
            / "out-2.json"
        )
        assert swapped_away.read_bytes() == OUT_2_BYTES
        assert swapped_away.stat().st_nlink == 2
        # ... no temporary was touched, and the durable rows stand.
        assert _tmp_names(root) == []
        assert _dump_tables(path, _DURABLE_TABLES) == before_rows
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record


def test_foreign_root_of_another_repository_is_false(tmp_path):
    root, path, receipt, record = _published(tmp_path, name="foreign-root.db")
    other = _root(tmp_path, name="other-root")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        foreign = store.publication_repository(other)
        # The fixed contrast: the f1a read still raises its typed ROOT
        # conflict on the same fixture, the observation flattens it.
        with pytest.raises(AgentPublicationConflict):
            foreign.get_by_receipt_output(receipt.receipt_id, OUT_2_REF)
        assert foreign.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True


@pytest.mark.parametrize(
    "label",
    [
        "same-byte-fresh-inode",
        "same-byte-foreign-hardlink",
        "symlink-to-exact-bytes",
        "missing-target",
        "corrupted-same-size",
        "grown-target",
        "shrunk-target",
    ],
)
def test_target_identity_attacks_are_false_without_side_effects(tmp_path, label):
    root, path, receipt, record = _published(tmp_path, name=f"attack-{label}.db")
    target = _target(root)
    decoy = root / ".publication-tmp" / "attacker-decoy.json"
    if label == "same-byte-fresh-inode":
        target.unlink()
        target.write_bytes(OUT_2_BYTES)
    elif label == "same-byte-foreign-hardlink":
        decoy.write_bytes(OUT_2_BYTES)
        target.unlink()
        os.link(decoy, target)
    elif label == "symlink-to-exact-bytes":
        decoy.write_bytes(OUT_2_BYTES)
        _require_symlink_capability(tmp_path, decoy)
        target.unlink()
        target.symlink_to(decoy)
    elif label == "missing-target":
        target.unlink()
    elif label == "corrupted-same-size":
        target.write_bytes(_FOREIGN_SAME_LENGTH)
    elif label == "grown-target":
        target.write_bytes(OUT_2_BYTES + b"-appended")
    else:
        target.write_bytes(OUT_2_BYTES[:-2])
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        before_rows = _dump_tables(path, _DURABLE_TABLES)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        # The failed proof observed only: rows, temporaries, and every
        # planted byte stand exactly as they were.
        assert _dump_tables(path, _DURABLE_TABLES) == before_rows
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record
        if label == "same-byte-fresh-inode":
            assert target.read_bytes() == OUT_2_BYTES
        elif label == "same-byte-foreign-hardlink":
            assert target.read_bytes() == OUT_2_BYTES
            assert decoy.read_bytes() == OUT_2_BYTES
        elif label == "symlink-to-exact-bytes":
            assert target.is_symlink()
            assert decoy.read_bytes() == OUT_2_BYTES
        elif label == "missing-target":
            assert not target.exists()
        elif label == "corrupted-same-size":
            assert target.read_bytes() == _FOREIGN_SAME_LENGTH
        elif label == "grown-target":
            assert target.read_bytes() == OUT_2_BYTES + b"-appended"
        else:
            assert target.read_bytes() == OUT_2_BYTES[:-2]


def test_legitimate_leftover_snapshot_hardlink_stays_true(tmp_path):
    # Publication publishes by hard link, and a failure-contained
    # cleanup may legitimately leave the owned snapshot beside the
    # committed target — the target then carries exactly two links.
    # The observation proves the exact committed inode and accepts
    # that stable state.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="leftover.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        record = repo.publish(_request(receipt.receipt_id))
    target = _target(root)
    assert target.stat().st_nlink == 2
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        assert target.stat().st_nlink == 2
        assert target.read_bytes() == OUT_2_BYTES
        assert record.commit is not None


def test_target_parent_directory_swap_is_false(tmp_path):
    # The target's own parent is replaced between publication and
    # observation: the verifier binds the parent around the open, and
    # the replacement's same-byte target is a foreign inode anyway.
    root, path, receipt, record = _published(tmp_path, name="parent-swap.db")
    parent = root / "published" / "run-42"
    replacement = tmp_path / "replacement-parent"
    replacement.mkdir()
    (replacement / "out-2.json").write_bytes(OUT_2_BYTES)
    os.rename(parent, tmp_path / "swapped-away-parent")
    os.rename(replacement, parent)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        assert (parent / "out-2.json").read_bytes() == OUT_2_BYTES


# ---------------------------------------------------------------------- --
# Matrix 4: the decoded commit byte count is the whole read bound.
# ---------------------------------------------------------------------- --


def test_wrong_sized_target_is_rejected_before_any_read(tmp_path, monkeypatch):
    root, path, receipt, record = _published(tmp_path, name="precheck.db")
    target = _target(root)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_read = publication_module.os.read
        reads: list[int] = []

        def recording_read(fd, size):
            reads.append(size)
            return original_read(fd, size)

        monkeypatch.setattr(publication_module.os, "read", recording_read)
        for contents in (OUT_2_BYTES + b"-appended", OUT_2_BYTES[:-2]):
            target.write_bytes(contents)
            reads.clear()
            assert repo.inspect_current_target_by_receipt_output(
                receipt.receipt_id, OUT_2_REF
            ) is False
            assert reads == [], contents


def test_cumulative_read_never_exceeds_the_committed_bytes(tmp_path, monkeypatch):
    # Deterministic concurrent growth: every read call appends one more
    # byte to the committed target. The bounded stream still asks for
    # and consumes exactly the committed byte count — never one byte
    # more — and the growth itself fails the post-read stability proof.
    root, path, receipt, record = _published(tmp_path, name="growth.db")
    target = _target(root)
    committed_bytes = record.commit.target_bytes
    chunk = 5
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        monkeypatch.setattr(publication_module, "_READ_CHUNK", chunk)
        original_read = publication_module.os.read
        requested: list[int] = []
        returned: list[int] = []

        def growing_read(fd, size):
            requested.append(size)
            data = original_read(fd, size)
            returned.append(len(data))
            os.write(growth, b"g")
            return data

        growth = os.open(
            str(target), os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0)
        )
        try:
            monkeypatch.setattr(publication_module.os, "read", growing_read)
            assert repo.inspect_current_target_by_receipt_output(
                receipt.receipt_id, OUT_2_REF
            ) is False
        finally:
            os.close(growth)
    schedule = []
    remaining = committed_bytes
    while remaining:
        take = min(chunk, remaining)
        schedule.append(take)
        remaining -= take
    assert requested == schedule
    assert sum(requested) == committed_bytes
    assert sum(returned) == committed_bytes
    # The attack was real and the committed prefix still stands.
    assert target.stat().st_size == committed_bytes + len(requested)
    assert target.read_bytes()[:committed_bytes] == OUT_2_BYTES


def test_shrink_during_the_read_is_false(tmp_path, monkeypatch):
    root, path, receipt, record = _published(tmp_path, name="shrink.db")
    target = _target(root)
    committed_bytes = record.commit.target_bytes
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        monkeypatch.setattr(publication_module, "_READ_CHUNK", 5)
        original_read = publication_module.os.read
        returned: list[int] = []
        fired: list[str] = []

        def shrinking_read(fd, size):
            data = original_read(fd, size)
            returned.append(len(data))
            if data and not fired:
                fired.append("shrank")
                target.write_bytes(OUT_2_BYTES[:2])
            return data

        monkeypatch.setattr(publication_module.os, "read", shrinking_read)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
    assert fired == ["shrank"]
    assert sum(returned) < committed_bytes
    assert target.read_bytes() == OUT_2_BYTES[:2]


def test_mutation_during_the_read_is_false(tmp_path, monkeypatch):
    # An mtime touch mid-read: the byte count is exactly right and the
    # stability proof still refuses it.
    root, path, receipt, record = _published(tmp_path, name="mtime.db")
    target = _target(root)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_read = publication_module.os.read
        fired: list[str] = []

        def touching_read(fd, size):
            data = original_read(fd, size)
            if data and not fired:
                fired.append("touched")
                os.utime(str(target), None)
            return data

        monkeypatch.setattr(publication_module.os, "read", touching_read)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
    assert fired == ["touched"]
    assert target.read_bytes() == OUT_2_BYTES


def test_link_count_change_during_the_read_is_false(tmp_path, monkeypatch):
    # A second hard link to the opened target mid-read is a real
    # link-count mutation of the committed inode; the stability proof
    # compares the count itself and refuses it.
    root, path, receipt, record = _published(tmp_path, name="nlink.db")
    target = _target(root)
    extra = root / "published" / "run-42" / "out-2-extra.json"
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        monkeypatch.setattr(publication_module, "_READ_CHUNK", 5)
        original_read = publication_module.os.read
        fired: list[str] = []

        def linking_read(fd, size):
            data = original_read(fd, size)
            if data and not fired:
                fired.append("linked")
                os.link(str(target), str(extra))
            return data

        monkeypatch.setattr(publication_module.os, "read", linking_read)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
    assert fired == ["linked"]
    # The mutation was real and nothing was repaired or deleted.
    assert target.stat().st_nlink == 2
    assert target.read_bytes() == OUT_2_BYTES
    assert extra.read_bytes() == OUT_2_BYTES


# ---------------------------------------------------------------------- --
# Matrix 5: the fixed, value-free boolean surface.
# ---------------------------------------------------------------------- --


def test_every_non_positive_outcome_is_only_false_with_no_leak(tmp_path, caplog):
    root = _root(tmp_path, name="surface-root")
    other = _root(tmp_path, name="surface-other")
    path, receipt, scene = _committed_store(tmp_path, name="surface.db")
    with caplog.at_level(logging.DEBUG):
        store = CandidateStore.open(path)
        try:
            repo = store.publication_repository(root)
            repo.publish(_request(receipt.receipt_id))
            verdicts: list[bool] = []
            # Malformed key shapes — no SQL ever runs.
            for bad_receipt_id in (
                "",
                "agrec_" + "0" * 63,
                "agrec_" + "g" * 64,
                5,
                None,
            ):
                verdicts.append(
                    repo.inspect_current_target_by_receipt_output(
                        bad_receipt_id, OUT_2_REF
                    )
                )
            for bad_ref in ("", "x" * 257, "run\x1foutput", 7, None):
                verdicts.append(
                    repo.inspect_current_target_by_receipt_output(
                        receipt.receipt_id, bad_ref
                    )
                )
            # An absent pair and a foreign receipt.
            verdicts.append(
                repo.inspect_current_target_by_receipt_output(
                    receipt.receipt_id, OUT_1_REF
                )
            )
            verdicts.append(
                repo.inspect_current_target_by_receipt_output(
                    "agrec_" + "9" * 64, OUT_2_REF
                )
            )
            # A foreign root.
            foreign = store.publication_repository(other)
            verdicts.append(
                foreign.inspect_current_target_by_receipt_output(
                    receipt.receipt_id, OUT_2_REF
                )
            )
            # Injected transaction, duplicate-row, and corruption
            # failures inside the snapshot.
            repo._conn = _RefusingConnection(store.conn, "BEGIN")
            verdicts.append(
                repo.inspect_current_target_by_receipt_output(
                    receipt.receipt_id, OUT_2_REF
                )
            )
            repo._conn = _RefusingConnection(store.conn, "COMMIT")
            verdicts.append(
                repo.inspect_current_target_by_receipt_output(
                    receipt.receipt_id, OUT_2_REF
                )
            )
            repo._conn = _DuplicatingPairConnection(store.conn)
            verdicts.append(
                repo.inspect_current_target_by_receipt_output(
                    receipt.receipt_id, OUT_2_REF
                )
            )
            repo._conn = store.conn
            _mutate(
                path,
                "UPDATE agent_publication_intents SET payload_json = 'not json'",
            )
            verdicts.append(
                repo.inspect_current_target_by_receipt_output(
                    receipt.receipt_id, OUT_2_REF
                )
            )
            assert all(verdict is False for verdict in verdicts)
            assert len(verdicts) == 17
            # The repeat verdict after the tampering is still the same
            # fixed boolean, and not one log record — value-bearing or
            # otherwise — was emitted anywhere along the way.
            assert repo.inspect_current_target_by_receipt_output(
                receipt.receipt_id, OUT_2_REF
            ) is False
            assert not store.conn.in_transaction
        finally:
            store.close()
    assert caplog.records == []


def test_injected_read_and_open_failures_flatten_to_false(tmp_path, monkeypatch):
    root, path, receipt, record = _published(tmp_path, name="injected.db")
    target = _target(root)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_open = publication_module.os.open

        def refusing_open(path_argument, *args, **kwargs):
            if str(path_argument).endswith("out-2.json"):
                raise PermissionError(f"open {SECRET}")
            return original_open(path_argument, *args, **kwargs)

        monkeypatch.setattr(publication_module.os, "open", refusing_open)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        monkeypatch.undo()

        def failing_read(fd, size):
            raise OSError(f"injected {SECRET}")

        monkeypatch.setattr(publication_module.os, "read", failing_read)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
    assert target.read_bytes() == OUT_2_BYTES


def test_foreign_open_transaction_fails_closed_and_is_preserved(tmp_path):
    root, path, receipt, record = _published(tmp_path, name="foreign-tx.db")
    store = CandidateStore.open(path)
    try:
        repo = store.publication_repository(root)
        store.conn.execute("BEGIN")
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        # Another caller's transaction was never rolled back.
        assert store.conn.in_transaction
        store.conn.execute("ROLLBACK")
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
    finally:
        store.close()


# ---------------------------------------------------------------------- --
# Matrix 6: the existing APIs stay exactly as they were.
# ---------------------------------------------------------------------- --


def test_existing_read_and_write_contracts_are_unchanged(tmp_path):
    root, path, receipt, record = _published(tmp_path, name="legacy.db")
    target = _target(root)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        # publish replay, get, recover, and the f1a pair read all keep
        # their exact existing behavior around the new observation.
        assert repo.publish(_request(receipt.receipt_id)) == record
        assert repo.get(record.publication_id) == record
        assert repo.recover(record.publication_id) == record
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        # The fixed typed error surface of the existing reads stands:
        # malformed identifiers still reject, and corruption of the
        # current target still raises on the verifying paths.
        with pytest.raises(AgentPublicationRejection):
            repo.get_by_receipt_output(receipt.receipt_id, "x" * 257)
        target.write_bytes(b"tampered")
        with pytest.raises(AgentPublicationCorruption):
            repo.recover(record.publication_id)
        # ...while the observation flattens the same durable fact.
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is False
        # The durable record itself is still returned unchanged by the
        # record reads: COMMITTED asserts nothing about current bytes.
        assert repo.get_by_receipt_output(receipt.receipt_id, OUT_2_REF) == record
        assert target.read_bytes() == b"tampered"


def test_observation_reads_only_the_selected_target_bytes(tmp_path):
    # The bounded proof opens exactly one leaf — the canonical target —
    # and reads exactly its committed bytes; the staged sources are
    # never opened at all.
    root, path, receipt, record = _published(tmp_path, name="one-leaf.db")
    (root / "staging" / "run-42" / "out-1.json").unlink()
    (root / "staging" / "run-42" / "out-2.json").unlink()
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_2_REF
        ) is True
        # With the sources gone the observation is unaffected: it
        # reads no source bytes, and a foreign pair is still absent.
        assert repo.inspect_current_target_by_receipt_output(
            receipt.receipt_id, OUT_1_REF
        ) is False
        assert _tmp_names(root) == []
