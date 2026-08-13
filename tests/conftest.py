# conftest.py — shared test fixtures for the promotion test-suite.

import importlib.util
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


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
