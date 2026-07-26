import csv
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

os.environ.setdefault("WINDIR", r"C:\Windows")
if "MPLCONFIGDIR" not in os.environ:
    _matplotlib_config_dir = (
        Path(tempfile.gettempdir()) / "auto-polymarket-trader-matplotlib"
    )
    _matplotlib_config_dir.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(_matplotlib_config_dir)

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

CSV_FIELDS = [
    "day",
    "cash",
    "position_value",
    "equity",
    "realized_pnl",
    "unrealized_pnl",
    "open_risk",
    "sample_count",
    "max_drawdown",
    "selected_pnl",
    "baseline_pnl",
    "pnl_uplift",
    "actual_executed_count",
    "fee_incomplete_count",
    "decision_sample_count",
    "decision_hit_rate",
    "decision_cumulative_return",
    "decision_label",
]

STRATEGY_VERSION_FIELDS = [
    "strategy_key",
    "strategy_version",
    "creation_lifecycle",
    "current_lifecycle",
    "mode",
    "phase",
    "league",
    "decision_sample_count",
    "decision_hit_count",
    "decision_hit_rate",
    "decision_cumulative_return",
    "actual_executed_count",
    "actual_realized_pnl",
    "fee_incomplete_count",
    "first_observed_at",
    "last_observed_at",
    "sample_label",
]

TOKEN_RECONCILIATION_FIELDS = [
    "captured_at",
    "condition_id",
    "token_id",
    "project_shares",
    "external_shares",
    "remote_shares",
    "expected_payout",
    "observed_redemption",
    "status",
]


@dataclass(frozen=True)
class SelectionUplift:
    selected_pnl: Decimal
    baseline_pnl: Decimal
    pnl_uplift: Decimal


@dataclass(frozen=True)
class ActualResultMetrics:
    realized_pnl: Decimal
    executed_count: int
    fee_incomplete_count: int


@dataclass(frozen=True)
class DecisionEvaluationMetrics:
    sample_count: int
    hit_count: int
    hit_rate: Decimal
    cumulative_return: Decimal


@dataclass(frozen=True)
class PerformanceMetrics:
    total_pnl: Decimal
    max_drawdown: Decimal
    sample_count: int
    uplift: SelectionUplift
    actual: ActualResultMetrics
    decision_evaluation: DecisionEvaluationMetrics


@dataclass(frozen=True)
class ReportPaths:
    csv: Path
    strategy_versions_csv: Path
    token_reconciliation_csv: Path
    equity_png: Path
    drawdown_png: Path
    metrics: PerformanceMetrics


def compute_drawdown(values: list[Decimal]) -> Decimal:
    if not values:
        return Decimal("0")
    peak = values[0]
    worst = Decimal("0")
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def compute_selection_uplift(selected, baseline) -> SelectionUplift:
    selected_pnl = sum((row["pnl"] for row in selected), Decimal("0"))
    baseline_pnl = sum((row["pnl"] for row in baseline), Decimal("0"))
    return SelectionUplift(selected_pnl, baseline_pnl, selected_pnl - baseline_pnl)


def compute_metrics(rows) -> PerformanceMetrics:
    values = [_decimal(_row_value(row, "equity")) for row in rows]
    total_pnl = sum(
        (_decimal(_row_value(row, "realized_pnl", "0")) for row in rows), Decimal("0")
    )
    actual = ActualResultMetrics(total_pnl, len(rows), 0)
    return PerformanceMetrics(
        total_pnl=total_pnl,
        max_drawdown=compute_drawdown(values),
        sample_count=len(rows),
        uplift=compute_selection_uplift([], []),
        actual=actual,
        decision_evaluation=DecisionEvaluationMetrics(0, 0, Decimal(0), Decimal(0)),
    )


def sample_label(count: int) -> str:
    if count < 30:
        return "<30 observation only"
    if count <= 100:
        return "30-100 preliminary"
    return ">100 parameter review allowed"


