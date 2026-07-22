from pathlib import Path

import pytest

from trader.storage import Storage
from trader.strategy_management import (
    StrategyVersionRow,
    list_strategy_versions,
    promote_strategy,
    retire_strategy,
)

CONFIG_TWO_VERSIONS = """\
[risk]
per_match_fraction = "0.01"

[trading]
mode = "manual"

[competitions]
codes = ["epl"]

[[strategies]]
key = "football_1x2_coverage"
version = "1.0.0"
lifecycle = "live"
payload_schema_version = 1
parameters = { balanced_single_threshold = "0.60" }

[[strategies]]
key = "football_1x2_coverage"
version = "1.1.0"
lifecycle = "shadow"
payload_schema_version = 1
parameters = { balanced_single_threshold = "0.55" }
"""

CONFIG_ONE_VERSION = """\
[risk]
per_match_fraction = "0.01"
per_match_cap_usd = "5"
daily_fraction = "0.05"
daily_cap_usd = "25"
unresolved_fraction = "0.10"
unresolved_cap_usd = "50"

[trading]
mode = "manual"

[competitions]
codes = ["epl"]

[[strategies]]
key = "football_1x2_coverage"
version = "1.0.0"
lifecycle = "live"
payload_schema_version = 1
parameters = { balanced_single_threshold = "0.60" }
"""


def test_promote_sets_target_live_and_retires_previous_live() -> None:
    result = promote_strategy(CONFIG_TWO_VERSIONS, "football_1x2_coverage", "1.1.0")
    assert 'version = "1.1.0"\nlifecycle = "live"' in result
    assert 'version = "1.0.0"\nlifecycle = "retired"' in result


def test_promote_preserves_other_sections_and_comments() -> None:
    config = (
        CONFIG_TWO_VERSIONS.replace(
            '[risk]\n', '# risk section\n[risk]\n'
        )
    )
    result = promote_strategy(config, "football_1x2_coverage", "1.1.0")
    assert "# risk section" in result
    assert 'per_match_fraction = "0.01"' in result


def test_promote_unknown_version_raises() -> None:
    with pytest.raises(LookupError):
        promote_strategy(CONFIG_TWO_VERSIONS, "football_1x2_coverage", "9.9.9")


def test_promote_unknown_key_raises() -> None:
    with pytest.raises(LookupError):
        promote_strategy(CONFIG_TWO_VERSIONS, "no_such_key", "1.1.0")


def test_promote_already_live_is_idempotent() -> None:
    result = promote_strategy(CONFIG_TWO_VERSIONS, "football_1x2_coverage", "1.0.0")
    assert 'version = "1.0.0"\nlifecycle = "live"' in result
    assert 'version = "1.1.0"\nlifecycle = "shadow"' in result


def test_promote_result_parses_and_keeps_one_live(tmp_path: Path) -> None:
    from trader.config import load_config

    config_path = tmp_path / "config.toml"
    config_path.write_text(
        promote_strategy(CONFIG_TWO_VERSIONS, "football_1x2_coverage", "1.1.0"),
        encoding="utf-8",
    )
    config = load_config(config_path)
    live = [s for s in config.strategies if s.lifecycle.value == "live"]
    retired = [s for s in config.strategies if s.lifecycle.value == "retired"]
    assert len(live) == 1
    assert live[0].version == "1.1.0"
    assert any(s.version == "1.0.0" for s in retired)


def test_retire_sets_target_retired() -> None:
    result = retire_strategy(CONFIG_TWO_VERSIONS, "football_1x2_coverage", "1.1.0")
    assert 'version = "1.1.0"\nlifecycle = "retired"' in result
    # the live 1.0.0 stays live (retiring a shadow must not promote anything)
    assert 'version = "1.0.0"\nlifecycle = "live"' in result


def test_retire_unknown_version_raises() -> None:
    with pytest.raises(LookupError):
        retire_strategy(CONFIG_TWO_VERSIONS, "football_1x2_coverage", "9.9.9")


def test_list_strategy_versions_reports_lifecycle_and_counts(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    # add a strategy referencing the default definition and a strategy_result
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO markets(market_id, event_id, league, title, starts_at,
                rules, rules_verified, neg_risk, payload_json)
            VALUES ('m1', 'e1', 'epl', 'A v B', '2026-07-17T12:00:00Z',
                '90-minute', 1, 0, '{}')
            """
        )
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at, "
            "assessment_json) VALUES ('r1', 'm1', 'T24', '2026-07-16T10:00:00Z', '{}')"
        )
        defn = conn.execute(
            "SELECT id FROM strategy_definitions WHERE strategy_key=? AND version=?",
            ("football_1x2_coverage", "1.0.0"),
        ).fetchone()
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode, status, "
            "valid_until, payload_json, strategy_definition_id, decision_phase, "
            "payload_schema_version, definition_lifecycle, parameters_json, "
            "code_revision, created_at) VALUES "
            "('s1', 'r1', 'm1', 'conservative', 'candidate', '2026-07-17T10:00:00Z', "
            "'{}', ?, 'T24', 1, 'live', '{}', 'rev', '2026-07-16T10:00:00Z')",
            (defn["id"],),
        )
        conn.execute(
            "INSERT INTO strategy_results(strategy_id, market_id, resolved_at, "
            "winning_outcome, decision_hit, decision_return_per_share, "
            "execution_status, realized_pnl, payload_json) VALUES "
            "('s1', 'm1', '2026-07-17T12:00:00Z', 'home', 1, '0.26', "
            "'executed', '1.25', '{}')"
        )
    try:
        from trader.config import load_config

        config_path = tmp_path / "config.toml"
        config_path.write_text(CONFIG_ONE_VERSION, encoding="utf-8")
        config = load_config(config_path)
        rows = list_strategy_versions(config, db)
        assert len(rows) == 1
        row = rows[0]
        assert isinstance(row, StrategyVersionRow)
        assert row.key == "football_1x2_coverage"
        assert row.version == "1.0.0"
        assert row.lifecycle == "live"
        assert row.generated_count == 1
        assert row.executed_count == 1
    finally:
        db.close()


def test_app_promote_updates_config_file_and_database(tmp_path: Path) -> None:
    from trader.cli import CodexTraderApp

    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG_TWO_VERSIONS, encoding="utf-8")
    app = CodexTraderApp(
        config_path=config_path, db_path=tmp_path / "trader.db"
    )
    message = app.strategy_promote(key="football_1x2_coverage", version="1.1.0")
    assert "promoted" in message

    # config file on disk reflects the edit
    on_disk = config_path.read_text(encoding="utf-8")
    assert 'version = "1.1.0"\nlifecycle = "live"' in on_disk
    assert 'version = "1.0.0"\nlifecycle = "retired"' in on_disk

    # in-memory config and database both re-synced immediately
    live = [
        s for s in app.config.strategies if s.lifecycle.value == "live"
    ]
    assert len(live) == 1
    assert live[0].version == "1.1.0"
    db_lifecycle = {
        (row["strategy_key"], row["version"]): row["lifecycle"]
        for row in app.storage.conn.execute(
            "SELECT strategy_key, version, lifecycle FROM strategy_definitions"
        )
    }
    assert db_lifecycle[("football_1x2_coverage", "1.1.0")] == "live"
    assert db_lifecycle[("football_1x2_coverage", "1.0.0")] == "retired"
