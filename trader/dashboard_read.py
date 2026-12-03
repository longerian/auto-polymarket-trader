import json
import logging
import re
import sqlite3
import threading

_LOGGER = logging.getLogger(__name__)
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Self

from trader.cron_manifest import parse_cron_manifest
from trader.dashboard_models import (
    AccountOverview,
    ActualPnlPoint,
    AlertView,
    AutomationKindAggregateView,
    AutomationRunView,
    AutomationTimelineRowView,
    AutomationView,
    CronJobView,
    CronManifestView,
    DelegationModelPairView,
    DelegationPhaseAggregateView,
    DelegationRowView,
    DelegationStatusAggregateView,
    DelegationsView,
    DiagnosticsView,
    DiagnosticView,
    EquityPoint,
    EvidenceItemView,
    Freshness,
    LeagueAccuracyView,
    MoneyMetric,
    OrderTimelineEvent,
    OrderTimelineView,
    OverviewView,
    PaperGateView,
    PaperPerformancePoint,
    PaperPerformanceView,
    PaperStrategyRow,
    PerformanceGroup,
    PerformanceView,
    PhaseAccuracyView,
    PredictionRowView,
    PredictionsView,
    ResearchDetailRowView,
    ResearchDetailView,
    ResearchMarketView,
    ResearchPageView,
    ResearchPhaseView,
    ResearchStatusView,
    StrategyBadgeView,
    StrategyView,
    UpcomingMatchView,
    WorkflowView,
)
from trader.delegation_traces import (
    discover_delegation_files,
    parse_delegations_file,
)
from trader.performance_query import (
    SCOPE_CASH,
    SCOPE_PAPER,
    SCOPE_PHASE,
    canonical_result_rows,
)
from trader.reporting_baseline import baseline_rows

_ACCOUNT_FRESH_FOR = timedelta(minutes=15)
_WORKFLOW_FRESH_FOR = timedelta(minutes=15)
_QUOTE_FRESH_FOR = timedelta(minutes=10)
_STRATEGY_MODES = ("conservative", "balanced", "aggressive")
_HEALTH_FRESH_FOR = timedelta(hours=7)
_DIRECT_SENSITIVE_KEYS = {
    "auth",
    "authorization",
    "bearer",
    "mnemonic",
    "password",
    "passphrase",
    "secret",
    "signature",
    "token",
}
_SENSITIVE_KEY_PARTS = {
    "authentication",
    "authorization",
    "bearer",
    "credential",
    "credentials",
    "mnemonic",
    "password",
    "passphrase",
    "secret",
}
def _safe_json_dict(text):
    """Parse a JSON object defensively; None on any failure."""
    try:
        import json as _json

        value = _json.loads(text)
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        return None




class DiagnosticHistoryView(DiagnosticView):
    events: tuple[dict[str, Any], ...]


class DiagnosticsProjection(DiagnosticsView):
    open_items: tuple[DiagnosticHistoryView, ...]
    recently_resolved: tuple[DiagnosticHistoryView, ...]
    health: tuple[dict[str, Any], ...]
    reconciliation: tuple[dict[str, Any], ...]
    cash_reconciliation: tuple[dict[str, Any], ...]
    external_activity: dict[str, Any]


def _performance_sample_label(count: int) -> str:
    if count < 30:
        return "<30 observation only"
    if count <= 100:
        return "30-100 preliminary"
    return ">100 parameter review allowed"


