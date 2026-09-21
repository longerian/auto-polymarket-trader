"""Canonical performance projection (issue #82).

Single source of truth for quantitative performance statistics. The raw
``strategy_results`` ledger stays one-row-per-strategy (T24/T2 lineages,
live/shadow creation snapshots, fill attribution all keep their own rows);
every *statistic* is computed over a canonical projection defined here:

- **phase observation** (B1): per ``(market_id, decision phase,
  strategy_definition_id, mode, is_baseline)`` keep only the last
  lineage, ranked by ``created_at DESC, id DESC``. Multiple T24
  fingerprint siblings of the same version collapse to one observation.
- **final production decision** (B2): the phase observations whose
  creation-time ``definition_lifecycle`` is live **and whose mode is the
  production strategy mode**, reduced to exactly one row per market —
  T2 overrides T24; ties break deterministically by
  ``created_at DESC, strategy_id DESC``. This mirrors
  ``_finalize_candidate()``'s contract: the recommended strategy is the
  live conservative-mode strategy, not whichever mode wins a lexicographic
  coin flip.
- **execution attribution** (B3): any strategy with a real confirmed fill
  or an executed/fee-incomplete settlement stays in the cash ledger even
  when a newer lineage superseded it — market dedup must never drop real
  money attribution.

``is_baseline`` keeps its benchmark semantics: benchmarks never become
actual-decision rows and are excluded from production statistics, but
benchmark and production lineages rank separately (issue #82 P1-1) so a
newer benchmark cannot evict a production observation from its own
lineage group.

Legacy rows written before strategy definitions existed carry NULL
``definition_lifecycle`` / ``strategy_definition_id``; they default to the
production ledger so historical samples stay countable.
"""

from decimal import Decimal
from typing import Any

# The production strategy mode every final/cash projection binds to
# (P1-4): mirrors ``config.trading.strategy_mode`` / the
# ``_finalize_candidate()`` recommendation contract.
PRODUCTION_MODE = "conservative"

_CTE_LINEAGE = """
WITH lineage AS (
    SELECT strategies.id AS strategy_id,
           strategies.market_id,
           COALESCE(strategies.decision_phase, research_runs.phase) AS phase,
           strategies.strategy_definition_id,
           strategies.mode,
           strategies.definition_lifecycle,
           strategies.is_baseline,
           strategies.created_at,
           ROW_NUMBER() OVER (
               PARTITION BY strategies.market_id,
                            COALESCE(strategies.decision_phase,
                                     research_runs.phase),
                            strategies.strategy_definition_id,
                            strategies.mode,
                            strategies.is_baseline
               ORDER BY strategies.created_at DESC, strategies.id DESC
           ) AS lineage_rank
    FROM strategies
    JOIN research_runs ON research_runs.id = strategies.research_id
    {market_clause}
)
"""

# ``final`` binds to the production mode: among same-phase live
# strategies the production decision is the configured strategy mode's
# row, never a ``strategy_id`` lexicographic coin flip between modes
# sharing ``created_at``.
_CTE_FINAL = """
, final AS (
    SELECT * FROM lineage
    WHERE lineage_rank = 1
      AND is_baseline = 0
      AND COALESCE(definition_lifecycle, 'live') = 'live'
      AND mode = ?
),
ranked AS (
    SELECT final.*,
           ROW_NUMBER() OVER (
               PARTITION BY market_id
               ORDER BY CASE phase WHEN 'T2' THEN 0 ELSE 1 END,
                        created_at DESC, strategy_id DESC
           ) AS final_rank
    FROM final
)
"""

_PHASE_IDS_SQL = "SELECT strategy_id FROM lineage WHERE lineage_rank = 1"

_FINAL_IDS_SQL = "SELECT strategy_id FROM ranked WHERE final_rank = 1"


