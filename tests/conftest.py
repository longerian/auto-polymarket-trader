import pytest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _bypass_fresh_eval_for_non_authoritative_tests(request):
    """Set _POLYMARKET_TEST_BYPASS_FRESH_EVAL for tests that use fixture DBs.

    The TestAuthoritativeEvidenceVerification class tests the fresh-evaluation
    path explicitly, so it does NOT get the bypass.
    """
    if not request.node.get_closest_marker("requires_fresh_eval"):
        import os
        old = os.environ.get("_POLYMARKET_TEST_BYPASS_FRESH_EVAL")
        os.environ["_POLYMARKET_TEST_BYPASS_FRESH_EVAL"] = "1"
        yield
        if old is None:
            os.environ.pop("_POLYMARKET_TEST_BYPASS_FRESH_EVAL", None)
        else:
            os.environ["_POLYMARKET_TEST_BYPASS_FRESH_EVAL"] = old
    else:
        yield
