"""Focused V3-06U read-only opener characterization tests.

The one narrow explicit-path opener of
``trader.persistence.sidecar_prepare_spawn_audit_read_open`` — the
frozen V3-06U contract — is proven here in isolation: the positive
row proves one already-initialized isolated current V3 database
opened through the opener yields exactly the existing read-only
prepare/spawn audit repository, that the repository reads through
the unchanged strict E1D/E1E2 audit port, and that the connection's
query-only and foreign-keys guards are both enabled, verified, and
closed on every path; the negative rows prove every refused input
shape — blank input, SQLite URI text, in-memory names and other
aliases, directories, missing paths, non-SQLite content, foreign and
V2-shaped identity, old/future/malformed schema, each pre-existing
journal/WAL/SHM sibling, and the unsupported WAL journal mode —
raises one fixed value-free error while leaving the complete
relevant database/sidecar file set byte-for-byte unchanged and every
missing input absent. The static and fresh-interpreter guards pin
the opener's source and import surface: no initialization,
migration, checkpoint, repair, immutable open, or read-write
fallback call exists, and importing the module loads no application
package and no publication/staging filesystem seam. No test opens,
reads, or probes any real live path: every negative path case uses a
synthetic path under ``tmp_path``.
"""

import ast
import hashlib
import importlib.util
import inspect
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import trader.persistence.sidecar_prepare_spawn_audit_read_open as opener_module
import trader.persistence.store as store_module
from trader.application.sidecar_prepare_spawn_audit import (
    audit_sidecar_prepare_spawn_evidence,
    audit_sidecar_prepare_spawn_evidence_full_batch,
)
from trader.persistence.errors import V3StoreIdentityError, V3StorePathError
from trader.persistence.sidecar_prepare_spawn_audit_read import (
    SidecarPrepareSpawnAuditReadRepository,
)
from trader.persistence.sidecar_prepare_spawn_audit_read_open import (
    open_read_only_sidecar_prepare_spawn_audit_repository,
)
from trader.persistence.store import CandidateStore

# The focused audit contract suite is the single source of the genuine
# durable scene harness (itself loading the frozen predecessor chain);
# loading it file-direct keeps this suite synchronized with the real
# scene machinery instead of copying its scaffolding.
_AUDIT_SUITE_SPEC = importlib.util.spec_from_file_location(
    "focused_audit_opener_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_prepare_spawn_audit.py",
)
audit = importlib.util.module_from_spec(_AUDIT_SUITE_SPEC)
_AUDIT_SUITE_SPEC.loader.exec_module(audit)

REPO_ROOT = Path(__file__).resolve().parents[1]
OCCURRENCE_ID = "occ-dr-1"
MISSING_PLAN = audit.MISSING_PLAN
_EXPLICIT_PATH_TEXT = (
    "an explicit non-empty store path is required; the isolated V3 "
    "store has no default path"
)


def _tree_snapshot(root: Path) -> dict:
    """Every entry under root: regular-file size and digest, or a marker.

    The complete relevant database/sidecar file set fingerprint the
    zero-change rows compare byte-for-byte across one refused or
    successful opener attempt.
    """

    snapshot: dict = {}
    for entry in sorted(root.rglob("*")):
        relative = str(entry.relative_to(root))
        if entry.is_file():
            info = entry.stat()
            snapshot[relative] = (
                "file",
                info.st_size,
                hashlib.sha256(entry.read_bytes()).hexdigest(),
            )
        else:
            snapshot[relative] = ("entry",)
    return snapshot


def _capturing_connect_factory(monkeypatch) -> dict:
    """Spy on ``sqlite3.connect`` and capture the opener's connection.

    The captured connection is the only way to observe the opener's
    private connection guards (query-only, foreign keys) and its
    close-on-every-path discipline without the opener ever exposing
    the connection; the patch is restored by pytest afterwards.
    """

    captured: dict = {}
    real_connect = sqlite3.connect

    def _capturing_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        captured["target"] = args[0] if args else kwargs.get("database")
        captured["conn"] = conn
        return conn

    monkeypatch.setattr(sqlite3, "connect", _capturing_connect)
    return captured