def _execution_ids_sql(market_clause: str) -> str:
    """Real-cash attribution ONLY (issue #92 R2 review 5014229899):
    paper_settled must never leak into this shared scope — promotion
    gate / evolution evidence / reporting treat SCOPE_CASH as real
    execution evidence. Paper attribution lives in SCOPE_PAPER.

    Issue #110 terminal hardening: canonical paper orders (the
    ``paper-`` remote-id prefix, issue #92 identity) carry CONFIRMED
    order_fills too — the fill-based union structurally excludes them
    so the A/B dual-paper books can never enter SCOPE_CASH. The final
    lineage leg keeps REAL production decisions (incl. not_executed)
    but excludes ``paper_settled`` finals — a paper-only final book
    stays in SCOPE_PAPER."""
    return """
SELECT ranked.strategy_id
FROM ranked
JOIN strategy_results ON strategy_results.strategy_id = ranked.strategy_id
WHERE ranked.final_rank = 1
  AND strategy_results.execution_status <> 'paper_settled'
UNION
SELECT DISTINCT strategies.id AS strategy_id
FROM strategies
JOIN orders ON orders.strategy_id = strategies.id
JOIN order_fills ON order_fills.order_id = orders.id
WHERE order_fills.status = 'confirmed'
  AND strategies.is_baseline = 0
  AND orders.remote_order_id IS NOT NULL
  AND orders.remote_order_id NOT LIKE 'paper-%'
  """ + market_clause + """
UNION
SELECT strategy_results.strategy_id
FROM strategy_results
JOIN strategies ON strategies.id = strategy_results.strategy_id
WHERE strategy_results.execution_status IN ('executed', 'fee_incomplete')
  AND strategies.is_baseline = 0
  """ + market_clause


_RESULT_COLUMNS = """
SELECT strategy_results.strategy_id,
       strategy_results.market_id,
       strategy_results.resolved_at,
       strategy_results.decision_hit,
       strategy_results.decision_return_per_share,
       strategy_results.execution_status,
       strategy_results.realized_pnl,
       strategy_results.executed_cost,
       strategies.mode,
       strategies.is_baseline,
       strategies.payload_json,
       COALESCE(strategies.decision_phase, research_runs.phase) AS phase,
       strategies.definition_lifecycle AS creation_lifecycle,
       strategy_definitions.lifecycle AS current_lifecycle,
       strategy_definitions.strategy_key,
       strategy_definitions.version AS strategy_version,
       markets.league
FROM strategy_results
JOIN strategies ON strategies.id = strategy_results.strategy_id
JOIN research_runs ON research_runs.id = strategies.research_id
JOIN markets ON markets.market_id = strategies.market_id
LEFT JOIN strategy_definitions
  ON strategy_definitions.id = strategies.strategy_definition_id
"""


