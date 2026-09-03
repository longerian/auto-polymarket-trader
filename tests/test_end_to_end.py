import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from trader.automation import build_t2_directive, record_automation_result
from trader.batch import execute_t2_plan
from trader.cli import CodexTraderApp, main
from trader.daily import (
    finalize_daily_run,
    finalize_t2_run,
    prepare_daily_run,
    prepare_t2_run,
)
from trader.execution import ExecutionService
from trader.fees import PlatformFeeDescriptor
from trader.models import FootballMarket, MarketResolution, Outcome, OutcomeQuote
from trader.operations import AdvanceResult
from trader.operations_models import WorkflowSource, WorkflowStage, WorkflowStatus
from trader.operations_storage import OperationsStorage
from trader.polymarket_live import CredentialInitializationError, RemoteOrder
from trader.reporting import write_report
from trader.settlement import SettlementService

NOW = datetime.now(UTC).replace(microsecond=0)


class FakePublic:
    def __init__(self, market: FootballMarket):
        self.market = market
        self.refresh_identity = None
        self.resolution = None

    def scan(self, leagues, starts_after, starts_before):
        _ = leagues, starts_after, starts_before
        return [self.market]

    def refresh_market(self, market_id, *, event_id=None, league=None):
        assert market_id == self.market.market_id
        assert event_id == self.market.event_id
        assert league == self.market.competition
        self.refresh_identity = (market_id, event_id, league)
        return self.market

    def check_geoblock(self):
        return type("Geo", (), {"blocked": False})()

    def resolve_market(self, market_id, *, event_id, league):
        assert (market_id, event_id, league) == (
            self.market.market_id,
            self.market.event_id,
            self.market.competition,
        )
        return self.resolution


class FakeLive:
    def __init__(self):
        self.configured_funder = "0xabcdef"
        self.configured_signature_type = 1
        self.cash = Decimal("100")
        self.post_count = 0
        self.cancel_count = 0
        self.replace_count = 0
        self.close_count = 0
        self.reprice_count = 0
        self.last_draft = None
        self.remote_trades = []

    def post_gtd(self, draft):
        return self.post_prepared_gtd(self.prepare_gtd(draft))

    def prepare_gtd(self, draft):
        self.last_draft = draft
        return type(
            "Prepared",
            (),
            {
                "order_id": "order-1",
                "signed_order": {"signed": True},
                "order_type": "GTD",
            },
        )()

    def post_prepared_gtd(self, prepared):
        self.post_count += 1
        return RemoteOrder(
            prepared.order_id, "live", {"id": prepared.order_id}
        )

    def open_orders(self):
        return [{"id": "order-1"}]

    def trades(self):
        return list(self.remote_trades)

    def order(self, order_id):
        assert order_id == "order-1"
        return {
            "id": order_id,
            "status": (
                "ORDER_STATUS_MATCHED" if self.remote_trades else "ORDER_STATUS_LIVE"
            ),
        }

    def positions(self):
        return []

    def account_state(self):
        return {
            "cash": self.cash,
            "position_value": Decimal("0"),
            "equity": self.cash,
            "open_risk": Decimal("0"),
            "collateral_allowance": Decimal("100"),
            "balance_matches_configured_order": True,
            "positions": [],
        }

    def platform_fee_descriptor(self, token_id):
        return PlatformFeeDescriptor(
            rate=Decimal("0"), exponent=0, taker_only=True
        )

    def cancel_all(self):
        self.cancel_count += 1
        return {"canceled": ["order-1"], "not_canceled": []}

    def replace_order(self, *_args, **_kwargs):
        self.replace_count += 1

    def close_position(self, *_args, **_kwargs):
        self.close_count += 1

    def reprice_order(self, *_args, **_kwargs):
        self.reprice_count += 1


class FakeOperationsService:
    def __init__(self):
        self.calls = []
        self.status_preflight = {"strategy_id": "strategy-1", "ready": True}
        self.approval_context = None
        self.operations = type(
            "Ops",
            (),
            {"latest_active_workflow": lambda self: None},
        )()

    def create(self, *, source, now, background=False):
        self.calls.append(("create", source, now, background))
        return _operations_result(source=source)

    def candidate_key_for_market(self, workflow_id, market_id):
        self.calls.append(("candidate", workflow_id, market_id))
        return "m001"

    def candidate_key_for_strategy(self, workflow_id, strategy_id):
        self.calls.append(("candidate-strategy", workflow_id, strategy_id))
        return "m001"

    def resume(self, workflow_id, *, now, candidate_key=None, background=False):
        self.calls.append(
            ("resume", workflow_id, now, candidate_key, background)
        )
        return _operations_result(
            source=WorkflowSource.INTERACTIVE,
            required_action="approve_trade",
            preflight={"strategy_id": "strategy-1", "ready": True},
        )

    def status(self, workflow_id, *, candidate_key=None, now=None):
        # Issue #57 R2: the CLI passes its wall clock so candidate-scoped
        # expiry is enforced for operator actions; the fake records the
        # same call shape it always did.
        _ = now
        self.calls.append(("status", workflow_id, candidate_key))
        return _operations_result(
            source=WorkflowSource.INTERACTIVE,
            required_action="approve_trade",
            preflight=self.status_preflight,
            approval_context=self.approval_context,
        )


class FakeApprovalService:
    def __init__(self):
        self.prepared = False
        self.calls = []

    def prepare_snapshot(
        self, workflow_id, strategy_id, now, *, preflight_at=None
    ):
        self.prepared = True
        stable_at = now if preflight_at is None else preflight_at
        self.calls.append(("prepare", workflow_id, strategy_id, now, stable_at))
        return type(
            "Snapshot",
            (),
            {
                "fingerprint": "b" * 64,
                "model_dump": lambda self, mode: {
                    "workflow_id": workflow_id,
                    "strategy_id": strategy_id,
                    "preflight_at": stable_at.isoformat().replace("+00:00", "Z"),
                },
            },
        )()

    def approve_and_execute(
        self, workflow_id, strategy_id, fingerprint, phrase, now
    ):
        assert self.prepared is True
        assert fingerprint == "b" * 64
        self.calls.append(("approve", workflow_id, strategy_id, phrase, now))
        return type("Remote", (), {"order_id": "remote-1", "status": "live"})()


def _operations_result(
    *,
    source,
    required_action="research_t24",
    preflight=None,
    approval_context=None,
):
    return AdvanceResult(
        workflow_id="wf-1",
        source=source,
        status=WorkflowStatus.WAITING,
        stage=(
            WorkflowStage.AWAITING_TRADE_APPROVAL
            if required_action == "approve_trade"
            else WorkflowStage.AWAITING_T24_RESEARCH
        ),
        required_action=required_action,
        artifacts={"research_brief": "runs/research-brief.md"},
        blockers=(),
        automation_directives=(),
        preflight=preflight,
        approval_context=approval_context,
    )


