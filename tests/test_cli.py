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
    assert calls == [(Path("data/trader.db"), "127.0.0.1", 8765)]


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
        self, *, workflow_id, market_id, source, hours, remote_writes_allowed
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

    def daily_auto_execute(self, *, workflow_id, market_id):
        self.calls.append(("daily-auto-execute", workflow_id, market_id))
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
    assert app.calls == [("daily-auto-execute", "wf-1", "market-1")]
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