def test_the_opener_yields_one_repository_that_reads_the_strict_audit_port(
    tmp_path,
) -> None:
    # The positive row: one genuine durable scene (the registered
    # occurrence with its valid sequence-1 PREPARE INTENT prefix and no
    # manifest — the MISSING_PLAN scope) is written and closed through
    # the unchanged writer, and the already-existing current-schema
    # file then opens through the read-only opener alone. The yielded
    # object is exactly the existing repository, its public surface is
    # the one read method with no connection or mutator, and both the
    # E1D and E1E2 audit entries read the scene unchanged through it;
    # the full-batch entry's MISSING_PLAN result never probes its
    # (absent) root. The file set is byte-for-byte unchanged by the
    # reads and no journal/WAL/SHM sibling ever appears.
    db_path = tmp_path / "opener-positive.db"
    with audit._IntentOnlyScene(tmp_path, "opener-positive.db"):
        pass
    before = _tree_snapshot(tmp_path)
    with open_read_only_sidecar_prepare_spawn_audit_repository(
        db_path
    ) as repository:
        assert (
            type(repository) is SidecarPrepareSpawnAuditReadRepository
        )
        assert [
            name for name in dir(repository) if not name.startswith("_")
        ] == ["read_durable_prepare_spawn_audit_scene"]
        observation = audit_sidecar_prepare_spawn_evidence(
            repository, OCCURRENCE_ID
        )
        full_batch_observation = audit_sidecar_prepare_spawn_evidence_full_batch(  # noqa: E501
            repository, OCCURRENCE_ID, str(tmp_path / "never-probed-root")
        )
    assert observation.classification is MISSING_PLAN
    assert observation.occurrence_id == OCCURRENCE_ID
    assert observation.checkpoint_head_sequence == 1
    assert observation.expected_task_count is None
    assert full_batch_observation.classification is MISSING_PLAN
    assert full_batch_observation is not observation
    assert not (tmp_path / "opener-positive.db-journal").exists()
    assert not (tmp_path / "opener-positive.db-wal").exists()
    assert not (tmp_path / "opener-positive.db-shm").exists()
    assert _tree_snapshot(tmp_path) == before


def test_the_opener_enables_and_verifies_both_connection_guards(
    tmp_path, monkeypatch
) -> None:
    # The opener connects through the percent-safe absolute
    # ``as_uri() + "?mode=ro"`` URI — never ``immutable=1`` — enables
    # and verifies both connection guards exactly, and closes the
    # connection when the context manager exits. A write through the
    # captured connection fails closed, proving the query-only guard
    # is effective on the exact connection the repository reads.
    db_path = tmp_path / "opener-guards.db"
    store = CandidateStore.open(db_path)
    store.close()
    captured = _capturing_connect_factory(monkeypatch)
    with open_read_only_sidecar_prepare_spawn_audit_repository(
        str(db_path)
    ) as repository:
        assert type(repository) is SidecarPrepareSpawnAuditReadRepository
        conn = captured["conn"]
        target = str(captured["target"])
        assert target.startswith("file:")
        assert target.endswith("?mode=ro")
        assert "immutable" not in target
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE opener_probe (x INTEGER)")
    with pytest.raises(sqlite3.ProgrammingError):
        captured["conn"].execute("SELECT 1")