def _seed_operations_approval_context(
    app, workflow_id="wf-1", strategy_id="strategy-1"
):
    persisted = OperationsStorage(app.storage)
    persisted.create_workflow(workflow_id, WorkflowSource.INTERACTIVE, NOW)
    attempt = persisted.begin_stage(
        workflow_id, WorkflowStage.PREFLIGHT_READY, "sha256:preflight", NOW
    )
    persisted.complete_stage(
        attempt.id,
        {
            "operation": "preflight",
            "candidate_key": "m001",
            "strategy_id": strategy_id,
            "ready": True,
            "blockers": [],
        },
        WorkflowStage.AWAITING_TRADE_APPROVAL,
        NOW,
    )
    return {
        "candidate_key": "m001",
        "strategy_id": strategy_id,
        "t24_fingerprint": "sha256:preflight",
        "preflight_attempt_id": attempt.id,
        "preflight_at": NOW,
    }


def test_scan_records_public_api_heartbeat_even_with_zero_markets(tmp_path):
    import json as _json

    class EmptyPublic:
        def scan(self, leagues, starts_after, starts_before):
            _ = leagues, starts_after, starts_before
            return []

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        public=EmptyPublic(),
    )
    result = app.scan(hours=48)
    assert result == "eligible markets: 0"
    row = app.storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'public_scan_completed' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    payload = _json.loads(row["payload_json"])
    assert payload["source"] == "scan"
    assert payload["count"] == 0


def test_diagnose_leagues_records_public_api_heartbeat(tmp_path):
    import json as _json

    class DiagnosePublic:
        def diagnose_leagues(self, codes, starts_after, starts_before):
            _ = codes, starts_after, starts_before
            return []

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        public=DiagnosePublic(),
    )
    app.diagnose_leagues(days=30)
    row = app.storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'public_scan_completed' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    payload = _json.loads(row["payload_json"])
    assert payload["source"] == "diagnose-leagues"


def test_codex_daily_decision_workflow_is_read_only(tmp_path):
    live = FakeLive()
    runs_dir = tmp_path / "runs"
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        runs_dir=runs_dir,
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )

    assert main(["daily-prepare", "--hours", "48"], app=app) == 0
    run_dir = next(runs_dir.iterdir())
    _write_daily_research(run_dir / "research" / "m001.json")

    assert main(["daily-finalize", "--run", run_dir.name], app=app) == 0

    plan = json.loads((run_dir / "strategy-plan.json").read_text(encoding="utf-8"))
    assert plan["preferred_mode"] == "conservative"
    assert plan["candidates"][0]["decision"] == "recommend"
    assert plan["candidates"][0]["recommended_strategy_id"].endswith(
        "-conservative"
    )
    assert live.post_count == 0
    assert live.cancel_count == 0


def test_operations_status_prepares_exact_snapshot_in_one_app_lifecycle(tmp_path):
    operations = FakeOperationsService()
    approval = FakeApprovalService()
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: approval,
    )
    operations.approval_context = _seed_operations_approval_context(app)

    status = app.daily_status(workflow_id="wf-1")

    assert status["approval_fingerprint"] == "b" * 64
    assert status["approval_snapshot"]["strategy_id"] == "strategy-1"
    assert status["remote_writes_allowed"] is False
    assert approval.prepared is True
    assert live.post_count == 0
    assert live.cancel_count == 0


def test_operations_status_finds_persisted_candidate_preflight_for_approval(
    tmp_path,
):
    operations = FakeOperationsService()
    operations.status_preflight = None
    approval = FakeApprovalService()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: approval,
    )
    persisted = OperationsStorage(app.storage)
    persisted.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    attempt = persisted.begin_stage(
        "wf-1", WorkflowStage.PREFLIGHT_READY, "sha256:preflight", NOW
    )
    persisted.complete_stage(
        attempt.id,
        {
            "operation": "preflight",
            "candidate_key": "m001",
            "strategy_id": "strategy-1",
            "ready": True,
            "blockers": [],
        },
        WorkflowStage.AWAITING_TRADE_APPROVAL,
        NOW,
    )
    operations.approval_context = {
        "candidate_key": "m001",
        "strategy_id": "strategy-1",
        "t24_fingerprint": "sha256:preflight",
        "preflight_attempt_id": attempt.id,
        "preflight_at": NOW,
    }

    status = app.daily_status(workflow_id="wf-1")

    assert status["approval_fingerprint"] == "b" * 64
    assert status["approval_snapshot"]["strategy_id"] == "strategy-1"


def test_operations_approval_consumes_snapshot_prepared_by_same_app(tmp_path):
    operations = FakeOperationsService()
    approval = FakeApprovalService()
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: approval,
    )
    operations.approval_context = _seed_operations_approval_context(app)
    app.daily_status(workflow_id="wf-1")

    result = app.daily_approve(
        workflow_id="wf-1",
        strategy_id="strategy-1",
        fingerprint="b" * 64,
        phrase="approve the current strategy",
    )

    assert result["remote_order_id"] == "remote-1"
    assert result["remote_writes_allowed"] is True
    assert [call[0] for call in approval.calls] == [
        "prepare",
        "prepare",
        "approve",
    ]


def test_daily_auto_execute_uses_exact_candidate_context_and_syncs(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    import trader.cli as cli
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.models import ExecutionMode

    operations = FakeOperationsService()
    approval = FakeApprovalService()
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: approval,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True
    operations.approval_context = _seed_operations_approval_context(app)
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class FakeAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            assert (workflow_id, strategy_id, preflight_at) == (
                "wf-1",
                "strategy-1",
                NOW,
            )
            assert now.tzinfo is not None
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-1",
                remote_status="live",
            )

    monkeypatch.setattr(cli, "AutoExecutionService", FakeAutoExecutionService)

    result = app.daily_auto_execute(workflow_id="wf-1", market_id="market-1")

    assert result["status"] == "eligible"
    assert result["remote_order_id"] == "remote-1"
    assert result["remote_writes_allowed"] is True
    assert result["sync"].startswith("synced open_orders=")
    assert operations.calls[0] == ("candidate", "wf-1", "market-1")


