"""Verify recorded synthetic settlement evidence and SQLite byte preservation."""

import hashlib
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path

import pytest
from fixtures.v3_07k_settlement_evidence_fixture import (
    DB_NAME,
    SQLITE_COMPANIONS,
    SettlementFixtureReadError,
    read_settlement_fixture,
    write_settlement_fixture,
)


@pytest.fixture
def settlement_root(tmp_path: Path) -> Path:
    root = tmp_path / "settlement evidence #07k %"
    write_settlement_fixture(root)
    return root


def _snapshot(root: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.iterdir()
    }


@contextmanager
def _preserves_files(root: Path, *companions: str):
    before = _snapshot(root)
    assert before.keys() == {DB_NAME, *companions}
    try:
        yield
    finally:
        assert _snapshot(root) == before, "readback changed SQLite inventory or bytes"


def test_exact_canonical_pair_returns_recorded_facts_only(settlement_root):
    with _preserves_files(settlement_root):
        evidence = read_settlement_fixture(
            settlement_root, market_id="resolved", strategy_id="selected"
        )

    assert evidence is not None
    assert asdict(evidence) == {
        "market_id": "resolved",
        "strategy_id": "selected",
        "resolved_at": "2026-08-20T18:00:00Z",
        "winning_outcome": "away",
        "execution_status": "not_executed",
    }


@pytest.mark.parametrize(
    ("market_id", "strategy_id"),
    [
        ("unresolved", "pending"),
        ("resolved-no-result", "missing"),
        ("resolved", "unknown"),
        ("unresolved", "selected"),
        ("resolved", "previous"),
    ],
    ids=[
        "unresolved",
        "resolution-only",
        "unknown-strategy",
        "wrong-market",
        "superseded-lineage",
    ],
)
def test_inapplicable_pair_returns_no_evidence(settlement_root, market_id, strategy_id):
    with _preserves_files(settlement_root):
        assert read_settlement_fixture(
            settlement_root, market_id=market_id, strategy_id=strategy_id
        ) is None


@pytest.mark.parametrize(
    ("mutation", "value"),
    [
        (
            "UPDATE strategy_results SET market_id = ? WHERE strategy_id = 'selected'",
            "unresolved",
        ),
        (
            "UPDATE strategy_results SET winning_outcome = ? "
            "WHERE strategy_id = 'selected'",
            "draw",
        ),
        (
            "UPDATE strategy_results SET resolved_at = ? "
            "WHERE strategy_id = 'selected'",
            "2026-08-20T19:00:00Z",
        ),
        (
            "UPDATE strategy_results SET execution_status = ? "
            "WHERE strategy_id = 'selected'",
            "executed",
        ),
    ],
    ids=["result-market", "outcome", "resolution-time", "executed-status"],
)
def test_inconsistent_record_returns_no_evidence(settlement_root, mutation, value):
    with closing(sqlite3.connect(settlement_root / DB_NAME)) as writer, writer:
        assert writer.execute(mutation, (value,)).rowcount == 1

    with _preserves_files(settlement_root):
        assert read_settlement_fixture(
            settlement_root, market_id="resolved", strategy_id="selected"
        ) is None


@pytest.mark.parametrize(
    "deletion",
    [
        "DELETE FROM market_resolutions WHERE market_id = 'resolved'",
        "DELETE FROM strategy_results WHERE strategy_id = 'selected'",
    ],
    ids=["missing-resolution", "no-fallback-to-previous"],
)
def test_partial_pair_returns_no_evidence(settlement_root, deletion):
    with closing(sqlite3.connect(settlement_root / DB_NAME)) as writer, writer:
        assert writer.execute(deletion).rowcount == 1

    with _preserves_files(settlement_root):
        assert read_settlement_fixture(
            settlement_root, market_id="resolved", strategy_id="selected"
        ) is None


@pytest.mark.parametrize("companion", SQLITE_COMPANIONS)
def test_unexpected_companion_is_refused_without_changes(settlement_root, companion):
    (settlement_root / companion).write_bytes(b"07K companion sentinel")
    with _preserves_files(settlement_root, companion):
        with pytest.raises(SettlementFixtureReadError) as refusal:
            read_settlement_fixture(
                settlement_root, market_id="resolved", strategy_id="selected"
            )
        assert refusal.value.args == ("settlement_fixture_unavailable",)


def test_closed_wal_fixture_is_refused_before_any_read(tmp_path, monkeypatch):
    root = tmp_path / "closed wal fixture"
    write_settlement_fixture(root)
    with closing(sqlite3.connect(root / DB_NAME)) as writer:
        assert writer.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
    assert {path.name for path in root.iterdir()} == {DB_NAME}

    def refuse_connect(*args, **kwargs):
        pytest.fail("readback tried to open a WAL-format fixture")

    monkeypatch.setattr(sqlite3, "connect", refuse_connect)
    with _preserves_files(root):
        with pytest.raises(SettlementFixtureReadError) as refusal:
            read_settlement_fixture(root, market_id="resolved", strategy_id="selected")
        assert refusal.value.args == ("settlement_fixture_unavailable",)


@pytest.mark.parametrize("make_alias", [Path.symlink_to, Path.hardlink_to])
def test_aliased_fixture_is_refused_before_any_read(tmp_path, monkeypatch, make_alias):
    external = tmp_path / "synthetic-external.db"
    external.write_bytes(b"external fixture sentinel")
    root = tmp_path / "alias fixture"
    root.mkdir()
    alias = root / DB_NAME
    make_alias(alias, external)
    before = external.stat(), alias.lstat()

    def refuse_open(*args, **kwargs):
        pytest.fail("readback tried to open an aliased fixture")

    monkeypatch.setattr(Path, "open", refuse_open)
    monkeypatch.setattr(sqlite3, "connect", refuse_open)
    with pytest.raises(SettlementFixtureReadError) as refusal:
        read_settlement_fixture(root, market_id="resolved", strategy_id="selected")

    assert refusal.value.args == ("settlement_fixture_unavailable",)
    assert set(root.iterdir()) == {alias}
    assert (external.stat(), alias.lstat()) == before


@pytest.mark.parametrize("alias_parent", [False, True], ids=["root", "ancestor"])
def test_aliased_fixture_root_is_refused_before_any_read(
    tmp_path, monkeypatch, alias_parent
):
    external_parent = tmp_path / "external fixture parent"
    external_parent.mkdir()
    external = external_parent / "fixture"
    write_settlement_fixture(external)
    alias = tmp_path / "alias fixture"
    alias.symlink_to(
        external_parent if alias_parent else external, target_is_directory=True
    )
    root = alias / external.name if alias_parent else alias
    before = {path.name: path.lstat() for path in external.iterdir()}
    assert before.keys() == {DB_NAME}
    alias_before = alias.lstat()

    def refuse_open(*args, **kwargs):
        pytest.fail("readback tried to open a redirected fixture")

    monkeypatch.setattr(Path, "open", refuse_open)
    monkeypatch.setattr(sqlite3, "connect", refuse_open)
    with pytest.raises(SettlementFixtureReadError) as refusal:
        read_settlement_fixture(root, market_id="resolved", strategy_id="selected")

    assert refusal.value.args == ("settlement_fixture_unavailable",)
    assert {path.name: path.lstat() for path in external.iterdir()} == before
    assert alias.lstat() == alias_before
