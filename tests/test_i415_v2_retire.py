"""#415: retire edge-sized-v2 per the #110 final adjudication.

Final adjudication (2026-10-16, issuecomment-6204400049): V2 REJECTED
@ n=24 — the challenger is retired in place (v1.2.0 precedent). These
tests pin the SSOT flip and the production close-on-retire behaviour:

* the registered definition lifecycle is RETIRED (parameters/payload
  stay immutable; historical 2.0.0–2.6.1 rows untouched);
* the daily dual-paper generation flag is fail-closed against a
  RETIRED challenger — a retired challenger never samples new V2
  paper decisions, regardless of ``strategy_v2.enabled``.
"""

from __future__ import annotations

from trader.models import StrategyLifecycle
from trader.strategy_versions import (
    EDGE_SIZED_V2_DEFINITION,
    EDGE_SIZED_V2_VERSION,
)


def test_v2_definition_lifecycle_is_retired() -> None:
    """SSOT flip: PAPER → RETIRED (in place, per v1.2.0 precedent)."""
    assert EDGE_SIZED_V2_DEFINITION.lifecycle is StrategyLifecycle.RETIRED
    # identity knobs are untouched (immutable contract preserved)
    assert EDGE_SIZED_V2_DEFINITION.version == EDGE_SIZED_V2_VERSION
    assert EDGE_SIZED_V2_DEFINITION.parameters == {
        "blend_lambda": "0.25",
        "kelly_discount": "0.25",
        "min_net_edge": "0.02",
        "max_loss_fraction": "0.01",
    }


def test_daily_v2_pass_is_disabled_for_retired_challenger() -> None:
    """A RETIRED challenger must never generate new paper decisions —
    ``v2_sampling_enabled`` resolves False even when
    strategy_v2.enabled is true in config (#415 close-on-retire)."""
    from types import SimpleNamespace

    from trader import daily

    config = SimpleNamespace(
        strategy_v2=SimpleNamespace(enabled=True)
    )
    assert daily.v2_sampling_enabled(config) is False
    # disabled flag stays disabled
    config_off = SimpleNamespace(
        strategy_v2=SimpleNamespace(enabled=False)
    )
    assert daily.v2_sampling_enabled(config_off) is False
    # missing strategy_v2 section stays disabled
    assert daily.v2_sampling_enabled(SimpleNamespace()) is False