def test_daily_auto_execute_halts_when_post_submit_sync_fails(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    import trader.cli as cli
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.models import ExecutionMode

    operations = FakeOperationsService()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: FakeApprovalService(),
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True
    operations.approval_context = _seed_operations_approval_context(app)
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class FakeAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, *_args, **_kwargs):
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-unknown",
                remote_status="live",
            )

    monkeypatch.setattr(cli, "AutoExecutionService", FakeAutoExecutionService)

    def fail_sync():
        raise TimeoutError("secret remote response must not be persisted")

    monkeypatch.setattr(app, "sync", fail_sync)

    result = app.daily_auto_execute(workflow_id="wf-1", market_id="market-1")

    assert result["status"] == "submitted_unverified"
    assert result["required_action"] == "diagnose_auto_halt"
    assert result["remote_order_id"] == "remote-unknown"
    assert result["remote_writes_allowed"] is True
    diagnostic = app.storage.conn.execute(
        "SELECT * FROM diagnostics WHERE code = 'auto_execution_halted'"
    ).fetchone()
    assert diagnostic is not None
    assert "secret remote response" not in str(dict(diagnostic))
    assert diagnostic["status"] == "open"


def test_operations_approval_rebuilds_stable_snapshot_in_independent_app(
    tmp_path,
):
    db_path = tmp_path / "trader.db"
    first_operations = FakeOperationsService()
    first_operations.status_preflight = None
    first_approval = FakeApprovalService()
    first = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: first_operations,
        approval_builder=lambda _app: first_approval,
    )
    persisted = OperationsStorage(first.storage)
    persisted.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    attempt = persisted.begin_stage(
        "wf-1", WorkflowStage.PREFLIGHT_READY, "sha256:preflight", NOW
    )
    persisted.complete_stage(
        attempt.id,
        {
            "operation": "preflight",
            "candidate_key": "m001",
            "strategy_id": "strategy-1",
            "ready": True,
            "blockers": [],
        },
        WorkflowStage.AWAITING_TRADE_APPROVAL,
        NOW,
    )
    first_operations.approval_context = {
        "candidate_key": "m001",
        "strategy_id": "strategy-1",
        "t24_fingerprint": "sha256:preflight",
        "preflight_attempt_id": attempt.id,
        "preflight_at": NOW,
    }
    shown = first.daily_status(workflow_id="wf-1")
    first.storage.close()

    second_approval = FakeApprovalService()
    second = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: first_operations,
        approval_builder=lambda _app: second_approval,
    )

    result = second.daily_approve(
        workflow_id="wf-1",
        strategy_id="strategy-1",
        fingerprint=shown["approval_fingerprint"],
        phrase="approve the current strategy",
    )

    assert result["remote_order_id"] == "remote-1"
    assert [call[0] for call in second_approval.calls] == ["prepare", "approve"]
    assert second_approval.calls[0][-1] == NOW


def test_cli_uses_service_current_lineage_context_not_newest_stale_row(tmp_path):
    operations = FakeOperationsService()
    approval = FakeApprovalService()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: approval,
    )
    persisted = OperationsStorage(app.storage)
    persisted.create_workflow("wf-1", WorkflowSource.INTERACTIVE, NOW)
    first = persisted.begin_stage(
        "wf-1", WorkflowStage.PREFLIGHT_READY, "sha256:A", NOW
    )
    persisted.complete_stage(
        first.id,
        {
            "operation": "preflight",
            "candidate_key": "m001",
            "strategy_id": "strategy-1",
            "ready": True,
            "t24_fingerprint": "sha256:A",
        },
        WorkflowStage.AWAITING_TRADE_APPROVAL,
        NOW,
    )
    stale_at = NOW + timedelta(minutes=1)
    stale = persisted.begin_stage(
        "wf-1", WorkflowStage.PREFLIGHT_READY, "sha256:B", stale_at
    )
    persisted.complete_stage(
        stale.id,
        {
            "operation": "preflight",
            "candidate_key": "m001",
            "strategy_id": "strategy-1",
            "ready": True,
            "t24_fingerprint": "sha256:B",
        },
        WorkflowStage.AWAITING_TRADE_APPROVAL,
        stale_at,
    )
    operations.approval_context = {
        "candidate_key": "m001",
        "strategy_id": "strategy-1",
        "t24_fingerprint": "sha256:A",
        "preflight_attempt_id": first.id,
        "preflight_at": NOW,
    }

    shown = app.daily_status(workflow_id="wf-1")
    result = app.daily_approve(
        workflow_id="wf-1",
        strategy_id="strategy-1",
        fingerprint=shown["approval_fingerprint"],
        phrase="approve the current strategy",
    )

    assert result["remote_order_id"] == "remote-1"
    assert [call[-1] for call in approval.calls if call[0] == "prepare"] == [
        NOW,
        NOW,
    ]
    assert stale_at not in [call[-1] for call in approval.calls]


def test_two_independent_cli_apps_can_approve_unchanged_persisted_snapshot(
    tmp_path, capsys
):
    db_path = tmp_path / "trader.db"
    config_path = _daily_config(tmp_path)
    market = _market()
    live = FakeLive()
    first_operations = FakeOperationsService()
    first = CodexTraderApp(
        config_path=config_path,
        db_path=db_path,
        runs_dir=tmp_path / "runs",
        public=FakePublic(market),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: first_operations,
    )
    first.storage.save_market_snapshot(market, NOW)
    research_path = tmp_path / "research.json"
    _write_daily_research(research_path)
    first.calculate(research_path=str(research_path), mode="conservative")
    strategy_id = first.storage.latest_ready_strategy_id("conservative")
    _seed_account_state(first)
    context = _seed_operations_approval_context(first, strategy_id=strategy_id)
    first_operations.approval_context = context
    first_operations.status_preflight = {
        "strategy_id": strategy_id,
        "ready": True,
    }

    assert main(["daily-status", "--workflow", "wf-1", "--json"], app=first) == 0
    shown = json.loads(capsys.readouterr().out)
    first.storage.close()

    second_operations = FakeOperationsService()
    second_operations.status_preflight = {
        "strategy_id": strategy_id,
        "ready": True,
    }
    second_operations.approval_context = context
    second = CodexTraderApp(
        config_path=config_path,
        db_path=db_path,
        runs_dir=tmp_path / "runs",
        public=FakePublic(market),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: second_operations,
    )

    assert (
        main(
            [
                "daily-approve",
                "--workflow",
                "wf-1",
                "--strategy",
                strategy_id,
                "--fingerprint",
                shown["fingerprint"],
                "--phrase",
                "approve the current strategy",
                "--json",
            ],
            app=second,
        )
        == 0
    )
    approved = json.loads(capsys.readouterr().out)
    assert approved["remote_order_id"] == "order-1"
    assert live.post_count == 1