def test_a_failure_after_opening_closes_the_connection(
    tmp_path, monkeypatch
) -> None:
    # A doctored old-schema store is refused after the connection has
    # opened — the reused identity validation rejects it — and the
    # captured connection is closed on that failure path too, with the
    # doctored file left byte-for-byte unchanged and never repaired,
    # migrated, or upgraded.
    db_path = tmp_path / "opener-failure-close.db"
    store = CandidateStore.open(db_path)
    store.conn.execute(
        "DELETE FROM v3_schema_migrations WHERE version = "
        "(SELECT max(version) FROM v3_schema_migrations)"
    )
    store.close()
    before = _tree_snapshot(tmp_path)
    captured = _capturing_connect_factory(monkeypatch)
    with pytest.raises(V3StoreIdentityError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._IDENTITY_UNUSABLE_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    with pytest.raises(sqlite3.ProgrammingError):
        captured["conn"].execute("SELECT 1")
    assert _tree_snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "argument",
    [
        "",
        "   ",
        None,
        123,
        b"opener.db",
        "file:/tmp/opener.db?mode=ro",
        "file:opener.db",
        "file::memory:?cache=shared",
        ":memory:",
        "sqlite:///tmp/opener.db",
    ],
)
def test_non_plain_path_inputs_are_refused_before_any_open(
    tmp_path, argument
) -> None:
    # Blank input, wrong types, SQLite URI text, in-memory names, and
    # other unsupported aliases are refused before any filesystem
    # observation or connection with one of the two frozen fixed
    # value-free path texts, leaving nothing created behind.
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StorePathError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(argument):
            pass
    assert str(excinfo.value) in {
        _EXPLICIT_PATH_TEXT,
        opener_module._ALIAS_REFUSED_TEXT,
    }
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert _tree_snapshot(tmp_path) == before


def test_refusals_never_echo_the_input_or_raw_sqlite_values(tmp_path) -> None:
    # Neither a hostile URI string nor a hostile non-SQLite file's raw
    # bytes ever reach an error, a cause, or a context: every refusal
    # is one fresh fixed value-free error object.
    hostile_uri = "file:///HOSTILE-sentinel-opener-VALUE.db?mode=ro"
    with pytest.raises(V3StorePathError) as uri_error:
        with open_read_only_sidecar_prepare_spawn_audit_repository(
            hostile_uri
        ):
            pass
    assert str(uri_error.value) == opener_module._ALIAS_REFUSED_TEXT
    hostile_file = tmp_path / "hostile-bytes.db"
    hostile_file.write_bytes(b"HOSTILE-sentinel-opener-VALUE not sqlite" * 8)
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StoreIdentityError) as identity_error:
        with open_read_only_sidecar_prepare_spawn_audit_repository(
            hostile_file
        ):
            pass
    assert str(identity_error.value) == opener_module._NOT_SQLITE_TEXT
    for excinfo in (uri_error, identity_error):
        assert "HOSTILE" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
    assert _tree_snapshot(tmp_path) == before


def test_missing_paths_and_directories_are_refused_and_never_created(
    tmp_path,
) -> None:
    # A missing path is refused and never created — no database,
    # journal, WAL, SHM, or parent directory — and an existing
    # directory or other non-regular entry is refused the same way.
    missing = tmp_path / "absent.db"
    with pytest.raises(V3StorePathError) as missing_error:
        with open_read_only_sidecar_prepare_spawn_audit_repository(missing):
            pass
    assert str(missing_error.value) == opener_module._MISSING_FILE_TEXT
    assert missing_error.value.__cause__ is None
    assert missing_error.value.__context__ is None
    assert not missing.exists()
    for suffix in ("-journal", "-wal", "-shm"):
        assert not Path(str(missing) + suffix).exists()
    directory = tmp_path / "a-directory"
    directory.mkdir()
    with pytest.raises(V3StorePathError) as directory_error:
        with open_read_only_sidecar_prepare_spawn_audit_repository(directory):
            pass
    assert str(directory_error.value) == opener_module._NOT_REGULAR_FILE_TEXT
    assert directory_error.value.__cause__ is None
    assert directory_error.value.__context__ is None
    assert directory.is_dir()


