"""Issue #110 Phase D: risk v2.

Why (issue #110 §8.2): ``Storage.risk_totals(day)`` only counts
UNRESOLVED strategies, so the legacy "daily_risk" was really "risk
active today AND still unresolved" — settled matches silently
released same-day capacity, letting the system re-commit beyond the
daily budget within one day. Before order-count gates are removed,
the P0 fix is a true CUMULATIVE daily-originated-risk authority:

- ``daily_originated_risk(day)``: every risk commitment whose order
  originated on *day* counts FOREVER (settlement never releases it).
- ``per_market_originated_risk(market_id)``: aggregate worst-case max
  loss across ALL strategies/orders on one market (per-market cap,
  not per-order).
- ``unresolved_risk(day)``: unchanged unresolved portfolio exposure
  (delegates to the existing risk_totals authority — fail-closed).
- ``evaluate_risk_v2`` combines the three caps fail-closed.
- ``check_order_circuit_breaker``: order count demoted from economic
  eligibility gate to operational runaway kill switch — the
  counterfactual ledger has no count limit, paper 200/day, live
  50/day; a tripped breaker is an operational anomaly
  (scheduler/duplicate-submit/strategy explosion) that must open
  diagnostics and fail-closed, NOT a strategy parameter and NOT part
  of promotion/tuning. R4 (#110 acceptance 7): with the cumulative
  daily-originated / per-market / unresolved authority real and
  regression-covered, the count gate is fully demoted — the economic
  eligibility decision is amount-based only.

R4 (PR #118): every risk book is GENERATION-AWARE. The A/B paper
experiment (v1.1.1 baseline vs EDGE_SIZED_V2 challenger) keeps one
isolated simulated risk book per implementation generation: a v2
paper commitment never consumes the v1 budget and vice versa, so the
head-to-head result cannot depend on execution order. The unresolved
portfolio cap inside each generation's book stays real for that
generation; the v1 legacy authority (``Storage.risk_totals``)
excludes v2-generation paper strategies entirely — paper exposure is
not live portfolio exposure.

Initial live risk totals are NOT enlarged by this module (issue
§8.5): caps are set by config, defaults stay conservative.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

ZERO = Decimal("0")


#: Operational circuit breaker thresholds by trading mode (issue §8.4).
#: R4 (#110 acceptance 7): the count gate is DEMOTED — with the
#: cumulative daily-originated-risk / per-market / unresolved
#: authorities real and regression-covered, these are HIGH runaway
#: thresholds, not economic limits. NOT an alpha parameter.
ORDER_CIRCUIT_BREAKER_LIMITS: dict[str, int | None] = {
    "counterfactual": None,
    "paper": 200,
    "live": 50,
}


class RiskCapsV2(BaseModel):
    """Amount-based risk budget hierarchy (all USD, all positive)."""

    model_config = ConfigDict(extra="forbid")

    per_market_cap_usd: Decimal = Field(gt=0)
    daily_originated_cap_usd: Decimal = Field(gt=0)
    unresolved_cap_usd: Decimal = Field(gt=0)


@dataclass(frozen=True)
class RiskDecisionV2:
    ok: bool
    reasons: tuple[str, ...]
    # #236 PR-C3 review P1-2: the exposures the gate ACTUALLY
    # aggregated and consumed when deciding — returned (never
    # re-queried after the gate) so the post-gate exact builder can
    # serialize the real decision-time inputs into gate-state.
    market_used: Decimal = ZERO
    daily_used: Decimal = ZERO
    unresolved_used: Decimal = ZERO


def _order_max_loss(row: Any) -> Decimal:
    payload = json.loads(row["payload_json"])
    value = payload.get("max_loss")
    return Decimal(str(value)) if value is not None else ZERO


def _order_rows(
    storage: Any,
    *,
    where: str,
    params: tuple,
    generation: str | None = None,
    exclude_generation: str | None = None,
) -> list[Any]:
    """Canonical orders JOIN strategies, optionally generation-scoped.

    R4: the A/B risk books are per implementation generation. With
    ``generation`` set, only orders whose payload carries that exact
    generation count (isolated book); ``None`` keeps the historical
    all-orders semantics for legacy callers.

    R5 (PR #118 P0-3): ``exclude_generation`` selects the COMPLEMENT —
    the v1 live book (everything EXCEPT the experimental v2 paper
    commitments). Used by the v1/auto authority so paper A/B exposure
    never consumes the real portfolio budget while the real caps stay
    fully enforced.
    """
    sql = (
        "SELECT orders.id, orders.created_at, orders.payload_json, "
        "strategies.market_id AS market_id "
        "FROM orders JOIN strategies ON strategies.id = orders.strategy_id "
        f"WHERE {where}"
    )
    if generation is not None:
        sql += (
            " AND json_extract(orders.payload_json, '$.generation') = ?"
        )
        params = (*params, generation)
    elif exclude_generation is not None:
        sql += (
            " AND COALESCE(json_extract(orders.payload_json,"
            " '$.generation'), '') != ?"
            " AND COALESCE(json_extract(orders.payload_json,"
            " '$.paper_trading'), 0) = 0"
        )
        params = (*params, exclude_generation)
    return storage.conn.execute(sql, params).fetchall()


def daily_originated_risk(
    storage: Any,
    day: date,
    *,
    generation: str | None = None,
    exclude_generation: str | None = None,
) -> Decimal:
    """Cumulative risk committed by orders ORIGINATED on *day*.

    Settlement state is deliberately ignored: once a commitment is
    made on its origination day it consumes that day's budget forever
    (the §8.2 P0 semantics fix). R4: ``generation`` scopes the book;
    R5: ``exclude_generation`` selects the v1 live book.
    """
    total = ZERO
    for row in _order_rows(
        storage,
        where="substr(orders.created_at, 1, 10) = ?",
        params=(day.isoformat(),),
        generation=generation,
        exclude_generation=exclude_generation,
    ):
        total += _order_max_loss(row)
    return total


def per_market_originated_risk(
    storage: Any,
    market_id: str,
    *,
    generation: str | None = None,
    exclude_generation: str | None = None,
) -> Decimal:
    """Aggregate worst-case max loss across ALL orders on one market.

    Same-market strategies are NOT independent (issue §8.3-1): the cap
    applies to the aggregate, not per order. R4: ``generation`` scopes
    the book (A/B isolation).
    """
    total = ZERO
    for row in _order_rows(
        storage,
        where="strategies.market_id = ?",
        params=(market_id,),
        generation=generation,
        exclude_generation=exclude_generation,
    ):
        total += _order_max_loss(row)
    return total


def unresolved_risk(
    storage: Any, day: date, *, generation: str | None = None
) -> Decimal:
    """Current unresolved portfolio exposure.

    ``generation=None`` delegates to the legacy authority
    (``Storage.risk_totals``), which excludes v2-generation paper
    strategies (paper is not live portfolio exposure, R4). With
    ``generation`` set, the unresolved exposure of that generation's
    own book is aggregated from the canonical tables directly — the
    real safety cap for that book.
    """
    if generation is None:
        return storage.risk_totals(day)[1]
    total = ZERO
    rows = storage.conn.execute(
        "SELECT orders.payload_json AS payload_json "
        "FROM orders JOIN strategies ON strategies.id = orders.strategy_id "
        "LEFT JOIN strategy_results"
        "  ON strategy_results.strategy_id = strategies.id "
        "WHERE json_extract(orders.payload_json, '$.generation') = ? "
        "AND strategy_results.strategy_id IS NULL",
        (generation,),
    ).fetchall()
    for row in rows:
        total += _order_max_loss(row)
    return total


def evaluate_risk_v2(
    storage: Any,
    *,
    market_id: str,
    proposed_max_loss: Decimal,
    day: date,
    caps: RiskCapsV2,
    generation: str | None = None,
) -> RiskDecisionV2:
    """Fail-closed combined check of the v2 risk caps.

    R4: pass ``generation=EDGE_SIZED_V2`` to evaluate the ISOLATED v2
    paper book (v1/v2 budgets never consume each other).
    """
    reasons: list[str] = []
    market_used = per_market_originated_risk(
        storage, market_id, generation=generation
    )
    if market_used + proposed_max_loss > caps.per_market_cap_usd:
        reasons.append(
            f"per-market aggregate max loss would exceed cap: "
            f"{market_used} + {proposed_max_loss} > "
            f"{caps.per_market_cap_usd}"
        )
    daily_used = daily_originated_risk(
        storage, day, generation=generation
    )
    if daily_used + proposed_max_loss > caps.daily_originated_cap_usd:
        reasons.append(
            f"daily originated risk budget would be exceeded: "
            f"{daily_used} + {proposed_max_loss} > "
            f"{caps.daily_originated_cap_usd}"
        )
    unresolved_used = unresolved_risk(storage, day, generation=generation)
    if unresolved_used + proposed_max_loss > caps.unresolved_cap_usd:
        reasons.append(
            f"unresolved portfolio risk budget would be exceeded: "
            f"{unresolved_used} + {proposed_max_loss} > "
            f"{caps.unresolved_cap_usd}"
        )
    # #236 PR-C3 review P1-2: the three used-exposure values the
    # decision consumed ride WITH the verdict (single SSOT — the
    # gate-state serializer uses these, never a re-query).
    return RiskDecisionV2(
        ok=not reasons,
        reasons=tuple(reasons),
        market_used=market_used,
        daily_used=daily_used,
        unresolved_used=unresolved_used,
    )


def generation_order_count(
    storage: Any, day: date, *, generation: str
) -> int:
    """Orders originated on *day* in ONE generation's book (R5 P1-3).

    The operational runaway kill switch for a generation-scoped paper
    book: the count is NOT an economic gate, it detects duplicate
    submissions / scheduler loops / strategy explosions inside the
    generation.
    """
    return len(
        _order_rows(
            storage,
            where="substr(orders.created_at, 1, 10) = ?",
            params=(day.isoformat(),),
            generation=generation,
        )
    )


#: P2-1 (issue #296 review): the (market, decision_phase)
#: idempotency gate is SKIP-based, so a fingerprint-drift loop
#: (research rewrites regenerating strategy ids) no longer lands
#: the duplicate orders the order-count breaker watches. The skip
#: journal itself restores the duplicate-submission detection
#: property: too many skip events for ONE book in ONE day means a
#: drift loop is spinning and this breaker trips. High runaway
#: threshold — NOT an alpha parameter.
IDEMPOTENCY_SKIP_BREAKER_LIMIT = 50


def idempotency_skip_count(
    storage: Any, day: date, *, book: str = "v1_1_1_paper_baseline"
) -> int:
    """Journal count of issue #296 idempotency skips for *day*/*book*.

    The audit trail of ``paper_order_idempotency_skip`` events is the
    detectable signal of a fingerprint-drift duplicate-submission
    loop (the placements themselves are skipped, so the order-count
    breaker is blind to them).
    """
    return int(
        storage.conn.execute(
            "SELECT COUNT(*) FROM audit_events"
            " WHERE kind = 'paper_order_idempotency_skip'"
            " AND substr(created_at, 1, 10) = ?"
            " AND json_extract(payload_json, '$.book') = ?",
            (day.isoformat(), book),
        ).fetchone()[0]
    )


def check_idempotency_skip_circuit_breaker(
    skips_today: int,
) -> tuple[bool, str | None]:
    """Runaway breaker for fingerprint-drift skip loops (issue #296).

    Same shape as :func:`check_order_circuit_breaker`: operational
    anomaly detection, NOT an eligibility gate — trip means open a
    diagnostic and fail-closed.
    """
    if skips_today >= IDEMPOTENCY_SKIP_BREAKER_LIMIT:
        return False, (
            f"idempotency skip circuit breaker tripped: {skips_today} "
            f"skip events today >= {IDEMPOTENCY_SKIP_BREAKER_LIMIT} — "
            "treat as a fingerprint-drift duplicate-submission loop "
            "(issue #296): open a diagnostic and fail-closed"
        )
    return True, None


def check_order_circuit_breaker(
    mode: str, *, orders_today: int
) -> tuple[bool, str | None]:
    """Operational runaway kill switch (NOT an eligibility gate).

    Returns ``(ok, reason)``. Failing this is an operational anomaly:
    open a diagnostic (code ``order_circuit_breaker``) and fail-closed.
    """
    limit = ORDER_CIRCUIT_BREAKER_LIMITS.get(mode)
    if limit is None and mode not in ORDER_CIRCUIT_BREAKER_LIMITS:
        return False, f"unknown trading mode '{mode}': circuit breaker fail-closed"
    if limit is None:
        return True, None
    if orders_today >= limit:
        return False, (
            f"order circuit breaker tripped for mode={mode}: "
            f"{orders_today} orders today >= {limit} — treat as a "
            "runaway loop (scheduler/duplicate submission/strategy "
            "explosion): open a diagnostic and fail-closed"
        )
    return True, None
