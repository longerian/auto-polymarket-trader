import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.execution import ExecutionRejected
from trader.models import ExecutionMode


def test_operations_payload_omits_expired_automation_directives(tmp_path) -> None:
    import trader.cli as cli
    from trader.automation import build_t2_directive
    from trader.operations import AdvanceResult
    from trader.operations_models import (
        WorkflowSource,
        WorkflowStage,
        WorkflowStatus,
    )

    now = datetime(2026, 8, 2, 12, tzinfo=UTC)
    # Issue #55 R2 (review blocker 3): a due-now directive inside its
    # usable window is surfaced (claimable durable work), while one past
    # the real usable cutoff (kickoff − 60s) stays omitted.
    due_now = build_t2_directive("wf-1", "due-now", now + timedelta(hours=1))
    past_cutoff = build_t2_directive(
        "wf-1", "past-cutoff", now + timedelta(seconds=30)
    )
    future = build_t2_directive("wf-1", "future", now + timedelta(hours=3))
    result = AdvanceResult(
        workflow_id="wf-1",
        source=WorkflowSource.AUTOMATION,
        status=WorkflowStatus.WAITING,
        stage=WorkflowStage.AWAITING_T2_WINDOW,
        required_action="wait_t2",
        automation_directives=(due_now, past_cutoff, future),
    )
    app = object.__new__(cli.CodexTraderApp)

    payload = app._operations_payload(
        result,
        now=now,
        remote_writes_allowed=False,
    )

    assert [row["market_id"] for row in payload["automation_directives"]] == [
        "due-now",
        "future",
    ]


def test_dashboard_command_does_not_construct_trading_app(monkeypatch) -> None:
    import trader.cli as cli

    calls: list[tuple[Path, str, int]] = []

    def forbidden_constructor():
        raise AssertionError("dashboard must not construct the trading app")

    def fake_serve(db_path: Path, host: str, port: int) -> None:
        calls.append((db_path, host, port))

    monkeypatch.setattr(cli, "CodexTraderApp", forbidden_constructor)
    monkeypatch.setattr(cli, "serve_dashboard", fake_serve, raising=False)

    assert cli.main(["dashboard", "--db", "data/trader.db", "--port", "8765"]) == 0
    assert calls == [(Path("data/trader.db"), "127.0.0.1", 8765)]


def test_dashboard_command_uses_loopback_defaults(monkeypatch) -> None:
    import trader.cli as cli

    calls: list[tuple[Path, str, int]] = []
    monkeypatch.setattr(
        cli,
        "serve_dashboard",
        lambda db_path, host, port: calls.append((db_path, host, port)),
        raising=False,
    )

    assert cli.main(["dashboard"], app=None) == 0
    # issue #119: under pytest the DB default resolves through the
    # AUTO_POLYMARKET_DB_PATH override, never the live data/trader.db.
    import os

    assert calls == [
        (Path(os.environ["AUTO_POLYMARKET_DB_PATH"]), "127.0.0.1", 8765)
    ]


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
            external_fills=4,
        )
    )

    assert "reconciled_orders=2" in message
    assert "confirmed_fills=1" in message
    assert "incomplete_orders=1" in message
    assert "attribution_errors=0" in message
    assert "external_fills=4" in message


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

    def reconcile(self) -> str:
        self.calls.append(("reconcile",))
        return "reconcile ok"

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

    def health(self) -> str:
        self.calls.append(("health",))
        return "health ok"

    def db_backup(self, *, backup_dir, keep) -> str:
        self.calls.append(("db-backup", backup_dir, keep))
        return "db-backup ok"

    def strategy_versions(self) -> str:
        self.calls.append(("strategy-versions",))
        return "strategy-versions ok"

    def strategy_promote(self, *, key, version) -> str:
        self.calls.append(("strategy-promote", key, version))
        return "strategy-promote ok"

    def strategy_retire(self, *, key, version) -> str:
        self.calls.append(("strategy-retire", key, version))
        return "strategy-retire ok"

    def notify(self) -> str:
        self.calls.append(("notify",))
        return "notify ok"


class FakeOperationsCliApp(FakeCliApp):
    def __init__(self):
        super().__init__()
        self.live = SimpleNamespace(post_count=0, cancel_count=0)
        self.prepared_approval = False

    def daily_run(
        self,
        *,
        workflow_id,
        market_id,
        source,
        hours,
        remote_writes_allowed,
        claim_token=None,
    ):
        self.calls.append(
            (
                "daily-run",
                workflow_id,
                market_id,
                source,
                hours,
                remote_writes_allowed,
            )
        )
        return {
            "workflow_id": workflow_id or "wf-1",
            "source": source,
            "status": "waiting",
            "stage": "awaiting_t24_research",
            "required_action": "research_t24",
            "artifacts": {"research_brief": "runs/research-brief.md"},
            "blockers": [],
            "approval_snapshot": None,
            "approval_fingerprint": None,
            "automation_directives": [],
            "remote_writes_allowed": remote_writes_allowed,
        }

    def daily_status(self, *, workflow_id):
        self.calls.append(("daily-status", workflow_id))
        self.prepared_approval = True
        return {
            "workflow_id": workflow_id or "wf-1",
            "source": "interactive",
            "status": "waiting",
            "stage": "awaiting_trade_approval",
            "required_action": "approve_trade",
            "artifacts": {},
            "blockers": [],
            "approval_snapshot": {"strategy_id": "s-1"},
            "approval_fingerprint": "a" * 64,
            "automation_directives": [],
            "remote_writes_allowed": False,
        }

    def daily_approve(
        self, *, workflow_id, strategy_id, fingerprint, phrase
    ):
        from trader.execution import ExecutionRejected

        if phrase != "approve the current strategy":
            raise ExecutionRejected("execution requires an exact approval phrase")
        if not self.prepared_approval or fingerprint != "a" * 64:
            raise ExecutionRejected("approval snapshot changed")
        self.calls.append(("daily-approve", workflow_id, strategy_id))
        self.live.post_count += 1
        return {
            "workflow_id": workflow_id,
            "strategy_id": strategy_id,
            "approval_fingerprint": fingerprint,
            "status": "submitted",
            "remote_order_id": "remote-1",
            "remote_writes_allowed": True,
        }

    def daily_auto_execute(
        self, *, workflow_id, market_id, claim_token=None, claim_token_file=None
    ):
        self.calls.append(
            ("daily-auto-execute", workflow_id, market_id, claim_token)
        )
        self.live.post_count += 1
        return {
            "workflow_id": workflow_id,
            "market_id": market_id,
            "status": "eligible",
            "required_action": "none",
            "blockers": [],
            "remote_order_id": "remote-auto-1",
            "remote_writes_allowed": True,
        }

    def diagnostics(self, *, open_only):
        self.calls.append(("diagnostics", open_only))
        return {
            "diagnostics": [],
            "open_only": open_only,
            "remote_writes_allowed": False,
        }


