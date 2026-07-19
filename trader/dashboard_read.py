import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Self

from trader.dashboard_models import (
    AccountOverview,
    ActualPnlPoint,
    AlertView,
    AutomationRunView,
    DiagnosticsView,
    DiagnosticView,
    EquityPoint,
    Freshness,
    MoneyMetric,
    OrderTimelineEvent,
    OrderTimelineView,
    OverviewView,
    PerformanceGroup,
    PerformanceView,
    StrategyView,
    UpcomingMatchView,
    WorkflowView,
)

_ACCOUNT_FRESH_FOR = timedelta(minutes=15)
_WORKFLOW_FRESH_FOR = timedelta(minutes=15)
_QUOTE_FRESH_FOR = timedelta(minutes=10)
_STRATEGY_MODES = ("conservative", "balanced", "aggressive")


def _performance_sample_label(count: int) -> str:
    if count < 30:
        return "<30 observation only"
    if count <= 100:
        return "30-100 preliminary"
    return ">100 parameter review allowed"


class DashboardReadStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row

    @classmethod
    def open(cls, path: Path) -> Self:
        absolute = path.resolve()
        if not absolute.is_file():
            raise FileNotFoundError(absolute)
        conn = sqlite3.connect(
            f"{absolute.as_uri()}?mode=ro",
            uri=True,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA foreign_keys = ON")
        return cls(conn)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    def overview(self, now: datetime) -> OverviewView:
        now = _utc(now)
        account = self._account(now)
        workflows = self._workflows(now)
        alerts = self._alerts(now, workflows)
        next_run = self.conn.execute(
            """
            SELECT scheduled_for FROM automation_runs
            WHERE status = 'scheduled' AND scheduled_for >= ?
            ORDER BY scheduled_for, id LIMIT 1
            """,
            (_timestamp(now),),
        ).fetchone()
        return OverviewView(
            generated_at=now,
            account=account,
            upcoming_matches=self._upcoming_matches(now),
            workflows=workflows,
            alerts=alerts,
            next_automation_at=(
                None if next_run is None else _parse_time(next_run["scheduled_for"])
            ),
        )

    def performance(self, now: datetime) -> PerformanceView:
        now = _utc(now)
        equity_rows = self.conn.execute(
            """
            SELECT captured_at, equity FROM account_snapshots
            WHERE captured_at <= ? ORDER BY captured_at, id
            """,
            (_timestamp(now),),
        ).fetchall()
        result_rows = self.conn.execute(
            """
            SELECT strategy_results.strategy_id,
                   strategy_results.resolved_at,
                   strategy_results.execution_status,
                   strategy_results.realized_pnl
            FROM strategy_results
            JOIN strategies ON strategies.id = strategy_results.strategy_id
            WHERE strategy_results.resolved_at <= ?
              AND strategies.is_baseline = 0
            ORDER BY strategy_results.resolved_at, strategy_results.strategy_id
            """,
            (_timestamp(now),),
        ).fetchall()
        exact = tuple(
            ActualPnlPoint(
                occurred_at=_parse_time(row["resolved_at"]),
                strategy_id=str(row["strategy_id"]),
                realized_pnl=Decimal(row["realized_pnl"]),
            )
            for row in result_rows
            if row["execution_status"] == "executed"
            and row["realized_pnl"] is not None
        )
        total = sum((point.realized_pnl for point in exact), Decimal("0"))
        metric_as_of = exact[-1].occurred_at if exact else None
        return PerformanceView(
            generated_at=now,
            equity_points=tuple(
                EquityPoint(
                    occurred_at=_parse_time(row["captured_at"]),
                    equity=Decimal(row["equity"]),
                )
                for row in equity_rows
            ),
            actual_points=exact,
            actual_realized_pnl=MoneyMetric(
                value=(total if exact else None),
                as_of=metric_as_of,
                freshness=(Freshness.FRESH if exact else Freshness.UNAVAILABLE),
            ),
            actual_executed_count=len(exact),
            fee_incomplete_count=sum(
                row["execution_status"] == "fee_incomplete" for row in result_rows
            ),
            groups=self._performance_groups(now),
        )

    def diagnostics(self, now: datetime) -> DiagnosticsView:
        now = _utc(now)
        rows = self.conn.execute(
            "SELECT * FROM diagnostics ORDER BY last_seen_at DESC, id DESC"
        ).fetchall()
        values = tuple(self._diagnostic(row, now) for row in rows)
        automation_rows = self.conn.execute(
            """
            SELECT id, kind, workflow_id, scheduled_for, started_at,
                   completed_at, status
            FROM automation_runs
            ORDER BY scheduled_for DESC, id DESC LIMIT 100
            """
        ).fetchall()
        return DiagnosticsView(
            generated_at=now,
            open_items=tuple(item for item in values if item.status == "open"),
            recently_resolved=tuple(
                item for item in values if item.status == "resolved"
            ),
            automation_runs=tuple(
                AutomationRunView(
                    id=str(row["id"]),
                    kind=str(row["kind"]),
                    workflow_id=str(row["workflow_id"]),
                    scheduled_for=_parse_time(row["scheduled_for"]),
                    started_at=_optional_time(row["started_at"]),
                    completed_at=_optional_time(row["completed_at"]),
                    status=str(row["status"]),
                    freshness=_freshness(
                        _parse_time(row["completed_at"] or row["scheduled_for"]),
                        now,
                        timedelta(hours=7),
                    ),
                )
                for row in automation_rows
            ),
        )

    def workflow(self, workflow_id: str, now: datetime) -> WorkflowView:
        now = _utc(now)
        row = self.conn.execute(
            "SELECT * FROM workflow_runs WHERE id = ?", (workflow_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"workflow {workflow_id!r} does not exist")
        return self._workflow(row, now)

    def order_timeline(self, order_id: int, now: datetime) -> OrderTimelineView:
        now = _utc(now)
        order = self.conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise LookupError(f"order {order_id!r} does not exist")
        events: list[OrderTimelineEvent] = [
            OrderTimelineEvent(
                kind=("submitted" if order["remote_order_id"] else "created"),
                occurred_at=_parse_time(order["created_at"]),
                summary="Order record created",
                evidence={
                    "status": str(order["status"]),
                    "remote_order_id": order["remote_order_id"],
                },
            )
        ]
        if order["status"] == "unknown_remote":
            events.append(
                OrderTimelineEvent(
                    kind="remote_unknown",
                    occurred_at=_parse_time(order["updated_at"]),
                    summary="Remote order state became unknown",
                    evidence={"status": "unknown_remote"},
                )
            )
        for row in self.conn.execute(
            """
            SELECT remote_trade_id, status, matched_at, price, size, fee_amount
            FROM order_fills WHERE order_id = ? ORDER BY matched_at, id
            """,
            (order_id,),
        ).fetchall():
            events.append(
                OrderTimelineEvent(
                    kind="fill",
                    occurred_at=_parse_time(row["matched_at"]),
                    summary=f"Fill {row['status']}",
                    evidence={key: row[key] for key in row.keys()},
                )
            )
        for row in self.conn.execute(
            """
            SELECT approved_at, status, invalidated_at, invalidation_reason
            FROM execution_approvals WHERE order_id = ? ORDER BY approved_at, id
            """,
            (order_id,),
        ).fetchall():
            events.append(
                OrderTimelineEvent(
                    kind=f"approval_{row['status']}",
                    occurred_at=_parse_time(
                        row["invalidated_at"] or row["approved_at"]
                    ),
                    summary=f"Execution approval {row['status']}",
                    evidence={
                        "status": row["status"],
                        "invalidation_reason": row["invalidation_reason"],
                    },
                )
            )
        events.sort(key=lambda event: (event.occurred_at, event.kind))
        return OrderTimelineView(
            generated_at=now,
            order_id=order_id,
            strategy_id=str(order["strategy_id"]),
            remote_order_id=order["remote_order_id"],
            status=str(order["status"]),
            events=tuple(events),
        )

    def _account(self, now: datetime) -> AccountOverview:
        row = self.conn.execute(
            """
            SELECT captured_at, cash, position_value, equity, open_risk
            FROM account_snapshots ORDER BY captured_at DESC, id DESC LIMIT 1
            """
        ).fetchone()
        if row is None:
            unavailable = MoneyMetric(
                value=None, as_of=None, freshness=Freshness.UNAVAILABLE
            )
            return AccountOverview(
                cash=unavailable,
                position_value=unavailable,
                equity=unavailable,
                open_risk=unavailable,
                freshness=Freshness.UNAVAILABLE,
            )
        captured_at = _parse_time(row["captured_at"])
        freshness = _freshness(captured_at, now, _ACCOUNT_FRESH_FOR)

        def metric(column: str) -> MoneyMetric:
            return MoneyMetric(
                value=Decimal(row[column]),
                as_of=captured_at,
                freshness=freshness,
            )

        return AccountOverview(
            cash=metric("cash"),
            position_value=metric("position_value"),
            equity=metric("equity"),
            open_risk=metric("open_risk"),
            freshness=freshness,
        )

    def _upcoming_matches(self, now: datetime) -> tuple[UpcomingMatchView, ...]:
        rows = self.conn.execute(
            """
            SELECT markets.*,
                   (SELECT captured_at FROM market_snapshots
                    WHERE market_id = markets.market_id
                    ORDER BY captured_at DESC, id DESC LIMIT 1) AS quote_as_of
            FROM markets
            WHERE starts_at >= ?
              AND rules_verified = 1
              AND neg_risk = 0
            ORDER BY starts_at, market_id
            """,
            (_timestamp(now),),
        ).fetchall()
        return tuple(
            UpcomingMatchView(
                market_id=str(row["market_id"]),
                event_id=str(row["event_id"]),
                league=str(row["league"]),
                title=str(row["title"]),
                kickoff_at=_parse_time(row["starts_at"]),
                quote_as_of=_optional_time(row["quote_as_of"]),
                freshness=(
                    Freshness.UNAVAILABLE
                    if row["quote_as_of"] is None
                    else _freshness(
                        _parse_time(row["quote_as_of"]), now, _QUOTE_FRESH_FOR
                    )
                ),
                strategies=self._strategies(str(row["market_id"]), now),
            )
            for row in rows
        )

    def _strategies(
        self, market_id: str, now: datetime
    ) -> tuple[StrategyView, ...]:
        rows = self.conn.execute(
            """
            SELECT id, mode, status, payload_json, created_at
            FROM strategies WHERE market_id = ?
            ORDER BY COALESCE(created_at, valid_until) DESC, id DESC
            """,
            (market_id,),
        ).fetchall()
        latest: dict[str, StrategyView] = {}
        for row in rows:
            mode = str(row["mode"])
            if mode in latest:
                continue
            payload = _object_json(row["payload_json"])
            created_at = _optional_time(row["created_at"])
            latest[mode] = StrategyView(
                strategy_id=str(row["id"]),
                mode=mode,
                covered_outcomes=tuple(
                    str(value) for value in payload.get("covered_outcomes", ())
                ),
                limit_price=_optional_decimal(payload.get("limit_price")),
                current_ask=_optional_decimal(payload.get("current_ask")),
                maximum_cost=None,
                max_loss=None,
                status=str(row["status"]),
                freshness=(
                    Freshness.UNKNOWN
                    if created_at is None
                    else _freshness(created_at, now, timedelta(hours=24))
                ),
            )
        return tuple(
            latest.get(mode)
            or StrategyView(
                strategy_id=f"unavailable:{market_id}:{mode}",
                mode=mode,
                covered_outcomes=(),
                limit_price=None,
                current_ask=None,
                maximum_cost=None,
                max_loss=None,
                status="unavailable",
                freshness=Freshness.UNAVAILABLE,
            )
            for mode in _STRATEGY_MODES
        )

    def _workflows(self, now: datetime) -> tuple[WorkflowView, ...]:
        rows = self.conn.execute(
            """
            SELECT * FROM workflow_runs
            WHERE status IN ('active','waiting','blocked','failed')
            ORDER BY updated_at DESC, id DESC
            """
        ).fetchall()
        return tuple(self._workflow(row, now) for row in rows)

    def _workflow(self, row: sqlite3.Row, now: datetime) -> WorkflowView:
        updated_at = _parse_time(row["updated_at"])
        pending = row["pending_action"]
        if row["stage"] == "awaiting_trade_approval":
            pending = "批准当前策略"
        return WorkflowView(
            id=str(row["id"]),
            source=str(row["source"]),
            status=str(row["status"]),
            stage=str(row["stage"]),
            next_action=pending,
            daily_run_id=row["daily_run_id"],
            updated_at=updated_at,
            freshness=_freshness(updated_at, now, _WORKFLOW_FRESH_FOR),
        )

    def _alerts(
        self, now: datetime, workflows: tuple[WorkflowView, ...]
    ) -> tuple[AlertView, ...]:
        alerts = [
            AlertView(
                id=f"approval:{workflow.id}",
                severity="critical",
                title="交易批准待处理",
                message="当前策略只能在 Codex 对话中精确批准",
                scope_type="workflow",
                scope_id=workflow.id,
                approval_required=True,
                updated_at=workflow.updated_at,
                freshness=workflow.freshness,
            )
            for workflow in workflows
            if workflow.stage == "awaiting_trade_approval"
        ]
        rows = self.conn.execute(
            "SELECT * FROM diagnostics WHERE status = 'open'"
        ).fetchall()
        alerts.extend(
            AlertView(
                id=f"diagnostic:{row['id']}",
                severity=str(row["severity"]),
                title=str(row["code"]),
                message=str(row["recommendation"]),
                scope_type=str(row["scope_type"]),
                scope_id=str(row["scope_id"]),
                approval_required=bool(row["approval_required"]),
                updated_at=_parse_time(row["last_seen_at"]),
                freshness=_freshness(
                    _parse_time(row["last_seen_at"]), now, timedelta(hours=24)
                ),
            )
            for row in rows
        )
        rank = {"critical": 0, "blocker": 1, "warning": 2, "info": 3}
        alerts.sort(key=lambda item: (rank.get(item.severity, 4), item.id))
        return tuple(alerts)

    def _performance_groups(
        self, now: datetime
    ) -> tuple[PerformanceGroup, ...]:
        rows = self.conn.execute(
            """
            SELECT
                COALESCE(strategy_definitions.strategy_key, 'unknown') strategy_key,
                COALESCE(strategy_definitions.version, 'unknown') strategy_version,
                COALESCE(strategies.definition_lifecycle, 'unknown') creation_lifecycle,
                strategies.mode,
                COALESCE(
                    strategies.decision_phase, research_runs.phase, 'unknown'
                ) phase,
                COALESCE(markets.league, 'unknown') league,
                strategies.payload_json,
                strategy_results.decision_hit,
                strategy_results.decision_return_per_share,
                strategy_results.execution_status,
                strategy_results.realized_pnl
            FROM strategy_results
            JOIN strategies ON strategies.id = strategy_results.strategy_id
            JOIN research_runs ON research_runs.id = strategies.research_id
            JOIN markets ON markets.market_id = strategy_results.market_id
            LEFT JOIN strategy_definitions
              ON strategy_definitions.id = strategies.strategy_definition_id
            WHERE strategy_results.resolved_at <= ? AND strategies.is_baseline = 0
            ORDER BY strategy_results.resolved_at, strategies.id
            """,
            (_timestamp(now),),
        ).fetchall()
        grouped: dict[tuple[str, ...], dict[str, Any]] = {}
        for row in rows:
            payload = _object_json(row["payload_json"])
            covered_outcomes = payload.get("covered_outcomes")
            coverage = {
                1: "single",
                2: "double",
            }.get(
                len(covered_outcomes)
                if isinstance(covered_outcomes, list | tuple)
                else 0,
                "unknown",
            )
            key = (
                str(row["strategy_key"]),
                str(row["strategy_version"]),
                str(row["creation_lifecycle"]),
                str(row["mode"]),
                str(row["phase"]),
                str(row["league"]),
                coverage,
            )
            item = grouped.setdefault(
                key,
                {
                    "count": 0,
                    "hits": 0,
                    "decision_return": Decimal("0"),
                    "executed": 0,
                    "realized": Decimal("0"),
                    "fee_incomplete": 0,
                },
            )
            item["count"] += 1
            item["hits"] += bool(row["decision_hit"])
            item["decision_return"] += Decimal(row["decision_return_per_share"])
            if (
                row["execution_status"] == "executed"
                and row["realized_pnl"] is not None
            ):
                item["executed"] += 1
                item["realized"] += Decimal(row["realized_pnl"])
            item["fee_incomplete"] += row["execution_status"] == "fee_incomplete"
        result = []
        for key, item in grouped.items():
            count = item["count"]
            result.append(
                PerformanceGroup(
                    strategy_key=key[0],
                    strategy_version=key[1],
                    creation_lifecycle=key[2],
                    mode=key[3],
                    phase=key[4],
                    league=key[5],
                    coverage=key[6],
                    sample_count=count,
                    hit_count=item["hits"],
                    hit_rate=(Decimal(item["hits"]) / Decimal(count)),
                    decision_return=item["decision_return"],
                    actual_executed_count=item["executed"],
                    actual_realized_pnl=item["realized"],
                    fee_incomplete_count=item["fee_incomplete"],
                    sample_label=_performance_sample_label(count),
                )
            )
        return tuple(result)

    def _diagnostic(self, row: sqlite3.Row, now: datetime) -> DiagnosticView:
        last_seen_at = _parse_time(row["last_seen_at"])
        return DiagnosticView(
            id=int(row["id"]),
            code=str(row["code"]),
            severity=str(row["severity"]),
            scope_type=str(row["scope_type"]),
            scope_id=str(row["scope_id"]),
            status=str(row["status"]),
            approval_required=bool(row["approval_required"]),
            evidence=_object_json(row["evidence_json"]),
            recommendation=str(row["recommendation"]),
            first_seen_at=_parse_time(row["first_seen_at"]),
            last_seen_at=last_seen_at,
            occurrence_count=int(row["occurrence_count"]),
            resolved_at=_optional_time(row["resolved_at"]),
            freshness=_freshness(last_seen_at, now, timedelta(hours=24)),
        )


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return value.astimezone(UTC)


def _timestamp(value: datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("database timestamp must be timezone-aware")
    return parsed.astimezone(UTC)


def _optional_time(value: str | None) -> datetime | None:
    return None if value is None else _parse_time(value)


def _freshness(
    observed_at: datetime, now: datetime, fresh_for: timedelta
) -> Freshness:
    if observed_at > now:
        return Freshness.UNKNOWN
    return (
        Freshness.FRESH
        if now - observed_at <= fresh_for
        else Freshness.STALE
    )


def _object_json(raw: str) -> dict[str, Any]:
    value = json.loads(raw)
    return value if isinstance(value, dict) else {}


def _optional_decimal(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))