def write_report(
    storage,
    output_dir: Path,
    days: int,
    mode,
    league,
    *,
    strategy_key: str | None = None,
    strategy_version: str | None = None,
) -> ReportPaths:
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "performance.csv"
    strategy_versions_csv = output_dir / "strategy_versions.csv"
    token_reconciliation_csv = output_dir / "token_reconciliation.csv"
    equity_png = output_dir / "equity.png"
    drawdown_png = output_dir / "drawdown.png"

    cutoff = _account_cutoff(storage, days)
    account_rows = _account_rows(storage, cutoff)
    equities = [_decimal(row["equity"]) for row in account_rows]
    max_drawdown = compute_drawdown(equities)
    uplift = _benchmark_uplift(
        storage,
        mode,
        league,
        cutoff,
        strategy_key,
        strategy_version,
    )
    latest_actual = (
        _actual_metrics(
            storage,
            account_rows[-1]["captured_at"],
            mode,
            league,
            cutoff,
            strategy_key,
            strategy_version,
        )
        if account_rows
        else ActualResultMetrics(Decimal(0), 0, 0)
    )
    decision_evaluation = (
        _decision_metrics(
            storage,
            account_rows[-1]["captured_at"],
            mode,
            league,
            cutoff,
            strategy_key,
            strategy_version,
        )
        if account_rows
        else DecisionEvaluationMetrics(0, 0, Decimal(0), Decimal(0))
    )
    latest_unrealized = (
        _latest_unrealized_pnl(storage, account_rows[-1]["captured_at"])
        if account_rows
        and strategy_key is None
        and strategy_version is None
        else Decimal("0")
    )
    metrics = PerformanceMetrics(
        total_pnl=latest_actual.realized_pnl + latest_unrealized,
        max_drawdown=max_drawdown,
        sample_count=len(account_rows),
        uplift=uplift,
        actual=latest_actual,
        decision_evaluation=decision_evaluation,
    )

    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in account_rows:
            actual = _actual_metrics(
                storage,
                row["captured_at"],
                mode,
                league,
                cutoff,
                strategy_key,
                strategy_version,
            )
            decision = _decision_metrics(
                storage,
                row["captured_at"],
                mode,
                league,
                cutoff,
                strategy_key,
                strategy_version,
            )
            unrealized = _latest_unrealized_pnl(storage, row["captured_at"])
            writer.writerow(
                {
                    "day": str(row["captured_at"])[:10],
                    "cash": row["cash"],
                    "position_value": row["position_value"],
                    "equity": row["equity"],
                    "realized_pnl": _money(actual.realized_pnl),
                    "unrealized_pnl": _money(unrealized),
                    "open_risk": row["open_risk"],
                    "sample_count": str(len(account_rows)),
                    "max_drawdown": str(max_drawdown),
                    "selected_pnl": str(uplift.selected_pnl),
                    "baseline_pnl": str(uplift.baseline_pnl),
                    "pnl_uplift": str(uplift.pnl_uplift),
                    "actual_executed_count": str(actual.executed_count),
                    "fee_incomplete_count": str(actual.fee_incomplete_count),
                    "decision_sample_count": str(decision.sample_count),
                    "decision_hit_rate": str(decision.hit_rate),
                    "decision_cumulative_return": str(
                        decision.cumulative_return
                    ),
                    "decision_label": "not cash P&L",
                }
            )

    _write_strategy_versions_csv(
        storage,
        strategy_versions_csv,
        cutoff=cutoff,
        as_of=(account_rows[-1]["captured_at"] if account_rows else None),
        mode=mode,
        league=league,
        strategy_key=strategy_key,
        strategy_version=strategy_version,
    )
    _write_token_reconciliation_csv(storage, token_reconciliation_csv)

    _write_chart(equity_png, equities, "Equity")
    _write_chart(drawdown_png, _drawdown_series(equities), "Drawdown")
    return ReportPaths(
        csv_path,
        strategy_versions_csv,
        token_reconciliation_csv,
        equity_png,
        drawdown_png,
        metrics,
    )


def _write_token_reconciliation_csv(storage, path: Path) -> None:
    rows = storage.latest_token_reconciliations()
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=TOKEN_RECONCILIATION_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {field: "" if row.get(field) is None else str(row.get(field))
                 for field in TOKEN_RECONCILIATION_FIELDS}
            )