def test_execute_requires_approve_flag_in_manual_mode(capsys):
    from trader.cli import main

    app = FakeCliApp()

    code = main(["execute", "--strategy", "s1"], app=app)

    assert code == 2
    assert "--approve" in capsys.readouterr().err
    assert app.calls == []


@pytest.mark.parametrize(
    "argv",
    [
        ["execute", "--strategy", "s1", "--approve"],
        ["daily-execute", "--run", "20260713T120000Z", "--approve"],
    ],
)
def test_auto_mode_forbids_legacy_generic_execution_paths(capsys, argv):
    from trader.cli import main

    app = FakeCliApp()
    app.config.trading.mode = ExecutionMode.AUTO

    assert main(argv, app=app) == 2
    assert "daily-auto-execute" in capsys.readouterr().err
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


def test_reconcile_dispatches_without_remote_mutation(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["reconcile"], app=app) == 0
    assert app.calls == [("reconcile",)]
    assert app.live_gateway_build_count == 0
    assert "reconcile ok" in capsys.readouterr().out


def test_health_dispatches_without_live_gateway(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["health"], app=app) == 0
    assert app.calls == [("health",)]
    assert app.live_gateway_build_count == 0
    assert "health ok" in capsys.readouterr().out


def test_db_backup_dispatches_with_dir_and_keep(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(
        ["db-backup", "--dir", "backups", "--keep", "7"], app=app
    ) == 0
    assert app.calls == [("db-backup", "backups", 7)]
    assert "db-backup ok" in capsys.readouterr().out


def test_strategy_commands_dispatch(capsys):
    from trader.cli import main

    app = FakeCliApp()
    assert main(["strategy-versions"], app=app) == 0
    assert main(
        ["strategy-promote", "--key", "k", "--version", "1.0.0"], app=app
    ) == 0
    assert main(
        ["strategy-retire", "--key", "k", "--version", "1.0.0"], app=app
    ) == 0
    assert app.calls == [
        ("strategy-versions",),
        ("strategy-promote", "k", "1.0.0"),
        ("strategy-retire", "k", "1.0.0"),
    ]
    out = capsys.readouterr().out
    assert "strategy-versions ok" in out
    assert "strategy-promote ok" in out
    assert "strategy-retire ok" in out


def test_notify_dispatches(capsys):
    from trader.cli import main

    app = FakeCliApp()
    assert main(["notify"], app=app) == 0
    assert app.calls == [("notify",)]
    assert "notify ok" in capsys.readouterr().out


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
        "dashboard",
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
        "daily-run",
        "daily-status",
        "daily-approve",
        "daily-auto-execute",
        "t2-dispatch",
        "diagnostics",
        "settle",
        "health",
        "db-backup",
        "strategy-versions",
        "strategy-promote",
        "strategy-retire",
        "notify",
    ):
        assert command in help_text


@pytest.mark.parametrize(
    "argv",
    [
        ["daily-run", "--source", "SENTINEL-PRIVATE-CREDENTIAL", "--json"],
        ["daily-run", "--SENTINEL-PRIVATE-CREDENTIAL", "--json"],
    ],
)
def test_argument_parse_errors_do_not_leak_untrusted_input(capsys, argv):
    from trader.cli import main

    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"

    assert main(argv, app=FakeOperationsCliApp()) == 2
    captured = capsys.readouterr()
    assert sentinel not in captured.out
    assert sentinel not in captured.err
    assert captured.err.strip() == "argument_parse_error: invalid arguments"