def test_two_independent_cli_apps_reject_material_change_before_post(
    tmp_path, capsys
):
    db_path = tmp_path / "trader.db"
    config_path = _daily_config(tmp_path)
    market = _market()
    live = FakeLive()
    first_operations = FakeOperationsService()
    first = CodexTraderApp(
        config_path=config_path,
        db_path=db_path,
        runs_dir=tmp_path / "runs",
        public=FakePublic(market),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: first_operations,
    )
    first.storage.save_market_snapshot(market, NOW)
    research_path = tmp_path / "research.json"
    _write_daily_research(research_path)
    first.calculate(research_path=str(research_path), mode="conservative")
    strategy_id = first.storage.latest_ready_strategy_id("conservative")
    _seed_account_state(first)
    context = _seed_operations_approval_context(first, strategy_id=strategy_id)
    first_operations.approval_context = context
    first_operations.status_preflight = {
        "strategy_id": strategy_id,
        "ready": True,
    }
    assert main(["daily-status", "--workflow", "wf-1", "--json"], app=first) == 0
    shown = json.loads(capsys.readouterr().out)
    first.storage.close()

    live.cash = Decimal("101")
    second_operations = FakeOperationsService()
    second_operations.status_preflight = {
        "strategy_id": strategy_id,
        "ready": True,
    }
    second_operations.approval_context = context
    second = CodexTraderApp(
        config_path=config_path,
        db_path=db_path,
        runs_dir=tmp_path / "runs",
        public=FakePublic(market),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: second_operations,
    )

    assert (
        main(
            [
                "daily-approve",
                "--workflow",
                "wf-1",
                "--strategy",
                strategy_id,
                "--fingerprint",
                shown["fingerprint"],
                "--phrase",
                "approve the current strategy",
                "--json",
            ],
            app=second,
        )
        == 2
    )
    assert "approval snapshot changed" in capsys.readouterr().err
    assert live.post_count == 0


@pytest.mark.v3_characterization
def test_automation_daily_run_forces_read_only_inside_app_boundary(tmp_path):
    operations = FakeOperationsService()
    approval = FakeApprovalService()
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: operations,
        approval_builder=lambda _app: approval,
    )

    result = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=True,
    )

    assert result["remote_writes_allowed"] is False
    assert operations.calls[0][0] == "create"
    assert live.post_count == 0
    assert live.cancel_count == 0


def test_scheduled_prompt_completes_read_only_cycle_without_remote_mutation(
    tmp_path,
):
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )

    result = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=True,
    )

    occurrence = app.storage.conn.execute(
        """
        SELECT kind, status, finding_json
        FROM automation_runs
        ORDER BY rowid DESC
        LIMIT 1
        """
    ).fetchone()
    assert result["remote_writes_allowed"] is False
    assert result["status"] in {"waiting", "completed", "blocked"}
    assert occurrence is not None
    assert occurrence["kind"] == "base"
    assert json.loads(occurrence["finding_json"])["workflow_status"] == result[
        "status"
    ]
    assert live.post_count == 0
    assert live.cancel_count == 0
    assert live.replace_count == 0
    assert live.close_count == 0
    assert live.reprice_count == 0


def test_background_account_read_failure_does_not_block_public_t24_scan(tmp_path):
    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"

    def unavailable_live():
        raise CredentialInitializationError(sentinel)

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=unavailable_live,
    )

    result = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=True,
    )

    assert result["required_action"] == "research_t24"
    assert result["stage"] == "awaiting_t24_research"
    assert result["remote_writes_allowed"] is False
    assert sentinel not in json.dumps(result)
    assert Path(result["artifacts"]["candidates_json"]).is_file()


def test_fake_t24_candidate_materializes_one_idempotent_t2_and_archives_it(
    tmp_path,
):
    live = FakeLive()
    market = _market().model_copy(
        update={"kickoff_at": NOW + timedelta(hours=8)}
    )
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(market),
        live_builder=lambda: live,
    )
    created = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
    )
    _write_daily_research(
        Path(created["artifacts"]["research_dir"]) / "m001.json"
    )
    scheduled = app.daily_run(
        workflow_id=created["workflow_id"],
        source="automation",
        hours=48,
        remote_writes_allowed=False,
    )
    repeated = app.daily_run(
        workflow_id=created["workflow_id"],
        source="automation",
        hours=48,
        remote_writes_allowed=False,
    )
    assert len(scheduled["automation_directives"]) == 1
    assert repeated["automation_directives"] == scheduled[
        "automation_directives"
    ]
    directive = build_t2_directive(
        created["workflow_id"], market.market_id, market.kickoff_at
    )
    assert scheduled["automation_directives"][0]["scheduled_for"] == (
        directive.scheduled_for.isoformat().replace("+00:00", "Z")
    )
    automation_dir = tmp_path / "automation-runs"
    automation_dir.mkdir()
    task_path = automation_dir / f"t2-{market.market_id}.json"
    task_payload = json.dumps(
        {
            "kind": directive.kind.value,
            "market_id": directive.market_id,
            "prompt": directive.prompt,
            "scheduled_for": directive.scheduled_for.isoformat(),
            "workflow_id": directive.workflow_id,
        },
        sort_keys=True,
    )
    task_path.write_text(task_payload, encoding="utf-8")
    task_path.write_text(task_payload, encoding="utf-8")

    assert list(automation_dir.glob("t2-*.json")) == [task_path]
    assert directive.scheduled_for == market.kickoff_at - timedelta(hours=2)

    triggered = app.daily_run(
        workflow_id=created["workflow_id"],
        source="automation",
        hours=48,
        remote_writes_allowed=False,
    )
    operations = OperationsStorage(app.storage)
    for run_id in ("fake-t2-manual", "fake-t2-manual-retry"):
        record_automation_result(
            operations,
            run_id=run_id,
            directive=directive,
            status="completed",
            finding={"workflow_status": triggered["status"]},
            now=NOW,
        )

    t2_count = app.storage.scalar(
        "SELECT COUNT(*) FROM automation_runs WHERE kind = 't2'"
    )
    assert t2_count == 1
    assert triggered["remote_writes_allowed"] is False
    assert live.post_count == 0
    assert live.cancel_count == 0
    assert live.replace_count == 0
    assert live.close_count == 0
    assert live.reprice_count == 0

    archived = task_path.with_suffix(".archived")
    task_path.replace(archived)
    archived.unlink()
    assert list(automation_dir.iterdir()) == []


def test_default_operations_adapter_runs_automation_to_research_without_post(
    tmp_path,
):
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )

    result = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=True,
    )

    assert result["required_action"] == "research_t24"
    assert result["remote_writes_allowed"] is False
    assert result["artifacts"]["research_brief"].endswith("research-brief.md")
    assert live.post_count == 0
    assert live.cancel_count == 0


def test_default_operations_adapter_denies_remote_mutations_downstream(tmp_path):
    from trader.cli import _CodexWorkflowActions

    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )
    execution = _CodexWorkflowActions(app)._execution()

    with pytest.raises(PermissionError, match="operations remote mutation"):
        execution.live.post_gtd(object())
    with pytest.raises(PermissionError, match="operations remote mutation"):
        execution.live.cancel_all()
    with pytest.raises(PermissionError, match="operations remote mutation"):
        execution.live.submit_order(object())
    with pytest.raises(PermissionError, match="operations remote mutation"):
        execution.live.close_position("market-1")

    assert live.post_count == 0
    assert live.cancel_count == 0