def _paper_settled_ranked_sql() -> str:
    """Issue #296 fingerprint-variant dedup (read-side only).

    The #296 incident: after the quota incident the backfilled research
    rewrite changed input fingerprints, strategy ids gained
    ``-t24-<fingerprint>`` suffixes, order idempotency keys stopped
    colliding, and the same ``(market, phase)`` decision opportunity was
    paper-settled once per fingerprint variant (three waves: 9/5, 9/13,
    9/19 — e.g. market 4273050 carries two T24 settled variants that
    double-counted ~-7.61 PnL).

    Deterministic canonical rule: within every lineage group
    ``(market, phase, strategy_definition_id, mode, is_baseline)`` keep
    only the **earliest** ``paper_settled`` row (ORDER BY resolved_at,
    created_at, strategy_id) — the first settlement is the real one;
    re-settlements of a fingerprint sibling are reporting artifacts.

    P3 hardening (PR #301 review): ``resolved_at`` / ``created_at`` are
    TEXT timestamps whose stored formats have drifted across writers
    (``...Z`` suffix, ``+00:00`` offsets, fractional seconds — the live
    ledger carries all of them). Lexical string ordering is NOT
    chronology across those formats, so both rank keys are normalized
    through SQLite ``julianday()`` (which accepts ISO-8601 with ``T`` or
    space separators, optional timezone suffix/offset, and fractional
    seconds) before comparison; ``strategy_id`` remains the unique
    final tie-break so the ordering is a deterministic total order even
    for unparseable/NULL timestamps (``julianday`` NULL groups sort
    first under ASC).

    Legitimate multiplicity is never collapsed because the group key is
    the same lineage identity the phase projection uses: different
    strategy definitions (versions), different modes (A/B paper books),
    baselines, and different phases (T24 vs T2 multi-channel) each keep
    their own settled rows. Only fingerprint-suffix variants — same
    definition + mode + phase — collapse. Superseded-but-sole settled
    lineages (issue #92 R2) stay visible: a group with a single settled
    row keeps it regardless of ``strategies.status``.

    DB rows are never modified: duplicates stay in the ledger and are
    retrievable (marked ``duplicate: True``) via
    :func:`paper_duplicate_result_rows` for audit/diagnostics.
    """
    return """
WITH paper_settled AS (
    SELECT strategies.id AS strategy_id,
           strategies.created_at,
           ROW_NUMBER() OVER w AS settle_rank,
           FIRST_VALUE(strategies.id) OVER w AS canonical_strategy_id
    FROM strategy_results
    JOIN strategies ON strategies.id = strategy_results.strategy_id
    JOIN research_runs ON research_runs.id = strategies.research_id
    WHERE strategy_results.execution_status = 'paper_settled'
      AND strategies.is_baseline = 0
    WINDOW w AS (
        PARTITION BY strategies.market_id,
                     COALESCE(strategies.decision_phase,
                              research_runs.phase),
                     strategies.strategy_definition_id,
                     strategies.mode,
                     strategies.is_baseline
        ORDER BY julianday(strategy_results.resolved_at) ASC,
                 julianday(strategies.created_at) ASC,
                 strategies.id ASC
    )
)
"""


def _paper_ids_sql() -> str:
    """Paper attribution projection (issue #92 + #296): the canonical
    (earliest) ``paper_settled`` row per lineage group — fingerprint-variant
    siblings of the same definition/mode/phase (#296) are excluded from
    statistics but remain in the ledger, marked as duplicates via
    :func:`paper_duplicate_result_rows`."""
    return _paper_settled_ranked_sql() + """
SELECT strategy_id FROM paper_settled WHERE settle_rank = 1
"""


def paper_duplicate_result_rows(
    conn: Any, market_id: str | None = None
) -> tuple[dict[str, Any], ...]:
    """Issue #296 audit view: the fingerprint-variant ``paper_settled``
    rows excluded from canonical paper statistics, each annotated with
    ``duplicate: True`` (and ``duplicate_reason``) plus a
    ``duplicate_of_strategy_id`` link to the canonical (earliest) row of
    its lineage group, so diagnostic/detail output stays fully
    auditable against the untouched ledger without re-deriving the
    group by hand. Rows are ordered chronologically by the same
    ``julianday(resolved_at)`` normalization the canonical ranking uses
    (not by raw TEXT ordering). Read-only."""
    sql = (
        _paper_settled_ranked_sql()
        + "SELECT base.*, ps_noncanon.canonical_strategy_id"
        " AS duplicate_of_strategy_id\nFROM (\n"
        + _RESULT_COLUMNS
        + ") AS base\n"
        "JOIN paper_settled ps_noncanon\n"
        "  ON ps_noncanon.strategy_id = base.strategy_id"
        "\n AND ps_noncanon.settle_rank > 1\nWHERE 1=1"
    )
    params: tuple[Any, ...] = ()
    if market_id is not None:
        sql += " AND base.market_id = ?"
        params = (market_id,)
    sql += (
        " ORDER BY julianday(base.resolved_at), "
        "base.resolved_at, base.strategy_id"
    )
    rows = conn.execute(sql, params).fetchall()
    marked: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["duplicate"] = True
        item["duplicate_reason"] = (
            "issue296_fingerprint_variant_settlement: superseded by the "
            "earliest paper_settled row of the same "
            "(market, phase, definition, mode) lineage group"
        )
        marked.append(item)
    return tuple(marked)


