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


# --- issue #427/#434: shared V1S shadow-arm test helpers --------------------
#
# These helpers were originally defined inside
# ``tests/test_i427_satdata.py``; the #434 review (P1) found that
# ``from tests.test_i427_satdata import ...`` is shadowed by a
# top-level ``tests`` package that py-order-utils installs into
# site-packages, breaking pytest collection for ANY test file that
# uses the ``tests.`` prefix. Test modules import them plain:
# ``from conftest import _candidate, _WritingSpawn`` (the tests dir is
# on sys.path under pytest's default prepend import mode, and each
# test module also inserts it explicitly).

NOW = "2026-10-16T00:00:00+00:00"


def _candidate(
    market_id: str = "market-1",
    key: str = "lal-a-b",
    kickoff=None,
):
    from datetime import UTC, datetime

    from trader.daily import DailyCandidate

    kickoff = kickoff or datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id=market_id,
        event_id="event-1",
        question=f"Will {key} home team win?",
        competition="LAL",
        home_team="RC Celta de Vigo",
        away_team="FC Barcelona",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


class _WritingSpawn:
    """Deterministic spawn stub: writes a valid v2 research artifact."""

    def __init__(self, effective_model="kimi/kimi-for-coding", fallback=False):
        self.effective_model = effective_model
        self.fallback = fallback
        self.messages: list[dict] = []
        self.model_overrides: list = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        import json
        from pathlib import Path
        from types import SimpleNamespace

        from trader.delegation import FallbackLayer, FallbackReason

        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        self.messages.append(envelope)
        self.model_overrides.append(kwargs.get("model_override"))
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "market_id": envelope["candidate"]["market_id"],
                    "researched_at": NOW,
                    "forecast_probabilities": {
                        "home": "0.55",
                        "draw": "0.25",
                        "away": "0.20",
                    },
                    "confidence": "medium",
                    "evidence": [
                        {
                            "claim": "home side favored",
                            "source_url": "https://example.com/x",
                            "source_name": "example",
                            "published_at": "2026-10-15T00:00:00Z",
                        }
                    ],
                    "veto_reasons": [],
                    "limitations": [],
                    "contrary_case": "away counterattack risk",
                    "summary": "home favorite",
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(
            returncode=0,
            effective_model=self.effective_model,
            fallback_used=self.fallback,
            fallback_layer=(
                FallbackLayer.NATIVE_PROVIDER if self.fallback else FallbackLayer.NONE
            ),
            fallback_reason=(FallbackReason.QUOTA if self.fallback else None),
            raw_trace={},
        )
