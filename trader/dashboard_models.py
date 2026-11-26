from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class Freshness(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


class DashboardModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    @field_validator("*", mode="after")
    @classmethod
    def _require_utc_datetimes(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() != timedelta(0):
                raise ValueError("dashboard timestamps must be aware UTC timestamps")
        return value


class MoneyMetric(DashboardModel):
    value: Decimal | None
    currency: str = "USDC"
    as_of: datetime | None
    freshness: Freshness


class AccountOverview(DashboardModel):
    cash: MoneyMetric
    position_value: MoneyMetric
    equity: MoneyMetric
    open_risk: MoneyMetric
    freshness: Freshness


class StrategyView(DashboardModel):
    strategy_id: str
    mode: str
    covered_outcomes: tuple[str, ...]
    limit_price: Decimal | None
    current_ask: Decimal | None
    maximum_cost: Decimal | None
    max_loss: Decimal | None
    status: str
    freshness: Freshness
    max_loss_fraction: Decimal | None = None
    target_size: Decimal | None = None
    principal: Decimal | None = None
    worst_case_fee: Decimal | None = None
    profit_if_hit: Decimal | None = None
    preview_ready: bool | None = None
    active_strategy: bool | None = None
    preview_as_of: datetime | None = None
    preview_freshness: Freshness = Freshness.UNAVAILABLE
    blockers: tuple[str, ...] = ()


class UpcomingMatchView(DashboardModel):
    market_id: str
    event_id: str
    league: str
    title: str
    kickoff_at: datetime
    quote_as_of: datetime | None
    freshness: Freshness
    strategies: tuple[StrategyView, ...] = ()


class EvidenceItemView(DashboardModel):
    claim: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    published_at: str | None = None
    supports: str | None = None
    reliability_note: str | None = None


class ResearchPhaseView(DashboardModel):
    phase: str
    research_id: str
    created_at: datetime
    ranking: tuple[str, ...] = ()
    confidence: str | None = None
    market_consistency: str | None = None
    evidence_count: int = 0
    # Full evidence payload. Only populated for the single-market detail
    # endpoint; the paginated list view keeps this empty so one page of 50
    # markets does not inline the entire evidence corpus (PR #557 P2-1).
    evidence: tuple[EvidenceItemView, ...] = ()
    limitations: tuple[str, ...] = ()
    feature_snapshot_status: str | None = None
    zero_evidence: bool = False
    single_source: bool = False
    low_confidence: bool = False


class ResearchMarketView(DashboardModel):
    market_id: str
    event_id: str | None = None
    league: str
    title: str
    kickoff_at: datetime | None = None
    resolved_at: datetime | None = None
    winning_outcome: str | None = None
    resolution_source: str | None = None
    phases: tuple[ResearchPhaseView, ...] = ()


class ResearchPageView(DashboardModel):
    generated_at: datetime
    total_markets: int
    offset: int
    limit: int
    phase: str | None = None
    date: str | None = None
    markets: tuple[ResearchMarketView, ...] = ()


class ResearchDetailRowView(DashboardModel):
    research_id: str
    phase: str
    created_at: datetime
    assessment: dict[str, Any]


class ResearchDetailView(DashboardModel):
    generated_at: datetime
    market: ResearchMarketView
    assessments: tuple[ResearchDetailRowView, ...] = ()


class PredictionRowView(DashboardModel):
    market_id: str
    league: str
    title: str
    phase: str
    research_id: str
    created_at: datetime
    predicted_top: str | None = None
    ranking: tuple[str, ...] = ()
    resolved_at: datetime | None = None
    winning_outcome: str | None = None
    hit: bool | None = None


class PhaseAccuracyView(DashboardModel):
    phase: str
    sample_count: int = 0
    hit_count: int = 0
    hit_rate: float | None = None


class LeagueAccuracyView(DashboardModel):
    league: str
    phase: str
    sample_count: int = 0
    hit_count: int = 0
    hit_rate: float | None = None


class PredictionsView(DashboardModel):
    generated_at: datetime
    sample_count: int = 0
    hit_count: int = 0
    hit_rate: float | None = None
    # Unresolved with a recorded prediction (hit is not None because a
    # ranking exists; the market has no winning outcome yet).
    unresolved_count: int = 0
    # Research runs whose latest prediction carried no ranking at all, so
    # no hit/no-hit sample exists (PR #557 P3-2: never mixed into rates).
    no_prediction_count: int = 0
    by_phase: tuple[PhaseAccuracyView, ...] = ()
    by_league: tuple[LeagueAccuracyView, ...] = ()
    # Aggregate metrics above are computed over ALL deduplicated runs; only
    # the most recent ``rows`` (bounded) are returned for the detail table
    # (PR #557 P2-2).
    rows: tuple[PredictionRowView, ...] = ()
    total_runs: int = 0
    rows_returned: int = 0


class WorkflowView(DashboardModel):
    id: str
    source: str
    status: str
    stage: str
    next_action: str | None
    daily_run_id: str | None
    updated_at: datetime
    freshness: Freshness


class AlertView(DashboardModel):
    id: str
    severity: str
    title: str
    message: str
    scope_type: str
    scope_id: str
    approval_required: bool
    updated_at: datetime
    freshness: Freshness


class OverviewView(DashboardModel):
    generated_at: datetime
    account: AccountOverview
    upcoming_matches: tuple[UpcomingMatchView, ...]
    workflows: tuple[WorkflowView, ...]
    alerts: tuple[AlertView, ...]
    next_automation_at: datetime | None


class EquityPoint(DashboardModel):
    occurred_at: datetime
    equity: Decimal


class ActualPnlPoint(DashboardModel):
    occurred_at: datetime
    strategy_id: str
    realized_pnl: Decimal


class PerformanceGroup(DashboardModel):
    strategy_key: str
    strategy_version: str
    creation_lifecycle: str
    mode: str
    phase: str
    league: str
    coverage: str
    sample_count: int
    hit_count: int
    hit_rate: Decimal | None
    decision_return: Decimal
    actual_executed_count: int
    actual_realized_pnl: Decimal
    fee_incomplete_count: int
    sample_label: str
    annualized_return: Decimal | None = None
    not_cash_pnl: bool = True

    @model_validator(mode="after")
    def _decision_ledger_is_always_non_cash(self) -> Self:
        if not self.not_cash_pnl:
            raise ValueError("decision evaluation must be labeled not cash P&L")
        return self


class PerformanceView(DashboardModel):
    generated_at: datetime
    equity_points: tuple[EquityPoint, ...]
    actual_points: tuple[ActualPnlPoint, ...]
    actual_realized_pnl: MoneyMetric
    actual_executed_count: int
    fee_incomplete_count: int
    groups: tuple[PerformanceGroup, ...]


class DiagnosticView(DashboardModel):
    id: int
    code: str
    severity: str
    scope_type: str
    scope_id: str
    status: str
    approval_required: bool
    evidence: dict[str, Any]
    recommendation: str
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    resolved_at: datetime | None
    freshness: Freshness


class AutomationRunView(DashboardModel):
    id: str
    kind: str
    workflow_id: str
    scheduled_for: datetime
    started_at: datetime | None
    completed_at: datetime | None
    status: str
    freshness: Freshness


class DiagnosticsView(DashboardModel):
    generated_at: datetime
    open_items: tuple[DiagnosticView, ...]
    recently_resolved: tuple[DiagnosticView, ...]
    automation_runs: tuple[AutomationRunView, ...]


class OrderTimelineEvent(DashboardModel):
    kind: str
    occurred_at: datetime
    summary: str
    evidence: dict[str, Any]


class OrderTimelineView(DashboardModel):
    generated_at: datetime
    order_id: int
    strategy_id: str
    remote_order_id: str | None
    status: str
    events: tuple[OrderTimelineEvent, ...]