SCOPE_PHASE = "phase"
SCOPE_FINAL = "final"
SCOPE_CASH = "cash"
# Issue #92: dedicated paper attribution scope — completely separate from
# SCOPE_CASH so promotion gate / evolution evidence / reporting real-cash
# semantics are unchanged (R2 review 5014229899).
SCOPE_PAPER = "paper"


def _lineage_sql(market_id: str | None) -> str:
    market_clause = (
        "WHERE strategies.market_id = ?" if market_id is not None else ""
    )
    return _CTE_LINEAGE.format(market_clause=market_clause)


def canonical_phase_strategy_ids(
    conn: Any, market_id: str | None = None
) -> tuple[str, ...]:
    """B1: last lineage per (market, phase, definition, mode)."""
    sql = _lineage_sql(market_id) + _PHASE_IDS_SQL
    rows = conn.execute(sql, () if market_id is None else (market_id,))
    return tuple(str(row[0]) for row in rows)


def canonical_final_strategy_ids(
    conn: Any,
    market_id: str | None = None,
    *,
    production_mode: str = PRODUCTION_MODE,
) -> tuple[str, ...]:
    """B2: one live-creation production decision per market."""
    sql = _lineage_sql(market_id) + _CTE_FINAL + _FINAL_IDS_SQL
    params: tuple[Any, ...] = (production_mode,)
    if market_id is not None:
        params = (market_id, production_mode)
    rows = conn.execute(sql, params)
    return tuple(str(row[0]) for row in rows)


def execution_attribution_strategy_ids(
    conn: Any,
    market_id: str | None = None,
    *,
    production_mode: str = PRODUCTION_MODE,
) -> tuple[str, ...]:
    """B3: final decisions plus every strategy that must keep cash
    attribution (confirmed fills or an executed/fee-incomplete result),
    superseded or not."""
    market_clause = (
        "AND strategies.market_id = ?" if market_id is not None else ""
    )
    sql = _lineage_sql(market_id) + _CTE_FINAL + _execution_ids_sql(
        market_clause
    )
    params: tuple[Any, ...] = (production_mode,)
    if market_id is not None:
        params = (market_id, production_mode, market_id, market_id)
    rows = conn.execute(sql, params)
    return tuple(str(row[0]) for row in rows)


def canonical_result_rows(
    conn: Any,
    *,
    scope: str,
    resolved_from: str | None = None,
    resolved_to: str | None = None,
    mode: str | None = None,
    league: str | None = None,
    strategy_key: str | None = None,
    strategy_version: str | None = None,
    production_mode: str = PRODUCTION_MODE,
) -> tuple[dict[str, Any], ...]:
    """Canonical ``strategy_results`` rows for statistics.

    The canonical projection is computed first (scope), then the analysis
    filters are applied to the selected rows. ``final``/``cash`` scopes
    bind to ``production_mode`` (P1-4); ``phase`` observations are
    per-mode and never mode-filtered.
    """
    ctes = _lineage_sql(None)
    if scope == SCOPE_PHASE:
        ids_sql = _PHASE_IDS_SQL + " AND is_baseline = 0"
    elif scope == SCOPE_FINAL:
        ctes += _CTE_FINAL
        ids_sql = _FINAL_IDS_SQL
    elif scope == SCOPE_CASH:
        ctes += _CTE_FINAL
        ids_sql = _execution_ids_sql("")
    elif scope == SCOPE_PAPER:
        # Issue #92 + #296: paper projection selects the canonical
        # (earliest) paper_settled id per lineage group — including
        # superseded paper lineages (a group with a sole settled row
        # keeps it) — while fingerprint-variant siblings of the same
        # (market, phase, definition, mode) group collapse to one
        # settled observation (#296); duplicates remain visible via
        # paper_duplicate_result_rows().
        ids_sql = _paper_ids_sql()
    else:
        raise ValueError(f"unknown canonical scope: {scope!r}")

    conditions = [f"strategy_results.strategy_id IN ({ids_sql})"]
    # only the final/cash scopes bind the production mode placeholder in
    # their CTE chain (mode = ?); phase and paper projections do not.
    params: list[Any] = (
        [production_mode] if scope in (SCOPE_FINAL, SCOPE_CASH) else []
    )
    if resolved_from is not None:
        conditions.append("strategy_results.resolved_at >= ?")
        params.append(resolved_from)
    if resolved_to is not None:
        conditions.append("strategy_results.resolved_at <= ?")
        params.append(resolved_to)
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

    sql = (
        ctes
        + _RESULT_COLUMNS
        + "WHERE "
        + " AND ".join(conditions)
        + " ORDER BY strategy_results.resolved_at, "
        "strategy_results.strategy_id"
    )
    rows = conn.execute(sql, tuple(params)).fetchall()
    return tuple(dict(row) for row in rows)


