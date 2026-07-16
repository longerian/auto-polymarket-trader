import argparse
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from trader.batch import execute_t2_plan
from trader.config import load_config
from trader.daily import (
    RUN_ID_PATTERN,
    finalize_daily_run,
    finalize_t2_run,
    prepare_daily_run,
    prepare_t2_run,
)
from trader.execution import ExecutionRejected, ExecutionService
from trader.models import (
    ExecutionMode,
    FootballMarket,
    ResearchAssessment,
    StrategyMode,
)
from trader.polymarket_live import build_live_gateway_from_env
from trader.polymarket_public import PublicPolymarket
from trader.research import research_is_tradeable
from trader.risk import strategy_expiry
from trader.settlement import SettlementService
from trader.storage import Storage
from trader.strategy_versions import (
    build_versioned_candidate,
    strategy_code_revision,
)


def _format_sync_summary(summary: Any) -> str:
    message = (
        f"synced open_orders={summary.open_orders} "
        f"trades={summary.trades} positions={summary.positions} "
        f"reconciled_orders={summary.reconciled_orders} "
        f"confirmed_fills={summary.confirmed_fills} "
        f"incomplete_orders={summary.incomplete_orders} "
        f"attribution_errors={summary.attribution_errors}"
    )
    if summary.cash is not None:
        message += (
            f" cash={summary.cash} "
            f"position_value={summary.position_value} equity={summary.equity}"
        )
    return message