def test_default_operations_gateway_allows_only_required_remote_reads(tmp_path):
    from trader.cli import _CodexWorkflowActions

    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )
    gateway = _CodexWorkflowActions(app)._execution().live

    assert gateway.open_orders() == [{"id": "order-1"}]
    assert gateway.trades() == []
    assert gateway.positions() == []
    assert gateway.account_state()["cash"] == Decimal("100")
    assert gateway.platform_fee_descriptor("token").rate == Decimal("0")
    assert gateway.configured_funder == "0xabcdef"
    assert gateway.configured_signature_type == 1
    with pytest.raises(PermissionError, match="not allowed"):
        gateway.future_read_or_write_method()


def test_daily_finalize_sanitizes_missing_live_gateway_into_no_trade(tmp_path):
    runs_dir = tmp_path / "runs"

    def missing_live():
        raise RuntimeError("PRIVATE-SECRET-SHOULD-NOT-APPEAR")

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        runs_dir=runs_dir,
        public=FakePublic(_market()),
        live_builder=missing_live,
    )
    assert main(["daily-prepare", "--hours", "48"], app=app) == 0
    run_dir = next(runs_dir.iterdir())
    _write_daily_research(run_dir / "research" / "m001.json")

    assert main(["daily-finalize", "--run", run_dir.name], app=app) == 0

    content = (run_dir / "strategy-plan.json").read_text(encoding="utf-8")
    assert "live preflight unavailable: RuntimeError" in content
    assert "PRIVATE-SECRET-SHOULD-NOT-APPEAR" not in content
    assert json.loads(content)["candidates"][0]["decision"] == "no_trade"


def test_quote_refreshes_saved_market_in_a_new_app_process(tmp_path):
    db_path = tmp_path / "trader.db"
    first_public = FakePublic(_market())
    first = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        public=first_public,
    )
    first.storage.save_market_snapshot(_market(), NOW)

    second_public = FakePublic(_market())
    second = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        public=second_public,
    )

    assert second.quote(market_id="m1") == "quoted market: m1"
    assert second_public.refresh_identity == ("m1", "event-1", "epl")


def test_daily_flow_from_scan_to_report(tmp_path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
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
        strategy_mode = "balanced"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    research_file = tmp_path / "research.json"
    research_file.write_text(
        """
        {
          "market_id": "m1",
          "researched_at": "2026-07-13T12:00:00Z",
          "ranking": ["home", "draw", "away"],
          "confidence": "high",
          "market_consistency": "aligned",
          "evidence": [
            {
              "claim": "Home side has the stronger current profile.",
              "source_url": "https://example.com/preview",
              "source_name": "Example Preview",
              "published_at": "2026-07-13T08:00:00Z",
              "supports": "home",
              "reliability_note": "Fixture source for end-to-end dry run."
            },
            {
              "claim": "Away has the shorter recovery window.",
              "source_url": "https://example.org/schedule",
              "source_name": "Example Schedule",
              "published_at": "2026-07-13T09:00:00Z",
              "supports": "home",
              "reliability_note": "Second independent dry-run source."
            }
          ],
          "veto_reasons": [],
          "limitations": [],
          "contrary_case": "Away transitions remain the main threat.",
          "summary": "Home or draw is preferred."
        }
        """,
        encoding="utf-8",
    )
    live = FakeLive()
    app = CodexTraderApp(
        config_path=config_path,
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        public=FakePublic(_market()),
        live_builder=lambda: live,
    )

    assert main(["scan", "--hours", "24"], app=app) == 0
    assert main(["calculate", "--research", str(research_file)], app=app) == 0
    strategy_id = app.storage.latest_ready_strategy_id("conservative")
    _seed_account_state(app)
    assert main(["execute", "--strategy", strategy_id, "--approve"], app=app) == 0
    assert main(["sync"], app=app) == 0
    assert main(["report", "--days", "30"], app=app) == 0
    assert (tmp_path / "reports" / "performance.csv").exists()
    assert live.post_count == 1


def test_complete_t24_t2_fill_settlement_and_report_chain_with_fake_gateway(
    tmp_path,
) -> None:
    market = _market().model_copy(update={"kickoff_at": NOW + timedelta(hours=3)})
    public = FakePublic(market)
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        reports_dir=tmp_path / "reports",
        runs_dir=tmp_path / "runs",
        public=public,
        live_builder=lambda: live,
    )
    service = ExecutionService(app.config, app.storage, public, live)

    prepared = prepare_daily_run(
        app.storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    _write_daily_research(prepared.research_dir / "m001.json")
    finalize_daily_run(
        app.storage,
        app.config,
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        service.preflight_strategy,
    )
    t2_now = NOW + timedelta(hours=1, minutes=30)
    recheck = prepare_t2_run(
        app.storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        t2_now,
    )
    _write_daily_research(recheck.research_dir / "m001.json")
    t2 = finalize_t2_run(
        app.storage,
        app.config,
        tmp_path / "runs",
        prepared.run_id,
        t2_now,
        service.preflight_strategy,
    )

    batch = execute_t2_plan(
        prepared.run_dir,
        approved=True,
        execution_mode=app.config.trading.mode,
        now=t2_now,
        execute_strategy=service.execute,
    )
    assert batch.submitted == (t2.plan.candidates[0].recommended_strategy_id,)
    assert live.post_count == 1
    assert live.last_draft is not None
    live.remote_trades = [
        {
            "id": "trade-1",
            "taker_order_id": "order-1",
            "asset_id": live.last_draft.token_id,
            "side": "BUY",
            "price": str(live.last_draft.price),
            "size": str(live.last_draft.size),
            "fee": "0",
            "status": "CONFIRMED",
            "match_time": (t2_now + timedelta(minutes=1)).isoformat(),
        }
    ]
    sync = service.sync(t2_now + timedelta(minutes=1))
    assert sync.confirmed_fills == 1

    public.resolution = MarketResolution(
        market_id=market.market_id,
        resolved_at=market.kickoff_at + timedelta(hours=2),
        winning_outcome=Outcome.AWAY,
        source_payload={"id": market.event_id, "closed": True},
    )
    settlement = SettlementService(app.storage, public).settle(
        market.kickoff_at + timedelta(hours=2)
    )
    service.sync(market.kickoff_at + timedelta(hours=2, minutes=1))
    paths = write_report(app.storage, tmp_path / "reports", 30, None, None)

    assert settlement.markets_resolved == 1
    # Issue #82: the ledger keeps one row per legitimate lineage — the T24
    # evaluation and the overriding T2 decision both settle (distinct
    # (phase, definition, mode) groups).
    assert settlement.strategy_results == 2
    assert paths.metrics.actual.executed_count == 1
    # Decision statistics use the canonical final production projection:
    # exactly one decision per market, T2 overrides T24 (issue #82).
    assert paths.metrics.decision_evaluation.sample_count == 1
    assert paths.metrics.actual.realized_pnl < 0
    assert "not cash P&L" in paths.csv.read_text(encoding="utf-8")


def _seed_account_state(app: CodexTraderApp) -> None:
    app.storage.allowance = Decimal("100")
    with app.storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (NOW.isoformat().replace("+00:00", "Z"), "100", "0", "100", "0"),
        )


