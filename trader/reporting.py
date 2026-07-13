import csv
import json
import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import matplotlib

os.environ.setdefault("WINDIR", r"C:\Windows")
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
]


@dataclass(frozen=True)
class SelectionUplift:
    selected_pnl: Decimal
    baseline_pnl: Decimal
    pnl_uplift: Decimal


@dataclass(frozen=True)
class PerformanceMetrics:
    total_pnl: Decimal
    max_drawdown: Decimal
    sample_count: int
    uplift: SelectionUplift


@dataclass(frozen=True)
class ReportPaths:
    csv: Path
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
    values = [_decimal(row["equity"]) for row in rows]
    total_pnl = sum(
        (_decimal(row.get("realized_pnl", "0")) for row in rows), Decimal("0")
    )
    return PerformanceMetrics(
        total_pnl=total_pnl,
        max_drawdown=compute_drawdown(values),
        sample_count=len(rows),
        uplift=compute_selection_uplift([], []),
    )


def sample_label(count: int) -> str:
    if count < 30:
        return "<30 observation only"
    if count <= 100:
        return "30-100 preliminary"
    return ">100 parameter review allowed"


def write_report(storage, output_dir: Path, days: int, mode, league) -> ReportPaths:
    _ = (days, mode, league)
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "performance.csv"
    equity_png = output_dir / "equity.png"
    drawdown_png = output_dir / "drawdown.png"

    account_rows = _account_rows(storage)
    unrealized = _latest_unrealized_pnl(storage)
    realized = _realized_pnl(storage)
    equities = [_decimal(row["equity"]) for row in account_rows]
    max_drawdown = compute_drawdown(equities)
    uplift = compute_selection_uplift([], [])
    metrics = PerformanceMetrics(
        total_pnl=realized + unrealized,
        max_drawdown=max_drawdown,
        sample_count=len(account_rows),
        uplift=uplift,
    )

    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in account_rows:
            writer.writerow(
                {
                    "day": str(row["captured_at"])[:10],
                    "cash": row["cash"],
                    "position_value": row["position_value"],
                    "equity": row["equity"],
                    "realized_pnl": _money(realized),
                    "unrealized_pnl": _money(unrealized),
                    "open_risk": row["open_risk"],
                    "sample_count": str(len(account_rows)),
                    "max_drawdown": str(max_drawdown),
                    "selected_pnl": str(uplift.selected_pnl),
                    "baseline_pnl": str(uplift.baseline_pnl),
                    "pnl_uplift": str(uplift.pnl_uplift),
                }
            )

    _write_chart(equity_png, equities, "Equity")
    _write_chart(drawdown_png, _drawdown_series(equities), "Drawdown")
    return ReportPaths(csv_path, equity_png, drawdown_png, metrics)


def _account_rows(storage) -> list[Any]:
    return list(
        storage.conn.execute(
            """
            SELECT captured_at, cash, position_value, equity, open_risk
            FROM account_snapshots
            ORDER BY captured_at
            """
        ).fetchall()
    )


def _realized_pnl(storage) -> Decimal:
    rows = storage.conn.execute("SELECT realized_pnl FROM settlements").fetchall()
    return sum((_decimal(row["realized_pnl"]) for row in rows), Decimal("0"))


def _latest_unrealized_pnl(storage) -> Decimal:
    position_row = storage.conn.execute(
        """
        SELECT payload_json FROM position_snapshots
        ORDER BY captured_at DESC, id DESC
        LIMIT 1
        """
    ).fetchone()
    if position_row is None:
        return Decimal("0")

    midpoints = _latest_midpoints(storage)
    payload = json.loads(position_row["payload_json"])
    positions = payload.get("positions", [])
    total = Decimal("0")
    for position in positions:
        token_id = str(position["token_id"])
        if token_id not in midpoints:
            continue
        size = _decimal(position["size"])
        avg_price = _decimal(position["avg_price"])
        total += (midpoints[token_id] - avg_price) * size
    return total


def _latest_midpoints(storage) -> dict[str, Decimal]:
    rows = storage.conn.execute(
        """
        SELECT payload_json FROM market_snapshots
        ORDER BY captured_at ASC, id ASC
        """
    ).fetchall()
    midpoints: dict[str, Decimal] = {}
    for row in rows:
        payload = json.loads(row["payload_json"])
        for quote in payload.get("quotes", []):
            token_id = quote.get("token_id")
            bid = quote.get("best_bid")
            ask = quote.get("best_ask")
            if token_id is not None and bid is not None and ask is not None:
                midpoints[str(token_id)] = (
                    _decimal(bid) + _decimal(ask)
                ) / Decimal("2")
    return midpoints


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