class CodexTraderApp:
    def __init__(
        self,
        *,
        config_path: str | Path = "config.toml",
        db_path: str | Path = "data/trader.db",
        reports_dir: str | Path = "reports",
        runs_dir: str | Path = "runs",
        public: Any | None = None,
        live_builder: Callable[[], Any] = build_live_gateway_from_env,
    ):
        self.config = load_config(config_path)
        self.storage = Storage.open(Path(db_path))
        self.storage.initialize(self.config.strategies)
        self.reports_dir = Path(reports_dir)
        self.runs_dir = Path(runs_dir)
        self._public: Any | None = public
        self._live: Any | None = None
        self._live_builder = live_builder

    @property
    def public(self) -> PublicPolymarket:
        if self._public is None:
            self._public = PublicPolymarket(httpx.Client(timeout=20))
        return self._public

    @property
    def live(self) -> Any:
        if self._live is None:
            self._live = self._live_builder()
        return self._live

    def scan(self, *, hours: int) -> str:
        now = datetime.now(UTC)
        markets = self.public.scan(
            self.config.competitions.codes,
            starts_after=now,
            starts_before=now + timedelta(hours=hours),
        )
        for market in markets:
            self.storage.save_market_snapshot(market, now)
        return f"eligible markets: {len(markets)}"

    def daily_prepare(self, *, hours: int) -> str:
        result = prepare_daily_run(
            storage=self.storage,
            public=self.public,
            competition_codes=self.config.competitions.codes,
            runs_dir=self.runs_dir,
            hours=hours,
            now=datetime.now(UTC),
        )
        return (
            f"daily run prepared: {result.run_id} "
            f"candidates={result.candidates_markdown} "
            f"research_brief={result.research_brief}"
        )

    def daily_finalize(self, *, run_id: str) -> str:
        global_blocker = None
        try:
            service = ExecutionService(
                self.config,
                self.storage,
                self.public,
                self.live,
            )
            preflight = service.preflight_strategy
        except Exception as exc:
            global_blocker = f"live preflight unavailable: {type(exc).__name__}"

            def preflight(strategy_id: str, now: datetime):
                _ = strategy_id, now
                raise RuntimeError("unavailable preflight callback")

        result = finalize_daily_run(
            storage=self.storage,
            config=self.config,
            runs_dir=self.runs_dir,
            run_id=run_id,
            now=datetime.now(UTC),
            preflight_strategy=preflight,
            global_blocker=global_blocker,
        )
        recommendations = sum(
            candidate.decision == "recommend"
            for candidate in result.plan.candidates
        )
        return (
            f"daily plan finalized: {result.run_id} "
            f"recommendations={recommendations} plan={result.plan_markdown}"
        )

    def daily_recheck_prepare(self, *, run_id: str, hours_before: int) -> str:
        result = prepare_t2_run(
            self.storage,
            self.public,
            self.runs_dir,
            run_id,
            hours_before,
            datetime.now(UTC),
        )
        return (
            f"T2 recheck prepared: {result.run_id} "
            f"candidates={result.candidates_json} "
            f"research_brief={result.research_brief}"
        )

    def daily_recheck_finalize(self, *, run_id: str) -> str:
        global_blocker = None
        try:
            service = ExecutionService(
                self.config, self.storage, self.public, self.live
            )
            preflight = service.preflight_strategy
        except Exception as exc:
            global_blocker = f"live preflight unavailable: {type(exc).__name__}"

            def preflight(strategy_id: str, now: datetime):
                _ = strategy_id, now
                raise RuntimeError("unavailable preflight callback")

        result = finalize_t2_run(
            self.storage,
            self.config,
            self.runs_dir,
            run_id,
            datetime.now(UTC),
            preflight,
            global_blocker,
        )
        recommendations = sum(
            candidate.decision == "recommend" for candidate in result.plan.candidates
        )
        return (
            f"T2 plan finalized: {result.run_id} "
            f"recommendations={recommendations} plan={result.plan_markdown}"
        )

    def daily_execute(self, *, run_id: str, approved: bool) -> str:
        if not RUN_ID_PATTERN.fullmatch(run_id):
            raise ValueError("invalid daily run ID")
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        summary = execute_t2_plan(
            self.runs_dir / run_id,
            approved=approved,
            execution_mode=self.config.trading.mode,
            now=datetime.now(UTC),
            execute_strategy=service.execute,
        )
        if summary.failed_strategy_id is not None:
            raise ExecutionRejected(
                f"T2 batch stopped after {len(summary.submitted)} submissions; "
                f"failed_strategy={summary.failed_strategy_id} "
                f"error_type={summary.error_type}"
            )
        return (
            f"T2 batch submitted={len(summary.submitted)} "
            f"remote_orders={','.join(summary.remote_order_ids)}"
        )

    def diagnose_leagues(self, *, days: int) -> str:
        now = datetime.now(UTC)
        rows = self.public.diagnose_leagues(
            self.config.competitions.codes,
            starts_after=now,
            starts_before=now + timedelta(days=days),
        )
        return _format_diagnosis(rows)

    def quote(self, *, market_id: str) -> str:
        now = datetime.now(UTC)
        identity = self.storage.load_market_identity(market_id)
        market = self.public.refresh_market(
            market_id,
            event_id=identity.event_id,
            league=identity.league,
        )
        self.storage.save_market_snapshot(market, now)
        return f"quoted market: {market.market_id}"

    def calculate(self, *, research_path: str, mode: str | None = None) -> str:
        research = ResearchAssessment.model_validate_json(
            Path(research_path).read_text(encoding="utf-8")
        )
        if not research.evidence:
            raise ValueError("research requires at least one evidence source")
        tradeable, reasons = research_is_tradeable(research)
        if not tradeable:
            raise ValueError("; ".join(reasons))
        market = _latest_market(self.storage, research.market_id)
        research_id = _research_id(research)
        self.storage.save_research(research_id, "T24", research, datetime.now(UTC))
        selected_modes = (StrategyMode(mode),) if mode else tuple(StrategyMode)
        definitions = tuple(
            definition
            for definition in self.config.strategies
            if definition.lifecycle.value in ("live", "shadow")
        )
        revision = strategy_code_revision()
        saved_ids = []
        for definition in definitions:
            for strategy_mode in selected_modes:
                candidate = build_versioned_candidate(
                    definition,
                    market,
                    research,
                    strategy_mode,
                )
                strategy_id = _strategy_id(
                    research.market_id,
                    strategy_mode,
                    definition.version,
                )
                self.storage.save_strategy(
                    strategy_id,
                    research_id,
                    candidate,
                    strategy_expiry(market.kickoff_at, "T24"),
                    definition=definition,
                    code_revision=revision,
                )
                saved_ids.append(strategy_id)
        return "saved strategies: " + ", ".join(saved_ids)

    def execute(self, *, strategy_id: str, approved: bool) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        remote = service.execute(strategy_id, approved=approved, now=datetime.now(UTC))
        return f"submitted order: {remote.order_id} {remote.status}"

    def sync(self) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        summary = service.sync(datetime.now(UTC))
        return _format_sync_summary(summary)

    def settle(self, *, market_id: str | None) -> str:
        summary = SettlementService(self.storage, self.public).settle(
            datetime.now(UTC), market_id
        )
        return (
            f"settled checked={summary.markets_checked} "
            f"resolved={summary.markets_resolved} "
            f"strategy_results={summary.strategy_results}"
        )

    def preflight_live(self) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        report = service.preflight_live(datetime.now(UTC))
        message = _format_live_preflight(report)
        if not report.ready:
            raise ExecutionRejected(message)
        return message

    def preflight_strategy(self, *, strategy_id: str) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        report = service.preflight_strategy(strategy_id, datetime.now(UTC))
        message = _format_strategy_preflight(report)
        if not report.ready:
            raise ExecutionRejected(message)
        return message

    def report(
        self,
        *,
        days: int,
        strategy_key: str | None = None,
        strategy_version: str | None = None,
    ) -> str:
        from trader.reporting import write_report

        paths = write_report(
            self.storage,
            self.reports_dir,
            days,
            None,
            None,
            strategy_key=strategy_key,
            strategy_version=strategy_version,
        )
        return (
            f"report csv: {paths.csv}; "
            f"strategy versions: {paths.strategy_versions_csv}"
        )

    def cancel_all(self) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        summary = service.cancel_all(datetime.now(UTC))
        return (
            f"canceled={len(summary.canceled)} not_canceled={len(summary.not_canceled)}"
        )