def _market() -> FootballMarket:
    return FootballMarket(
        market_id="m1",
        event_id="event-1",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(days=1),
        rules="Regulation time including stoppage. Extra time does not count.",
        rules_verified=True,
        quotes=(
            OutcomeQuote(
                outcome=Outcome.HOME,
                token_id="yes-home",
                no_token_id="no-home",
                best_bid=Decimal("0.50"),
                best_ask=Decimal("0.52"),
                no_bid=Decimal("0.47"),
                no_ask=Decimal("0.49"),
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            ),
            OutcomeQuote(
                outcome=Outcome.DRAW,
                token_id="yes-draw",
                no_token_id="no-draw",
                best_bid=Decimal("0.28"),
                best_ask=Decimal("0.30"),
                no_bid=Decimal("0.69"),
                no_ask=Decimal("0.71"),
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            ),
            OutcomeQuote(
                outcome=Outcome.AWAY,
                token_id="yes-away",
                no_token_id="no-away",
                best_bid=Decimal("0.19"),
                best_ask=Decimal("0.21"),
                no_bid=Decimal("0.78"),
                no_ask=Decimal("0.80"),
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            ),
        ),
    )


def _daily_config(tmp_path):
    path = tmp_path / "daily-config.toml"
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


def _write_daily_research(path):
    path.write_text(
        json.dumps(
            {
                "market_id": "m1",
                "researched_at": NOW.isoformat().replace("+00:00", "Z"),
                "ranking": ["home", "draw", "away"],
                "confidence": "high",
                "market_consistency": "aligned",
                "evidence": [
                    {
                        "claim": "Home has the stronger current profile.",
                        "source_url": "https://example.com/team-news",
                        "source_name": "Example Team News",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Independent integration fixture.",
                    },
                    {
                        "claim": "Away has the shorter recovery window.",
                        "source_url": "https://example.org/schedule",
                        "source_name": "Example Schedule",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Second independent fixture.",
                    },
                ],
                "veto_reasons": [],
                "limitations": [],
                "contrary_case": "Away transitions remain the main threat.",
                "summary": "Home or draw is preferred.",
            }
        ),
        encoding="utf-8",
    )


def test_daily_auto_execute_reaches_execution_for_early_ready_candidate(
    tmp_path, monkeypatch
):
    """Issue #47: a ready early-kickoff candidate must reach the auto
    execution path even while a later-kickoff candidate is still pending."""
    from types import SimpleNamespace

    import trader.cli as cli
    from test_operations import NOW as OPS_NOW
    from test_operations import FakeActions as OpsFakeActions
    from test_operations import _write_research as ops_write_research
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.models import ExecutionMode
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = OpsFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", OPS_NOW + timedelta(hours=4)),
            ("m002", "market-2", OPS_NOW + timedelta(hours=8)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=OPS_NOW)
    ops_write_research(actions, "m001")
    ops_write_research(actions, "m002")
    service.resume(created.workflow_id, now=OPS_NOW)
    early = OPS_NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    ops_write_research(actions, "m001", phase="T2")
    finalized = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert finalized.required_action == "approve_trade"
    # Issue #127 R4 (P0-6): a scheduled durable occurrence is NOT a
    # tokenless authority — the production path claims it via the
    # dispatcher before the auto tail runs. Claim it and carry the real
    # token into daily-auto-execute.
    from trader.automation import dispatch_due_t2_work

    tick = dispatch_due_t2_work(operations, now=early)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    # m002 (kickoff NOW+8h) has not reached T-2; the batch stage must not
    # block the early candidate.
    run = operations.load_workflow(created.workflow_id)
    assert run.stage is not WorkflowStage.AWAITING_TRADE_APPROVAL

    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    executed = {}

    class FakeAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            executed["workflow_id"] = workflow_id
            executed["strategy_id"] = strategy_id
            assert now.tzinfo is not None
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-1",
                remote_status="live",
            )

    monkeypatch.setattr(cli, "AutoExecutionService", FakeAutoExecutionService)

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: service,
        approval_builder=lambda _app: FakeApprovalService(),
        # Issue #57 R2: deterministic operator wall clock at the test's
        # era (m001 kickoff OPS_NOW+4h stays inside its usable window).
        wall_clock=lambda: early,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True

    payload = app.daily_auto_execute(
        workflow_id=created.workflow_id,
        market_id="market-1",
        claim_token=_i127_claim_token(storage, service, created.workflow_id, "m001"),
    )

    # The early candidate reached the AutoExecutionService path instead of
    # returning no_action while m002 is still pending.
    assert payload["status"] == "eligible"
    assert payload["required_action"] == "none"
    assert executed["workflow_id"] == created.workflow_id
    assert executed["strategy_id"] == "strategy-m001"
    assert payload["remote_writes_allowed"] is True
    storage.close()