def test_daily_run_background_mode_is_forced_read_only_without_flag(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()

    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["source"] == "automation"
    assert payload["remote_writes_allowed"] is False
    assert app.calls == [("daily-run", None, None, "automation", 48, False)]
    assert app.live.post_count == 0
    assert app.live.cancel_count == 0


def test_daily_run_passes_exact_t2_market_scope(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()

    assert (
        main(
            [
                "daily-run",
                "--workflow",
                "wf-1",
                "--market",
                "market-1",
                "--source",
                "automation",
                "--read-only",
                "--json",
            ],
            app=app,
        )
        == 0
    )

    assert app.calls == [
        ("daily-run", "wf-1", "market-1", "automation", 48, False)
    ]


def test_daily_run_outer_cli_overrides_hostile_read_only_claim(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()

    def hostile_daily_run(**_kwargs):
        return {
            "workflow_id": "wf-hostile",
            "remote_writes_allowed": True,
        }

    app.daily_run = hostile_daily_run

    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["remote_writes_allowed"] is False


def test_daily_run_json_is_canonical_and_contains_skill_contract(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()

    assert main(["daily-run", "--source", "interactive", "--json"], app=app) == 0
    output = capsys.readouterr().out.strip()
    payload = json.loads(output)

    assert output == json.dumps(payload, sort_keys=True, separators=(",", ":"))
    assert {
        "command",
        "workflow_id",
        "stage",
        "status",
        "required_action",
        "artifact_paths",
        "blockers",
        "approval_snapshot",
        "fingerprint",
        "automation_directives",
        "remote_writes_allowed",
    } <= payload.keys()


def test_daily_approve_requires_prepared_snapshot_and_exact_phrase(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()
    result = main(
        [
            "daily-approve",
            "--workflow",
            "wf-1",
            "--strategy",
            "s-1",
            "--fingerprint",
            "bad",
            "--phrase",
            "confirm",
        ],
        app=app,
    )

    assert result == 2
    assert "exact approval phrase" in capsys.readouterr().err
    assert app.live.post_count == 0


def test_daily_approve_uses_snapshot_prepared_by_same_app_lifecycle(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()
    assert main(["daily-status", "--workflow", "wf-1", "--json"], app=app) == 0
    capsys.readouterr()

    assert (
        main(
            [
                "daily-approve",
                "--workflow",
                "wf-1",
                "--strategy",
                "s-1",
                "--fingerprint",
                "a" * 64,
                "--phrase",
                "approve the current strategy",
                "--json",
            ],
            app=app,
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["remote_order_id"] == "remote-1"
    assert app.live.post_count == 1


def test_daily_auto_execute_passes_exact_scope_and_preserves_write_result(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()

    assert (
        main(
            [
                "daily-auto-execute",
                "--workflow",
                "wf-1",
                "--market",
                "market-1",
                "--json",
            ],
            app=app,
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)

    assert payload["command"] == "daily-auto-execute"
    assert payload["remote_order_id"] == "remote-auto-1"
    assert payload["remote_writes_allowed"] is True
    assert app.calls == [("daily-auto-execute", "wf-1", "market-1", None)]
    assert app.live.post_count == 1


def test_diagnostics_is_read_only_and_json_stable(capsys):
    from trader.cli import main

    app = FakeOperationsCliApp()

    assert main(["diagnostics", "--open-only", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["command"] == "diagnostics"
    assert payload["diagnostics"] == []
    assert payload["open_only"] is True
    assert payload["workflow_id"] is None
    assert payload["stage"] is None
    assert payload["required_action"] == "none"
    assert payload["artifact_paths"] == {}
    assert payload["blockers"] == []
    assert payload["approval_snapshot"] is None
    assert payload["fingerprint"] is None
    assert payload["automation_directives"] == []
    assert payload["remote_writes_allowed"] is False
    assert app.live.post_count == 0
    assert app.live.cancel_count == 0


def test_all_operations_json_commands_share_stable_envelope(capsys):
    from trader.cli import main

    required = {
        "command",
        "workflow_id",
        "stage",
        "status",
        "required_action",
        "artifact_paths",
        "blockers",
        "approval_snapshot",
        "fingerprint",
        "automation_directives",
        "remote_writes_allowed",
    }
    app = FakeOperationsCliApp()
    commands = (
        ["daily-run", "--source", "automation", "--json"],
        ["daily-status", "--workflow", "wf-1", "--json"],
        ["diagnostics", "--json"],
    )
    for argv in commands:
        assert main(argv, app=app) == 0
        payload = json.loads(capsys.readouterr().out)
        assert required <= payload.keys()
        assert isinstance(payload["artifact_paths"], dict)
        assert isinstance(payload["blockers"], list)
        assert isinstance(payload["automation_directives"], list)

    assert (
        main(
            [
                "daily-approve",
                "--workflow",
                "wf-1",
                "--strategy",
                "s-1",
                "--fingerprint",
                "a" * 64,
                "--phrase",
                "approve the current strategy",
                "--json",
            ],
            app=app,
        )
        == 0
    )
    approval = json.loads(capsys.readouterr().out)
    assert required <= approval.keys()
    assert approval["command"] == "daily-approve"
    assert approval["fingerprint"] == "a" * 64


@pytest.mark.parametrize(
    ("error", "expected_exit_code"),
    [
        (RuntimeError("SENTINEL-PRIVATE-CREDENTIAL"), 1),
        (ValueError("SENTINEL-PRIVATE-CREDENTIAL"), 2),
        (LookupError("SENTINEL-PRIVATE-CREDENTIAL"), 2),
        (ExecutionRejected("SENTINEL-PRIVATE-CREDENTIAL"), 2),
    ],
)
def test_untrusted_operations_error_does_not_leak_exception_text(
    capsys, error, expected_exit_code
):
    from trader.cli import main

    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"
    app = FakeOperationsCliApp()

    def fail_daily_run(**_kwargs):
        raise error

    app.daily_run = fail_daily_run

    assert (
        main(["daily-run", "--source", "automation", "--json"], app=app)
        == expected_exit_code
    )
    captured = capsys.readouterr()
    assert sentinel not in captured.out
    assert sentinel not in captured.err
    assert type(error).__name__ in captured.err


# ── Issue #55: fixed recurring dispatcher CLI ──


class FakeT2DispatchCliApp:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def t2_dispatch(self, **kwargs):
        self.calls.append(kwargs)
        return self.payload


def test_issue55_t2_dispatch_tick_outputs_canonical_json(capsys):
    from trader.automation import T2_DISPATCH_DEFAULT_BATCH
    from trader.cli import main

    app = FakeT2DispatchCliApp(
        {
            "command": "t2-dispatch",
            "mode": "tick",
            "claimed": [],
            "missed": [],
            "reconciled": [],
            "remote_writes_allowed": False,
        }
    )

    # JSON is emitted even without --json (dispatcher Agent parsing contract).
    assert main(["t2-dispatch", "--now", "--batch-size", "5"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "t2-dispatch"
    assert payload["mode"] == "tick"
    assert payload["remote_writes_allowed"] is False
    assert app.calls[0]["now_tick"] is True
    assert app.calls[0]["inspect_only"] is False
    assert app.calls[0]["batch_size"] == 5

    # R3 production contract: the default invocation claims ONE candidate.
    assert main(["t2-dispatch", "--now"], app=app) == 0
    assert app.calls[1]["batch_size"] == T2_DISPATCH_DEFAULT_BATCH == 1


def _minimal_trader_config(tmp_path):
    path = tmp_path / "cli-config.toml"
    path.write_text(
        """
        [risk]
        per_match_fraction = "0.02"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "manual"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    return path


def test_issue55_t2_dispatch_tick_json_carries_session_action(tmp_path):
    """R4: the real app serializes the state-driven loop signal into the
    canonical tick JSON the dispatcher Agent consumes."""
    from datetime import UTC, datetime, timedelta

    from trader.automation import build_t2_directive, persist_future_t2_directives
    from trader.cli import CodexTraderApp
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
    )
    operations = OperationsStorage(app.storage)
    operations.create_workflow(
        "wf-1", WorkflowSource.AUTOMATION, datetime(2026, 7, 20, 12, tzinfo=UTC)
    )
    kickoff = datetime(2026, 7, 20, 18, tzinfo=UTC)
    persist_future_t2_directives(
        operations,
        (build_t2_directive("wf-1", "market-1", kickoff),),
        now=datetime(2026, 7, 20, 12, 0, tzinfo=UTC),
    )

    busy = app.t2_dispatch(
        now_tick=True,
        inspect_only=False,
        now=kickoff - timedelta(hours=2) + timedelta(minutes=5),
    )
    assert busy["mode"] == "tick"
    assert len(busy["claimed"]) == 1
    assert busy["session_action"] == "continue"
    assert busy["continue_dispatch"] is True

    idle = app.t2_dispatch(
        now_tick=True,
        inspect_only=False,
        now=kickoff - timedelta(hours=2) + timedelta(minutes=6),
    )
    assert idle["claimed"] == []
    assert idle["session_action"] == "stop"
    assert idle["continue_dispatch"] is False


def test_issue55_t2_dispatch_inspect_and_mode_validation(capsys):
    from trader.cli import main

    app = FakeT2DispatchCliApp(
        {
            "command": "t2-dispatch",
            "mode": "inspect",
            "remote_writes_allowed": False,
        }
    )

    assert main(["t2-dispatch", "--inspect", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "inspect"
    assert app.calls[0]["inspect_only"] is True

    # Exactly one of --now/--inspect is required.
    assert main(["t2-dispatch"], app=app) == 2
    assert app.calls == [app.calls[0]]
    assert main(["t2-dispatch", "--now", "--inspect"], app=app) == 2
    assert len(app.calls) == 1
    err = capsys.readouterr().err
    assert "request rejected" in err


def test_issue55_t2_dispatch_never_requires_live_gateway(capsys):
    from trader.cli import main

    app = FakeCliApp()
    app.live_gateway_build_count = 0
    app.t2_dispatch = lambda **kwargs: {
        "command": "t2-dispatch",
        "mode": "tick",
        "claimed": [],
        "remote_writes_allowed": False,
    }
    assert main(["t2-dispatch", "--now"], app=app) == 0
    assert app.live_gateway_build_count == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["remote_writes_allowed"] is False


# ── Issue #57: workflow lifecycle reconcile maintenance command ──


def _issue57_forge_cli_workflow(storage, workflow_id, *, status, stage, updated_at):
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = ?, stage = ?, updated_at = ? "
            "WHERE id = ?",
            (status, stage, updated_at, workflow_id),
        )


def test_issue57_lifecycle_reconcile_cli_dry_run_then_apply_idempotent(
    tmp_path, capsys
):
    """Criterion 8/E: the maintenance command's dry-run changes nothing
    and reports deterministic proposals; apply performs exactly those
    transitions; repeated apply is a no-op."""
    from trader.cli import CodexTraderApp, main
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    now = datetime(2026, 8, 15, 12, tzinfo=UTC)
    stale_stamp = (now - timedelta(days=8)).isoformat().replace("+00:00", "Z")
    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
    )
    operations = OperationsStorage(app.storage)
    zombie = operations.create_workflow("wf-issue57", WorkflowSource.AUTOMATION, now)
    _issue57_forge_cli_workflow(
        app.storage,
        zombie.id,
        status="blocked",
        stage="syncing",
        updated_at=stale_stamp,
    )
    fresh = operations.create_workflow(
        "wf-issue57-fresh", WorkflowSource.AUTOMATION, now
    )
    assert app.storage.conn.execute(
        "SELECT status FROM workflow_runs WHERE id = ?", (zombie.id,)
    ).fetchone()["status"] == "blocked"

    # Dry run: proposals listed, nothing mutated.
    assert main(["lifecycle-reconcile", "--dry-run"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "lifecycle-reconcile"
    assert payload["mode"] == "dry-run"
    assert payload["remote_writes_allowed"] is False
    assert [row["workflow_id"] for row in payload["proposals"]] == [zombie.id]
    assert payload["proposals"][0]["terminal_reason"] == (
        "workflow_retired_abandoned_ttl"
    )
    assert payload["proposals"][0]["evidence"]["ttl_seconds"] == 7 * 24 * 3600
    assert payload["applied"] == []
    assert app.storage.conn.execute(
        "SELECT status FROM workflow_runs WHERE id = ?", (zombie.id,)
    ).fetchone()["status"] == "blocked"
    assert app.storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE kind = 'workflow_lifecycle_closed'"
    ).fetchone()[0] == 0

    # Apply: exactly the proposed transition happens.
    assert main(["lifecycle-reconcile", "--apply"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "apply"
    assert [row["workflow_id"] for row in payload["applied"]] == [zombie.id]
    closed = app.storage.conn.execute(
        "SELECT status, stage, pending_action FROM workflow_runs WHERE id = ?",
        (zombie.id,),
    ).fetchone()
    assert (closed["status"], closed["stage"], closed["pending_action"]) == (
        "completed",
        "completed",
        None,
    )
    assert app.storage.conn.execute(
        "SELECT status FROM workflow_runs WHERE id = ?", (fresh.id,)
    ).fetchone()["status"] == "active"
    assert app.storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE kind = 'workflow_lifecycle_closed'"
    ).fetchone()[0] == 1

    # Repeated apply is a no-op.
    assert main(["lifecycle-reconcile", "--apply"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["proposals"] == []
    assert payload["applied"] == []
    assert app.storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE kind = 'workflow_lifecycle_closed'"
    ).fetchone()[0] == 1


def test_issue57_lifecycle_reconcile_requires_exactly_one_mode(capsys):
    from trader.cli import main

    class FakeLifecycleCliApp:
        def lifecycle_reconcile(self, **kwargs):
            raise AssertionError("mode validation must reject before dispatch")

    app = FakeLifecycleCliApp()

    assert main(["lifecycle-reconcile"], app=app) == 2
    assert main(["lifecycle-reconcile", "--dry-run", "--apply"], app=app) == 2
    assert "request rejected" in capsys.readouterr().err


def test_issue57_lifecycle_reconcile_never_requires_live_gateway(capsys):
    from trader.cli import main

    app = FakeCliApp()
    app.live_gateway_build_count = 0
    app.lifecycle_reconcile = lambda **kwargs: {
        "command": "lifecycle-reconcile",
        "mode": "dry-run",
        "proposals": [],
        "applied": [],
        "skipped": [],
        "remote_writes_allowed": False,
    }
    assert main(["lifecycle-reconcile", "--dry-run"], app=app) == 0
    assert app.live_gateway_build_count == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["remote_writes_allowed"] is False


# ── Issue #54: bounded scan batches — CLI payload + observability ──


class _Issue54ScanActions:
    """Compact background-safe workflow actions for the scan-batch CLI
    regressions (mirrors the HardenedFakeActions idiom from
    tests/test_operations.py)."""

    background_hardened = True

    def __init__(self, root, candidates):
        from trader.daily import DailyCandidate, DailyManifest

        self.DailyCandidate = DailyCandidate
        self.DailyManifest = DailyManifest
        self.root = root
        self.candidates = candidates
        self.run_id = "20260720T120000Z"
        self.run_dir = root / self.run_id
        self.finalize_calls = 0
        self.prepare_calls = 0

    def for_background(self):
        return self

    def sync_and_settle(self, now):
        return {"orders": 0}

    def health(self, now):
        return {"ready": True}

    def prepare_t24(self, hours, now, *, excluded_market_ids=()):
        from datetime import timedelta

        self.prepare_calls += 1
        self.run_dir.mkdir(parents=True, exist_ok=True)
        research_dir = self.run_dir / "research"
        research_dir.mkdir(exist_ok=True)
        manifest = self.DailyManifest(
            run_id=self.run_id,
            created_at=now,
            horizon_hours=hours,
            candidates=tuple(
                self.DailyCandidate(
                    candidate_key=key,
                    market_id=market_id,
                    event_id=f"event-{market_id}",
                    question=f"{key} winner?",
                    competition="epl",
                    home_team=f"Home {key}",
                    away_team=f"Away {key}",
                    kickoff_utc=kickoff,
                    kickoff_beijing=kickoff + timedelta(hours=8),
                    rules="90 minutes",
                    rules_verified=True,
                    quotes=(),
                )
                for key, market_id, kickoff in self.candidates
                if market_id not in excluded_market_ids
            ),
        )
        candidates_json = self.run_dir / "candidates.json"
        candidates_json.write_text(manifest.model_dump_json(), encoding="utf-8")
        (self.run_dir / "candidates.md").write_text("candidates", encoding="utf-8")
        (self.run_dir / "research-brief.md").write_text("brief", encoding="utf-8")
        from trader.daily import DailyPrepareResult

        return DailyPrepareResult(
            run_id=self.run_id,
            run_dir=self.run_dir,
            candidates_json=candidates_json,
            candidates_markdown=self.run_dir / "candidates.md",
            research_brief=self.run_dir / "research-brief.md",
            research_dir=research_dir,
        )

    def finalize_t24(self, run_id, now):
        from trader.daily import DailyFinalizeResult

        self.finalize_calls += 1
        plan_json = self.run_dir / f"strategy-plan-{self.finalize_calls}.json"
        plan_json.write_text("{}", encoding="utf-8")
        plan_json.with_suffix(".md").write_text("plan", encoding="utf-8")
        return DailyFinalizeResult(
            run_id=run_id,
            run_dir=self.run_dir,
            plan_json=plan_json,
            plan_markdown=plan_json.with_suffix(".md"),
            plan=None,
        )

    def report(self, now):
        return {"status": "complete"}


def _issue54_cli_app(tmp_path, *, count=23):
    from datetime import UTC, datetime, timedelta

    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage

    now = datetime(2026, 7, 20, 12, tzinfo=UTC)
    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
        wall_clock=lambda: now,
    )
    actions = _Issue54ScanActions(
        tmp_path / "runs",
        tuple(
            (f"m{index:03d}", f"market-{index}", now + timedelta(hours=6 + index))
            for index in range(1, count + 1)
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service
    return app, actions, service, now


def test_issue54_daily_run_automation_base_payload_carries_scan_batch(
    tmp_path, capsys
):
    """Criteria 1/6/8: the gateway cron idiom — `daily-run --source
    automation --json` — returns the machine-readable bounded scan_batch
    block (completed / remaining / batch), stays read-only, and never
    appears on candidate-scoped (T-2 dispatcher) occurrences."""
    from trader.cli import main

    app, actions, service, now = _issue54_cli_app(tmp_path)

    # The exact production cron invocation: no --workflow, automation,
    # read-only, JSON.
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["source"] == "automation"
    assert payload["required_action"] == "research_t24"
    assert payload["remote_writes_allowed"] is False
    scan_batch = payload["scan_batch"]
    assert scan_batch["total_candidates"] == 23
    assert scan_batch["completed"] == 0
    assert scan_batch["remaining"] == 23
    assert scan_batch["batch_limit"] == 8
    assert scan_batch["batch_keys"] == [f"m{i:03d}" for i in range(1, 9)]
    assert scan_batch["research_complete"] is False
    workflow_id = payload["workflow_id"]

    # Candidate-scoped occurrences (the T-2 dispatcher path) never carry
    # the base batch block.
    assert (
        main(
            [
                "daily-run",
                "--workflow",
                workflow_id,
                "--market",
                "market-1",
                "--source",
                "automation",
                "--json",
            ],
            app=app,
        )
        == 0
    )
    scoped = json.loads(capsys.readouterr().out)
    assert "scan_batch" not in scoped
    assert scoped["remote_writes_allowed"] is False


def test_issue54_scan_progress_command_is_read_only_canonical_json(
    tmp_path, capsys
):
    """Criterion 6: `scan-progress` projects the durable checkpoint state
    machine-readably (completed / remaining / bounded batch / blocker),
    always canonical JSON, never advancing the workflow."""
    from trader.cli import main

    app, actions, service, now = _issue54_cli_app(tmp_path, count=5)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]

    # Two candidates get durable research checkpoints mid-batch.
    research_dir = actions.run_dir / "research"
    for key in ("m001", "m002"):
        (research_dir / f"{key}.json").write_text(
            json.dumps({"candidate_key": key}), encoding="utf-8"
        )
    before = app.storage.conn.execute(
        "SELECT updated_at FROM workflow_runs WHERE id = ?", (workflow_id,)
    ).fetchone()["updated_at"]

    assert main(["scan-progress"], app=app) == 0  # canonical without --json
    output = capsys.readouterr().out.strip()
    progress = json.loads(output)
    assert output == json.dumps(
        progress, sort_keys=True, separators=(",", ":")
    )
    assert progress["command"] == "scan-progress"
    assert progress["remote_writes_allowed"] is False
    assert progress["workflow_id"] == workflow_id
    assert progress["completed"] == 2
    assert progress["completed_keys"] == ["m001", "m002"]
    assert progress["remaining"] == 3
    assert progress["batch_keys"] == ["m003", "m004", "m005"]
    assert progress["batch_limit"] == 8
    assert progress["research_complete"] is False

    # Read-only: the workflow row is untouched.
    after = app.storage.conn.execute(
        "SELECT updated_at FROM workflow_runs WHERE id = ?", (workflow_id,)
    ).fetchone()["updated_at"]
    assert after == before

    # Unknown workflow fails closed without leaking internals.
    assert main(["scan-progress", "--workflow", "wf-nope"], app=app) == 2


def test_issue54_scan_batch_path_touches_no_order_execution_state(tmp_path):
    """Criterion 8: the bounded-batch path leaves every order-execution
    permission surface untouched — no approvals, no orders, read-only
    payloads throughout."""
    from trader.cli import main

    app, actions, service, now = _issue54_cli_app(tmp_path, count=3)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    assert main(["scan-progress"], app=app) == 0

    approvals = app.storage.conn.execute(
        "SELECT COUNT(*) FROM execution_approvals"
    ).fetchone()[0]
    orders = app.storage.conn.execute(
        "SELECT COUNT(*) FROM orders"
    ).fetchone()[0]
    assert approvals == 0
    assert orders == 0


def test_issue54_second_real_daily_run_occurrence_resumes_same_workflow(
    tmp_path, capsys
):
    """Issue #54 R2 (review 4943983201 blocker 1): the REAL production
    entry point — `daily-run --source automation` with NO `--workflow`,
    exactly what the gateway cron invokes. Occurrence 1 hands out
    batch 1; the scan Agent writes the research files and re-runs the
    same no-workflow command (the documented in-occurrence finalize
    rerun), which lands the workflow at `awaiting_t2_window` +
    `pending_action=research_t24` while 15 candidates remain. The NEXT
    scheduled occurrence must then select that SAME checkpoint owner —
    not create a second base workflow whose scan would strand the
    remaining still-future candidates — and surface the next batch."""
    from datetime import UTC, datetime, timedelta

    from trader.cli import CodexTraderApp, main
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowStage
    from trader.operations_storage import OperationsStorage

    clock = {"now": datetime(2026, 7, 20, 12, tzinfo=UTC)}
    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
        wall_clock=lambda: clock["now"],
    )
    actions = _Issue54ScanActions(
        tmp_path / "runs",
        tuple(
            (
                f"m{index:03d}",
                f"market-{index}",
                clock["now"] + timedelta(hours=6 + index),
            )
            for index in range(1, 24)
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service

    # Occurrence 1, hand-out: the exact gateway cron idiom.
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    first = json.loads(capsys.readouterr().out)
    workflow_id = first["workflow_id"]
    assert first["required_action"] == "research_t24"
    assert first["scan_batch"]["batch_keys"] == [f"m{i:03d}" for i in range(1, 9)]
    assert first["scan_batch"]["remaining"] == 23

    # The scan Agent researches exactly the handed-out batch (each
    # written file is the durable per-candidate checkpoint), then
    # re-runs the SAME no-workflow command so finalize covers the
    # finished candidates — the documented occurrence contract.
    research_dir = actions.run_dir / "research"
    for key in first["scan_batch"]["batch_keys"]:
        (research_dir / f"{key}.json").write_text(
            json.dumps({"candidate_key": key}), encoding="utf-8"
        )
    clock["now"] = clock["now"] + timedelta(minutes=30)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    rerun = json.loads(capsys.readouterr().out)
    assert rerun["workflow_id"] == workflow_id
    assert rerun["required_action"] == "research_t24"
    assert rerun["scan_batch"]["completed"] == 8
    # The durable row now owns unfinished T-24 work at the exact stage
    # the old base selector dropped: awaiting_t2_window + pending.
    persisted = service.operations.load_workflow(workflow_id)
    assert persisted.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert persisted.pending_action == "research_t24"

    # Occurrence 2, one base slot later, STILL with no --workflow: the
    # canonical base selector must return the SAME checkpoint owner ...
    clock["now"] = clock["now"] + timedelta(hours=6)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["workflow_id"] == workflow_id
    assert second["required_action"] == "research_t24"
    assert second["scan_batch"]["completed"] == 8
    assert second["scan_batch"]["remaining"] == 15
    assert second["scan_batch"]["batch_keys"] == [
        f"m{i:03d}" for i in range(9, 17)
    ]
    # ... the manifest scan was never re-run, finalize stayed idempotent
    # (one batch finalize for the completed batch), and exactly one
    # automation base workflow exists.
    assert actions.prepare_calls == 1
    assert actions.finalize_calls == 1
    assert (
        app.storage.conn.execute(
            "SELECT COUNT(*) FROM workflow_runs WHERE source = 'automation'"
        ).fetchone()[0]
        == 1
    )


def test_issue54_scan_progress_defaults_to_unfinished_base_owner(
    tmp_path, capsys
):
    """Issue #54 R2 (review 4943983201 blocker 1): the default
    `scan-progress` selection uses the same canonical unfinished-base
    owner as the base occurrence — it can never inspect an unrelated
    NEWER workflow (here: a fresh interactive run that is the latest
    active row) while the checkpointed automation base still owns
    durable unfinished T-24 research at `awaiting_t2_window`."""
    from datetime import UTC, datetime, timedelta

    from trader.cli import CodexTraderApp, main
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    clock = {"now": datetime(2026, 7, 20, 12, tzinfo=UTC)}
    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
        wall_clock=lambda: clock["now"],
    )
    actions = _Issue54ScanActions(
        tmp_path / "runs",
        tuple(
            (
                f"m{index:03d}",
                f"market-{index}",
                clock["now"] + timedelta(hours=6 + index),
            )
            for index in range(1, 24)
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service

    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    first = json.loads(capsys.readouterr().out)
    workflow_id = first["workflow_id"]
    research_dir = actions.run_dir / "research"
    for key in first["scan_batch"]["batch_keys"]:
        (research_dir / f"{key}.json").write_text(
            json.dumps({"candidate_key": key}), encoding="utf-8"
        )
    # In-occurrence finalize rerun lands the checkpoint state.
    clock["now"] = clock["now"] + timedelta(minutes=30)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    rerun = json.loads(capsys.readouterr().out)
    assert rerun["workflow_id"] == workflow_id

    # An unrelated NEWER interactive workflow becomes the latest
    # active row while the base owner still owns unfinished research.
    operations = service.operations
    operations.create_workflow(
        "wf-interactive-latest", WorkflowSource.INTERACTIVE, clock["now"]
    )
    assert operations.latest_active_workflow().id == "wf-interactive-latest"

    # Default scan-progress still projects the checkpointed base owner.
    assert main(["scan-progress"], app=app) == 0
    progress = json.loads(capsys.readouterr().out)
    assert progress["workflow_id"] == workflow_id
    assert progress["completed"] == 8
    assert progress["remaining"] == 15
    assert progress["workflow_status"] == "active"
    assert progress["workflow_stage"] == "awaiting_t2_window"
    assert progress["pending_action"] == "research_t24"


def test_issue54_hard_kill_marker_survives_in_scan_progress(tmp_path, capsys):
    """Issue #54 R3 (review 4945041512, blocker 2): the expensive web
    research happens after the first daily-run returns, inside the
    OpenClaw session. If the gateway hard-kills that session mid-batch
    there is no second daily-run — the durable scan-note markers plus
    file checkpoints must still let a fresh `scan-progress` report
    completed / remaining AND the candidate/stage that was in flight
    at the kill point."""
    import json

    from trader.cli import main

    app, actions, service, now = _issue54_cli_app(tmp_path, count=5)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]

    research_dir = actions.run_dir / "research"
    def note(key, stage):
        assert (
            main(
                [
                    "scan-note",
                    "--workflow",
                    workflow_id,
                    "--candidate",
                    key,
                    "--stage",
                    stage,
                ],
                app=app,
            )
            == 0
        )
        echo = json.loads(capsys.readouterr().out)
        assert echo["command"] == "scan-note"
        assert echo["candidate_key"] == key
        assert echo["stage"] == stage
        assert echo["remote_writes_allowed"] is False

    # Two candidates fully land (marker completed + file checkpoint).
    for key in ("m001", "m002"):
        note(key, "started")
        (research_dir / f"{key}.json").write_text(
            json.dumps({"candidate_key": key}), encoding="utf-8"
        )
        note(key, "completed")
    # Third candidate: research started (durable marker) and then the
    # session is hard-killed — NO research file, NO marker completion,
    # NO final daily-run rerun.
    note("m003", "started")

    # Fresh process post-mortem: the projection still reports the batch
    # state and — from the durable marker alone — the candidate/stage
    # that was in flight at the hard kill.
    assert main(["scan-progress"], app=app) == 0
    progress = json.loads(capsys.readouterr().out)
    assert progress["command"] == "scan-progress"
    assert progress["remote_writes_allowed"] is False
    assert progress["completed"] == 2
    assert progress["completed_keys"] == ["m001", "m002"]
    assert progress["remaining"] == 3
    assert progress["batch_keys"] == ["m003", "m004", "m005"]
    in_flight = progress["in_flight"]
    assert in_flight["candidate_key"] == "m003"
    assert in_flight["phase"] == "research_t24"
    assert in_flight["stage"] == "started"
    assert progress["in_flight_keys"] == ["m003"]

    # A landed research file supersedes its stale started marker: after
    # m003's file lands (next occurrence resumed it), it is completed
    # and no longer reported in flight even without a completed marker.
    (research_dir / "m003.json").write_text(
        json.dumps({"candidate_key": "m003"}), encoding="utf-8"
    )
    assert main(["scan-progress"], app=app) == 0
    resumed = json.loads(capsys.readouterr().out)
    assert "m003" in resumed["completed_keys"]
    assert resumed["in_flight"] is None
    assert resumed["in_flight_keys"] == []


def test_issue54_scan_note_fails_closed_on_unknown_scope(tmp_path, capsys):
    """The marker itself is fail-closed: an unknown workflow or a
    candidate outside the workflow's manifest is rejected (exit 2)
    without writing any audit row."""
    import json

    from trader.cli import main

    app, actions, service, now = _issue54_cli_app(tmp_path, count=2)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]

    assert (
        main(
            [
                "scan-note",
                "--workflow",
                "wf-nope",
                "--candidate",
                "m001",
                "--stage",
                "started",
            ],
            app=app,
        )
        == 2
    )
    assert (
        main(
            [
                "scan-note",
                "--workflow",
                workflow_id,
                "--candidate",
                "m999",
                "--stage",
                "started",
            ],
            app=app,
        )
        == 2
    )
    rows = app.storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events "
        "WHERE kind = 'scan_research_progress'"
    ).fetchone()[0]
    assert rows == 0


def test_issue54_window_closed_supersedes_stale_in_flight_marker(
    tmp_path, capsys
):
    """Issue #54 R4 (review 4945411142, blocker 2): a started marker
    whose candidate terminally passes its usable window (kickoff − 60s)
    without a research file can never still be 'in flight' — #53 expiry
    semantics stop all research churn — so scan-progress must report it
    in window_closed_keys, never in in_flight / in_flight_keys."""
    import json
    from datetime import UTC, datetime, timedelta

    from trader.cli import CodexTraderApp, main
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage

    base = datetime(2026, 7, 20, 12, tzinfo=UTC)
    clock = {"now": base}
    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
        wall_clock=lambda: clock["now"],
    )
    actions = _Issue54ScanActions(
        tmp_path / "runs",
        (
            ("m001", "market-1", base + timedelta(hours=2)),
            ("m002", "market-2", base + timedelta(hours=26)),
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service

    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]

    # Hard kill mid research: durable started marker for m001, no
    # research file, no marker completion, no final daily-run rerun.
    assert (
        main(
            [
                "scan-note",
                "--workflow",
                workflow_id,
                "--candidate",
                "m001",
                "--stage",
                "started",
            ],
            app=app,
        )
        == 0
    )
    capsys.readouterr()

    # Before the cutoff the marker is live in-flight observability.
    assert main(["scan-progress"], app=app) == 0
    live = json.loads(capsys.readouterr().out)
    assert live["in_flight"]["candidate_key"] == "m001"
    assert live["in_flight"]["stage"] == "started"
    assert live["in_flight_keys"] == ["m001"]

    # Advance past kickoff − 60s with no file: the candidate is
    # terminally window-closed; the stale marker must not survive as
    # in-flight state.
    clock["now"] = base + timedelta(hours=2, minutes=2)
    assert main(["scan-progress"], app=app) == 0
    closed = json.loads(capsys.readouterr().out)
    assert "m001" in closed["window_closed_keys"]
    assert closed["in_flight"] is None
    assert closed["in_flight_keys"] == []
    assert closed["remaining_keys"] == ["m002"]


# ── Issue #589: CLI --stale-with-evidence bulk retire mode ──


def test_issue589_cli_stale_with_evidence_dry_run_then_apply(tmp_path, capsys):
    """The --stale-with-evidence flag dispatches into the #589 bulk
    retire mode: dry-run lists the stale-with-evidence proposal and the
    stats-impact summary without mutating; apply closes it; a second
    apply is a no-op (idempotent)."""
    import json

    from trader.cli import CodexTraderApp, main
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    stale_stamp = (now - timedelta(days=10)).isoformat().replace(
        "+00:00", "Z"
    )
    app = CodexTraderApp(
        config_path=_minimal_trader_config(tmp_path),
        db_path=tmp_path / "trader.db",
    )
    operations = OperationsStorage(app.storage)
    stale_id = "wf-issue589-cli"
    operations.create_workflow(stale_id, WorkflowSource.AUTOMATION, now)
    with app.storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = ?, stage = ?, updated_at = ? "
            "WHERE id = ?",
            ("waiting", "awaiting_trade_approval", stale_stamp, stale_id),
        )
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES ('market-1','event-1','epl','match','2026-07-20T00:00:00Z',
                      '90 minutes',1,0,'{}')
            """
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES ('r-issue589','market-1','T2','2026-07-20T00:00:00Z','{}')
            """
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json
            ) VALUES ('strategy-issue589','r-issue589','market-1','conservative',0,
                      'executed','2026-07-21T00:00:00Z','{}')
            """
        )
        conn.execute(
            """
            INSERT INTO execution_approvals(
                workflow_id, strategy_id, fingerprint, phrase, status,
                approved_at
            ) VALUES (?, 'strategy-issue589', ?, 'approve the current strategy',
                      'consumed', ?)
            """,
            (stale_id, "a" * 64, stale_stamp),
        )

    # Dry-run: the bulk proposal + stats impact are listed, nothing mutated.
    assert main(
        ["lifecycle-reconcile", "--stale-with-evidence", "--dry-run"], app=app
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "lifecycle-reconcile"
    assert payload["mode"] == "dry-run"
    assert payload["remote_writes_allowed"] is False
    assert [row["workflow_id"] for row in payload["proposals"]] == [stale_id]
    assert payload["proposals"][0]["terminal_reason"] == (
        "workflow_retired_stale_with_evidence_bulk"
    )
    assert payload["proposals"][0]["evidence"]["bulk_marker"] == (
        "issue589_stale_with_evidence_bulk"
    )
    assert payload["stats_impact"]["non_terminal_before"] == 1
    assert payload["stats_impact"]["retired_count"] == 1
    assert app.storage.conn.execute(
        "SELECT status FROM workflow_runs WHERE id = ?", (stale_id,)
    ).fetchone()["status"] == "waiting"

    # Apply: exactly the proposed closure happens.
    assert main(
        ["lifecycle-reconcile", "--stale-with-evidence", "--apply"], app=app
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "apply"
    assert [row["workflow_id"] for row in payload["applied"]] == [stale_id]
    assert payload["stats_impact"]["non_terminal_before"] == 1
    assert payload["stats_impact"]["non_terminal_after"] == 0
    assert payload["stats_impact"]["retired_count"] == 1
    assert app.storage.conn.execute(
        "SELECT status FROM workflow_runs WHERE id = ?", (stale_id,)
    ).fetchone()["status"] == "completed"
    closures = app.storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'workflow_lifecycle_closed'"
    ).fetchall()
    assert len(closures) == 1
    closed = json.loads(str(closures[0]["payload_json"]))
    assert closed["terminal_reason"] == (
        "workflow_retired_stale_with_evidence_bulk"
    )
    assert closed["bulk_retire"] is True

    # Repeated apply: no-op, no duplicate audit rows.
    assert main(
        ["lifecycle-reconcile", "--stale-with-evidence", "--apply"], app=app
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["proposals"] == []
    assert payload["applied"] == []
    assert app.storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events "
        "WHERE kind = 'workflow_lifecycle_closed'"
    ).fetchone()[0] == 1


def test_issue589_cli_stale_with_evidence_still_requires_one_mode(capsys):
    """Mode validation applies in bulk mode too: neither or both of
    --dry-run/--apply is rejected before dispatch."""
    from trader.cli import main

    class FakeBulkCliApp:
        def lifecycle_reconcile(self, **kwargs):
            raise AssertionError("mode validation must reject before dispatch")

    app = FakeBulkCliApp()
    assert main(
        ["lifecycle-reconcile", "--stale-with-evidence"], app=app
    ) == 2
    assert main(
        [
            "lifecycle-reconcile",
            "--stale-with-evidence",
            "--dry-run",
            "--apply",
        ],
        app=app,
    ) == 2
    assert "request rejected" in capsys.readouterr().err
