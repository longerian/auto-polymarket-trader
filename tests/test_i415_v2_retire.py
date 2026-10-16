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


def _fake_finalize_capturer(monkeypatch):
    """Instrument trader.cli so a finalize pass records which
    preflight flavor was selected (paper-baseline vs live)."""
    from types import SimpleNamespace

    from trader import cli

    calls: dict[str, object] = {}

    class FakeExecutionService:
        def __init__(self, config, storage, public, live):
            calls["ctor_live"] = live

        def preflight_strategy(self, strategy_id, now):  # pragma: no cover
            raise AssertionError("live preflight must not be invoked")

        def paper_baseline_preflight_strategy(  # pragma: no cover
            self, strategy_id, now
        ):
            raise AssertionError(
                "paper-baseline preflight must not be selected post-retire"
            )

    captured: dict[str, object] = {}

    def fake_finalize_daily_run(**kwargs):
        captured["preflight"] = kwargs["preflight_strategy"]
        result = SimpleNamespace(
            run_id=kwargs["run_id"],
            plan=SimpleNamespace(candidates=[], ),
            plan_markdown="",
        )
        captured["result"] = result
        return result

    monkeypatch.setattr(cli, "ExecutionService", FakeExecutionService)
    monkeypatch.setattr(cli, "finalize_daily_run", fake_finalize_daily_run)
    return calls, captured


def test_cli_daily_finalize_uses_live_preflight_when_retired(
    monkeypatch,
) -> None:
    """#415 P0 regression: with strategy_v2.enabled=true but the V2
    lifecycle RETIRED (the production close-on-retire state), the
    daily finalize must select the LIVE preflight — not the
    paper-baseline one that raises on the missing freeze context."""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from trader import cli

    calls, captured = _fake_finalize_capturer(monkeypatch)
    live = object()
    app = cli.CodexTraderApp.__new__(cli.CodexTraderApp)
    app.config = SimpleNamespace(strategy_v2=SimpleNamespace(enabled=True))
    app.storage = object()
    app._public = object()
    app._live = live
    app.runs_dir = "/tmp/runs"
    app._wall_clock = lambda: datetime.now(UTC)

    app.daily_finalize(run_id="20261016T000000Z")

    # live preflight flavor selected: constructor got the live
    # gateway (not the paper-safe None) and the bound preflight is
    # the live one, not the paper baseline.
    assert calls["ctor_live"] is live
    preflight = captured["preflight"]
    assert (
        getattr(preflight, "__name__", "") == "preflight_strategy"
    ), "must NOT select paper_baseline_preflight_strategy"


def test_cli_finalize_t24_uses_live_preflight_when_retired(
    monkeypatch,
) -> None:
    """#415 P0 regression: same lifecycle-aware gate for the T+24
    finalize — enabled=true + RETIRED must take the live preflight."""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from trader import cli

    calls, captured = _fake_finalize_capturer(monkeypatch)
    actions = cli._CodexWorkflowActions.__new__(cli._CodexWorkflowActions)
    actions.app = SimpleNamespace(
        config=SimpleNamespace(strategy_v2=SimpleNamespace(enabled=True)),
        storage=object(),
        public=object(),
        runs_dir="/tmp/runs",
    )
    def preflight_strategy(strategy_id, now):
        return "live"

    actions._execution = lambda: SimpleNamespace(
        preflight_strategy=preflight_strategy
    )

    actions.finalize_t24("20261016T000000Z", datetime.now(UTC))

    # live flavor: the paper-baseline service was never built and
    # the selected preflight is the live one
    assert "ctor_live" not in calls
    preflight = captured["preflight"]
    assert (
        getattr(preflight, "__name__", "") == "preflight_strategy"
    ), "must NOT select paper_baseline_preflight_strategy"
