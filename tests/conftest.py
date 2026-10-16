# conftest.py — shared test fixtures for the promotion test-suite.

import importlib.util
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]



def sanitized_config_text(source: Path) -> str:
    """Return config.toml text without ``lifecycle = "shadow"`` strategy blocks.

    The production repo config legitimately registers an active shadow
    experiment (e.g. v1.2.0 — evo-20260912-001). Tests that assert
    materialization outcomes must not inherit that registration, or the
    materializer correctly answers BLOCKED ("an active shadow experiment
    already exists for this strategy key"). This helper copies the real
    config and drops ONLY top-level ``[[strategies]]`` blocks whose
    lifecycle is ``shadow`` — every other table/section survives intact.
    """
    lines = source.read_text().splitlines(keepends=True)
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        if lines[i].startswith("[[strategies]]"):
            j = i + 1
            while j < n and not lines[j].startswith("["):
                j += 1
            block = lines[i:j]
            if not any('lifecycle = "shadow"' in ln for ln in block):
                out.extend(block)
            i = j
        else:
            out.append(lines[i])
            i += 1
    return "".join(out)


def write_sanitized_config(dest: Path) -> Path:
    dest.write_text(sanitized_config_text(PROJECT_ROOT / "config.toml"))
    return dest


@pytest.fixture()
def mock_fresh_eval(monkeypatch):
    """Monkeypatch _run_fresh_canonical_evaluation to return the fixture report.

    Most tests use a fixture DB that doesn't have real conformance eval data.
    This fixture patches the fresh evaluation to return PAIRED_EVAL_REPORT,
    simulating "nothing changed since review". Tests that need the real
    fresh evaluation path simply don't request this fixture.
    """
    # Import PAIRED_EVAL_REPORT from the test module
    test_file = Path(__file__).parent / "test_promotion_decision.py"
    mod_name = "tests.test_promotion_decision"
    if mod_name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "test_promotion_decision", test_file
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    else:
        mod = sys.modules[mod_name]

    _fixture_report = dict(mod.PAIRED_EVAL_REPORT)
    monkeypatch.setattr(
        "trader.promotion_executor._run_fresh_canonical_evaluation",
        lambda *a, **kw: _fixture_report,
    )


# --- issue #119: hard test isolation from the live runtime DB ---------------
#
# Every test gets a per-test DB override via AUTO_POLYMARKET_DB_PATH pointing
# at tmp_path/data/trader.db. Subprocesses launched by tests inherit it
# through os.environ. Explicit db_path=... arguments still win; a second
# fail-closed guard in Storage.open refuses the live repo DB in test mode.

@pytest.fixture(autouse=True)
def _isolated_db_path(tmp_path, monkeypatch):
    env_db = tmp_path / "data" / "trader.db"
    monkeypatch.setenv("AUTO_POLYMARKET_DB_PATH", str(env_db))
    # PR #140 P0-4: football.db gets the SAME per-test double-layer
    # isolation as trader.db — autouse env override pointing at a
    # tmp_path location, inherited by pytest-spawned subprocesses via
    # os.environ. The fail-closed guard in FootballWarehouse.open()
    # remains the second line of defense.
    from trader.football.warehouse import FOOTBALL_DB_ENV

    env_football = tmp_path / "data" / "football" / "football.db"
    monkeypatch.setenv(FOOTBALL_DB_ENV, str(env_football))
    yield env_db


@pytest.fixture
def paper_v2_challenger(monkeypatch):
    """#415: EDGE_SIZED_V2 is RETIRED in the SSOT (per the #110 final
    adjudication 2026-10-16), which fail-closes the daily dual-paper
    sampling pass. Tests that exercise the dual-paper machinery
    (recovery / idempotency / dual-paper regressions) re-activate a
    PAPER copy of the challenger locally via this fixture — production
    keeps sampling disabled for a retired challenger."""
    from trader import daily, strategy_versions
    from trader.models import StrategyLifecycle

    paper = strategy_versions.EDGE_SIZED_V2_DEFINITION.model_copy(
        update={"lifecycle": StrategyLifecycle.PAPER}
    )
    monkeypatch.setattr(strategy_versions, "EDGE_SIZED_V2_DEFINITION", paper)
    monkeypatch.setattr(daily, "EDGE_SIZED_V2_DEFINITION", paper)
    return paper
