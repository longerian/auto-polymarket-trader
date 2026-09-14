"""Market-favorite baseline statistics (reporting-only, 2026-09-14).

Issue context: the single 70% win-rate target was replaced by a
three-gate scientific objective (beat the market / positive expectancy
after fees vs a naive favorite-buying baseline / calibration, see
``lessons-learned.md``). This module computes the "market favorite"
control group against which our picks are compared:

- **favorite** = the outcome with the highest market midpoint
  (``(best_bid + best_ask) / 2``) in the latest ``market_snapshots``
  row captured at or before the market's settlement time
  (``strategy_results.resolved_at``). If historical snapshots are
  missing for a market, that market is excluded from the baseline and
  counted in the coverage gap — coverage is reported honestly.
- **our pick** = the canonical final production decision per market
  (``performance_query`` SCOPE_FINAL projection), one row per market.
- **excess hit** = our ``decision_hit`` minus favorite hit, per settled
  market; aggregate excess = our hit rate − favorite hit rate (pp).

This module is strictly reporting-only: it never writes to the DB and
is not imported by any strategy decision path.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from trader.performance_query import SCOPE_FINAL, canonical_result_rows


@dataclass(frozen=True)
class BaselineRow:
    """One settled market with our pick vs the market favorite."""

    market_id: str
    resolved_at: str
    league: str | None
    our_pick: str | None
    our_hit: bool
    favorite_outcome: str | None
    favorite_hit: bool | None  # None when no snapshot coverage
    snapshot_captured_at: str | None

    @property
    def excess_hit(self) -> int | None:
        """+1 we hit & favorite missed, -1 opposite, 0 same, None no coverage."""
        if self.favorite_hit is None:
            return None
        return int(self.our_hit) - int(self.favorite_hit)


@dataclass(frozen=True)
class BaselineStats:
    sample_count: int
    covered_count: int  # markets with a usable favorite determination
    our_hit_count: int
    favorite_hit_count: int
    coverage: Decimal  # covered_count / sample_count

    @property
    def our_hit_rate(self) -> Decimal | None:
        if self.sample_count == 0:
            return None
        return (
            Decimal(self.our_hit_count) / Decimal(self.sample_count) * 100
        )

    @property
    def favorite_hit_rate(self) -> Decimal | None:
        if self.covered_count == 0:
            return None
        return (
            Decimal(self.favorite_hit_count)
            / Decimal(self.covered_count)
            * 100
        )

    @property
    def excess_pp(self) -> Decimal | None:
        """Our hit rate minus favorite hit rate, in percentage points.

        Note: hit rates use different denominators when coverage < 100%;
        the excess is still reported but callers must surface coverage
        alongside it (see ``coverage``).
        """
        ours = self.our_hit_rate
        favorite = self.favorite_hit_rate
        if ours is None or favorite is None:
            return None
        return ours - favorite


def our_pick_from_payload(payload_json: str | None) -> str | None:
    """Extract our pick outcome from a strategy payload.

    Strategies carry ``covered_outcomes`` (list, first element is the
    pick) or a legacy ``outcome``/``pick`` field.
    """
    if not payload_json:
        return None
    try:
        payload = json.loads(payload_json)
    except (TypeError, ValueError):
        return None
    covered = payload.get("covered_outcomes")
    if isinstance(covered, list) and covered:
        return str(covered[0])
    for key in ("outcome", "pick"):
        value = payload.get(key)
        if value:
            return str(value)
    return None


def favorite_from_quotes(quotes: list[dict[str, Any]]) -> str | None:
    """Highest-midpoint outcome from a snapshot's quotes list.

    Ties break deterministically by outcome name (ascending) so tests
    and reruns are stable.
    """
    best_outcome: str | None = None
    best_mid = Decimal("-1")
    for quote in quotes:
        outcome = quote.get("outcome")
        bid = quote.get("best_bid")
        ask = quote.get("best_ask")
        if outcome is None or bid is None or ask is None:
            continue
        try:
            mid = (Decimal(str(bid)) + Decimal(str(ask))) / Decimal("2")
        except Exception:  # noqa: BLE001 - malformed price, skip quote
            continue
        if mid > best_mid or (
            mid == best_mid and best_outcome is not None and str(outcome) < best_outcome
        ):
            best_mid = mid
            best_outcome = str(outcome)
    return best_outcome


def _winning_outcome(conn: Any, strategy_id: str) -> str | None:
    row = conn.execute(
        "SELECT winning_outcome FROM strategy_results WHERE strategy_id = ?",
        (strategy_id,),
    ).fetchone()
    return None if row is None else str(row["winning_outcome"])


def _latest_snapshot_before(
    conn: Any, market_id: str, resolved_at: str
) -> tuple[str | None, str | None]:
    """Return (favorite_outcome, captured_at) for the latest market
    snapshot at or before ``resolved_at``; (None, None) when absent."""
    row = conn.execute(
        """
        SELECT captured_at, payload_json
        FROM market_snapshots
        WHERE market_id = ? AND captured_at <= ?
        ORDER BY captured_at DESC, id DESC
        LIMIT 1
        """,
        (market_id, resolved_at),
    ).fetchone()
    if row is None:
        return None, None
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, ValueError):
        return None, row["captured_at"]
    quotes = payload.get("quotes")
    if not isinstance(quotes, list):
        return None, row["captured_at"]
    return favorite_from_quotes(quotes), row["captured_at"]


def baseline_rows(
    conn: Any,
    *,
    resolved_from: str | None = None,
    resolved_to: str | None = None,
    league: str | None = None,
) -> tuple[BaselineRow, ...]:
    """Per-settled-market baseline rows over the canonical final scope."""
    rows = canonical_result_rows(
        conn,
        scope=SCOPE_FINAL,
        resolved_from=resolved_from,
        resolved_to=resolved_to,
        league=league,
    )
    results: list[BaselineRow] = []
    for row in sorted(rows, key=lambda r: str(r["resolved_at"])):
        market_id = str(row["market_id"])
        resolved_at = str(row["resolved_at"])
        winning = _winning_outcome(conn, str(row["strategy_id"]))
        if winning is None:
            continue
        favorite, snapshot_at = _latest_snapshot_before(
            conn, market_id, resolved_at
        )
        favorite_hit = None
        if favorite is not None:
            favorite_hit = favorite == winning
        results.append(
            BaselineRow(
                market_id=market_id,
                resolved_at=resolved_at,
                league=row.get("league"),
                our_pick=our_pick_from_payload(row.get("payload_json")),
                our_hit=bool(row["decision_hit"]),
                favorite_outcome=favorite,
                favorite_hit=favorite_hit,
                snapshot_captured_at=snapshot_at,
            )
        )
    return tuple(results)


def baseline_stats(
    conn: Any,
    *,
    resolved_from: str | None = None,
    resolved_to: str | None = None,
    league: str | None = None,
) -> BaselineStats:
    """Aggregate baseline statistics for a settled window.

    ``our_hit_*`` counts use the full sample (every canonical settled
    decision); ``favorite_hit_*`` only the covered subset.
    """
    rows = baseline_rows(
        conn,
        resolved_from=resolved_from,
        resolved_to=resolved_to,
        league=league,
    )
    sample = len(rows)
    covered = sum(1 for r in rows if r.favorite_hit is not None)
    our_hits = sum(1 for r in rows if r.our_hit)
    favorite_hits = sum(1 for r in rows if r.favorite_hit)
    return BaselineStats(
        sample_count=sample,
        covered_count=covered,
        our_hit_count=our_hits,
        favorite_hit_count=favorite_hits,
        coverage=(
            Decimal(covered) / Decimal(sample) if sample else Decimal("0")
        ),
    )


def format_control_line(stats: BaselineStats) -> str:
    """The fixed-口径 control line required by the daily-review prompt.

    「本期命中率 X% vs 市场热门基准 Y% vs 超额 Zpp（热门=结算时点市场概率最高 outcome）」
    Coverage note appended when historical market prices are incomplete.
    """
    ours = (
        f"{stats.our_hit_rate.quantize(Decimal('0.1'))}%"
        if stats.our_hit_rate is not None
        else "N/A"
    )
    favorite = (
        f"{stats.favorite_hit_rate.quantize(Decimal('0.1'))}%"
        if stats.favorite_hit_rate is not None
        else "N/A"
    )
    excess = (
        f"{stats.excess_pp.quantize(Decimal('0.1'))}pp"
        if stats.excess_pp is not None
        else "N/A"
    )
    line = (
        f"本期命中率 {ours} vs 市场热门基准 {favorite} vs 超额 {excess}"
        "（热门=结算时点市场概率最高 outcome）"
    )
    if stats.sample_count and stats.covered_count != stats.sample_count:
        pct = (stats.coverage * 100).quantize(Decimal("0.1"))
        line += f" [热门基准覆盖率 {stats.covered_count}/{stats.sample_count} = {pct}%]"
    return line