def main(argv: list[str] | None = None, *, app: Any | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)

    app = app or CodexTraderApp()
    if (
        args.command in {"execute", "daily-execute"}
        and app.config.trading.mode is ExecutionMode.MANUAL
        and not args.approve
    ):
        print("manual mode requires --approve before execute", file=sys.stderr)
        return 2

    try:
        result = _dispatch(args, app)
    except (ExecutionRejected, ValueError, LookupError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover - final safety net for operators
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if result:
        print(result)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trader.py")
    subcommands = parser.add_subparsers(dest="command", required=True)

    scan = subcommands.add_parser("scan", help="scan upcoming football markets")
    scan.add_argument("--hours", type=int, default=24)

    daily_prepare = subcommands.add_parser(
        "daily-prepare",
        help="prepare a public Codex football research run",
    )
    daily_prepare.add_argument("--hours", type=int, default=48)

    daily_finalize = subcommands.add_parser(
        "daily-finalize",
        help="finalize research into a read-only strategy plan",
    )
    daily_finalize.add_argument("--run", required=True)

    daily_recheck_prepare = subcommands.add_parser(
        "daily-recheck-prepare",
        help="refresh public markets and prepare T2 Codex research",
    )
    daily_recheck_prepare.add_argument("--run", required=True)
    daily_recheck_prepare.add_argument("--hours-before", type=int, default=2)

    daily_recheck_finalize = subcommands.add_parser(
        "daily-recheck-finalize",
        help="finalize T2 Codex research into a fresh read-only plan",
    )
    daily_recheck_finalize.add_argument("--run", required=True)

    daily_execute = subcommands.add_parser(
        "daily-execute",
        help="execute only recommended strategies from a finalized T2 plan",
    )
    daily_execute.add_argument("--run", required=True)
    daily_execute.add_argument("--approve", action="store_true")

    quote = subcommands.add_parser("quote", help="refresh one market")
    quote.add_argument("--market", required=True)

    calculate = subcommands.add_parser("calculate", help="build strategy candidates")
    calculate.add_argument("--research", required=True)
    calculate.add_argument("--mode", choices=[mode.value for mode in StrategyMode])

    execute = subcommands.add_parser("execute", help="submit an approved strategy")
    execute.add_argument("--strategy", required=True)
    execute.add_argument("--approve", action="store_true")

    subcommands.add_parser("sync", help="sync remote orders and positions")
    settle = subcommands.add_parser(
        "settle", help="check public resolutions and settle saved strategies"
    )
    settle.add_argument("--market-id")
    subcommands.add_parser(
        "preflight-live",
        help="run read-only live account and risk checks",
    )
    preflight_strategy = subcommands.add_parser(
        "preflight-strategy",
        help="preview one strategy with all live gates and no order",
    )
    preflight_strategy.add_argument("--strategy", required=True)

    report = subcommands.add_parser("report", help="write performance report")
    report.add_argument("--days", type=int, default=30)
    report.add_argument("--strategy-key")
    report.add_argument("--strategy-version")

    subcommands.add_parser("cancel-all", help="cancel all open remote orders")

    diagnose = subcommands.add_parser(
        "diagnose-leagues",
        help="diagnose public sports discovery and market parsing",
    )
    diagnose.add_argument("--days", type=int, default=30)
    return parser


def _dispatch(args: argparse.Namespace, app: Any) -> str:
    if args.command == "scan":
        return app.scan(hours=args.hours)
    if args.command == "daily-prepare":
        return app.daily_prepare(hours=args.hours)
    if args.command == "daily-finalize":
        return app.daily_finalize(run_id=args.run)
    if args.command == "daily-recheck-prepare":
        return app.daily_recheck_prepare(
            run_id=args.run, hours_before=args.hours_before
        )
    if args.command == "daily-recheck-finalize":
        return app.daily_recheck_finalize(run_id=args.run)
    if args.command == "daily-execute":
        return app.daily_execute(run_id=args.run, approved=args.approve)
    if args.command == "quote":
        return app.quote(market_id=args.market)
    if args.command == "calculate":
        return app.calculate(research_path=args.research, mode=args.mode)
    if args.command == "execute":
        return app.execute(strategy_id=args.strategy, approved=args.approve)
    if args.command == "sync":
        return app.sync()
    if args.command == "settle":
        return app.settle(market_id=args.market_id)
    if args.command == "preflight-live":
        return app.preflight_live()
    if args.command == "preflight-strategy":
        return app.preflight_strategy(strategy_id=args.strategy)
    if args.command == "report":
        return app.report(
            days=args.days,
            strategy_key=args.strategy_key,
            strategy_version=args.strategy_version,
        )
    if args.command == "cancel-all":
        return app.cancel_all()
    if args.command == "diagnose-leagues":
        return app.diagnose_leagues(days=args.days)
    raise ValueError(f"unknown command: {args.command}")


def _latest_market(storage: Storage, market_id: str) -> FootballMarket:
    row = storage.conn.execute(
        """
        SELECT payload_json FROM market_snapshots
        WHERE market_id = ?
        ORDER BY captured_at DESC, id DESC
        LIMIT 1
        """,
        (market_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"market {market_id!r} has no snapshot")
    return FootballMarket.model_validate(json.loads(row["payload_json"]))


def _strategy_id(
    market_id: str, mode: StrategyMode, version: str = "1.0.0"
) -> str:
    version_id = version.replace(".", "_")
    return f"{market_id}-{version_id}-{mode.value}"


def _research_id(research: ResearchAssessment) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    return f"cli-{research.market_id}-{stamp}"


def _format_diagnosis(rows: list[dict[str, Any]]) -> str:
    lines = ["league | discovery | events | eligible | top_rejections"]
    for row in rows:
        rejections = row.get("rejections", {})
        top_rejections = ", ".join(
            f"{reason}:{count}"
            for reason, count in sorted(
                rejections.items(), key=lambda item: (-item[1], item[0])
            )[:3]
        )
        lines.append(
            f"{row['league']} | {row['discovery']} | "
            f"{row['events']} | {row['eligible']} | {top_rejections}"
        )
    return "\n".join(lines)


def _format_live_preflight(report: Any) -> str:
    geo = "blocked" if report.geo_blocked else "allowed"
    account_config = "matched" if report.account_config_matches else "mismatch"
    allowance = report.collateral_allowance
    if allowance is None:
        allowance_text = "unavailable"
    elif allowance >= Decimal("1e18"):
        allowance_text = "unlimited"
    else:
        allowance_text = str(allowance)
    lines = [
        f"live preflight: {'READY' if report.ready else 'BLOCKED'}",
        (
            f"mode={report.execution_mode} geo={geo} "
            f"account_config={account_config}"
        ),
        (
            f"cash={report.cash} position_value={report.position_value} "
            f"equity={report.equity}"
        ),
        (
            f"collateral_allowance={allowance_text} "
            f"open_orders={report.open_orders} positions={report.positions}"
        ),
        (
            f"daily_remaining={report.daily_remaining} "
            f"open_remaining={report.open_remaining} "
            f"next_trade_budget={report.next_trade_budget}"
        ),
        "side_effects=none (no order or cancellation was sent)",
        (
            "note=strategy market, price, tick size, and minimum size "
            "are checked later by execute"
        ),
    ]
    lines.extend(f"blocker={blocker}" for blocker in report.blockers)
    return "\n".join(lines)


def _format_strategy_preflight(report: Any) -> str:
    geo = "blocked" if report.geo_blocked else "allowed"
    account_config = "matched" if report.account_config_matches else "mismatch"
    covered = "+".join(report.covered_outcomes) or "unavailable"
    allowance = report.collateral_allowance
    if allowance is None:
        allowance_text = "unavailable"
    elif allowance >= Decimal("1e18"):
        allowance_text = "unlimited"
    else:
        allowance_text = str(allowance)
    lines = [
        f"strategy preflight: {'READY' if report.ready else 'NO TRADE'}",
        (
            f"strategy={report.strategy_id} mode={report.mode} "
            f"covered={covered}"
        ),
        (
            f"execution_mode={report.execution_mode} geo={geo} "
            f"account_config={account_config}"
        ),
        (
            f"cash={report.cash} equity={report.equity} "
            f"collateral_allowance={allowance_text} "
            f"open_orders={report.open_orders} positions={report.positions}"
        ),
        (
            f"limit_price={report.limit_price} current_ask={report.current_ask} "
            f"tick_size={report.tick_size} min_order_size={report.min_order_size}"
        ),
        (
            f"risk_budget={report.risk_budget} target_size={report.target_size} "
            f"max_loss={report.max_loss} profit_if_hit={report.profit_if_hit}"
        ),
        (
            f"principal={report.principal} "
            f"worst_case_fee={report.worst_case_fee} "
            f"maximum_cost={report.maximum_cost}"
        ),
        (
            f"fee_rate={report.fee_rate} fee_exponent={report.fee_exponent} "
            f"fee_source={report.fee_source}"
        ),
        (
            f"minimum_required_cost={report.minimum_required_cost} "
            f"share_shortfall={report.share_shortfall} "
            f"budget_shortfall={report.budget_shortfall}"
        ),
        "side_effects=none (no order or cancellation was sent)",
    ]
    lines.extend(f"blocker={blocker}" for blocker in report.blockers)
    return "\n".join(lines)