def test_daily_auto_execute_reaches_execution_despite_mutated_sibling_research(
    tmp_path, monkeypatch
):
    """Issue #53 R2 (review blocker 2): at the batch approval state, a
    sibling's mutated T24 research must not block the ready candidate's
    auto execution — daily_auto_execute(A) still reaches the
    AutoExecutionService path."""
    from types import SimpleNamespace

    import trader.cli as cli
    from test_operations import NOW as OPS_NOW
    from test_operations import FakeActions as OpsFakeActions
    from test_operations import _write_research as ops_write_research
    from trader.auto_execution import (
        AutoDecisionStatus,
        AutoExecutionResult,
        AutoPolicyDecision,
    )
    from trader.models import ExecutionMode
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = OpsFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", OPS_NOW + timedelta(hours=4)),
            ("m002", "market-2", OPS_NOW + timedelta(hours=5)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=OPS_NOW)
    ops_write_research(actions, "m001")
    ops_write_research(actions, "m002")
    service.resume(created.workflow_id, now=OPS_NOW)
    early = OPS_NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    ops_write_research(actions, "m001", phase="T2")
    finalized = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert finalized.required_action == "approve_trade"
    # Issue #127 R4 (P0-6): a scheduled durable occurrence is NOT a
    # tokenless authority — the production path claims it via the
    # dispatcher before the auto tail runs. Claim it and carry the real
    # token into daily-auto-execute.
    from trader.automation import dispatch_due_t2_work

    tick = dispatch_due_t2_work(operations, now=early)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    b_fire = OPS_NOW + timedelta(hours=3)
    service.resume(created.workflow_id, now=b_fire, candidate_key="m002")
    ops_write_research(actions, "m002", phase="T2")
    actions.recommend_t2 = False  # m002 finalizes with no recommendation
    service.resume(created.workflow_id, now=b_fire, candidate_key="m002")
    run = operations.load_workflow(created.workflow_id)
    assert run.status is WorkflowStatus.WAITING
    assert run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL

    # Mutate only the sibling's T24 research at the approval state.
    (actions.run_dir / "research" / "m002.json").write_text(
        json.dumps({"candidate_key": "m002", "revision": 2}),
        encoding="utf-8",
    )
    # The workflow-wide view reports the allowed batch inconsistency.
    assert (
        service.status(created.workflow_id).required_action == "investigate"
    )

    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    executed = {}

    class FakeAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            executed["workflow_id"] = workflow_id
            executed["strategy_id"] = strategy_id
            assert now.tzinfo is not None
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-1",
                remote_status="live",
            )

    monkeypatch.setattr(cli, "AutoExecutionService", FakeAutoExecutionService)

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: service,
        approval_builder=lambda _app: FakeApprovalService(),
        # Issue #57 R2: deterministic operator wall clock at the test's
        # era (m001 kickoff OPS_NOW+4h stays inside its usable window).
        wall_clock=lambda: b_fire,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True

    payload = app.daily_auto_execute(
        workflow_id=created.workflow_id,
        market_id="market-1",
        claim_token=_i127_claim_token(storage, service, created.workflow_id, "m001"),
    )

    # m001 still reached the AutoExecutionService path despite m002's
    # mutated research flipping the workflow-wide view to investigate.
    assert payload["status"] == "eligible"
    assert payload["required_action"] == "none"
    assert payload["candidate_key"] == "m001"
    assert executed["workflow_id"] == created.workflow_id
    assert executed["strategy_id"] == "strategy-m001"
    assert payload["remote_writes_allowed"] is True
    storage.close()


def _issue53_manual_approval_state(tmp_path):
    """Issue #53 R3 setup: A (m001) finalized T2 with a READY preflight,
    B (m002) finalized T2 with no trade (batch WAITING/
    AWAITING_TRADE_APPROVAL), then only B's T24 research is mutated so
    the workflow-wide view reports investigate while status(A) stays
    approve_trade. Mirrors the R2 auto-execution setup."""
    from test_operations import NOW as OPS_NOW
    from test_operations import FakeActions as OpsFakeActions
    from test_operations import _write_research as ops_write_research

    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = OpsFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", OPS_NOW + timedelta(hours=4)),
            ("m002", "market-2", OPS_NOW + timedelta(hours=5)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=OPS_NOW)
    ops_write_research(actions, "m001")
    ops_write_research(actions, "m002")
    service.resume(created.workflow_id, now=OPS_NOW)
    early = OPS_NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    ops_write_research(actions, "m001", phase="T2")
    finalized = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert finalized.required_action == "approve_trade"
    # Issue #127 R4 (P0-6): a scheduled durable occurrence is NOT a
    # tokenless authority — the production path claims it via the
    # dispatcher before the auto tail runs. Claim it and carry the real
    # token into daily-auto-execute.
    from trader.automation import dispatch_due_t2_work

    tick = dispatch_due_t2_work(operations, now=early)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    b_fire = OPS_NOW + timedelta(hours=3)
    service.resume(created.workflow_id, now=b_fire, candidate_key="m002")
    ops_write_research(actions, "m002", phase="T2")
    actions.recommend_t2 = False  # m002 finalizes with no recommendation
    service.resume(created.workflow_id, now=b_fire, candidate_key="m002")
    # Mutate only the sibling's T24 research at the approval state.
    (actions.run_dir / "research" / "m002.json").write_text(
        json.dumps({"candidate_key": "m002", "revision": 2}),
        encoding="utf-8",
    )
    approval = FakeApprovalService()
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: service,
        approval_builder=lambda _app: approval,
        # Issue #57 R2: deterministic operator wall clock at this
        # fixture's era (b_fire; m001 kickoff OPS_NOW+4h is still inside
        # its usable window), never the real wall clock.
        wall_clock=lambda: b_fire,
    )
    return storage, service, created.workflow_id, approval, live, app


def test_daily_approve_reaches_execution_despite_mutated_sibling_research(
    tmp_path,
):
    """Issue #53 R3 (review blocker): manual daily_approve(A) must use the
    candidate-scoped approval status exactly like daily_auto_execute, so a
    sibling's mutated T24 research (workflow-wide investigate) does not
    block approving the ready candidate through the approval service."""
    storage, service, workflow_id, approval, live, app = (
        _issue53_manual_approval_state(tmp_path)
    )

    # Review R2/R3 precondition: workflow-wide status reports the allowed
    # batch inconsistency while the candidate-scoped view stays approvable.
    assert service.status(workflow_id).required_action == "investigate"
    scoped = service.status(workflow_id, candidate_key="m001")
    assert scoped.required_action == "approve_trade"
    assert scoped.approval_context["strategy_id"] == "strategy-m001"

    result = app.daily_approve(
        workflow_id=workflow_id,
        strategy_id="strategy-m001",
        fingerprint="b" * 64,
        phrase="approve the current strategy",
    )

    # The ready candidate reached the approval-service execution path.
    assert result["remote_order_id"] == "remote-1"
    assert result["status"] == "live"
    assert result["remote_writes_allowed"] is True
    assert [call[0] for call in approval.calls] == ["prepare", "approve"]
    assert approval.calls[-1][2] == "strategy-m001"
    storage.close()


def test_daily_approve_fails_closed_when_strategy_is_not_bound_to_candidate(
    tmp_path,
):
    """Issue #53 R3: a strategy that cannot be uniquely bound to a
    candidate of this workflow fails closed before any snapshot or
    execution attempt."""
    from trader.execution import SafeOperatorError

    storage, service, workflow_id, approval, live, app = (
        _issue53_manual_approval_state(tmp_path)
    )

    with pytest.raises(SafeOperatorError) as caught:
        app.daily_approve(
            workflow_id=workflow_id,
            strategy_id="strategy-unknown",
            fingerprint="b" * 64,
            phrase="approve the current strategy",
        )
    assert caught.value.code == "strategy_not_bound_to_candidate"
    # Nothing was prepared or executed: safe non-executing failure.
    assert approval.calls == []
    assert live.post_count == 0
    storage.close()