_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class DashboardReadStore:
    # Delegation JSONL trace files are resolved lazily at first use from
    # the data root recorded at store construction (Issue #556 module 6).
    # Explicit attribute (not derived from the sqlite path) so tests can
    # point it at a tmp fixture tree.
    delegation_data_root: Path | None = None
    cron_manifest_path: Path | None = None

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        # P3-4: delegation parse cache keyed by (mtime_ns, size) per file.
        # ThreadingHTTPServer serves concurrently, so guard with a lock.
        self._delegation_cache: dict[
            Path, tuple[tuple[int, int], tuple[dict[str, Any], ...], int, bool]
        ] = {}
        self._delegation_cache_lock = threading.Lock()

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
        # 写库方（cron/dispatcher/backfill）持有写锁时读请求短暂等待而不是立刻 503
        conn.execute("PRAGMA busy_timeout = 5000")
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
            system_status=self._system_status(now),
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
        # Issue #82: actual cash P&L reuses the canonical cash projection
        # (final production decisions UNION execution attribution) so a
        # superseded strategy with real fills is never dropped by dedup.
        result_rows = canonical_result_rows(
            self.conn,
            scope=SCOPE_CASH,
            resolved_to=_timestamp(now),
        )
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

    def paper_performance(self, now: datetime) -> PaperPerformanceView:
        """i551 模拟盘策略表现（issue #92/#296 SCOPE_PAPER 口径）。

        按策略分组聚合（strategy_key + version + mode + phase）：
        版本徽标、样本数、命中率、累计决策收益率（名义投入口径，
        decision_return_per_share 累计 / 累计名义投入）、累计已结算
        PnL（USD）、资金收益率（累计 PnL / 期初资金）。时间序列点
        同时按组输出（双口径曲线数据源）。三 gate（Brier / 扣费
        ROI / 校准）从 canonical rows 可得时如实计算，缺数据标
        available=False（「数据不足」），不造数。
        """
        now = _utc(now)
        rows = canonical_result_rows(
            self.conn, scope=SCOPE_PAPER, resolved_to=_timestamp(now)
        )
        ordered = sorted(rows, key=lambda r: str(r["resolved_at"]))
        grouped: dict[tuple[str, ...], dict[str, Any]] = {}
        for row in ordered:
            key = (
                str(row["strategy_key"] or "unknown"),
                str(row["strategy_version"] or "unknown"),
                str(row["mode"]),
                str(row["phase"]),
            )
            item = grouped.setdefault(
                key,
                {
                    "points": [],
                    "decision_return": Decimal("0"),
                    "nominal": Decimal("0"),
                    "hits": 0,
                    "settled_pnl": Decimal("0"),
                    "settled_count": 0,
                },
            )
            ret = Decimal(str(row["decision_return_per_share"]))
            item["decision_return"] += ret
            # 名义投入：win → price = 1 - ret；loss → price = -ret
            price = (Decimal("1") - ret) if ret > 0 else -ret
            item["nominal"] += price
            item["hits"] += int(bool(row["decision_hit"]))
            if row["realized_pnl"] is not None:
                item["settled_pnl"] += Decimal(str(row["realized_pnl"]))
                item["settled_count"] += 1
            item["points"].append(
                (
                    _parse_time(row["resolved_at"]),
                    str(row["market_id"]),
                    item["decision_return"],
                    item["nominal"],
                    item["settled_pnl"],
                    item["settled_count"],
                )
            )
        capital_row = self.conn.execute(
            "SELECT equity FROM account_snapshots"
            " ORDER BY captured_at ASC, id ASC LIMIT 1"
        ).fetchone()
        capital = (
            Decimal(str(capital_row["equity"])) if capital_row else Decimal("0")
        )
        strategies: list[PaperStrategyRow] = []
        for key, item in grouped.items():
            nominal = item["nominal"]
            decision_roi = (
                (item["decision_return"] / nominal) if nominal > 0 else None
            )
            capital_roi = (
                (item["settled_pnl"] / capital) if capital > 0 else None
            )
            strategies.append(
                PaperStrategyRow(
                    strategy_key=key[0],
                    strategy_version=key[1],
                    mode=key[2],
                    phase=key[3],
                    sample_count=len(item["points"]),
                    hit_count=item["hits"],
                    hit_rate=(
                        Decimal(item["hits"]) / Decimal(len(item["points"]))
                        if item["points"]
                        else None
                    ),
                    decision_return=item["decision_return"],
                    decision_roi=decision_roi,
                    settled_pnl=item["settled_pnl"],
                    capital_roi=capital_roi,
                    points=tuple(
                        PaperPerformancePoint(
                            resolved_at=point[0],
                            market_id=point[1],
                            decision_return=point[2],
                            decision_roi=(
                                point[2] / point[3] if point[3] > 0 else None
                            ),
                            realized_pnl=point[4],
                            settled_count=point[5],
                        )
                        for point in item["points"]
                    ),
                )
            )
        # 市场热门基准对照曲线（reporting_baseline 同口径）：按时间
        # 累计 favorite 命中率，作为对照曲线叠加。
        baseline: list[PaperPerformancePoint] = []
        baseline_note = None
        try:
            base_rows = baseline_rows(self.conn)
        except (sqlite3.Error, ValueError):
            base_rows = ()
            baseline_note = "热门基准数据不可用"
        fav_hits = 0
        fav_seen = 0
        for base in base_rows:
            if base.favorite_hit is None:
                continue
            fav_seen += 1
            fav_hits += int(base.favorite_hit)
            baseline.append(
                PaperPerformancePoint(
                    resolved_at=_parse_time(base.resolved_at),
                    market_id=base.market_id,
                    decision_return=Decimal(str(fav_hits)),
                    decision_roi=(
                        Decimal(fav_hits) / Decimal(fav_seen)
                        if fav_seen
                        else None
                    ),
                    realized_pnl=Decimal("0"),
                    settled_count=fav_seen,
                )
            )
        if base_rows and not baseline:
            baseline_note = "热门基准覆盖率不足，对照曲线不可用"
        gates = self._paper_gates(ordered, capital)
        return PaperPerformanceView(
            generated_at=now,
            strategies=tuple(strategies),
            gates=tuple(gates),
            baseline_points=tuple(baseline),
            baseline_note=baseline_note,
        )

    def _paper_gates(
        self, rows: tuple[dict[str, Any], ...], capital: Decimal
    ) -> tuple[PaperGateView, ...]:
        """三 gate 对照卡：Brier vs 市场隐含 / 扣费 ROI vs 热门基准 /
        校准偏差。

        Brier / 校准需要概率型观测（p 与市场隐含 q 逐 outcome 对
        齐）；match_predictions 表承载 brier_score /
        market_brier_score（ledgers.py 写入），存在则取均值对照；
        校准偏差需要概率分桶命中数据 —— 当前账本不落这些列，缺
        数据时如实标 available=False，不造数。
        """
        gates: list[PaperGateView] = []
        brier_row = None
        try:
            brier_row = self.conn.execute(
                "SELECT COUNT(*) AS n, AVG(brier_score) AS brier,"
                " AVG(market_brier_score) AS market_brier"
                " FROM match_predictions"
                " WHERE brier_score IS NOT NULL"
                " AND market_brier_score IS NOT NULL"
            ).fetchone()
        except sqlite3.Error:
            brier_row = None
        if brier_row is not None and brier_row["n"]:
            gates.append(
                PaperGateView(
                    gate_id="brier",
                    label="Brier 分数 vs 市场隐含",
                    note=f"match_predictions n={int(brier_row['n'])}，均值口径",
                    available=True,
                    value=Decimal(str(brier_row["brier"])),
                    reference=Decimal(str(brier_row["market_brier"])),
                )
            )
        else:
            gates.append(
                PaperGateView(
                    gate_id="brier",
                    label="Brier 分数 vs 市场隐含",
                    note="账本缺少概率型观测（brier_score / market_brier_score）",
                    available=False,
                )
            )
        # Gate 2: 扣费 ROI 对照 —— 热门基准是命中率口径（非扣费
        # ROI），同名对照：我方累计命中率 vs 热门命中率。
        try:
            base_rows = baseline_rows(self.conn)
        except (sqlite3.Error, ValueError):
            base_rows = ()
        ours_hit = sum(1 for r in rows if bool(r["decision_hit"]))
        if rows and base_rows:
            covered = [b for b in base_rows if b.favorite_hit is not None]
            if covered:
                fav_hit = sum(1 for b in covered if b.favorite_hit)
                fav_rate = Decimal(fav_hit) / Decimal(len(covered))
                # 同名口径：纸面账本命中率（hits / sample_count）
                gates.append(
                    PaperGateView(
                        gate_id="hit_vs_favorite",
                        label="命中率 vs 热门基准",
                        note=(
                            "命中率口径对照（热门=结算时点市场概率最高"
                            f" outcome）；覆盖 {len(covered)}/{len(base_rows)}；"
                            "纸面账本口径（hits/sample_count）"
                        ),
                        available=True,
                        value=Decimal(ours_hit) / Decimal(len(rows)),
                        reference=fav_rate,
                    )
                )
            else:
                gates.append(
                    PaperGateView(
                        gate_id="hit_vs_favorite",
                        label="命中率 vs 热门基准",
                        note="热门基准无快照覆盖",
                        available=False,
                    )
                )
        else:
            gates.append(
                PaperGateView(
                    gate_id="hit_vs_favorite",
                    label="命中率 vs 热门基准",
                    note="缺少热门基准（market_snapshots）数据",
                    available=False,
                )
            )
        # Gate 3: 校准偏差 —— 需要概率分桶命中统计（如 0.7 桶实测
        # 命中率 0.7），当前账本没有每 outcome 概率观测列。
        gates.append(
            PaperGateView(
                gate_id="calibration",
                label="校准偏差",
                note="缺少概率分桶观测（预测概率未随结算落库），数据不足",
                available=False,
            )
        )
        return tuple(gates)


    def diagnostics(self, now: datetime) -> DiagnosticsProjection:
        now = _utc(now)
        rows = self.conn.execute(
            "SELECT * FROM diagnostics ORDER BY last_seen_at DESC, id DESC"
        ).fetchall()
        # 行级防御：历史诊断行可能残留坏 JSON/naive 时间戳等数据质量问题，
        # 单行降级跳过并告警，不再让一颗老鼠屎整页 503（出事时这页恰是最需要打开的）。
        converted: list[DiagnosticView] = []
        for row in rows:
            try:
                converted.append(self._diagnostic(row, now))
            except (ValueError, TypeError, json.JSONDecodeError):
                _LOGGER.warning(
                    "dashboard diagnostics row unparseable, skipped: id=%s",
                    dict(row).get("id") if hasattr(row, "keys") else "?",
                )
        values = tuple(converted)
        automation_rows = self.conn.execute(
            """
            SELECT id, kind, workflow_id, scheduled_for, started_at,
                   completed_at, status
            FROM automation_runs
            ORDER BY scheduled_for DESC, id DESC LIMIT 100
            """
        ).fetchall()
        return DiagnosticsProjection(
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
            health=self._health(now),
            reconciliation=self._reconciliation(now),
            cash_reconciliation=self._cash_reconciliation(now),
            external_activity=self._external_activity(),
        )

    @staticmethod
    def _parse_assessment(raw: str) -> dict[str, Any]:
        return _safe_evidence(_object_json(raw))

    def _research_market_row(self, row: sqlite3.Row) -> ResearchMarketView:
        return ResearchMarketView(
            market_id=str(row["market_id"]),
            event_id=(
                str(row["event_id"]) if row["event_id"] is not None else None
            ),
            league=str(row["league"]),
            title=str(row["title"]),
            kickoff_at=_optional_time(row["starts_at"]),
            resolved_at=_optional_time(row["resolved_at"]),
            winning_outcome=(
                str(row["winning_outcome"])
                if row["winning_outcome"] is not None
                else None
            ),
            resolution_source=(
                str(row["resolution_source"])
                if row["resolution_source"] is not None
                else None
            ),
        )

    def _phase_view(
        self, row: sqlite3.Row, *, include_evidence: bool = False
    ) -> ResearchPhaseView:
        """Project a research_run row into a phase view.

        Evidence payloads are only inlined for the single-market detail
        endpoint (``include_evidence=True``); the paginated research list
        keeps them out of the response so a 50-market page does not carry
        the full evidence corpus (PR #557 P2-1). The same flags logic serves
        both views — no duplicated quality-flag derivation (PR #557 P3-1).
        """
        assessment = self._parse_assessment(row["assessment_json"])
        ranking = _string_tuple(assessment.get("ranking"))
        confidence = assessment.get("confidence")
        confidence_str = confidence if isinstance(confidence, str) else None
        market_consistency_raw = assessment.get("market_consistency")
        market_consistency = market_consistency_raw if isinstance(
            market_consistency_raw, str
        ) else None
        evidence = _evidence_items(assessment.get("evidence"))
        source_count = len({
            str(item.get("source_name") or item.get("source_url") or "")
            for item in evidence
        } - {""})
        return ResearchPhaseView(
            phase=str(row["phase"]),
            research_id=str(row["id"]),
            created_at=_parse_time(row["created_at"]),
            ranking=ranking,
            confidence=confidence_str,
            market_consistency=market_consistency,
            evidence_count=len(evidence),
            evidence=(
                tuple(
                    EvidenceItemView(
                        claim=item["claim"],
                        source_url=item["source_url"],
                        source_name=item["source_name"],
                        published_at=item["published_at"],
                        supports=item["supports"],
                        reliability_note=item["reliability_note"],
                    )
                    for item in evidence
                )
                if include_evidence
                else ()
            ),
            limitations=_string_tuple(assessment.get("limitations")),
            feature_snapshot_status=_feature_snapshot_status(assessment),
            zero_evidence=not evidence,
            single_source=bool(evidence) and source_count <= 1,
            low_confidence=confidence_str is not None
            and confidence_str.lower() == "low",
        )

    def research_page(
        self,
        now: datetime,
        *,
        phase: str | None = None,
        date: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> ResearchPageView:
        now = _utc(now)
        filters: list[str] = []
        params: list[object] = []
        if phase is not None:
            if phase not in ("T24", "T2"):
                raise ValueError("phase filter must be T24 or T2")
            filters.append(
                "markets.market_id IN"
                " (SELECT market_id FROM research_runs WHERE phase = ?)"
            )
            params.append(phase)
        if date is not None:
            if _DATE_RE.fullmatch(date) is None:
                raise ValueError("date filter must be YYYY-MM-DD")
            filters.append("substr(markets.starts_at, 1, 10) = ?")
            params.append(date)
        where_extra = (" AND " + " AND ".join(filters)) if filters else ""
        base_query = (
            "SELECT markets.market_id, markets.event_id, markets.league,"
            " markets.title, markets.starts_at,"
            " market_resolutions.resolved_at, market_resolutions.winning_outcome,"
            " market_resolutions.source AS resolution_source"
            " FROM markets"
            " LEFT JOIN market_resolutions"
            " ON market_resolutions.market_id = markets.market_id"
            " WHERE markets.market_id IN (SELECT DISTINCT market_id FROM research_runs)"
        )
        count_query = (
            "SELECT COUNT(*) AS n FROM markets"
            " WHERE markets.market_id IN (SELECT DISTINCT market_id FROM research_runs)"
            + where_extra
        )
        total = int(
            self.conn.execute(count_query, tuple(params)).fetchone()["n"]
        )
        query = base_query + where_extra
        query += " ORDER BY markets.starts_at DESC, markets.market_id LIMIT ? OFFSET ?"
        rows = self.conn.execute(
            query, tuple([*params, int(limit), int(offset)])
        ).fetchall()
        markets = []
        for row in rows:
            view = self._research_market_row(row)
            phase_rows = self.conn.execute(
                "SELECT id, phase, created_at, assessment_json"
                " FROM research_runs WHERE market_id = ?"
                " ORDER BY phase DESC, created_at",
                (view.market_id,),
            ).fetchall()
            view = view.model_copy(
                update={
                    "phases": tuple(
                        self._phase_view(r) for r in phase_rows
                    )
                }
            )
            markets.append(view)
        return ResearchPageView(
            generated_at=now,
            total_markets=total,
            offset=int(offset),
            limit=int(limit),
            phase=phase,
            # The date filter compares substr(starts_at, 1, 10) against a
            # literal YYYY-MM-DD, i.e. the UTC calendar day of kickoff, not
            # the Beijing-time day. Documented as UTC in API docs and the
            # UI (PR #557 P3-3).
            date=date,
            markets=tuple(markets),
        )

    def research_detail(
        self, market_id: str, now: datetime
    ) -> ResearchDetailView:
        now = _utc(now)
        row = self.conn.execute(
            "SELECT markets.market_id, markets.event_id, markets.league,"
            " markets.title, markets.starts_at,"
            " market_resolutions.resolved_at, market_resolutions.winning_outcome,"
            " market_resolutions.source AS resolution_source"
            " FROM markets"
            " LEFT JOIN market_resolutions"
            " ON market_resolutions.market_id = markets.market_id"
            " WHERE markets.market_id = ?",
            (market_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"market {market_id!r} does not exist")
        view = self._research_market_row(row)
        phase_rows = self.conn.execute(
            "SELECT id, phase, created_at, assessment_json"
            " FROM research_runs WHERE market_id = ?"
            " ORDER BY phase DESC, created_at",
            (market_id,),
        ).fetchall()
        view = view.model_copy(
            update={
                "phases": tuple(
                    self._phase_view(r, include_evidence=True)
                    for r in phase_rows
                )
            }
        )
        assessments = tuple(
            ResearchDetailRowView(
                research_id=str(r["id"]),
                phase=str(r["phase"]),
                created_at=_parse_time(r["created_at"]),
                assessment=self._parse_assessment(r["assessment_json"]),
            )
            for r in phase_rows
        )
        return ResearchDetailView(
            generated_at=now, market=view, assessments=assessments
        )

    # ---- Issue #556 module 6 P2: system operations ----

    _AUTOMATION_KINDS = frozenset({"base", "t2"})
    _AUTOMATION_STATUSES = frozenset(
        {"scheduled", "running", "completed", "failed", "missed"}
    )
    _AUTOMATION_WINDOW = timedelta(days=7)

    def automation_page(
        self,
        now: datetime,
        *,
        kind: str | None = None,
        status: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> AutomationView:
        """Paginated automation_runs timeline with 7-day kind aggregates.

        Read-only: single SELECT family over ``automation_runs``. Elapsed
        time is derived from started_at/completed_at (None while running or
        for never-started rows) — never from lease bookkeeping.
        """
        now = _utc(now)
        if kind is not None and kind not in self._AUTOMATION_KINDS:
            raise ValueError("kind filter must be base or t2")
        if status is not None and status not in self._AUTOMATION_STATUSES:
            raise ValueError("status filter must be a known automation status")
        filters: list[str] = []
        params: list[object] = []
        if kind is not None:
            filters.append("kind = ?")
            params.append(kind)
        if status is not None:
            filters.append("status = ?")
            params.append(status)
        where = (" WHERE " + " AND ".join(filters)) if filters else ""
        total = int(
            self.conn.execute(
                "SELECT COUNT(*) AS n FROM automation_runs" + where,
                tuple(params),
            ).fetchone()["n"]
        )
        rows = self.conn.execute(
            "SELECT id, kind, workflow_id, scope_key, scheduled_for,"
            " started_at, completed_at, status, failure_count, claim_count,"
            " claimed_at, finding_json"
            " FROM automation_runs" + where
            + " ORDER BY scheduled_for DESC, id DESC LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)),
        ).fetchall()
        window_start = _timestamp(now - self._AUTOMATION_WINDOW)
        aggregates = [
            AutomationKindAggregateView(
                kind=str(row["kind"]),
                window_runs=int(row["n"]),
                window_completed=int(row["completed"]),
                window_failures=int(row["failed"]),
                window_fail_closed=int(row["missed"]),
            )
            for row in self.conn.execute(
                "SELECT kind, COUNT(*) AS n,"
                " SUM(status = 'completed') AS completed,"
                " SUM(status = 'failed') AS failed,"
                " SUM(status = 'missed') AS missed"
                " FROM automation_runs WHERE scheduled_for >= ?"
                " GROUP BY kind ORDER BY kind",
                (window_start,),
            )
        ]
        return AutomationView(
            generated_at=now,
            total_runs=total,
            offset=int(offset),
            limit=int(limit),
            kind=kind,
            status=status,
            rows=tuple(self._automation_row(row) for row in rows),
            last_7_days=tuple(aggregates),
        )

    def _automation_row(
        self, row: sqlite3.Row
    ) -> AutomationTimelineRowView:
        started = _optional_time(row["started_at"])
        completed = _optional_time(row["completed_at"])
        elapsed = (
            (completed - started).total_seconds()
            if started is not None and completed is not None
            else None
        )
        # i556: ledger writes started_at == completed_at (completion-time
        # bookkeeping); derive true wall duration from claimed_at.
        if elapsed is not None and elapsed <= 0:
            claimed = _optional_time(row["claimed_at"])
            if claimed is not None and completed is not None:
                elapsed = (completed - claimed).total_seconds()
        return AutomationTimelineRowView(
            id=str(row["id"]),
            kind=str(row["kind"]),
            workflow_id=str(row["workflow_id"]),
            scope_key=str(row["scope_key"]),
            scheduled_for=_parse_time(row["scheduled_for"]),
            started_at=started,
            completed_at=completed,
            status=str(row["status"]),
            elapsed_seconds=elapsed,
            failure_count=int(row["failure_count"]),
            claim_count=int(row["claim_count"]),
            finding=(
                None
                if not row["finding_json"]
                else _safe_json_dict(str(row["finding_json"]))
            ),
        )

    def delegations_page(
        self,
        now: datetime,
        *,
        offset: int = 0,
        limit: int = 50,
    ) -> DelegationsView:
        """Aggregate all delegation JSONL traces, newest first, read-only.

        Files come from ``self.delegation_data_root`` (falls back to the
        conventional ``data/`` beside the database). Unreadable or partially
        malformed files are reported in ``skipped_sources`` instead of
        failing the endpoint.
        """
        now = _utc(now)
        data_root = self._resolve_data_root()
        files = discover_delegation_files(data_root) if data_root else ()
        sources: list[str] = []
        skipped: list[str] = []
        skipped_files = 0
        malformed_total = 0
        records: list[dict[str, Any]] = []
        for path in files:
            file_records, malformed, truncated = self._cached_parse(path)
            malformed_total += malformed
            records.extend(file_records)
            if truncated:
                skipped_files += 1
            if malformed and not file_records:
                skipped_files += 1
            if file_records or (not malformed and not truncated):
                sources.append(str(path))
            else:
                skipped.append(str(path))
        if not files:
            skipped.append(
                f"no delegation JSONL found under {data_root}"
                if data_root
                else "data root unavailable"
            )
        records.sort(
            # i556-sysdetail: some terminal records carry finished_at but
            # no started_at; fall back so completed rows (with artifacts)
            # are not buried at the tail by the None sort key.
            key=lambda record: str(
                record.get("started_at") or record.get("finished_at") or ""
            ),
            reverse=True,
        )
        total = len(records)
        window = records[int(offset) : int(offset) + int(limit)]
        status_counts: dict[str, int] = {}
        phase_stats: dict[str, list[int]] = {}
        pair_counts: dict[tuple[str, str], int] = {}
        fallback_count = 0
        completed_valid = 0
        for record in records:
            status = str(record.get("status") or "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
            if status == "completed_valid":
                completed_valid += 1
            phase = str(record.get("phase") or "unknown")
            stats = phase_stats.setdefault(phase, [0, 0, 0])
            stats[0] += 1
            if status == "completed_valid":
                stats[1] += 1
            if record.get("fallback_used") is True:
                stats[2] += 1
                fallback_count += 1
            requested = record.get("requested_model")
            effective = record.get("effective_model")
            if requested and effective:
                key = (str(requested), str(effective))
                pair_counts[key] = pair_counts.get(key, 0) + 1
        return DelegationsView(
            generated_at=now,
            sources=tuple(sources),
            skipped_sources=tuple(skipped),
            skipped_files=skipped_files,
            skipped_lines=malformed_total,
            completed_valid_rate_note=(
                "completed_valid / total delegations (including in-flight "
                "running/pending records, not terminal-state only)"
            ),
            total_delegations=total,
            offset=int(offset),
            limit=int(limit),
            rows=tuple(self._delegation_row(record) for record in window),
            completed_valid_count=completed_valid,
            completed_valid_rate=(
                completed_valid / total if total else None
            ),
            fallback_count=fallback_count,
            by_status=tuple(
                DelegationStatusAggregateView(status=status, count=count)
                for status, count in sorted(
                    status_counts.items(), key=lambda item: -item[1]
                )
            ),
            by_phase=tuple(
                DelegationPhaseAggregateView(
                    phase=phase,
                    count=stats[0],
                    completed_valid=stats[1],
                    completed_valid_rate=(
                        stats[1] / stats[0] if stats[0] else None
                    ),
                    fallback_count=stats[2],
                )
                for phase, stats in sorted(phase_stats.items())
            ),
            by_model_pair=tuple(
                DelegationModelPairView(
                    requested_model=requested,
                    effective_model=effective,
                    count=count,
                )
                for (requested, effective), count in sorted(
                    pair_counts.items(), key=lambda item: -item[1]
                )
            ),
        )

    def _delegation_row(
        self, record: Mapping[str, Any]
    ) -> DelegationRowView:
        started_raw = record.get("started_at")
        started = (
            None
            if not started_raw
            else _parse_iso_lenient(str(started_raw))
        )
        elapsed = record.get("elapsed_seconds")
        return DelegationRowView(
            task_id=str(record.get("task_id") or "unknown"),
            phase=str(record.get("phase") or "unknown"),
            subject_id=str(record.get("subject_id") or "—"),
            requested_model=_optional_str_value(record.get("requested_model")),
            effective_model=_optional_str_value(record.get("effective_model")),
            status=str(record.get("status") or "unknown"),
            fallback_used=(
                None
                if record.get("fallback_used") is None
                else bool(record.get("fallback_used"))
            ),
            fallback_layer=_optional_str_value(record.get("fallback_layer")),
            fallback_reason=_optional_str_value(record.get("fallback_reason")),
            validation_result=_optional_str_value(
                record.get("validation_result")
            ),
            started_at=started,
            elapsed_seconds=(
                None if elapsed is None else float(elapsed)
            ),
            run_id=_optional_str_value(record.get("run_id")),
            workflow_id=_optional_str_value(record.get("workflow_id")),
            output_artifact=_optional_str_value(record.get("output_artifact")),
            error_class=_optional_str_value(record.get("error_class")),
            experiment_arm=_optional_str_value(record.get("experiment_arm")),
            research_regime=_optional_str_value(record.get("research_regime")),
        )

    def _cached_parse(
        self, path: Path
    ) -> tuple[tuple[dict[str, Any], ...], int, bool]:
        """parse_delegations_file with an (mtime_ns, size) cache (P3-4).

        The delegations endpoint is polled by the frontend on a refresh
        cadence; reparsing multi-MB JSONL on every poll is wasted work.
        Cache validity is keyed on stat (mtime_ns, size) so an appended
        line invalidates it. Stat races (file vanishing mid-request) are
        tolerated: treat OSError as a cold miss with an empty result.
        """
        try:
            stat = path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return (), 0, False
        with self._delegation_cache_lock:
            cached = self._delegation_cache.get(path)
        if cached is not None and cached[0] == key:
            return cached[1], cached[2], cached[3]
        parsed = parse_delegations_file(path)
        entry = (key, parsed.records, parsed.malformed, parsed.truncated)
        with self._delegation_cache_lock:
            self._delegation_cache[path] = entry
        return parsed.records, parsed.malformed, parsed.truncated

    def _resolve_data_root(self) -> Path | None:
        if self.delegation_data_root is not None:
            return Path(self.delegation_data_root)
        # Conventional production layout: data/trader.db → data/
        row = self.conn.execute(
            "PRAGMA database_list"
        ).fetchall()
        for entry in row:
            file = entry["file"]
            if file:
                return Path(str(file)).resolve().parent
        return None

    # i556-sysdetail: gateway live cron state (read-only, same-user file)
    _GATEWAY_STATE_DB = Path.home() / ".openclaw" / "state" / "openclaw.sqlite"

    def gateway_cron_page(
        self,
        now: datetime,
        *,
        limit: int = 30,
        receipts_job: str | None = None,
        receipts_limit: int = 100,
        receipts_offset: int = 0,
    ) -> dict:
        """All gateway automations with live last/next run + recent receipts.

        Read-only: opens the gateway state sqlite in ro URI mode. The
        dashboard server and the gateway run as the same user, so file
        permissions permit the read; any failure degrades to an honest
        error dict instead of raising (the rest of the page stays up).
        """
        import sqlite3 as _sq
        import json as _json

        now = _utc(now)
        db = self._GATEWAY_STATE_DB
        if not db.is_file():
            return {"available": False, "reason": "gateway state db not found", "jobs": [], "receipts": []}
        try:
            conn = _sq.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
            conn.row_factory = _sq.Row
        except _sq.Error as exc:
            return {"available": False, "reason": f"open failed: {exc}", "jobs": [], "receipts": []}
        try:
            job_rows = conn.execute(
                "SELECT job_id, name, enabled, agent_id, state_json, runtime_updated_at_ms"
                " FROM cron_jobs ORDER BY name"
            ).fetchall()
        except _sq.Error as exc:
            conn.close()
            return {"available": False, "reason": f"read failed: {exc}", "jobs": [], "receipts": []}
        jobs = []
        for row in job_rows:
            try:
                state = _json.loads(row["state_json"] or "{}")
            except ValueError:
                state = {}
            last_ms = state.get("lastRunAtMs")
            next_ms = state.get("nextRunAtMs")
            last_dt = (
                datetime.fromtimestamp(last_ms / 1000, tz=timezone.utc).isoformat()
                if isinstance(last_ms, int)
                else None
            )
            next_dt = (
                datetime.fromtimestamp(next_ms / 1000, tz=timezone.utc).isoformat()
                if isinstance(next_ms, int)
                else None
            )
            jobs.append({
                "job_id": str(row["job_id"]),
                "name": str(row["name"]),
                "enabled": bool(row["enabled"]),
                "agent_id": str(row["agent_id"]),
                "last_run_at": last_dt,
                "last_run_status": state.get("lastRunStatus"),
                "last_duration_ms": state.get("lastDurationMs"),
                "last_delivery_status": state.get("lastDeliveryStatus"),
                "consecutive_errors": state.get("consecutiveErrors"),
                "next_run_at": next_dt,
            })
        receipts = []
        receipt_total = None
        try:
            if receipts_job:
                receipt_rows = conn.execute(
                    "SELECT job_id, status, started_at_ms, finished_at_ms, error_text"
                    " FROM cron_run_receipts WHERE job_id = ?"
                    " ORDER BY started_at_ms DESC LIMIT ? OFFSET ?",
                    (receipts_job, int(receipts_limit), int(receipts_offset)),
                ).fetchall()
                receipt_total = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM cron_run_receipts WHERE job_id = ?",
                        (receipts_job,),
                    ).fetchone()[0]
                )
            else:
                receipt_rows = conn.execute(
                    "SELECT job_id, status, started_at_ms, finished_at_ms, error_text"
                    " FROM cron_run_receipts ORDER BY started_at_ms DESC LIMIT ?",
                    (int(limit) * 5,),
                ).fetchall()
                receipt_total = None
            name_by_id = {str(r["job_id"]): str(r["name"]) for r in job_rows}
            for rr in receipt_rows:
                started_ms = rr["started_at_ms"]
                finished_ms = rr["finished_at_ms"]
                receipts.append({
                    "job_id": str(rr["job_id"]),
                    "job_name": name_by_id.get(str(rr["job_id"]), str(rr["job_id"])),
                    "status": str(rr["status"]),
                    "started_at": (
                        datetime.fromtimestamp(started_ms / 1000, tz=timezone.utc).isoformat()
                        if isinstance(started_ms, int)
                        else None
                    ),
                    "elapsed_seconds": (
                        round((finished_ms - started_ms) / 1000, 1)
                        if isinstance(finished_ms, int) and isinstance(started_ms, int)
                        else None
                    ),
                    "error_text": rr["error_text"],
                })
        except _sq.Error:
            pass
        finally:
            conn.close()
        result = {
            "available": True,
            "generated_at": now.isoformat(),
            "gateway_state_db": str(db),
            "jobs": jobs,
            "receipts": receipts,
        }
        if receipt_total is not None:
            result["receipts_total"] = receipt_total
            result["receipts_job"] = receipts_job
        return result

    def cron_manifest(self, now: datetime) -> CronManifestView:
        """Render the repository-side cron manifest (read-only, no gateway).

        Gateway runtime state (last/next run) is out of scope: the dashboard
        server has no gateway credentials, so those columns are the
        frontend's explicit "pending wiring" placeholder.
        """
        now = _utc(now)
        path = (
            Path(self.cron_manifest_path)
            if self.cron_manifest_path is not None
            else Path("openclaw/cron/cron-manifest.yaml")
        )
        if not path.is_file():
            return CronManifestView(
                generated_at=now,
                source="missing",
                manifest_path=str(path),
                note=(
                    "cron manifest not found at "
                    f"{path}: gateway cron runtime state is not persisted "
                    "in trader.db, and the repository-side manifest file "
                    "is absent — nothing to render"
                ),
                jobs=(),
            )
        jobs = parse_cron_manifest(path)
        return CronManifestView(
            generated_at=now,
            source="ok",
            manifest_path=str(path),
            note=(
                "manifest = repository-side declaration; last/next run is "
                "gateway runtime state and is not queried by this server"
            ),
            jobs=tuple(
                CronJobView(
                    name=job.name,
                    job_id=job.job_id,
                    schedule_expr=job.schedule_expr,
                    schedule_tz=job.schedule_tz,
                    delivery_channel=job.delivery_channel,
                    delivery_target=job.delivery_target,
                    timeout_seconds=job.timeout_seconds,
                    prompt_file=job.prompt_file,
                    failure_alert_after=job.failure_alert_after,
                )
                for job in jobs
            ),
        )

    def _prediction_row(self, row: sqlite3.Row) -> PredictionRowView:
        assessment = self._parse_assessment(row["assessment_json"])
        ranking = _string_tuple(assessment.get("ranking"))
        predicted_top = ranking[0] if ranking else None
        winning = row["winning_outcome"]
        strategy_id = row["strategy_id"] if "strategy_id" in row.keys() else None
        winning_str = str(winning) if winning is not None else None
        hit = (
            None
            if predicted_top is None or winning_str is None
            else predicted_top.lower() == winning_str.lower()
        )
        return PredictionRowView(
            market_id=str(row["market_id"]),
            league=str(row["league"]),
            title=str(row["title"]),
            phase=str(row["phase"]),
            research_id=str(row["id"]),
            created_at=_parse_time(row["created_at"]),
            predicted_top=predicted_top,
            ranking=ranking,
            resolved_at=_optional_time(row["resolved_at"]),
            winning_outcome=winning_str,
            hit=hit,
            strategy_id=strategy_id,
        )

    _PREDICTION_ROW_LIMIT = 100

    def predictions(self, now: datetime, offset: int = 0, limit: int | None = None, league: str | None = None) -> PredictionsView:
        now = _utc(now)
        # NOTE(P3-5): one markets lookup per (market_id, phase) is a small
        # bounded N+1 at the current data volume (hundreds of runs); left
        # unfactored until the dataset outgrows it.
        # Deduplicate per (market_id, phase): a market may have multiple
        # research runs for the same phase (e.g. re-runs) and every older
        # run must not count as an extra accuracy sample. The latest
        # created_at wins (ties broken by higher row id) — PR #557 P1-1.
        rows = self.conn.execute(
            "SELECT research_runs.id, research_runs.market_id, research_runs.phase,"
            " research_runs.created_at, research_runs.assessment_json,"
            " markets.league, markets.title, s.id AS strategy_id,"
            " market_resolutions.resolved_at, market_resolutions.winning_outcome"
            " FROM research_runs"
            " JOIN markets ON markets.market_id = research_runs.market_id"
            " LEFT JOIN strategies s ON s.market_id = research_runs.market_id AND s.decision_phase = research_runs.phase"
            " LEFT JOIN market_resolutions"
            " ON market_resolutions.market_id = research_runs.market_id"
            " ORDER BY research_runs.created_at DESC, research_runs.id DESC"
        ).fetchall()
        seen: set[tuple[str, str]] = set()
        latest_rows: list[sqlite3.Row] = []
        for row in rows:
            key = (str(row["market_id"]), str(row["phase"]))
            if key in seen:
                continue
            seen.add(key)
            latest_rows.append(row)
        views = [self._prediction_row(row) for row in latest_rows]
        resolved = [row for row in views if row.hit is not None]
        no_prediction_count = sum(1 for row in views if row.hit is None)
        unresolved_count = sum(
            1 for row in views if row.hit is None and row.predicted_top is not None
        )

        def _accuracy(
            group: tuple[PredictionRowView, ...] | list[PredictionRowView],
        ) -> tuple[int, int, float | None]:
            samples = len(group)
            hits = sum(1 for row in group if row.hit)
            rate = hits / samples if samples else None
            return samples, hits, rate

        phase_groups: dict[str, list[PredictionRowView]] = {}
        league_groups: dict[tuple[str, str], list[PredictionRowView]] = {}
        for row in resolved:
            phase_groups.setdefault(row.phase, []).append(row)
            league_groups.setdefault((row.league, row.phase), []).append(row)
        total_samples, total_hits, total_rate = _accuracy(resolved)
        by_phase = tuple(
            PhaseAccuracyView(
                phase=phase,
                sample_count=samples,
                hit_count=hits,
                hit_rate=rate,
            )
            for phase, (samples, hits, rate) in (
                (phase, _accuracy(group))
                for phase, group in sorted(phase_groups.items())
            )
        )
        by_league = tuple(
            LeagueAccuracyView(
                league=league,
                phase=phase,
                sample_count=samples,
                hit_count=hits,
                hit_rate=rate,
            )
            for (league, phase), (samples, hits, rate) in (
                (key, _accuracy(group)) for key, group in sorted(league_groups.items())
            )
        )
        # Aggregates above use ALL deduplicated runs; only the most recent
        # bounded slice becomes the detail table payload (PR #557 P2-2).
        row_limit = self._PREDICTION_ROW_LIMIT if limit is None else limit
        # i595: 联赛下钻——服务端过滤（客户端窗口过滤对老联赛会空表）
        if league:
            views_for_rows = [v for v in views if v.league == league]
        else:
            views_for_rows = views
        return PredictionsView(
            generated_at=now,
            sample_count=total_samples,
            hit_count=total_hits,
            hit_rate=total_rate,
            unresolved_count=unresolved_count,
            no_prediction_count=no_prediction_count,
            by_phase=by_phase,
            by_league=by_league,
            rows=tuple(views_for_rows[offset : offset + row_limit]),
            total_runs=len(views_for_rows),
            rows_returned=min(len(views_for_rows), row_limit),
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
        has_durable_fill = self.conn.execute(
            "SELECT 1 FROM order_fills WHERE order_id = ? LIMIT 1",
            (order_id,),
        ).fetchone() is not None
        status = str(order["status"])
        has_submitted_status = (
            order["remote_order_id"] is not None
            and status not in {"pending_submit", "submitting", "unknown_remote"}
        )
        submission_proven = has_durable_fill or has_submitted_status
        prepared_only = order["remote_order_id"] is not None and not submission_proven
        if submission_proven:
            initial_kind = "submitted"
        elif prepared_only:
            initial_kind = "prepared"
        else:
            initial_kind = "created"
        initial_summary = {
            "submitted": "Order submission recorded",
            "prepared": "Order prepared locally; submission pending",
            "created": "Order record created",
        }[initial_kind]
        initial_evidence = {"status": status}
        if initial_kind == "submitted":
            initial_evidence["remote_order_id"] = order["remote_order_id"]
        elif initial_kind == "prepared":
            initial_evidence["prepared_order_id"] = order["remote_order_id"]
        events: list[OrderTimelineEvent] = [
            OrderTimelineEvent(
                kind=initial_kind,
                occurred_at=_parse_time(order["created_at"]),
                summary=initial_summary,
                evidence=initial_evidence,
            )
        ]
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
        has_remote_unknown_event = False
        diagnostic_rows = self.conn.execute(
            """
            SELECT diagnostic_events.id, diagnostic_events.occurred_at,
                   diagnostic_events.event_type,
                   diagnostic_events.evidence_json,
                   diagnostics.code, diagnostics.severity
            FROM diagnostic_events
            JOIN diagnostics
              ON diagnostics.id = diagnostic_events.diagnostic_id
            WHERE diagnostics.scope_type = 'order'
              AND diagnostics.scope_id = ?
            ORDER BY diagnostic_events.occurred_at, diagnostic_events.id
            """,
            (str(order_id),),
        ).fetchall()
        for row in diagnostic_rows:
            is_remote_unknown = (
                str(row["code"]) == "remote_order_detail_unavailable"
                and str(row["event_type"]) in {"opened", "repeated"}
            )
            has_remote_unknown_event = has_remote_unknown_event or is_remote_unknown
            evidence = _safe_evidence(_object_json(row["evidence_json"]))
            evidence.update(
                {
                    "diagnostic_event_id": int(row["id"]),
                    "diagnostic_code": str(row["code"]),
                    "event_type": str(row["event_type"]),
                    "severity": str(row["severity"]),
                }
            )
            events.append(
                OrderTimelineEvent(
                    kind=(
                        "remote_unknown"
                        if is_remote_unknown
                        else f"diagnostic_{row['event_type']}"
                    ),
                    occurred_at=_parse_time(row["occurred_at"]),
                    summary=(
                        "Remote order state became unknown"
                        if is_remote_unknown
                        else f"Diagnostic {row['event_type']}: {row['code']}"
                    ),
                    evidence=evidence,
                )
            )
        if order["status"] == "unknown_remote" and not has_remote_unknown_event:
            events.append(
                OrderTimelineEvent(
                    kind="remote_unknown",
                    occurred_at=_parse_time(order["updated_at"]),
                    summary="Remote order state is unknown",
                    evidence={
                        "status": "unknown_remote",
                        "source": "persisted_order_state",
                    },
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
                research=self._match_research_status(str(row["market_id"])),
                strategy_badges=self._strategy_badges(str(row["market_id"])),
            )
            for row in rows
        )

    def _match_research_status(self, market_id: str) -> ResearchStatusView:
        """i551 matchday: two-phase research completion + latest ranking.

        SELECT-only projection over research_runs; the latest assessment
        (newest created_at, tie-break by id) supplies predicted_top and
        confidence. Same-source logic as the research module (no re-derivation
        of quality flags here — this is card-level status only).
        """
        rows = self.conn.execute(
            """
            SELECT id, phase, created_at, assessment_json
            FROM research_runs WHERE market_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (market_id,),
        ).fetchall()
        phases = {str(row["phase"]) for row in rows}
        latest = rows[0] if rows else None
        predicted_top: str | None = None
        predicted_confidence: str | None = None
        predicted_phase: str | None = None
        if latest is not None:
            assessment = _safe_evidence(_object_json(latest["assessment_json"]))
            ranking = _string_tuple(assessment.get("ranking"))
            confidence = assessment.get("confidence")
            predicted_top = ranking[0] if ranking else None
            predicted_confidence = (
                confidence if isinstance(confidence, str) else None
            )
            predicted_phase = str(latest["phase"])
        return ResearchStatusView(
            t24_done="T24" in phases,
            t2_done="T2" in phases,
            predicted_top=predicted_top,
            predicted_confidence=predicted_confidence,
            predicted_phase=predicted_phase,
        )

    def _strategy_badges(self, market_id: str) -> tuple[StrategyBadgeView, ...]:
        """i551 matchday: distinct strategy arms per market with badges.

        strategy_results links market_id -> distinct strategy_id; each arm is
        parsed for version/mode from the strategies row (created_at desc so a
        market with multiple arm generations keeps the newest row per id).
        SELECT-only, read-only.
        """
        rows = self.conn.execute(
            """
            SELECT s.id, s.market_id, s.mode, s.status, s.decision_phase,
                   s.created_at, s.definition_lifecycle
            FROM strategies s
            WHERE s.market_id = ?
              AND EXISTS (
                SELECT 1 FROM strategy_results sr
                WHERE sr.strategy_id = s.id AND sr.market_id = s.market_id
              )
            ORDER BY s.created_at DESC, s.id DESC
            """,
            (market_id,),
        ).fetchall()
        badges = []
        for row in rows:
            strategy_id = str(row["id"])
            mode = str(row["mode"])
            decision_phase = (
                str(row["decision_phase"])
                if row["decision_phase"] is not None
                else None
            )
            lifecycle = (
                str(row["definition_lifecycle"])
                if row["definition_lifecycle"] is not None
                else None
            )
            is_experiment = lifecycle == "paper" or lifecycle == "shadow"
            label_parts = [mode]
            if decision_phase:
                label_parts.append(decision_phase)
            if lifecycle and lifecycle != "live":
                label_parts.append(lifecycle)
            badges.append(
                StrategyBadgeView(
                    strategy_id=strategy_id,
                    mode=mode,
                    status=str(row["status"]),
                    decision_phase=decision_phase,
                    is_experiment=is_experiment,
                    label=" · ".join(label_parts),
                )
            )
        return tuple(badges)

    def _system_status(self, now: datetime) -> str:
        """i551 matchday: green/yellow/red lamp from last-24h automation runs.

        Simple deterministic rule: no runs -> unknown; >=40% failed/missed or
        any workflow in failed/blocked state -> red; any failed/missed ->
        yellow; otherwise green.
        """
        window_start = _timestamp(now - timedelta(hours=24))
        rows = self.conn.execute(
            """
            SELECT status FROM automation_runs WHERE scheduled_for >= ?
            """,
            (window_start,),
        ).fetchall()
        statuses = [str(row["status"]) for row in rows]
        failed_or_missed = sum(
            1 for status in statuses if status in {"failed", "missed"}
        )
        workflow_rows = self.conn.execute(
            "SELECT status FROM workflow_runs"
        ).fetchall()
        workflow_blocked = any(
            str(row["status"]) in {"failed", "blocked"} for row in workflow_rows
        )
        if not statuses and not workflow_rows:
            return "unknown"
        if workflow_blocked or (statuses and failed_or_missed * 2 >= len(statuses)):
            return "red"
        if failed_or_missed:
            return "yellow"
        if not statuses and workflow_rows:
            return "yellow"
        return "green"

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
            preview = self._latest_strategy_preflight(str(row["id"]))
            preview_payload = preview[0] if preview is not None else {}
            preview_as_of = preview[1] if preview is not None else None
            latest[mode] = StrategyView(
                strategy_id=str(row["id"]),
                mode=mode,
                covered_outcomes=tuple(
                    str(value) for value in payload.get("covered_outcomes", ())
                ),
                limit_price=_optional_decimal(payload.get("limit_price")),
                current_ask=_optional_decimal(
                    preview_payload.get("current_ask", payload.get("current_ask"))
                ),
                maximum_cost=_optional_decimal(
                    preview_payload.get("maximum_cost")
                ),
                max_loss=_optional_decimal(preview_payload.get("max_loss")),
                status=str(row["status"]),
                freshness=(
                    Freshness.UNKNOWN
                    if created_at is None
                    else _freshness(created_at, now, timedelta(hours=24))
                ),
                max_loss_fraction=_optional_decimal(
                    preview_payload.get(
                        "max_loss_fraction", payload.get("max_loss_fraction")
                    )
                ),
                target_size=_optional_decimal(preview_payload.get("target_size")),
                principal=_optional_decimal(preview_payload.get("principal")),
                worst_case_fee=_optional_decimal(
                    preview_payload.get("worst_case_fee")
                ),
                profit_if_hit=_optional_decimal(
                    preview_payload.get("profit_if_hit")
                ),
                preview_ready=_optional_bool(preview_payload.get("ready")),
                active_strategy=_optional_bool(
                    preview_payload.get("active_strategy")
                ),
                preview_as_of=preview_as_of,
                preview_freshness=(
                    Freshness.UNAVAILABLE
                    if preview_as_of is None
                    else _freshness(preview_as_of, now, _QUOTE_FRESH_FOR)
                ),
                blockers=_string_tuple(preview_payload.get("blockers")),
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
                max_loss_fraction=None,
            )
            for mode in _STRATEGY_MODES
        )

    def _latest_strategy_preflight(
        self, strategy_id: str
    ) -> tuple[dict[str, Any], datetime] | None:
        rows = self.conn.execute(
            """
            SELECT created_at, payload_json
            FROM audit_events
            WHERE kind = 'strategy_preflight_observed'
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()
        for row in rows:
            payload = _safe_optional_object_json(row["payload_json"])
            if payload is None or payload.get("strategy_id") != strategy_id:
                continue
            if payload.get("remote_writes_allowed") is not False:
                continue
            return payload, _parse_time(row["created_at"])
        return None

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
        # Issue #82: groups aggregate the canonical phase projection —
        # one observation per (market, phase, definition, mode) lineage.
        rows = canonical_result_rows(
            self.conn,
            scope=SCOPE_PHASE,
            resolved_to=_timestamp(now),
        )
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
                str(row["strategy_key"] or "unknown"),
                str(row["strategy_version"] or "unknown"),
                str(row["creation_lifecycle"] or "unknown"),
                str(row["mode"]),
                str(row["phase"]),
                str(row["league"] or "unknown"),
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

    def _diagnostic(
        self, row: sqlite3.Row, now: datetime
    ) -> DiagnosticHistoryView:
        last_seen_at = _parse_time(row["last_seen_at"])
        event_rows = self.conn.execute(
            """
            SELECT id, occurred_at, event_type, prior_state_json,
                   evidence_json, new_state_json
            FROM diagnostic_events
            WHERE diagnostic_id = ?
            ORDER BY occurred_at, id
            """,
            (int(row["id"]),),
        ).fetchall()
        return DiagnosticHistoryView(
            id=int(row["id"]),
            code=str(row["code"]),
            severity=str(row["severity"]),
            scope_type=str(row["scope_type"]),
            scope_id=str(row["scope_id"]),
            status=str(row["status"]),
            approval_required=bool(row["approval_required"]),
            evidence=_safe_evidence(_object_json(row["evidence_json"])),
            recommendation=str(row["recommendation"]),
            first_seen_at=_parse_time(row["first_seen_at"]),
            last_seen_at=last_seen_at,
            occurrence_count=int(row["occurrence_count"]),
            resolved_at=_optional_time(row["resolved_at"]),
            freshness=_freshness(last_seen_at, now, timedelta(hours=24)),
            events=tuple(
                {
                    "id": int(event["id"]),
                    "occurred_at": _parse_time(event["occurred_at"]),
                    "event_type": str(event["event_type"]),
                    "prior_state": _safe_optional_object_json(
                        event["prior_state_json"]
                    ),
                    "evidence": _safe_evidence(
                        _object_json(event["evidence_json"])
                    ),
                    "new_state": _safe_optional_object_json(
                        event["new_state_json"]
                    ),
                }
                for event in event_rows
            ),
        )

    def _health(self, now: datetime) -> tuple[dict[str, Any], ...]:
        sync = self._latest_stage_attempt("syncing")
        health = self._latest_stage_attempt("health_checked")
        sync_output = (
            _object_json(sync["output_json"])
            if sync is not None and sync["output_json"] is not None
            else {}
        )
        health_output = (
            _object_json(health["output_json"])
            if health is not None and health["output_json"] is not None
            else {}
        )
        sync_value = sync_output.get("sync", sync_output)
        if not isinstance(sync_value, dict):
            sync_value = {}

        def attempt_row(
            key: str,
            label: str,
            attempt: sqlite3.Row | None,
            *,
            detail_ready: str,
        ) -> dict[str, Any]:
            if attempt is None:
                return _health_row(key, label, "unavailable", "暂无持久化证据")
            observed_at = _optional_time(
                attempt["completed_at"] or attempt["started_at"]
            )
            status = str(attempt["status"])
            projected = {
                "completed": "ready",
                "running": "review",
                "failed": "stop",
            }.get(status, "unknown")
            detail = detail_ready if status == "completed" else f"最近状态：{status}"
            return _health_row(
                key, label, projected, detail, observed_at=observed_at, now=now
            )

        if sync is not None:
            public_workflow = attempt_row(
                "public_api",
                "公共 API",
                sync,
                detail_ready="最近同步已完成公共数据读取",
            )
            auth_workflow = attempt_row(
                "authenticated_reads",
                "认证只读接口",
                sync,
                detail_ready=(
                    "订单 / 成交 / 持仓读取完成"
                    if sync_value
                    else "同步完成，但缺少认证读取摘要"
                ),
            )
            if sync["status"] == "completed" and not sync_value:
                auth_workflow["status"] = "unavailable"
        else:
            public_workflow = None
            auth_workflow = None
        # Pick the newer evidence by observed time so a stale workflow stage
        # never masks fresh standalone scan/sync evidence. The public-scan
        # heartbeat proves the public API is reachable even when an off-season
        # scan wrote no market_snapshot.
        scan_heartbeat = self._latest_audit("public_scan_completed")
        scan_heartbeat_time = (
            _optional_time(scan_heartbeat["created_at"]) if scan_heartbeat else None
        )
        public_api = _newer_of(
            public_workflow,
            _newer_of(
                self._freshness_row(
                    "public_api",
                    "公共 API",
                    self._latest_market_snapshot_time(),
                    ready_detail="最近扫描已读取公共市场数据",
                    review_detail="公共市场数据已过期，建议重新 scan",
                    now=now,
                ),
                self._freshness_row(
                    "public_api",
                    "公共 API",
                    scan_heartbeat_time,
                    ready_detail="最近 scan 已访问公共 API",
                    review_detail="公共 API 访问已过期，建议重新 scan",
                    now=now,
                ),
            ),
        )
        authenticated_reads = _newer_of(
            auth_workflow,
            self._freshness_row(
                "authenticated_reads",
                "认证只读接口",
                self._latest_account_snapshot_time(),
                ready_detail="最近同步已读取订单 / 成交 / 持仓",
                review_detail="同步已过期，建议重新 sync",
                now=now,
            ),
        )

        # Account/geo: pick the newer of the workflow health_checked stage and
        # the latest persisted preflight-live observation.
        health_time = _attempt_time(health)
        audit = self._latest_audit("preflight_live_observed")
        audit_time = _optional_time(audit["created_at"]) if audit else None
        audit_output = _object_json(audit["payload_json"]) if audit else {}
        if audit_time is not None and (
            health_time is None or audit_time > health_time
        ):
            health_source = audit_output
            health_observed_at = audit_time
        elif health is not None:
            health_source = health_output
            health_observed_at = health_time
        else:
            health_source = audit_output
            health_observed_at = audit_time

        account_match = health_source.get("account_config_matches")
        account_row = _boolean_health_row(
            "account_funder_match",
            "账户与 Funder",
            account_match,
            ready_detail="持久化预检显示账户配置匹配",
            stop_detail="持久化预检显示账户配置不匹配",
            observed_at=health_observed_at,
            now=now,
        )
        geo_blocked = health_source.get("geo_blocked")
        geography = _boolean_health_row(
            "geography",
            "地区资格",
            None if not isinstance(geo_blocked, bool) else not geo_blocked,
            ready_detail=(
                "最近预检允许；地区 "
                f"{health_source.get('geo_country') or '未记录'}"
            ),
            stop_detail="最近预检显示地区受限",
            observed_at=health_observed_at,
            now=now,
        )

        integrity = self.conn.execute("PRAGMA quick_check").fetchone()
        schema = self.conn.execute(
            "SELECT MAX(version) AS version FROM schema_migrations"
        ).fetchone()
        schema_ok = integrity is not None and str(integrity[0]).lower() == "ok"
        schema_version = None if schema is None else schema["version"]
        database = _health_row(
            "database_schema",
            "SQLite 账本",
            "ready" if schema_ok and schema_version is not None else "stop",
            (
                f"只读完整性检查通过；schema v{schema_version}"
                if schema_ok and schema_version is not None
                else "完整性或 schema 版本不可确认"
            ),
            observed_at=now,
            now=now,
        )
        if sync is not None:
            latest_workflow = attempt_row(
                "latest_sync",
                "最近同步",
                sync,
                detail_ready=(
                    f"远端订单 {sync_value.get('open_orders', '—')} / "
                    f"成交 {sync_value.get('trades', '—')} / "
                    f"持仓 {sync_value.get('positions', '—')}"
                ),
            )
        else:
            latest_workflow = None
        latest_sync = _newer_of(latest_workflow, self._manual_sync_health(now))
        return (
            public_api,
            authenticated_reads,
            account_row,
            geography,
            database,
            latest_sync,
            self._automation_health("base", "base_automation", "六小时基础自动化", now),
            self._automation_health("t2", "t2_automation", "T-2 单次复核", now),
        )

    def _latest_stage_attempt(self, stage: str) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT * FROM workflow_stage_attempts
            WHERE stage = ?
            ORDER BY COALESCE(completed_at, started_at) DESC, id DESC LIMIT 1
            """,
            (stage,),
        ).fetchone()

    def _latest_audit(self, kind: str) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT created_at, payload_json FROM audit_events
            WHERE kind = ?
            ORDER BY created_at DESC, id DESC LIMIT 1
            """,
            (kind,),
        ).fetchone()

    def _latest_market_snapshot_time(self) -> datetime | None:
        row = self.conn.execute(
            "SELECT captured_at FROM market_snapshots "
            "ORDER BY captured_at DESC, id DESC LIMIT 1"
        ).fetchone()
        return None if row is None else _optional_time(row["captured_at"])

    def _latest_account_snapshot_time(self) -> datetime | None:
        row = self.conn.execute(
            "SELECT captured_at FROM account_snapshots "
            "ORDER BY captured_at DESC, id DESC LIMIT 1"
        ).fetchone()
        return None if row is None else _optional_time(row["captured_at"])

    def _freshness_row(
        self,
        key: str,
        label: str,
        observed_at: datetime | None,
        *,
        ready_detail: str,
        review_detail: str,
        now: datetime,
    ) -> dict[str, Any]:
        if observed_at is None:
            return _health_row(key, label, "unavailable", "暂无持久化证据")
        fresh = _freshness(observed_at, now, _HEALTH_FRESH_FOR)
        if fresh == Freshness.FRESH:
            return _health_row(
                key, label, "ready", ready_detail, observed_at=observed_at, now=now
            )
        return _health_row(
            key, label, "review", review_detail, observed_at=observed_at, now=now
        )

    def _manual_sync_health(self, now: datetime) -> dict[str, Any]:
        """Latest-sync health when no workflow pipeline attempt exists.

        A manual ``python trader.py sync`` refreshes account_snapshots but
        does not write a workflow ``syncing`` stage attempt, so the health
        cell previously read "unavailable" even right after a sync. Fall back
        to the most recent account snapshot: ready while fresh, review once
        stale, unavailable only when no snapshot exists at all.
        """
        row = self.conn.execute(
            "SELECT captured_at FROM account_snapshots "
            "ORDER BY captured_at DESC, id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return _health_row(
                "latest_sync", "最近同步", "unavailable", "暂无持久化证据"
            )
        observed_at = _parse_time(row["captured_at"])
        fresh = _freshness(observed_at, now, _HEALTH_FRESH_FOR)
        if fresh == Freshness.FRESH:
            return _health_row(
                "latest_sync",
                "最近同步",
                "ready",
                "手动同步账户快照",
                observed_at=observed_at,
                now=now,
            )
        return _health_row(
            "latest_sync",
            "最近同步",
            "review",
            "手动同步已过期，建议重新 sync",
            observed_at=observed_at,
            now=now,
        )

    def _automation_health(
        self, kind: str, key: str, label: str, now: datetime
    ) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT * FROM automation_runs WHERE kind = ?
            ORDER BY scheduled_for DESC, id DESC LIMIT 1
            """,
            (kind,),
        ).fetchone()
        if row is None:
            return _health_row(key, label, "unavailable", "暂无持久化运行记录")
        status = str(row["status"])
        projected = {
            "completed": "ready",
            "scheduled": "review",
            "running": "review",
            "failed": "stop",
            "missed": "stop",
        }.get(status, "unknown")
        observed_at = _optional_time(
            row["completed_at"] or row["started_at"] or row["scheduled_for"]
        )
        return _health_row(
            key,
            label,
            projected,
            f"{status} · {row['id']}",
            observed_at=observed_at,
            now=now,
        )

    def _reconciliation(self, now: datetime) -> tuple[dict[str, Any], ...]:
        rows = self.conn.execute(
            """
            SELECT id, strategy_id, remote_order_id, status, created_at,
                   updated_at, payload_json
            FROM orders ORDER BY updated_at DESC, id DESC LIMIT 100
            """
        ).fetchall()
        result = []
        for row in rows:
            fills = self.conn.execute(
                """
                SELECT status, matched_at, size FROM order_fills
                WHERE order_id = ? ORDER BY matched_at, id
                """,
                (int(row["id"]),),
            ).fetchall()
            confirmed = [
                fill for fill in fills if str(fill["status"]).lower() == "confirmed"
            ]
            confirmed_size = sum(
                (Decimal(str(fill["size"])) for fill in confirmed), Decimal("0")
            )
            payload = _safe_evidence(_object_json(row["payload_json"]))
            remote_status = payload.get("status")
            local_status = str(row["status"])
            if local_status == "unknown_remote":
                state = "stop"
            elif local_status in {"partially_filled", "submitting", "pending_submit"}:
                state = "review"
            elif row["remote_order_id"] is None:
                state = "unavailable"
            else:
                state = "ready"
            updated_at = _parse_time(row["updated_at"])
            result.append(
                {
                    "local_order_id": int(row["id"]),
                    "strategy_id": str(row["strategy_id"]),
                    "remote_order_id": row["remote_order_id"],
                    "local_status": local_status,
                    "remote_status": (
                        None if remote_status is None else str(remote_status)
                    ),
                    "confirmed_fill_count": len(confirmed),
                    "confirmed_fill_size": str(confirmed_size),
                    "latest_fill_at": (
                        None
                        if not fills
                        else _parse_time(fills[-1]["matched_at"])
                    ),
                    "updated_at": updated_at,
                    "state": state,
                    "freshness": _freshness(
                        updated_at, now, timedelta(hours=24)
                    ),
                }
            )
        return tuple(result)

    def _external_activity(self) -> dict[str, Any]:
        """Summary of platform trades this system never submitted.

        Exposed on the read-only diagnostics projection so the operator can
        confirm trades placed directly on Polymarket are recorded. No P&L is
        synthesized per trade; realized P&L still flows through strategy
        settlement for this-system trades.
        """
        existing = self.conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='external_fills'"
        ).fetchone()
        if existing is None:
            return {"count": 0, "recent": []}
        count_row = self.conn.execute(
            "SELECT COUNT(*) FROM external_fills"
        ).fetchone()
        total = int(count_row[0]) if count_row else 0
        recent_rows = self.conn.execute(
            """
            SELECT remote_trade_id, status, matched_at, token_id, side,
                   price, size, fee_amount
            FROM external_fills
            ORDER BY matched_at DESC, id DESC
            LIMIT 10
            """
        ).fetchall()
        recent = [
            {
                "remote_trade_id": str(row["remote_trade_id"]),
                "status": str(row["status"]),
                "matched_at": _parse_time(row["matched_at"]),
                "token_id": str(row["token_id"]),
                "side": str(row["side"]),
                "price": str(row["price"]),
                "size": str(row["size"]),
                "fee_amount": (
                    None if row["fee_amount"] is None else str(row["fee_amount"])
                ),
            }
            for row in recent_rows
        ]
        return {"count": total, "recent": recent}

    def _cash_reconciliation(self, now: datetime) -> tuple[dict[str, Any], ...]:
        existing = self.conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='token_reconciliations'"
        ).fetchone()
        if existing is None:
            return ()
        rows = self.conn.execute(
            """
            SELECT token_reconciliations.*
            FROM token_reconciliations
            JOIN (
                SELECT condition_id, token_id, MAX(id) AS max_id
                FROM token_reconciliations
                GROUP BY condition_id, token_id
            ) latest ON latest.max_id = token_reconciliations.id
            ORDER BY token_reconciliations.captured_at DESC,
                     token_reconciliations.condition_id,
                     token_reconciliations.token_id
            """
        ).fetchall()
        return tuple(
            {
                "captured_at": _parse_time(row["captured_at"]),
                "condition_id": str(row["condition_id"]),
                "token_id": str(row["token_id"]),
                "project_shares": str(row["project_shares"]),
                "external_shares": str(row["external_shares"]),
                "remote_shares": str(row["remote_shares"]),
                "expected_payout": (
                    None
                    if row["expected_payout"] is None
                    else str(row["expected_payout"])
                ),
                "observed_redemption": str(row["observed_redemption"]),
                "status": str(row["status"]),
                "freshness": _freshness(
                    _parse_time(row["captured_at"]), now, _HEALTH_FRESH_FOR
                ),
            }
            for row in rows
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


def _parse_iso_lenient(value: str) -> datetime | None:
    """Parse delegation trace timestamps; bad values degrade to None.

    Trace files are operational JSONL, not database rows: a malformed
    timestamp must never take the whole delegations view down.
    """
    try:
        return _parse_time(value)
    except ValueError:
        return None


def _optional_str_value(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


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
    # 防御性解析：历史诊断行可能残留空/坏 JSON，单行降级为空 dict 并告警，不再整页 503
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        _LOGGER.warning("dashboard diagnostics row has invalid JSON payload, degraded to empty: %r", raw[:80] if raw else raw)
        return {}
    return value if isinstance(value, dict) else {}


def _safe_optional_object_json(raw: str | None) -> dict[str, Any] | None:
    return None if raw is None else _safe_evidence(_object_json(raw))


def _safe_evidence(value: Any, key: str = "") -> Any:
    if key and _is_sensitive_evidence_key(key):
        return "[redacted]"
    if isinstance(value, Mapping):
        return {
            str(item_key): _safe_evidence(item_value, str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        return [_safe_evidence(item) for item in value]
    return value


def _is_sensitive_evidence_key(key: str) -> bool:
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    normalized = re.sub(r"[^a-z0-9]+", "_", snake.lower()).strip("_")
    collapsed = normalized.replace("_", "")
    parts = tuple(part for part in normalized.split("_") if part)
    if not normalized:
        return False
    if normalized in {"token_id", "token_ids", "signature_type"}:
        return False
    if normalized in _DIRECT_SENSITIVE_KEYS:
        return True
    if normalized == "api_key" or normalized.endswith("_api_key"):
        return True
    if collapsed in {"apikey", "privatekey", "signedorder"}:
        return True
    if "private_key" in normalized or "signed_order" in normalized:
        return True
    if any(part in _SENSITIVE_KEY_PARTS for part in parts):
        return True
    if "auth" in parts:
        return True
    if parts and parts[-1] == "token":
        return True
    if parts and parts[-1] == "signature":
        return True
    return False


def _attempt_time(row: sqlite3.Row | None) -> datetime | None:
    if row is None:
        return None
    return _optional_time(row["completed_at"] or row["started_at"])


def _newer_of(
    a: dict[str, Any] | None, b: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Return whichever health row carries the more recent observation time.

    Used to choose between a workflow stage attempt and standalone command
    evidence (snapshots, audit) so a stale workflow stage can never mask
    newer standalone evidence. Ties go to ``a`` (the workflow candidate).
    """
    if a is None:
        return b
    if b is None:
        return a
    ta = a.get("observed_at")
    tb = b.get("observed_at")
    if ta is None:
        return b
    if tb is None:
        return a
    return a if ta >= tb else b


def _health_row(
    key: str,
    label: str,
    status: str,
    detail: str,
    *,
    observed_at: datetime | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    freshness = Freshness.UNAVAILABLE
    if observed_at is not None and now is not None:
        freshness = _freshness(observed_at, now, _HEALTH_FRESH_FOR)
    return {
        "key": key,
        "label": label,
        "status": status,
        "detail": detail,
        "observed_at": observed_at,
        "freshness": freshness,
    }


def _boolean_health_row(
    key: str,
    label: str,
    value: Any,
    *,
    ready_detail: str,
    stop_detail: str,
    observed_at: datetime | None,
    now: datetime,
) -> dict[str, Any]:
    if not isinstance(value, bool):
        return _health_row(
            key,
            label,
            "unavailable",
            "暂无持久化预检证据",
            observed_at=observed_at,
            now=now,
        )
    return _health_row(
        key,
        label,
        "ready" if value else "stop",
        ready_detail if value else stop_detail,
        observed_at=observed_at,
        now=now,
    )


def _optional_decimal(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _optional_bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    return ()


def _evidence_items(value: object) -> tuple[dict[str, str | None], ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    items: list[dict[str, str | None]] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            continue
        item: dict[str, str | None] = {}
        for key in (
            "claim",
            "source_url",
            "source_name",
            "published_at",
            "supports",
            "reliability_note",
        ):
            raw = entry.get(key)
            item[key] = raw if isinstance(raw, str) else None
        items.append(item)
    return tuple(items)


def _feature_snapshot_status(assessment: Mapping[str, Any]) -> str | None:
    snapshot = assessment.get("feature_snapshot")
    if isinstance(snapshot, Mapping):
        status = snapshot.get("status")
        if isinstance(status, str) and status:
            return status
    return None