def _write_strategy_versions_csv(
    storage,
    path: Path,
    *,
    cutoff: str | None,
    as_of: str | None,
    mode,
    league,
    strategy_key: str | None,
    strategy_version: str | None,
) -> None:
    conditions: list[str] = []
    params: list[str] = []
    if cutoff is not None:
        conditions.append("strategy_results.resolved_at >= ?")
        params.append(cutoff)
    if as_of is not None:
        conditions.append("strategy_results.resolved_at <= ?")
        params.append(as_of)
    if mode is not None:
        conditions.append("strategies.mode = ?")
        params.append(str(mode))
    if league is not None:
        conditions.append("markets.league = ?")
        params.append(str(league))
    if strategy_key is not None:
        conditions.append("strategy_definitions.strategy_key = ?")
        params.append(strategy_key)
    if strategy_version is not None:
        conditions.append("strategy_definitions.version = ?")
        params.append(strategy_version)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = storage.conn.execute(
        f"""
        SELECT
            strategy_definitions.strategy_key,
            strategy_definitions.version AS strategy_version,
            strategies.definition_lifecycle AS creation_lifecycle,
            strategy_definitions.lifecycle AS current_lifecycle,
            strategies.mode,
            research_runs.phase,
            markets.league,
            strategy_results.resolved_at,
            strategy_results.decision_hit,
            strategy_results.decision_return_per_share,
            strategy_results.execution_status,
            strategy_results.realized_pnl
        FROM strategy_results
        JOIN strategies ON strategies.id = strategy_results.strategy_id
        JOIN strategy_definitions
          ON strategy_definitions.id = strategies.strategy_definition_id
        JOIN research_runs ON research_runs.id = strategies.research_id
        JOIN markets ON markets.market_id = strategies.market_id
        {where}
        ORDER BY strategy_definitions.strategy_key,
                 strategy_definitions.version,
                 strategies.definition_lifecycle,
                 strategies.mode,
                 research_runs.phase,
                 markets.league,
                 strategy_results.resolved_at
        """,
        tuple(params),
    ).fetchall()

    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in rows:
        key = (
            row["strategy_key"],
            row["strategy_version"],
            row["creation_lifecycle"],
            row["current_lifecycle"],
            row["mode"],
            row["phase"],
            row["league"],
        )
        group = groups.setdefault(
            key,
            {
                "sample_count": 0,
                "hit_count": 0,
                "decision_return": Decimal("0"),
                "executed_count": 0,
                "realized_pnl": Decimal("0"),
                "fee_incomplete_count": 0,
                "first": row["resolved_at"],
                "last": row["resolved_at"],
            },
        )
        group["sample_count"] += 1
        group["hit_count"] += int(bool(row["decision_hit"]))
        group["decision_return"] += _decimal(
            row["decision_return_per_share"]
        )
        group["first"] = min(group["first"], row["resolved_at"])
        group["last"] = max(group["last"], row["resolved_at"])
        if (
            row["execution_status"] == "executed"
            and row["realized_pnl"] is not None
        ):
            group["executed_count"] += 1
            group["realized_pnl"] += _decimal(row["realized_pnl"])
        if row["execution_status"] == "fee_incomplete":
            group["fee_incomplete_count"] += 1

    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=STRATEGY_VERSION_FIELDS)
        writer.writeheader()
        for key in sorted(groups):
            group = groups[key]
            count = int(group["sample_count"])
            hits = int(group["hit_count"])
            writer.writerow(
                {
                    "strategy_key": key[0],
                    "strategy_version": key[1],
                    "creation_lifecycle": key[2],
                    "current_lifecycle": key[3],
                    "mode": key[4],
                    "phase": key[5],
                    "league": key[6],
                    "decision_sample_count": str(count),
                    "decision_hit_count": str(hits),
                    "decision_hit_rate": str(
                        Decimal(hits) / Decimal(count)
                        if count
                        else Decimal("0")
                    ),
                    "decision_cumulative_return": str(
                        group["decision_return"]
                    ),
                    "actual_executed_count": str(group["executed_count"]),
                    "actual_realized_pnl": _money(group["realized_pnl"]),
                    "fee_incomplete_count": str(
                        group["fee_incomplete_count"]
                    ),
                    "first_observed_at": group["first"],
                    "last_observed_at": group["last"],
                    "sample_label": sample_label(count),
                }
            )