def test_issue55_dispatcher_claims_and_runs_candidate_scoped_t2_flow(tmp_path):
    """Issue #55 end to end: scan persists durable T-2 work, the fixed
    dispatcher claims it exactly once, and the claimed command drives the
    existing candidate-scoped research loop on the same durable row."""
    from test_operations import NOW as OPS_NOW
    from test_operations import HardenedFakeActions as OpsFakeActions
    from test_operations import _write_research as ops_write_research

    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = OpsFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", OPS_NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    live = FakeLive()
    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: live,
        operations_builder=lambda _app, _hours: service,
        approval_builder=lambda _app: FakeApprovalService(),
    )

    # Base occurrence: scan persists the future T-2 directive durably.
    created = service.create(source=WorkflowSource.AUTOMATION, now=OPS_NOW)
    ops_write_research(actions, "m001")
    service.resume(created.workflow_id, now=OPS_NOW)

    scheduled_for = OPS_NOW + timedelta(hours=2)

    # Inspect: one durable scheduled row, not yet due.
    state = app.t2_dispatch(
        now_tick=False, inspect_only=True, now=OPS_NOW + timedelta(hours=1)
    )
    assert state["status_counts"] == {"scheduled": 1}
    assert state["due_now"] == 0

    # Dispatcher ticks before due time perform no T-2 work.
    early = app.t2_dispatch(
        now_tick=True, inspect_only=False, now=scheduled_for - timedelta(minutes=5)
    )
    assert early["claimed"] == []
    assert early["remote_writes_allowed"] is False

    # At due time the tick claims the candidate exactly once.
    tick = app.t2_dispatch(
        now_tick=True, inspect_only=False, now=scheduled_for + timedelta(minutes=5)
    )
    assert len(tick["claimed"]) == 1
    job = tick["claimed"][0]
    assert job["workflow_id"] == created.workflow_id
    assert job["market_id"] == "market-1"
    assert job["kickoff"] == (OPS_NOW + timedelta(hours=4)).isoformat().replace(
        "+00:00", "Z"
    )
    assert job["command"].startswith(
        f"python trader.py daily-run --workflow {created.workflow_id} "
        "--market market-1 --source automation --read-only "
        "--hours 48 --json --claim-token "
    )

    # A replayed tick cannot double-claim the running candidate.
    replay = app.t2_dispatch(
        now_tick=True, inspect_only=False, now=scheduled_for + timedelta(minutes=6)
    )
    assert replay["claimed"] == []

    # The claimed command's flow: candidate-scoped background resume drives
    # the same durable row into the research loop.
    result = service.resume(
        created.workflow_id,
        now=scheduled_for + timedelta(minutes=10),
        candidate_key="m001",
        background=True,
    )
    assert result.required_action == "research_t2"
    row = storage.conn.execute(
        "SELECT id, status, claim_count, finding_json FROM automation_runs "
        "WHERE kind = 't2'"
    ).fetchone()
    assert row["id"] == job["run_id"]
    assert row["status"] == "running"
    assert int(row["claim_count"]) == 1
    assert json.loads(row["finding_json"])["required_action"] == "research_t2"

    # Complete the T-2 research loop and finish the occurrence read-only.
    ops_write_research(actions, "m001", phase="T2")
    final = service.resume(
        created.workflow_id,
        now=scheduled_for + timedelta(minutes=25),
        candidate_key="m001",
        background=True,
    )
    assert final.required_action == "approve_trade"
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (job["run_id"],)
    ).fetchone()
    assert row["status"] == "completed"

    # No remote order was touched anywhere in the dispatched flow.
    assert live.post_count == 0
    storage.close()


def test_issue57_r3_daily_run_base_occurrence_continues_past_zombie(tmp_path):
    """Issue #57 R3 (review 4943797761 blocker 1): the REAL
    daily_run(workflow_id=None, source='automation') path invoked ONCE
    over an eligible stale base zombie must both terminalize the zombie
    AND return/advance a fresh live workflow — not the just-completed
    historical row — doing new scan work in the same occurrence."""
    from test_operations import NOW as OPS_NOW
    from test_operations import HardenedFakeActions, _issue57_forge_state
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage

    late = OPS_NOW + timedelta(hours=4, minutes=5)

    class RotatingKickoffActions(HardenedFakeActions):
        """First prepare_t24 (zombie setup) scans a candidate already
        kicked off by `late`; every later scan returns live candidates
        so the workflow this invocation must create stays fresh."""

        def prepare_t24(self, hours, now, *, excluded_market_ids=()):
            if self.prepare_t24_calls >= 1:
                self.candidates = (
                    ("m001", "market-1", late + timedelta(hours=26)),
                )
            return super().prepare_t24(
                hours, now, excluded_market_ids=excluded_market_ids
            )

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = RotatingKickoffActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", OPS_NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    zombie = service.create(source=WorkflowSource.AUTOMATION, now=OPS_NOW)
    _issue57_forge_state(
        operations, zombie.workflow_id, status="waiting", stage="t24_finalized"
    )
    # Precondition: the zombie owns the base selection as it stands.
    assert (
        operations.latest_automation_pre_t2_workflow().id == zombie.workflow_id
    )

    app = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        public=FakePublic(_market()),
        live_builder=lambda: FakeLive(),
        operations_builder=lambda _app, _hours: service,
        approval_builder=lambda _app: FakeApprovalService(),
        wall_clock=lambda: late,
    )

    payload = app.daily_run(
        workflow_id=None,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
    )

    # The zombie was terminalized with its atomic closure audit ...
    persisted = operations.load_workflow(zombie.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    closures = app.storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'workflow_lifecycle_closed'"
    ).fetchall()
    assert len(closures) == 1
    assert (
        json.loads(str(closures[0]["payload_json"]))["terminal_reason"]
        == "workflow_expired_all_candidates_terminal"
    )
    # ... and the SAME invocation returned a fresh live workflow that
    # did real new scan work (a second prepare_t24), not the zombie.
    assert payload["workflow_id"] != zombie.workflow_id
    assert payload["status"] in {"waiting", "active"}
    assert payload["required_action"] == "research_t24"
    assert actions.prepare_t24_calls == 2
    fresh = operations.load_workflow(payload["workflow_id"])
    assert fresh.status is not WorkflowStatus.COMPLETED
    # The base occurrence surfaced fresh research work for the live
    # candidate instead of ending on the cleaned-up history row.
    storage.close()


def _i127_claim_token(storage, service, workflow_id, candidate_key):
    """Issue #127 R3 P0-4 helper: the original T-2 claim token
    (run_id:claimed_at) for a durable running occurrence."""
    from trader.automation import automation_run_id

    directive = service._t2_directive(workflow_id, candidate_key)
    run_id = automation_run_id(directive)
    row = storage.conn.execute(
        "SELECT claimed_at FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row is not None and row["claimed_at"] is not None
    return f"{run_id}:{row['claimed_at']}"