def settlement_strategy_rows(conn: Any, market_id: str) -> tuple[dict[str, Any], ...]:
    """Issue #82 settlement write-set for one market.

    Only materialize results for:

    1. the last lineage of every (phase, definition, mode, is_baseline)
       group — same selector as the canonical phase projection
       (baselines included; benchmark and production lineages each keep
       their own last row);
    2. plus any strategy with confirmed fills or an executed /
       fee-incomplete attribution, so superseded money is still settled.

    Deliberately NOT filtered by ``status != 'superseded'`` — that would
    drop the whole T24 phase evaluation.
    """
    sql = (
        _lineage_sql(market_id)
        + ", settlement AS (\n"
        + _PHASE_IDS_SQL
        + "\nUNION\n"
        + "SELECT DISTINCT strategies.id AS strategy_id\n"
        "FROM strategies\n"
        "JOIN orders ON orders.strategy_id = strategies.id\n"
        "JOIN order_fills ON order_fills.order_id = orders.id\n"
        "WHERE order_fills.status = 'confirmed'\n"
        "  AND strategies.market_id = ?\n"
        "UNION\n"
        "SELECT strategy_results.strategy_id\n"
        "FROM strategy_results\n"
        "JOIN strategies ON strategies.id = strategy_results.strategy_id\n"
        "WHERE strategy_results.execution_status IN "
        "('executed', 'fee_incomplete')\n"
        "  AND strategies.market_id = ?\n"
        ")\n"
        "SELECT strategies.id, strategies.payload_json,\n"
        "       strategies.payload_schema_version, research_runs.phase\n"
        "FROM strategies\n"
        "JOIN research_runs ON research_runs.id = strategies.research_id\n"
        "WHERE strategies.id IN (SELECT strategy_id FROM settlement)\n"
        "ORDER BY strategies.id"
    )
    rows = conn.execute(sql, (market_id, market_id, market_id)).fetchall()
    return tuple(dict(row) for row in rows)


