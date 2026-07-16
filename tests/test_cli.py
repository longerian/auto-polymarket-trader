from decimal import Decimal
from types import SimpleNamespace

from trader.models import ExecutionMode


def test_sync_summary_displays_reconciliation_health() -> None:
    from trader.cli import _format_sync_summary

    message = _format_sync_summary(
        SimpleNamespace(
            open_orders=1,
            trades=3,
            positions=2,
            cash=Decimal("10"),
            position_value=Decimal("4"),
            equity=Decimal("14"),
            reconciled_orders=2,
            confirmed_fills=1,
            incomplete_orders=1,
            attribution_errors=0,
        )
    )

    assert "reconciled_orders=2" in message
    assert "confirmed_fills=1" in message
    assert "incomplete_orders=1" in message
    assert "attribution_errors=0" in message


class FakeCliApp:
    def __init__(self):
        self.live_gateway_build_count = 0
        self.calls = []
        self.config = SimpleNamespace(
            trading=SimpleNamespace(mode=ExecutionMode.MANUAL)
        )

    def scan(self, *, hours: int) -> str:
        self.calls.append(("scan", hours))
        return "scan ok"

    def daily_prepare(self, *, hours: int) -> str:
        self.calls.append(("daily-prepare", hours))
        return "daily prepare ok"

    def daily_finalize(self, *, run_id: str) -> str:
        self.calls.append(("daily-finalize", run_id))
        return "daily finalize ok"

    def daily_recheck_prepare(self, *, run_id: str, hours_before: int) -> str:
        self.calls.append(("daily-recheck-prepare", run_id, hours_before))
        return "daily recheck prepare ok"

    def daily_recheck_finalize(self, *, run_id: str) -> str:
        self.calls.append(("daily-recheck-finalize", run_id))
        return "daily recheck finalize ok"

    def daily_execute(self, *, run_id: str, approved: bool) -> str:
        self.calls.append(("daily-execute", run_id, approved))
        return "daily execute ok"

    def diagnose_leagues(self, *, days: int) -> str:
        self.calls.append(("diagnose-leagues", days))
        return "diagnose ok"

    def calculate(self, *, research_path: str, mode: str | None = None) -> str:
        self.calls.append(("calculate", research_path, mode))
        return "calculate ok"

    def execute(self, *, strategy_id: str, approved: bool) -> str:
        self.calls.append(("execute", strategy_id, approved))
        return "execute ok"

    def sync(self) -> str:
        self.calls.append(("sync",))
        return "sync ok"

    def settle(self, *, market_id: str | None) -> str:
        self.calls.append(("settle", market_id))
        return "settle ok"

    def preflight_live(self) -> str:
        self.calls.append(("preflight-live",))
        return "preflight ready"

    def preflight_strategy(self, *, strategy_id: str) -> str:
        self.calls.append(("preflight-strategy", strategy_id))
        return "strategy preflight: READY"

    def report(
        self,
        *,
        days: int,
        strategy_key: str | None = None,
        strategy_version: str | None = None,
    ) -> str:
        self.calls.append(("report", days, strategy_key, strategy_version))
        return "report ok"

    def cancel_all(self) -> str:
        self.calls.append(("cancel-all",))
        return "cancel ok"


def test_execute_requires_approve_flag_in_manual_mode(capsys):
    from trader.cli import main

    app = FakeCliApp()

    code = main(["execute", "--strategy", "s1"], app=app)

    assert code == 2
    assert "--approve" in capsys.readouterr().err
    assert app.calls == []


def test_daily_execute_requires_manual_approval_and_dispatches_when_approved(
    capsys,
) -> None:
    from trader.cli import main

    app = FakeCliApp()
    assert main(["daily-execute", "--run", "20260713T120000Z"], app=app) == 2
    assert app.calls == []
    assert "--approve" in capsys.readouterr().err

    assert main(
        ["daily-execute", "--run", "20260713T120000Z", "--approve"],
        app=app,
    ) == 0
    assert app.calls == [
        ("daily-execute", "20260713T120000Z", True)
    ]
    assert "daily execute ok" in capsys.readouterr().out


def test_scan_and_calculate_do_not_initialize_live_gateway(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["scan", "--hours", "24"], app=app) == 0
    assert (
        main(
            ["calculate", "--research", "tests/fixtures/research_high_aligned.json"],
            app=app,
        )
        == 0
    )
    assert main(["report", "--days", "30"], app=app) == 0
    assert main(["diagnose-leagues", "--days", "30"], app=app) == 0
    assert app.live_gateway_build_count == 0
    assert "scan ok" in capsys.readouterr().out


def test_report_dispatches_strategy_version_filters(capsys) -> None:
    from trader.cli import main

    app = FakeCliApp()

    code = main(
        [
            "report",
            "--days",
            "30",
            "--strategy-key",
            "football_1x2_coverage",
            "--strategy-version",
            "1.1.0",
        ],
        app=app,
    )

    assert code == 0
    assert app.calls == [
        ("report", 30, "football_1x2_coverage", "1.1.0")
    ]
    assert "report ok" in capsys.readouterr().out