def _account_rows(storage, cutoff: str | None) -> list[Any]:
    if cutoff is None:
        return []
    return list(
        storage.conn.execute(
            """
            SELECT captured_at, cash, position_value, equity, open_risk
            FROM account_snapshots
            WHERE captured_at >= ?
            ORDER BY captured_at
            """,
            (cutoff,),
        ).fetchall()
    )


def _account_cutoff(storage, days: int) -> str | None:
    row = storage.conn.execute(
        "SELECT captured_at FROM account_snapshots ORDER BY captured_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    latest = _parse_time(row["captured_at"])
    return (latest - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def _actual_metrics(
    storage,
    as_of: str,
    mode,
    league,
    cutoff: str | None,
    strategy_key: str | None = None,
    strategy_version: str | None = None,
) -> ActualResultMetrics:
    conditions = ["strategy_results.resolved_at <= ?", "strategies.is_baseline = 0"]
    params = [as_of]
    if cutoff is not None:
        conditions.append("strategy_results.resolved_at >= ?")
        params.append(cutoff)
    if mode is not None:
        conditions.append("strategies.mode = ?")
        params.append(str(mode))
    if league is not None:
        conditions.append("markets.league = ?")
        params.append(str(league))
    if strategy_key is not None:
        conditions.append("strategy_definitions.strategy_key = ?")
        params.append(strategy_key)
    if strategy_version is not None:
        conditions.append("strategy_definitions.version = ?")
        params.append(strategy_version)
    rows = storage.conn.execute(
        f"""
        SELECT strategy_results.execution_status, strategy_results.realized_pnl
        FROM strategy_results
        JOIN strategies ON strategies.id = strategy_results.strategy_id
        LEFT JOIN strategy_definitions
          ON strategy_definitions.id = strategies.strategy_definition_id
        JOIN markets ON markets.market_id = strategy_results.market_id
        WHERE {" AND ".join(conditions)}
        """,
        tuple(params),
    ).fetchall()
    exact = [
        row
        for row in rows
        if row["execution_status"] == "executed"
        and row["realized_pnl"] is not None
    ]
    return ActualResultMetrics(
        realized_pnl=sum(
            (_decimal(row["realized_pnl"]) for row in exact), Decimal("0")
        ),
        executed_count=len(exact),
        fee_incomplete_count=sum(
            row["execution_status"] == "fee_incomplete" for row in rows
        ),
    )


def _decision_metrics(
    storage,
    as_of: str,
    mode,
    league,
    cutoff: str | None,
    strategy_key: str | None = None,
    strategy_version: str | None = None,
) -> DecisionEvaluationMetrics:
    conditions = ["strategy_results.resolved_at <= ?", "strategies.is_baseline = 0"]
    params = [as_of]
    if cutoff is not None:
        conditions.append("strategy_results.resolved_at >= ?")
        params.append(cutoff)
    if mode is not None:
        conditions.append("strategies.mode = ?")
        params.append(str(mode))
    if league is not None:
        conditions.append("markets.league = ?")
        params.append(str(league))
    if strategy_key is not None:
        conditions.append("strategy_definitions.strategy_key = ?")
        params.append(strategy_key)
    if strategy_version is not None:
        conditions.append("strategy_definitions.version = ?")
        params.append(strategy_version)
    rows = storage.conn.execute(
        f"""
        SELECT strategy_results.decision_hit,
               strategy_results.decision_return_per_share
        FROM strategy_results
        JOIN strategies ON strategies.id = strategy_results.strategy_id
        LEFT JOIN strategy_definitions
          ON strategy_definitions.id = strategies.strategy_definition_id
        JOIN markets ON markets.market_id = strategy_results.market_id
        WHERE {" AND ".join(conditions)}
        """,
        tuple(params),
    ).fetchall()
    count = len(rows)
    hits = sum(bool(row["decision_hit"]) for row in rows)
    return DecisionEvaluationMetrics(
        sample_count=count,
        hit_count=hits,
        hit_rate=(Decimal(hits) / Decimal(count) if count else Decimal(0)),
        cumulative_return=sum(
            (_decimal(row["decision_return_per_share"]) for row in rows),
            Decimal(0),
        ),
    )


def _latest_unrealized_pnl(storage, as_of: str) -> Decimal:
    position_row = storage.conn.execute(
        """
        SELECT payload_json FROM position_snapshots
        WHERE captured_at <= ?
        ORDER BY captured_at DESC, id DESC
        LIMIT 1
        """,
        (as_of,),
    ).fetchone()
    if position_row is None:
        return Decimal("0")

    midpoints = _latest_midpoints(storage, as_of)
    payload = json.loads(position_row["payload_json"])
    positions = payload.get("positions", [])
    total = Decimal("0")
    for position in positions:
        token_id = _position_field(position, "token_id", "asset_id", "asset")
        size = _position_field(position, "size")
        avg_price = _position_field(position, "avg_price", "avgPrice")
        if token_id in (None, "") or size is None or avg_price is None:
            continue
        token_key = str(token_id)
        if token_key not in midpoints:
            continue
        total += (midpoints[token_key] - _decimal(avg_price)) * _decimal(size)
    return total


def _latest_midpoints(storage, as_of: str) -> dict[str, Decimal]:
    rows = storage.conn.execute(
        """
        SELECT payload_json FROM market_snapshots
        WHERE captured_at <= ?
        ORDER BY captured_at ASC, id ASC
        """,
        (as_of,),
    ).fetchall()
    midpoints: dict[str, Decimal] = {}
    for row in rows:
        payload = json.loads(row["payload_json"])
        for quote in payload.get("quotes", []):
            token_id = quote.get("token_id")
            bid = quote.get("best_bid")
            ask = quote.get("best_ask")
            if token_id is not None and bid is not None and ask is not None:
                midpoints[str(token_id)] = (_decimal(bid) + _decimal(ask)) / Decimal(
                    "2"
                )
    return midpoints


def _benchmark_uplift(
    storage,
    mode,
    league,
    cutoff: str | None,
    strategy_key: str | None = None,
    strategy_version: str | None = None,
) -> SelectionUplift:
    conditions = []
    params = []
    if cutoff is not None:
        conditions.append("strategy_results.resolved_at >= ?")
        params.append(cutoff)
    if mode is not None:
        conditions.append("strategies.mode = ?")
        params.append(str(mode))
    if league is not None:
        conditions.append("markets.league = ?")
        params.append(str(league))
    if strategy_key is not None:
        conditions.append("strategy_definitions.strategy_key = ?")
        params.append(strategy_key)
    if strategy_version is not None:
        conditions.append("strategy_definitions.version = ?")
        params.append(strategy_version)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = storage.conn.execute(
        f"""
        SELECT strategies.is_baseline, strategy_results.realized_pnl AS pnl
        FROM strategies
        LEFT JOIN strategy_definitions
          ON strategy_definitions.id = strategies.strategy_definition_id
        JOIN markets ON markets.market_id = strategies.market_id
        JOIN strategy_results ON strategy_results.strategy_id = strategies.id
        AND strategy_results.execution_status = 'executed'
        AND strategy_results.realized_pnl IS NOT NULL
        {where}
        """,
        tuple(params),
    ).fetchall()
    selected = [
        {"pnl": _decimal(row["pnl"])} for row in rows if row["is_baseline"] == 0
    ]
    baseline = [
        {"pnl": _decimal(row["pnl"])} for row in rows if row["is_baseline"] == 1
    ]
    return compute_selection_uplift(selected, baseline)


def _drawdown_series(values: list[Decimal]) -> list[Decimal]:
    series: list[Decimal] = []
    peak = values[0] if values else Decimal("0")
    for value in values:
        peak = max(peak, value)
        series.append((peak - value) / peak if peak > 0 else Decimal("0"))
    return series


def _write_chart(path: Path, values: list[Decimal], title: str) -> None:
    fig, ax = plt.subplots(figsize=(6, 3))
    y_values = [float(value) for value in values] or [0.0]
    ax.plot(range(len(y_values)), y_values)
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _row_value(row, key: str, default: str = "0"):
    if hasattr(row, "keys") and key in row.keys():
        return row[key]
    if isinstance(row, dict):
        return row.get(key, default)
    return default


def _position_field(position: dict[str, Any], *names: str) -> Any | None:
    for name in names:
        value = position.get(name)
        if value is not None:
            return value
    return None
