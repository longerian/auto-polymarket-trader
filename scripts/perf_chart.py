#!/usr/bin/env python3
"""Three-panel performance chart (reporting-only, promoted from an ad-hoc
inline script on 2026-09-14 — KPI switch to three-gate targets).

Panels:
  1. 累计决策收益 + 收益率（decision_return_per_share 累计）
  2. 滚动20场胜率 + 累计市场热门基准命中率（对照曲线；无 70% 目标线）
  3. 累计已结算 PnL + 资金收益率（USD）

The favorite baseline uses the same口径 as the daily review control line:
热门 = 结算时点市场概率最高 outcome（trader/reporting_baseline.py）。
Historical market-price coverage is annotated on panel 2 when incomplete.

Reporting-only: never writes to the DB, never touches strategy paths.
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties, findfont  # noqa: E402

from trader.dbpaths import live_db_path, resolve_db_path  # noqa: E402
from trader.performance_query import (  # noqa: E402
    SCOPE_FINAL,
    canonical_result_rows,
)
from trader.reporting_baseline import baseline_rows  # noqa: E402


def _cjk_font() -> FontProperties | None:
    """Noto Sans CJK for Chinese labels; silently falls back if absent."""
    for name in (
        "Noto Sans CJK SC",
        "Noto Sans CJK",
        "WenQuanYi Zen Hei",
    ):
        try:
            findfont(FontProperties(family=name), fallback_to_default=False)
            return FontProperties(family=name)
        except Exception:  # noqa: BLE001 - font missing, try next
            continue
    return None


def _dec(value) -> Decimal:
    return Decimal(str(value))


def load_series(conn, league: str | None) -> dict:
    finals = sorted(
        canonical_result_rows(conn, scope=SCOPE_FINAL, league=league),
        key=lambda r: str(r["resolved_at"]),
    )
    # Panel 1: cumulative decision return + cumulative decision ROI
    cum_return: list[Decimal] = []
    cum_roi: list[float] = []
    total = Decimal("0")
    nominal = Decimal("0")
    for row in finals:
        ret = _dec(row["decision_return_per_share"])
        total += ret
        # win: ret = 1 - price > 0 → price = 1 - ret; loss: ret = -price < 0 → price = -ret
        price = (Decimal("1") - ret) if ret > 0 else -ret
        nominal += price
        cum_return.append(total)
        cum_roi.append(100.0 * float(total / nominal) if nominal else float("nan"))

    # Panel 2: rolling-20 hit rate + cumulative favorite baseline rate
    hits = [1 if row["decision_hit"] else 0 for row in finals]
    rolling: list[float] = []
    window = 20
    for i in range(len(hits)):
        lo = max(0, i - window + 1)
        chunk = hits[lo : i + 1]
        rolling.append(100.0 * sum(chunk) / len(chunk))
    base_rows = baseline_rows(conn, league=league)
    by_market = {r.market_id: r for r in base_rows}
    favorite_cum: list[float] = []
    fav_hits = 0
    fav_seen = 0
    ours_cum: list[float] = []
    for idx, row in enumerate(finals):
        base = by_market.get(str(row["market_id"]))
        if base is not None and base.favorite_hit is not None:
            fav_seen += 1
            fav_hits += int(base.favorite_hit)
        favorite_cum.append(100.0 * fav_hits / fav_seen if fav_seen else float("nan"))
        ours_cum.append(100.0 * sum(hits[: idx + 1]) / (idx + 1))
    coverage = (
        (fav_seen, len(finals)) if finals else (0, 0)
    )

    # Panel 3: cumulative settled realized PnL (USD) + capital ROI
    cash = sorted(
        [
            r
            for r in canonical_result_rows(conn, scope=SCOPE_FINAL, league=league)
            if r["execution_status"] == "paper_settled"
            and r["realized_pnl"] is not None
        ],
        key=lambda r: str(r["resolved_at"]),
    )
    cum_pnl: list[Decimal] = []
    pnl_roi: list[float] = []
    pnl_total = Decimal("0")
    capital_d = _dec(
        conn.execute(
            "SELECT equity FROM account_snapshots ORDER BY captured_at ASC LIMIT 1"
        ).fetchone()[0]
        if conn.execute(
            "SELECT equity FROM account_snapshots ORDER BY captured_at ASC LIMIT 1"
        ).fetchone()
        else "0"
    )
    for row in cash:
        pnl_total += _dec(row["realized_pnl"])
        cum_pnl.append(pnl_total)
        pnl_roi.append(
            100.0 * float(pnl_total / capital_d) if capital_d else float("nan")
        )
    capital = capital_d
    return {
        "n": len(finals),
        "cum_return": cum_return,
        "cum_roi": cum_roi,
        "rolling": rolling,
        "ours_cum": ours_cum,
        "favorite_cum": favorite_cum,
        "coverage": coverage,
        "cum_pnl": cum_pnl,
        "pnl_roi": pnl_roi,
        "capital": capital,
    }


def build_figure(series: dict, out: Path) -> Path:
    font = _cjk_font()

    def _text(ax, *args, **kwargs):
        if font is not None:
            kwargs["fontproperties"] = font
        ax.text(*args, **kwargs)

    fig, axes = plt.subplots(3, 1, figsize=(10, 12))

    # Panel 1
    ax = axes[0]
    values = [float(v) for v in series["cum_return"]] or [0.0]
    ax.plot(range(1, len(values) + 1), values, color="#1f77b4", label="累计决策收益（每份额，USD）")
    ax.set_ylabel("USD（每份额）")
    roi1 = series["cum_roi"]
    ax2 = ax.twinx()
    ax2.plot(range(1, len(roi1) + 1), roi1, color="#ff7f0e", linestyle="--", label="决策收益率（累计收益/名义投入，右轴）")
    ax2.set_ylabel("收益率 %")
    ax.set_title("① 累计决策收益 + 决策收益率" if font else "Cumulative decision return + ROI")
    legend1 = ax.legend(loc="upper left")
    legend1b = ax2.legend(loc="lower right")
    if font:
        for artist in (ax.title, ax.xaxis.label, ax.yaxis.label, ax2.yaxis.label):
            artist.set_fontproperties(font)
        for lg in (legend1, legend1b):
            for text in lg.get_texts():
                text.set_fontproperties(font)

    # Panel 2: rolling hit rate + cumulative favorite baseline, no target line
    ax = axes[1]
    n = series["n"] or 1
    ax.plot(range(1, n + 1), series["rolling"], color="#1f77b4", label="滚动20场胜率")
    ax.plot(
        range(1, n + 1),
        series["favorite_cum"],
        color="#d62728",
        linestyle="--",
        zorder=2,
        label="市场热门基准命中率（累计）",
    )
    ax.plot(
        range(1, n + 1),
        series["ours_cum"],
        color="#2ca02c",
        linewidth=2.2,
        zorder=3,
        label="累计胜率（我方）",
    )
    ax.set_ylim(0, 100)
    ax.set_ylabel("命中率 %")
    legend = ax.legend(loc="lower right")
    if font:
        ax.title.set_fontproperties(font)
        ax.yaxis.label.set_fontproperties(font)
        for text in legend.get_texts():
            text.set_fontproperties(font)
    fav, total = series["coverage"]
    if total and fav != total:
        _text(
            ax,
            0.02,
            0.06,
            f"热门基准覆盖率 {fav}/{total}",
            transform=ax.transAxes,
            fontsize=9,
            color="#666666",
        )

    # Panel 3: cumulative settled PnL (USD) + capital ROI (right axis)
    ax = axes[2]
    pnl = [float(v) for v in series["cum_pnl"]] or [0.0]
    ax.plot(range(1, len(pnl) + 1), pnl, color="#9467bd", label="累计已结算 PnL（USD）")
    ax.axhline(0, color="#999999", linewidth=0.8)
    ax.set_ylabel("USD")
    capital = float(series["capital"])
    roi3 = series["pnl_roi"]
    if capital:
        ax3 = ax.twinx()
        ax3.plot(
            range(1, len(roi3) + 1),
            roi3,
            color="#ff7f0e",
            linestyle="--",
            label="资金收益率（PnL/期初资金，右轴）",
        )
        ax3.set_ylabel("资金收益率 %")
        roi_final = roi3[-1] if roi3 else 0.0
        _text(
            ax,
            0.02,
            0.92,
            f"期末资金收益率 {roi_final:.2f}%（期初资金 {capital:,.2f} USD）",
            transform=ax.transAxes,
            fontsize=9,
        )
    ax.set_title("③ 累计已结算 PnL + 资金收益率" if font else "Cumulative settled PnL + capital ROI")
    legend3 = ax.legend(loc="upper left")
    if font:
        ax.title.set_fontproperties(font)
        ax.yaxis.label.set_fontproperties(font)
        for text in legend3.get_texts():
            text.set_fontproperties(font)
        if capital:
            ax3.yaxis.label.set_fontproperties(font)

    for ax in axes:
        ax.grid(alpha=0.3)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--db",
        default=None,
        help="path to trader.db (default: resolve_db_path / data/trader.db)",
    )
    parser.add_argument(
        "--out",
        default="reports/perf_chart.png",
        help="output PNG path (default: %(default)s)",
    )
    parser.add_argument("--league", default=None, help="optional league filter")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    import sqlite3

    db_path = Path(args.db) if args.db else resolve_db_path() or live_db_path()
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        series = load_series(conn, args.league)
        path = build_figure(series, Path(args.out))
        print(path)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
