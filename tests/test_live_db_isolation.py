"""Issue #119 regressions: tests are hard-isolated from the live runtime DB.

Covers the triage acceptance list (comment 5466190338):
- default pytest entrypoints use the per-test tmp DB, never the live DB
- test mode with explicit relative ``data/trader.db``: refused
- test mode with explicit absolute live path: refused
- symlink alias to the live DB: refused
- ``/tmp/.../data/trader.db``: allowed
- pytest-launched CLI subprocess inherits the tmp DB override
- production mode (test flag unset) defaults to ``data/trader.db`` legally
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import write_sanitized_config

from trader.dbpaths import (
    DB_PATH_ENV,
    LiveDatabaseAccessError,
    guard_live_db,
    is_test_mode,
    live_db_path,
    resolve_db_path,
)
from trader.storage import Storage


def test_conftest_autouse_fixture_sets_tmp_db_override():
    # Every test inherits the autouse fixture: the env override must point
    # into tmp_path, never at the live repository database.
    assert os.environ.get(DB_PATH_ENV)
    resolved = Path(os.environ[DB_PATH_ENV]).resolve()
    assert resolved != live_db_path()
    assert "tmp" in str(resolved)


def test_resolve_db_path_env_override_wins_over_default():
    assert resolve_db_path(None) == Path(os.environ[DB_PATH_ENV])


def test_resolve_db_path_explicit_wins_over_env():
    assert resolve_db_path(Path("somewhere/else.db")) == Path("somewhere/else.db")


def test_resolve_db_path_default_when_env_unset(monkeypatch):
    monkeypatch.delenv(DB_PATH_ENV, raising=False)
    assert resolve_db_path(None) == Path("data/trader.db")


def test_storage_open_default_test_run_uses_env_override(tmp_path):
    # Opening with the ambient (fixture-injected) override works and lands
    # in tmp, not at the live path.
    db = Path(os.environ[DB_PATH_ENV])
    storage = Storage.open(db)
    storage.close()
    assert db.exists()
    if live_db_path().exists():
        assert not live_db_path().samefile(db)


def test_test_mode_relative_live_path_refused():
    assert is_test_mode()
    with pytest.raises(LiveDatabaseAccessError):
        Storage.open(Path("data/trader.db"))


def test_test_mode_absolute_live_path_refused():
    with pytest.raises(LiveDatabaseAccessError):
        Storage.open(live_db_path())


def test_test_mode_symlink_alias_to_live_db_refused(tmp_path):
    alias = tmp_path / "alias.db"
    alias.symlink_to(live_db_path())
    with pytest.raises(LiveDatabaseAccessError):
        Storage.open(alias)


def test_tmp_path_named_trader_db_allowed(tmp_path):
    # A path literally named data/trader.db under /tmp must be allowed.
    db = tmp_path / "data" / "trader.db"
    storage = Storage.open(db)
    storage.close()
    assert db.exists()


def test_guard_noop_in_production_mode(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert not is_test_mode()
    # Must not raise even for the live path itself.
    guard_live_db(live_db_path())
    guard_live_db(Path("data/trader.db"))


PROPOSAL_JSON = {
    "proposal_schema_version": 1,
    "proposal_id": "i119-isolation-probe",
    "strategy_key": "football_1x2_bounded_loss",
    "base_version": "1.1.1",
    "hypothesis": "probe hypothesis for db isolation regression",
    "falsification": "probe falsification",
    "changes": {"minimum_top_probability": "0.38"},
    "evidence": {"resolved_sample_count": 42, "references": []},
    "created_at": "2026-08-30T00:00:00Z",
    "source": "test",
}


def _enable_evolution_sentinel(sp, tmp_path):
    sentinel = tmp_path / "data" / "evolution" / ".enabled"
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.touch()
    sp.ENABLED_SENTINEL = sentinel
    # P1-1 review: submit_proposal now load_or_bootstraps the lesson
    # registry — keep these repo-cwd tests hermetic.
    sp.LESSONS_REGISTRY_ROOT = tmp_path / "data" / "lesson-registry"


def test_submit_proposal_real_path_defaults_to_tmp_db(tmp_path, monkeypatch):
    """The exact #119 incident path: tests/test_submit_proposal.py ->
    scripts.submit_proposal.submit_proposal() with NO explicit db_path.
    It must resolve the conftest env override (tmp DB), never the live DB."""
    import scripts.submit_proposal as sp

    _enable_evolution_sentinel(sp, tmp_path)
    # Sanitized config: the production config.toml legitimately registers
    # shadow v1.2.0 (evo-20260912-001), which would make the materializer
    # BLOCK this proposal at step 1 — before the db_path is ever consumed.
    # Dropping only shadow blocks keeps the DB-isolation path under test.
    config = write_sanitized_config(tmp_path / "config.toml")
    proposal = tmp_path / "proposal.json"
    import json

    proposal.write_text(json.dumps(PROPOSAL_JSON))

    captured: dict[str, str] = {}

    def _capture(db_path, config_path, strategy_key):
        captured["db"] = str(Path(db_path).resolve())
        return 0

    monkeypatch.setattr(sp, "_authoritative_resolved_count", _capture)
    sp.submit_proposal(proposal, config_path=config, dry_run=True)
    assert Path(captured["db"]) == Path(os.environ[DB_PATH_ENV]).resolve()
    assert captured["db"] != live_db_path()


def test_submit_proposal_real_path_refuses_explicit_live_db(tmp_path, monkeypatch):
    """Same real path, but an explicit live db_path must fail closed."""
    import scripts.submit_proposal as sp

    _enable_evolution_sentinel(sp, tmp_path)
    config = write_sanitized_config(tmp_path / "config.toml")
    proposal = tmp_path / "proposal.json"
    import json

    proposal.write_text(json.dumps(PROPOSAL_JSON))
    with pytest.raises(LiveDatabaseAccessError):
        sp.submit_proposal(
            proposal, config_path=config, db_path="data/trader.db", dry_run=True
        )


def test_real_entrypoint_subprocess_consumes_env_override(tmp_path):
    """A pytest-launched subprocess running the REAL submit_proposal
    entrypoint (no explicit --db) must resolve the inherited env override."""
    import json

    config = write_sanitized_config(tmp_path / "config.toml")
    proposal = tmp_path / "proposal.json"
    proposal.write_text(json.dumps(PROPOSAL_JSON))
    script = (
        "import sys, os, json\n"
        "sys.path.insert(0, '.')\n"
        "from pathlib import Path\n"
        "import scripts.submit_proposal as sp\n"
        "sp.ENABLED_SENTINEL = Path(sys.argv[1]) / 'data/evolution/.enabled'\n"
        "sp.LESSONS_REGISTRY_ROOT = (\n"
        "    Path(sys.argv[1]) / 'data/lesson-registry'\n"
        ")\n"
        "sp.ENABLED_SENTINEL.parent.mkdir(parents=True, exist_ok=True)\n"
        "sp.ENABLED_SENTINEL.touch()\n"
        "captured = {}\n"
        "sp._authoritative_resolved_count = (\n"
        "    lambda db, cfg, k: (captured.__setitem__('db', str(db)), 0)[1]\n"
        ")\n"
        "sp.submit_proposal(Path(sys.argv[2]), config_path=sys.argv[3], dry_run=True)\n"
        "print('DBCAP=' + captured.get('db', 'MISSING'))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), str(proposal), str(config)],
        cwd=Path(__file__).resolve().parents[1],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    line = [ln for ln in result.stdout.splitlines() if ln.startswith("DBCAP=")]
    assert line, result.stdout + result.stderr
    assert Path(line[0][len("DBCAP="):]).resolve() == Path(
        os.environ[DB_PATH_ENV]
    ).resolve()