def test_foreign_and_v2_shaped_files_are_refused(tmp_path) -> None:
    # A plain empty SQLite file and a V2-shaped file (the V2
    # ``schema_migrations`` marker table) are both refused with the one
    # fixed identity text and never opened, migrated, or repaired.
    v2_shaped = tmp_path / "v2-shaped.db"
    conn = sqlite3.connect(v2_shaped)
    conn.execute(
        "CREATE TABLE schema_migrations "
        "(version INTEGER, name TEXT, applied_at TEXT)"
    )
    conn.commit()
    conn.close()
    plain = tmp_path / "plain-empty.db"
    sqlite3.connect(plain).close()
    before = _tree_snapshot(tmp_path)
    for path in (v2_shaped, plain):
        with pytest.raises(V3StoreIdentityError) as excinfo:
            with open_read_only_sidecar_prepare_spawn_audit_repository(path):
                pass
        assert str(excinfo.value) == opener_module._IDENTITY_UNUSABLE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None
    assert _tree_snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "doctor_sql",
    [
        "DELETE FROM v3_schema_migrations WHERE version = "
        "(SELECT max(version) FROM v3_schema_migrations)",
        "INSERT INTO v3_schema_migrations (version, name, applied_at) "
        "VALUES ((SELECT max(version) + 1 FROM v3_schema_migrations), "
        "'future-opener-marker', '2026-12-02T00:00:00Z')",
        "DELETE FROM v3_schema_migrations",
    ],
)
def test_old_future_and_malformed_schema_files_are_refused(
    tmp_path, doctor_sql
) -> None:
    # A doctored migration ledger — one row missing (old schema), one
    # future row appended, or the whole ledger emptied (malformed) —
    # is refused with the one fixed identity text, byte-for-byte
    # unchanged: the opener never initializes, migrates, upgrades, or
    # repairs anything.
    db_path = tmp_path / "doctored.db"
    store = CandidateStore.open(db_path)
    store.conn.execute(doctor_sql)
    store.close()
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StoreIdentityError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._IDENTITY_UNUSABLE_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert _tree_snapshot(tmp_path) == before


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_preexisting_sidecar_siblings_are_refused_unchanged(
    tmp_path, suffix
) -> None:
    # A pre-existing journal, WAL, or shared-memory sibling beside an
    # otherwise current V3 store is refused before any connection
    # opens: the opener never deletes, checkpoints, or opens any
    # sibling, and the sibling and database stay byte-for-byte
    # unchanged.
    db_path = tmp_path / "sibling-case.db"
    store = CandidateStore.open(db_path)
    store.close()
    sibling = tmp_path / ("sibling-case.db" + suffix)
    sibling.write_bytes(b"preexisting sibling payload")
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StorePathError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._SIDECAR_SIBLING_PRESENT_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert _tree_snapshot(tmp_path) == before


def test_a_wal_journal_mode_file_is_refused(tmp_path) -> None:
    # A store switched to WAL journal mode — leaving the WAL state
    # recorded in the file header with no sibling present after the
    # clean writer close — is refused with the one fixed journal-mode
    # text: only the ordinary closed-writer rollback-journal state is
    # supported, and the opener never checkpoints or changes the mode.
    db_path = tmp_path / "wal-mode.db"
    store = CandidateStore.open(db_path)
    store.close()
    writer = sqlite3.connect(db_path)
    writer.execute("PRAGMA journal_mode = WAL").fetchone()
    writer.close()
    assert not Path(str(db_path) + "-wal").exists()
    assert not Path(str(db_path) + "-shm").exists()
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StoreIdentityError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._JOURNAL_MODE_UNSUPPORTED_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert _tree_snapshot(tmp_path) == before


def test_the_live_v2_boundary_rejection_is_resurfaced_value_free(
    tmp_path, monkeypatch
) -> None:
    # The reused live-V2 refusal boundary's own message names the live
    # path, so the opener re-raises one fresh fixed value-free error
    # of the same category after the handler: no path value, no cause,
    # no context. The boundary is exercised only through a synthetic
    # monkeypatched rejection over a path under tmp_path — the real
    # live path is never constructed, probed, or opened, and the
    # refusal happens before any other filesystem observation.
    db_path = tmp_path / "opener-live-guard.db"
    store = CandidateStore.open(db_path)
    store.close()
    synthetic_live = tmp_path / "synthetic-live-trader.db"
    hostile = (
        f"refusing to open the live V2 runtime database "
        f"{synthetic_live} as the isolated V3 candidate store; "
        f"HOSTILE-sentinel-live-guard"
    )

    def _synthetic_rejection(path):
        raise V3StorePathError(hostile)

    monkeypatch.setattr(
        opener_module, "_reject_live_v2_path", _synthetic_rejection
    )
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StorePathError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._LIVE_V2_REFUSED_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert "HOSTILE" not in str(excinfo.value)
    assert str(synthetic_live) not in str(excinfo.value)
    assert not synthetic_live.exists()
    assert _tree_snapshot(tmp_path) == before