def test_daily_commands_dispatch_with_explicit_run_boundary(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["daily-prepare", "--hours", "48"], app=app) == 0
    assert (
        main(["daily-finalize", "--run", "20260713T120000Z"], app=app)
        == 0
    )
    assert app.calls == [
        ("daily-prepare", 48),
        ("daily-finalize", "20260713T120000Z"),
    ]
    assert app.live_gateway_build_count == 0
    output = capsys.readouterr().out
    assert "daily prepare ok" in output
    assert "daily finalize ok" in output


def test_daily_recheck_prepare_dispatches_without_live_gateway(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(
        [
            "daily-recheck-prepare",
            "--run",
            "20260713T120000Z",
            "--hours-before",
            "2",
        ],
        app=app,
    ) == 0
    assert app.calls == [
        ("daily-recheck-prepare", "20260713T120000Z", 2)
    ]
    assert app.live_gateway_build_count == 0
    assert "daily recheck prepare ok" in capsys.readouterr().out


def test_daily_recheck_finalize_dispatches_explicit_run(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(
        ["daily-recheck-finalize", "--run", "20260713T120000Z"], app=app
    ) == 0
    assert app.calls == [
        ("daily-recheck-finalize", "20260713T120000Z")
    ]
    assert "daily recheck finalize ok" in capsys.readouterr().out


def test_preflight_live_dispatches_without_approval_flag(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["preflight-live"], app=app) == 0
    assert app.calls == [("preflight-live",)]
    assert "preflight ready" in capsys.readouterr().out


def test_settle_dispatches_as_public_only_command(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["settle", "--market-id", "market-1"], app=app) == 0
    assert app.calls == [("settle", "market-1")]
    assert app.live_gateway_build_count == 0
    assert "settle ok" in capsys.readouterr().out


def test_preflight_strategy_dispatches_without_approval_flag(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["preflight-strategy", "--strategy", "s1"], app=app) == 0
    assert app.calls == [("preflight-strategy", "s1")]
    assert "strategy preflight: READY" in capsys.readouterr().out


def test_strategy_preflight_formatter_explains_no_trade_without_side_effects():
    from trader.cli import _format_strategy_preflight

    report = SimpleNamespace(
        ready=False,
        strategy_id="s1",
        mode="conservative",
        covered_outcomes=("home", "draw"),
        execution_mode="manual",
        geo_blocked=True,
        account_config_matches=False,
        cash=Decimal("58.1985"),
        equity=Decimal("68.5476"),
        collateral_allowance=Decimal("1e30"),
        open_orders=0,
        positions=6,
        limit_price=Decimal("0.80"),
        current_ask=Decimal("0.80"),
        tick_size=Decimal("0.01"),
        min_order_size=Decimal("5"),
        minimum_required_cost=Decimal("4.00"),
        risk_budget=Decimal("0.685476"),
        target_size=Decimal("0.85"),
        principal=Decimal("0.6800"),
        worst_case_fee=Decimal("0.008824"),
        maximum_cost=Decimal("0.688824"),
        fee_rate=Decimal("0.05"),
        fee_exponent=1,
        fee_source="clob-market-v2",
        share_shortfall=Decimal("4.15"),
        budget_shortfall=Decimal("3.314524"),
        max_loss=Decimal("0.6800"),
        profit_if_hit=Decimal("0.1700"),
        blockers=("risk-sized order is below market minimum",),
    )

    message = _format_strategy_preflight(report)

    assert message.startswith("strategy preflight: NO TRADE")
    assert "covered=home+draw" in message
    assert "collateral_allowance=unlimited" in message
    assert "minimum_required_cost=4.00" in message
    assert "share_shortfall=4.15" in message
    assert "budget_shortfall=3.314524" in message
    assert "principal=0.6800" in message
    assert "worst_case_fee=0.008824" in message
    assert "maximum_cost=0.688824" in message
    assert "fee_rate=0.05" in message
    assert "fee_source=clob-market-v2" in message
    assert "side_effects=none" in message
    assert "blocker=risk-sized order is below market minimum" in message


def test_help_lists_all_commands(capsys):
    from trader.cli import main

    code = main(["--help"], app=FakeCliApp())

    assert code == 0
    help_text = capsys.readouterr().out
    for command in (
        "scan",
        "quote",
        "calculate",
        "execute",
        "sync",
        "preflight-live",
        "preflight-strategy",
        "report",
        "cancel-all",
        "diagnose-leagues",
        "daily-prepare",
        "daily-finalize",
        "daily-recheck-prepare",
        "daily-recheck-finalize",
        "daily-execute",
        "settle",
    ):
        assert command in help_text