def _decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def performance_summary(
    conn: Any, *, production_mode: str = PRODUCTION_MODE
) -> dict[str, Any]:
    """Machine-readable canonical statistics (``trader.py
    performance-summary --json``). This CLI — not raw ad-hoc
    ``COUNT(strategy_results)`` — is the quantitative entry point for
    daily-review / lessons-learned (issue #82)."""
    final_rows = canonical_result_rows(
        conn, scope=SCOPE_FINAL, production_mode=production_mode
    )
    phase_rows = canonical_result_rows(conn, scope=SCOPE_PHASE)
    cash_rows = canonical_result_rows(
        conn, scope=SCOPE_CASH, production_mode=production_mode
    )

    final_markets = {row["market_id"] for row in final_rows}
    # Issue #92 R2: paper attribution comes from the dedicated SCOPE_PAPER
    # projection — SCOPE_CASH stays real-only so promotion/evolution/report
    # semantics are unchanged.
    paper_rows_raw = canonical_result_rows(conn, scope=SCOPE_PAPER)
    paper_rows = [
        row
        for row in paper_rows_raw
        if row["execution_status"] == "paper_settled"
        and row["realized_pnl"] is not None
    ]
    # Issue #296: fingerprint-variant duplicate settlements excluded from
    # the canonical counts above stay auditable here (counts + excluded
    # PnL only — the ledger rows themselves are never modified).
    paper_duplicates = paper_duplicate_result_rows(conn)
    duplicate_excluded_pnl = sum(
        (
            _decimal(row["realized_pnl"])
            for row in paper_duplicates
            if row["realized_pnl"] is not None
        ),
        Decimal("0"),
    )
    by_phase: dict[str, int] = {}
    hits = 0
    cumulative = Decimal("0")
    for row in final_rows:
        by_phase[str(row["phase"])] = by_phase.get(str(row["phase"]), 0) + 1
        hits += int(bool(row["decision_hit"]))
        cumulative += _decimal(row["decision_return_per_share"])

    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in phase_rows:
        key = (
            str(row["strategy_key"] or "unknown"),
            str(row["strategy_version"] or "unknown"),
            str(row["creation_lifecycle"] or "unknown"),
            str(row["mode"]),
            str(row["phase"]),
            str(row["league"] or "unknown"),
        )
        group = groups.setdefault(
            key,
            {
                "sample_count": 0,
                "hit_count": 0,
                "decision_cumulative_return": Decimal("0"),
                "actual_executed_count": 0,
                "actual_realized_pnl": Decimal("0"),
                "fee_incomplete_count": 0,
            },
        )
        group["sample_count"] += 1
        group["hit_count"] += int(bool(row["decision_hit"]))
        group["decision_cumulative_return"] += _decimal(
            row["decision_return_per_share"]
        )
        if (
            row["execution_status"] == "executed"
            and row["realized_pnl"] is not None
        ):
            group["actual_executed_count"] += 1
            group["actual_realized_pnl"] += _decimal(row["realized_pnl"])
        if row["execution_status"] == "fee_incomplete":
            group["fee_incomplete_count"] += 1

    executed = [
        row
        for row in cash_rows
        if row["execution_status"] == "executed"
        and row["realized_pnl"] is not None
    ]
    return {
        "canonical": {
            "final_production_decision": {
                "sample_count": len(final_rows),
                "distinct_markets": len(final_markets),
                "hit_count": hits,
                "hit_rate": (
                    str(Decimal(hits) / Decimal(len(final_rows)))
                    if final_rows
                    else "0"
                ),
                "decision_cumulative_return": str(cumulative),
                "by_phase": by_phase,
            },
            "phase_observation_groups": [
                {
                    "strategy_key": key[0],
                    "strategy_version": key[1],
                    "creation_lifecycle": key[2],
                    "mode": key[3],
                    "phase": key[4],
                    "league": key[5],
                    "sample_count": group["sample_count"],
                    "hit_count": group["hit_count"],
                    "decision_hit_rate": str(
                        Decimal(group["hit_count"])
                        / Decimal(group["sample_count"])
                    ),
                    "decision_cumulative_return": str(
                        group["decision_cumulative_return"]
                    ),
                    "actual_executed_count": group["actual_executed_count"],
                    "actual_realized_pnl": str(group["actual_realized_pnl"]),
                    "fee_incomplete_count": group["fee_incomplete_count"],
                }
                for key, group in sorted(groups.items())
            ],
            "actual_cash": {
                "executed_count": len(executed),
                "realized_pnl": str(
                    sum(
                        (_decimal(row["realized_pnl"]) for row in executed),
                        Decimal("0"),
                    )
                ),
                "fee_incomplete_count": sum(
                    row["execution_status"] == "fee_incomplete"
                    for row in cash_rows
                ),
            },
            "paper_cash": {
                "settled_count": len(paper_rows),
                "executed_cost": str(
                    sum(
                        (
                            _decimal(row["executed_cost"])
                            for row in paper_rows
                            if row["executed_cost"] is not None
                        ),
                        Decimal("0"),
                    )
                ),
                "realized_pnl": str(
                    sum(
                        (_decimal(row["realized_pnl"]) for row in paper_rows),
                        Decimal("0"),
                    )
                ),
                "duplicate_settlements": {
                    "excluded_count": len(paper_duplicates),
                    "excluded_realized_pnl": str(duplicate_excluded_pnl),
                },
            },
        },
        "invariant": {
            "final_rows_equal_distinct_markets": len(final_rows)
            == len(final_markets)
        },
    }