def test_a_live_v2_symlink_alias_is_rejected_by_the_real_boundary(
    tmp_path, monkeypatch
) -> None:
    # The real reused live-V2 refusal boundary — never a monkeypatched
    # stand-in — proves a path alias cannot smuggle the live database
    # past the opener: one ordinary synthetic V3 store file stands in
    # for the live database, a symlink alias to it is handed to the
    # opener, and only the live-path locator is monkeypatched to the
    # synthetic file, so the genuine boundary's own resolution
    # resolves the alias onto that synthetic live path and rejects it
    # before any connection is attempted. The public error is the
    # opener's fixed value-free re-raise of its own category — no
    # path text, no cause, no context — and the store file, the
    # alias, and the whole tree stay byte-for-byte unchanged. The real
    # live path is never constructed or probed.
    if sys.platform != "linux":
        pytest.skip(
            "the live-V2 symlink alias proof is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )
    target = tmp_path / "synthetic-live-alias-target.db"
    store = CandidateStore.open(target)
    store.close()
    alias = tmp_path / "synthetic-alias.db"
    os.symlink(str(target), str(alias))
    monkeypatch.setattr(store_module, "live_db_path", lambda: target)
    before = _tree_snapshot(tmp_path)
    captured = _capturing_connect_factory(monkeypatch)
    with pytest.raises(V3StorePathError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(alias):
            pass
    message = str(excinfo.value)
    assert message == opener_module._LIVE_V2_REFUSED_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert str(target) not in message
    assert str(alias) not in message
    assert captured == {}
    assert alias.is_symlink()
    assert _tree_snapshot(tmp_path) == before


def test_a_symlink_loop_path_is_refused_value_free(
    tmp_path, monkeypatch
) -> None:
    # A cyclic pair of synthetic aliases — each pointing at the
    # other, so ``Path.resolve()`` raises its path-bearing
    # RuntimeError — is refused with the one fixed value-free
    # unsafe-path error at each resolution boundary separately: first
    # through the real reused live-V2 boundary (whose internal
    # resolution raises the loop error), then, with that boundary
    # neutralized by a no-op monkeypatch, through the opener's own
    # canonicalization. Both refusals carry no path text, no cause,
    # no context, no live-database claim, no connection attempt, and
    # no filesystem or file-content change. The real live path is
    # never constructed, resolved, or probed.
    if sys.platform != "linux":
        pytest.skip(
            "the symlink-loop unsafe-path proof is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )
    first = tmp_path / "loop-first.db"
    second = tmp_path / "loop-second.db"
    os.symlink(str(first), str(second))
    os.symlink(str(second), str(first))
    before = _tree_snapshot(tmp_path)
    captured = _capturing_connect_factory(monkeypatch)
    # Boundary one: the genuine reused live-V2 boundary resolves the
    # loop internally and its RuntimeError is refused value-free.
    with pytest.raises(V3StorePathError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(first):
            pass
    message = str(excinfo.value)
    assert message == opener_module._UNSAFE_PATH_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert str(first) not in message
    assert str(second) not in message
    assert captured == {}
    # Boundary two, in isolation: with the reused boundary neutralized
    # by a no-op monkeypatch, the same synthetic loop reaches the
    # opener's own canonicalization, whose ``Path.resolve()`` raises
    # the same path-bearing RuntimeError — refused the same fixed
    # value-free way.
    monkeypatch.setattr(
        opener_module, "_reject_live_v2_path", lambda path: None
    )
    with pytest.raises(V3StorePathError) as second_excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(first):
            pass
    second_message = str(second_excinfo.value)
    assert second_message == opener_module._UNSAFE_PATH_TEXT
    assert second_excinfo.value.__cause__ is None
    assert second_excinfo.value.__context__ is None
    assert str(first) not in second_message
    assert str(second) not in second_message
    assert captured == {}
    assert first.is_symlink()
    assert second.is_symlink()
    assert _tree_snapshot(tmp_path) == before


def test_a_guard_pragma_failure_becomes_the_fixed_error_and_closes(
    tmp_path, monkeypatch
) -> None:
    # A hostile failure while enabling the connection guards — here a
    # spy connection raising a raw value-bearing OperationalError on
    # the first guard pragma after the connection has opened and the
    # identity validation has passed — is the one staged fixed
    # refusal: the underlying connection is closed on that failure
    # path, no raw exception text or context escapes, and the store
    # file is byte-for-byte unchanged.
    db_path = tmp_path / "opener-pragma-failure.db"
    store = CandidateStore.open(db_path)
    store.close()
    captured = {}
    real_connect = sqlite3.connect

    class _PragmaFailingConn:
        """Spy connection failing the first guard pragma, hostile."""

        def __init__(self, real):
            self._real = real

        def execute(self, sql, parameters=()):
            if sql == "PRAGMA query_only = ON":
                raise sqlite3.OperationalError(
                    "HOSTILE-sentinel-pragma-failure"
                )
            return self._real.execute(sql, parameters)

        def close(self):
            self._real.close()

        def __getattr__(self, name):
            return getattr(self._real, name)

    def _proxied_connect(*args, **kwargs):
        real = real_connect(*args, **kwargs)
        captured["real"] = real
        return _PragmaFailingConn(real)

    monkeypatch.setattr(sqlite3, "connect", _proxied_connect)
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StoreIdentityError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._PRAGMA_UNVERIFIED_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert "HOSTILE" not in str(excinfo.value)
    with pytest.raises(sqlite3.ProgrammingError):
        captured["real"].execute("SELECT 1")
    assert _tree_snapshot(tmp_path) == before


def test_a_construction_sqlite_failure_becomes_the_fixed_error_and_closes(
    tmp_path, monkeypatch
) -> None:
    # A hostile SQLite failure inside the repository's own
    # construction — after the opener's identity validation and both
    # connection guards already passed — is the one staged fixed
    # value-free not-readable refusal: the constructor's re-run of the
    # store validation and its foreign-keys read can never leak raw
    # error text through the outer fence, the underlying connection
    # is closed on that failure path, and the store file stays
    # byte-for-byte unchanged.
    db_path = tmp_path / "opener-construction-failure.db"
    store = CandidateStore.open(db_path)
    store.close()
    captured = {}
    real_connect = sqlite3.connect

    class _ConstructionFailingConn:
        """Spy connection failing at repository construction."""

        def __init__(self, real):
            self._real = real
            self._foreign_keys_reads = 0

        def execute(self, sql, parameters=()):
            # The opener's own verification performs the first
            # ``PRAGMA foreign_keys`` read; the repository
            # constructor's read is the second and fails hostile.
            if sql == "PRAGMA foreign_keys":
                self._foreign_keys_reads += 1
                if self._foreign_keys_reads > 1:
                    raise sqlite3.OperationalError(
                        "HOSTILE-sentinel-construction-failure"
                    )
            return self._real.execute(sql, parameters)

        def close(self):
            self._real.close()

        def __getattr__(self, name):
            return getattr(self._real, name)

    def _proxied_connect(*args, **kwargs):
        real = real_connect(*args, **kwargs)
        captured["real"] = real
        return _ConstructionFailingConn(real)

    monkeypatch.setattr(sqlite3, "connect", _proxied_connect)
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StoreIdentityError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._NOT_SQLITE_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert "HOSTILE" not in str(excinfo.value)
    with pytest.raises(sqlite3.ProgrammingError):
        captured["real"].execute("SELECT 1")
    assert _tree_snapshot(tmp_path) == before


def test_a_dangling_symlink_sidecar_sibling_is_refused(tmp_path) -> None:
    # A dangling ``-journal`` symlink beside an otherwise current V3
    # store is a refused sibling even though following it would report
    # no file: presence is observed without following the link, and
    # the dangling link, its absent target, and the store stay
    # untouched — nothing is created, resolved, or changed.
    if sys.platform != "linux":
        pytest.skip(
            "the dangling-symlink sidecar sibling proof is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )
    db_path = tmp_path / "dangling-sibling.db"
    store = CandidateStore.open(db_path)
    store.close()
    absent_target = tmp_path / "never-created-target"
    dangling = tmp_path / "dangling-sibling.db-journal"
    os.symlink(str(absent_target), str(dangling))
    before = _tree_snapshot(tmp_path)
    with pytest.raises(V3StorePathError) as excinfo:
        with open_read_only_sidecar_prepare_spawn_audit_repository(db_path):
            pass
    assert str(excinfo.value) == opener_module._SIDECAR_SIBLING_PRESENT_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None
    assert dangling.is_symlink()
    assert not absent_target.exists()
    assert _tree_snapshot(tmp_path) == before


def _source_without_docstrings() -> ast.Module:
    """The opener's AST with every docstring node removed."""

    tree = ast.parse(inspect.getsource(opener_module))
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                node.body = body[1:] or [ast.Pass()]
    return tree


def test_the_opener_source_carries_no_write_or_fallback_call() -> None:
    # The static source guard: no initialization, migration,
    # checkpoint, vacuum, immutable open, or read-write fallback name
    # or string exists anywhere in the opener's executable source,
    # and the one connection is built through the percent-safe
    # ``"?mode=ro"`` suffix alone.
    tree = _source_without_docstrings()
    referenced = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    referenced |= {
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    }
    referenced |= {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not referenced & {
        "initialize_store",
        "upgrade_store",
        "wal_checkpoint",
        "CandidateStore",
    }
    string_constants = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    assert not any(
        "immutable" in value
        or "mode=rw" in value
        or "VACUUM" in value.upper()
        or "wal_checkpoint" in value
        for value in string_constants
    )
    assert any(value == "?mode=ro" for value in string_constants)


def test_importing_the_opener_loads_no_application_or_publication_seam(
    tmp_path,
) -> None:
    # The fresh-interpreter import guard: importing the opener module
    # loads no application package module and neither frozen
    # publication/staging filesystem seam, exactly as the package
    # boundaries require.
    program = (
        "import sys\n"
        "import trader.persistence.sidecar_prepare_spawn_audit_read_open\n"
        "loaded = sorted(name for name in sys.modules if name.startswith('trader.'))\n"
        "banned = [name for name in loaded if (\n"
        "    name.startswith('trader.application')\n"
        "    or name.endswith('sidecar_child_input_publication_read')\n"
        "    or name.endswith('sidecar_child_input_staging_store')\n"
        ")]\n"
        "print('BANNED:' + ','.join(banned))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        cwd=str(tmp_path),
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(REPO_ROOT),
        },
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "BANNED:"


def test_the_opener_module_surface_is_the_one_factory() -> None:
    # The frozen public surface: exactly one exported factory, and no
    # CandidateStore, generic path opener, capability token, or other
    # repository among the module's public names.
    assert opener_module.__all__ == [
        "open_read_only_sidecar_prepare_spawn_audit_repository"
    ]
    public_names = {
        name for name in vars(opener_module) if not name.startswith("_")
    }
    assert "CandidateStore" not in public_names
    assert sorted(
        name for name in public_names if callable(getattr(opener_module, name))
    ) == [
        "Iterator",
        "Path",
        "SidecarPrepareSpawnAuditReadRepository",
        "V3StoreIdentityError",
        "V3StorePathError",
        "open_read_only_sidecar_prepare_spawn_audit_repository",
        "validate_existing_store",
    ]
