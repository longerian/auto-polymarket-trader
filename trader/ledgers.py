"""Issue #110: Forecast / Counterfactual / paper-execution ledgers.

The strategy-v2 evaluation stack (issue #110 §六, R4 semantics):

- Forecast ledger — EVERY valid research forecast becomes a sample
  (p_raw / p_calibrated / provenance). R1 (PR #118 P0-4): the
  decision-time market benchmark q_mid — plus bid/ask/spread, the real
  snapshot timestamp and the decision-time ``selected_outcome`` — is
  FROZEN into the row at Market Join time. Settlement may only write
  the winning outcome and score fields; it can never inject or modify
  a market quote, so decision-time provenance of every benchmark used
  by Brier Skill / market-relative metrics is structural, not
  customary. R4: ``snapshot_id`` ties the frozen quotes to the exact
  persisted market snapshot row (identity, not a splice).
- Counterfactual ledger (R4 rename of "Shadow ledger") — every
  priceable candidate outcome at decision time (q_mid / bid / ask /
  entry cost / edges / counterfactual sizing and P&L). It is NOT a
  third execution strategy and never places orders: it is the full
  H/D/A opportunity data layer that keeps every outcome the papers
  did NOT choose, so min_edge / Kelly / blend-lambda can be replayed
  later without paper-only selection bias.
- Executed ledger — the v2 PAPER execution record (same-caliber
  fill/slippage/fee semantics as the v1 paper path): planned vs
  modeled fill, fee, realized P&L and edge realization.

Ledger-stack semantics (R4): the evaluation bookkeeping has four
layers — Forecast (100% of forecasts), Counterfactual (100% of H/D/A
opportunities), v1 Paper (baseline, in trader.db), v2 Paper
(challenger: canonical commitments in trader.db + this executed
ledger projection).

R1 (PR #118 P0-4) lineage/idempotency: every row carries a stable
``lineage_key`` (e.g. research_run_id + market [+ outcome]) with a
UNIQUE constraint; recording is an idempotent upsert, so scheduler
retries and crash replays can never duplicate samples.

Storage is an isolated SQLite file (default ``data/strategy-v2/
ledgers.db``) — separate from the v1 ``trader.db`` so v1.1.1
execution authority is untouched. No update/delete of sample rows is
possible through the public API except the explicit, idempotent
settlement functions.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader.provenance import REPO_ROOT
from trader.storage import StorageConflictError  # noqa: F401 — re-export

DEFAULT_LEDGERS_PATH = REPO_ROOT / "data" / "strategy-v2" / "ledgers.db"

#: Shadow clock epoch (#662): counting the live-gate shadow ledger
#: toward the n>=30 promotion gate starts at this instant (the #662
#: merge). Single source of truth — the cron report
#: (scripts/live_gate_shadow_report.py) and the dashboard shadow view
#: (trader/dashboard_shadow.py) both import it; rows decided before the
#: epoch are excluded from their cohorts and never deleted. Adjust here
#: (or pass the report's ``--epoch``) if the real merge date drifts —
#: the epoch is a labeling boundary, never a data rewrite.
SHADOW_CLOCK_EPOCH = "2026-12-11T00:00:00+00:00"

_ZERO = Decimal("0")
_ONE = Decimal("1")
OUTCOMES = ("home", "draw", "away")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS forecast_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lineage_key TEXT NOT NULL UNIQUE,
    market_id TEXT NOT NULL,
    decision_ts TEXT NOT NULL,
    snapshot_ts TEXT NOT NULL,
    snapshot_id INTEGER,
    p_raw TEXT NOT NULL,
    p_calibrated TEXT NOT NULL,
    calibration_version TEXT NOT NULL,
    provenance TEXT NOT NULL,
    q_mid TEXT NOT NULL,
    best_bid TEXT NOT NULL,
    best_ask TEXT NOT NULL,
    spread TEXT NOT NULL,
    selected_outcome TEXT,
    outcome TEXT,
    brier_score TEXT,
    log_loss TEXT,
    market_brier_score TEXT,
    market_log_loss TEXT,
    settled_at TEXT
);
CREATE TABLE IF NOT EXISTS counterfactual_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lineage_key TEXT NOT NULL UNIQUE,
    market_id TEXT NOT NULL,
    decision_ts TEXT NOT NULL,
    snapshot_ts TEXT NOT NULL,
    snapshot_id INTEGER,
    outcome TEXT NOT NULL,
    q_mid TEXT NOT NULL,
    best_bid TEXT NOT NULL,
    best_ask TEXT NOT NULL,
    entry_cost TEXT NOT NULL,
    p_raw TEXT NOT NULL,
    p_trade TEXT NOT NULL,
    forecast_edge TEXT NOT NULL,
    net_edge TEXT NOT NULL,
    counterfactual_size TEXT NOT NULL,
    counterfactual_stake TEXT NOT NULL,
    settled_pnl TEXT,
    settled_at TEXT
);
CREATE TABLE IF NOT EXISTS executed_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lineage_key TEXT NOT NULL UNIQUE,
    market_id TEXT NOT NULL,
    decision_ts TEXT NOT NULL,
    snapshot_ts TEXT NOT NULL,
    snapshot_id INTEGER,
    outcome TEXT NOT NULL,
    planned_entry_cost TEXT NOT NULL,
    net_edge TEXT NOT NULL,
    size TEXT NOT NULL,
    fill_price TEXT,
    fee TEXT,
    slippage TEXT,
    realized_pnl TEXT,
    edge_realized TEXT,
    settled_at TEXT,
    created_at TEXT NOT NULL
);
-- #658 first slice: the T-40~T-30 live-gate SHADOW ledger. Append-only,
-- lineage-idempotent bookkeeping of the live micro-decision bundles
-- (confirm / downgrade / abstain) — the module has NO execution path;
-- rows exist so the shadow phase can compare the live final call
-- against the T-2 final call on the same match (acceptance criterion:
-- shadow 账本与 T-2 终决账本同场对照可查). Same-match multi-timepoint
-- structure follows the T-2 bundle convention: lineage
-- "live:<fixture>:<attempt>" with an attempt ordinal per firing.
CREATE TABLE IF NOT EXISTS live_gate_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lineage_key TEXT NOT NULL UNIQUE,
    attempt INTEGER NOT NULL CHECK (attempt > 0),
    fixture_id TEXT NOT NULL,
    market_id TEXT,
    competition_id TEXT,
    kickoff_at TEXT NOT NULL,
    decided_at TEXT NOT NULL,
    baseline_at TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('confirm','downgrade','abstain')),
    reason TEXT NOT NULL,
    data_gaps_json TEXT NOT NULL,
    triggered_conditions_json TEXT NOT NULL,
    confidence_delta TEXT NOT NULL,
    executed_price_hint TEXT,
    delta_json TEXT NOT NULL,
    decision_source TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('shadow')),
    schema_version INTEGER NOT NULL,
    settled_outcome TEXT,
    settled_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_gate_fixture
    ON live_gate_ledger(fixture_id, kickoff_at);
CREATE INDEX IF NOT EXISTS idx_live_gate_market
    ON live_gate_ledger(market_id);
"""


def _as_dec(value: Any) -> Decimal:
    return Decimal(str(value))


#: #249 R4 P1-2: the COMPLETE legal lineage extension domain — a
#: settlement lineage is either the decision lineage itself or the
#: lineage plus exactly ONE outcome segment. Wildcards can never
#: appear because matching is by exact equality (SQL ``IN``), not
#: LIKE.
_OUTCOME_SUFFIXES: tuple[str, ...] = ("home", "draw", "away")


def _outcome_lineage_variants(lineage_key: str) -> list[str]:
    """Exact-match lineage variants for settled-id queries.

    #249 R4 P1-2: ``[base, base:home, base:draw, base:away]`` — an
    explicit enumeration instead of ``LIKE base || ':%'`` so that
    (a) arbitrarily deep descendants (``base:child:home``) are NOT
    absorbed and (b) ``%``/``_`` inside the lineage itself are NOT
    interpreted as SQL wildcards.
    """
    return [lineage_key] + [
        f"{lineage_key}:{suffix}" for suffix in _OUTCOME_SUFFIXES
    ]


def _probs(mapping: Mapping[str, Any]) -> dict[str, str]:
    return {k: str(_as_dec(v)) for k, v in mapping.items()}


def _verify_immutable(
    table: str,
    lineage_key: str,
    expected: Mapping[str, Any],
    conn: sqlite3.Connection,
) -> int:
    """R2 (PR #118 P0-4): insert-or-verify on lineage_key collisions.

    Same lineage_key MUST carry the same immutable semantics. Every
    semantic field is compared field-by-field (Decimals numerically,
    JSON mappings after Decimal normalization, provenance by
    canonical key-sorted JSON); ANY divergence fails closed with
    ``StorageConflictError`` instead of silently returning the old
    id — aligned with the canonical trader.db insert-or-verify
    contract (issue #80 R1).
    """
    row = conn.execute(
        f"SELECT * FROM {table} WHERE lineage_key = ?", (lineage_key,)
    ).fetchone()
    if row is None:
        return 0
    json_fields = {
        "p_raw", "p_calibrated", "provenance", "q_mid", "best_bid",
        "best_ask", "spread", "p_trade",
    }
    for column, value in expected.items():
        stored = row[column]
        if column in json_fields:
            if column == "provenance":
                same = stored == json.dumps(dict(value), sort_keys=True)
            else:
                try:
                    stored_map = json.loads(stored) if stored else None
                except (TypeError, json.JSONDecodeError):
                    stored_map = None
                same = (
                    isinstance(stored_map, dict)
                    and set(stored_map) == set(value)
                    and all(
                        _as_dec(stored_map[k]) == _as_dec(value[k])
                        for k in value
                    )
                )
        elif isinstance(value, Decimal) or column in {
            "entry_cost", "forecast_edge", "net_edge",
            "counterfactual_size", "counterfactual_stake",
            "planned_entry_cost", "size", "fill_price", "fee",
        }:
            try:
                same = (
                    (stored is None and value is None)
                    or (
                        stored is not None
                        and value is not None
                        and _as_dec(stored) == _as_dec(value)
                    )
                )
            except Exception:  # noqa: BLE001 — non-numeric drift
                same = False
        else:
            same = stored == value
        if not same:
            raise StorageConflictError(
                f"{table}.lineage_key={lineage_key!r} already exists "
                f"with different content (field {column!r}: stored="
                f"{stored!r} retry={value!r}) — same lineage must carry "
                "the same immutable semantics (R2 P0-4, fail-closed)"
            )
    return int(row["id"])


def _brier(probs: Mapping[str, Any], winning: str) -> Decimal:
    total = _ZERO
    for outcome in OUTCOMES:
        actual = _ONE if outcome == winning else _ZERO
        total += (_as_dec(probs[outcome]) - actual) ** 2
    return total


def _log_loss(probs: Mapping[str, Any], winning: str) -> Decimal:
    p = max(_as_dec(probs[winning]), Decimal("1e-12"))
    return -Decimal(str(p.ln()))


class LedgerStore:
    """Append-only, lineage-idempotent store for the three v2 ledgers."""

    def __init__(self, path: str | Path = DEFAULT_LEDGERS_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    # -- Forecast ledger ----------------------------------------------------

    def record_forecast(
        self,
        *,
        market_id: str,
        decision_ts: datetime,
        snapshot_ts: datetime,
        snapshot_id: int | None,
        lineage_key: str,
        p_raw: Mapping[str, Any],
        p_calibrated: Mapping[str, Any],
        calibration_version: str,
        provenance: Mapping[str, Any],
        q_mid: Mapping[str, Any],
        best_bid: Mapping[str, Any],
        best_ask: Mapping[str, Any],
        spread: Mapping[str, Any],
        selected_outcome: str | None = None,
    ) -> int:
        """Freeze one decision-time forecast sample (idempotent upsert).

        R1 (PR #118 P0-4): ``q_mid``/bid/ask/spread are REQUIRED join-
        time arguments — the market benchmark must already be frozen
        when the row is written, never injected at settlement.
        """
        row_id = _verify_immutable(
            "forecast_ledger",
            lineage_key,
            {
                "market_id": market_id,
                "decision_ts": decision_ts.isoformat(),
                "snapshot_ts": snapshot_ts.isoformat(),
                "snapshot_id": snapshot_id,
                "p_raw": _probs(p_raw),
                "p_calibrated": _probs(p_calibrated),
                "calibration_version": calibration_version,
                "provenance": dict(provenance),
                "q_mid": _probs(q_mid),
                "best_bid": _probs(best_bid),
                "best_ask": _probs(best_ask),
                "spread": _probs(spread),
                "selected_outcome": selected_outcome,
            },
            self.conn,
        )
        if row_id:
            return row_id
        cur = self.conn.execute(
            """
            INSERT INTO forecast_ledger
              (lineage_key, market_id, decision_ts, snapshot_ts,
               snapshot_id,
               p_raw, p_calibrated, calibration_version, provenance,
               q_mid, best_bid, best_ask, spread, selected_outcome)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                market_id,
                decision_ts.isoformat(),
                snapshot_ts.isoformat(),
                snapshot_id,
                json.dumps(_probs(p_raw)),
                json.dumps(_probs(p_calibrated)),
                calibration_version,
                json.dumps(dict(provenance), sort_keys=True),
                json.dumps(_probs(q_mid)),
                json.dumps(_probs(best_bid)),
                json.dumps(_probs(best_ask)),
                json.dumps(_probs(spread)),
                selected_outcome,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def settle_forecast(
        self,
        *,
        forecast_id: int,
        winning_outcome: str,
    ) -> None:
        """Backfill ONLY the outcome + score fields (idempotent-guarded).

        R1 (PR #118 P0-4): settlement accepts no market data at all.
        Every q field was frozen at Market Join time and is structurally
        immutable here.
        """
        row = self.conn.execute(
            "SELECT outcome, p_calibrated, q_mid FROM forecast_ledger"
            " WHERE id = ?",
            (forecast_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown forecast_id={forecast_id}")
        if row["outcome"] is not None:
            raise ValueError(
                f"forecast {forecast_id} already settled to "
                f"{row['outcome']}; double settlement fail-closed"
            )
        p_cal = json.loads(row["p_calibrated"])
        q_mid = json.loads(row["q_mid"])
        market_brier = _brier(q_mid, winning_outcome)
        market_ll = _log_loss(q_mid, winning_outcome)
        self.conn.execute(
            """
            UPDATE forecast_ledger SET
              outcome = ?, brier_score = ?, log_loss = ?,
              market_brier_score = ?, market_log_loss = ?, settled_at = ?
            WHERE id = ?
            """,
            (
                winning_outcome,
                str(_brier(p_cal, winning_outcome)),
                str(_log_loss(p_cal, winning_outcome)),
                str(market_brier),
                str(market_ll),
                datetime.now(UTC).isoformat(),
                forecast_id,
            ),
        )
        self.conn.commit()

    def forecast_records(self, **filters: Any) -> list[dict[str, Any]]:
        return self._records("forecast_ledger", filters)

    # -- Counterfactual ledger ------------------------------------------------

    def record_counterfactual(
        self,
        *,
        market_id: str,
        decision_ts: datetime,
        snapshot_ts: datetime,
        snapshot_id: int | None,
        lineage_key: str,
        outcome: str,
        q_mid: Mapping[str, Any],
        best_bid: Mapping[str, Any],
        best_ask: Mapping[str, Any],
        entry_cost: Any,
        p_raw: Mapping[str, Any],
        p_trade: Mapping[str, Any],
        forecast_edge: Any,
        net_edge: Any,
        counterfactual_size: Any,
        counterfactual_stake: Any,
    ) -> int:
        row_id = _verify_immutable(
            "counterfactual_ledger",
            lineage_key,
            {
                "market_id": market_id,
                "decision_ts": decision_ts.isoformat(),
                "snapshot_ts": snapshot_ts.isoformat(),
                "snapshot_id": snapshot_id,
                "outcome": outcome,
                "q_mid": _probs(q_mid),
                "best_bid": _probs(best_bid),
                "best_ask": _probs(best_ask),
                "entry_cost": entry_cost,
                "p_raw": _probs(p_raw),
                "p_trade": _probs(p_trade),
                "forecast_edge": forecast_edge,
                "net_edge": net_edge,
                "counterfactual_size": counterfactual_size,
                "counterfactual_stake": counterfactual_stake,
            },
            self.conn,
        )
        if row_id:
            return row_id
        cur = self.conn.execute(
            """
            INSERT INTO counterfactual_ledger
              (lineage_key, market_id, decision_ts, snapshot_ts,
               snapshot_id, outcome,
               q_mid, best_bid, best_ask, entry_cost, p_raw, p_trade,
               forecast_edge, net_edge, counterfactual_size,
               counterfactual_stake)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                market_id,
                decision_ts.isoformat(),
                snapshot_ts.isoformat(),
                snapshot_id,
                outcome,
                json.dumps(_probs(q_mid)),
                json.dumps(_probs(best_bid)),
                json.dumps(_probs(best_ask)),
                str(_as_dec(entry_cost)),
                json.dumps(_probs(p_raw)),
                json.dumps(_probs(p_trade)),
                str(_as_dec(forecast_edge)),
                str(_as_dec(net_edge)),
                str(_as_dec(counterfactual_size)),
                str(_as_dec(counterfactual_stake)),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def settle_counterfactual(
        self, *, counterfactual_id: int, winning_outcome: str
    ) -> None:
        row = self.conn.execute(
            "SELECT settled_pnl, counterfactual_size,"
            " counterfactual_stake, outcome"
            " FROM counterfactual_ledger WHERE id = ?",
            (counterfactual_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown counterfactual_id={counterfactual_id}")
        if row["settled_pnl"] is not None:
            raise ValueError(
                f"counterfactual {counterfactual_id} already "
                "settled; double settlement fail-closed"
            )
        size = _as_dec(row["counterfactual_size"])
        stake = _as_dec(row["counterfactual_stake"])
        if size <= _ZERO:
            pnl = _ZERO
        elif row["outcome"] == winning_outcome:
            pnl = size - stake
        else:
            pnl = -stake
        self.conn.execute(
            "UPDATE counterfactual_ledger SET settled_pnl = ?, settled_at = ? "
            "WHERE id = ?",
            (str(pnl), datetime.now(UTC).isoformat(), counterfactual_id),
        )
        self.conn.commit()

    def counterfactual_records(self, **filters: Any) -> list[dict[str, Any]]:
        return self._records("counterfactual_ledger", filters)

    def unsettled_counterfactual_ids(self, market_id: str) -> list[int]:
        rows = self.conn.execute(
            "SELECT id FROM counterfactual_ledger WHERE market_id = ? "
            "AND settled_pnl IS NULL ORDER BY id",
            (market_id,),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    # -- Executed ledger ------------------------------------------------------

    def record_executed(
        self,
        *,
        market_id: str,
        decision_ts: datetime,
        snapshot_ts: datetime,
        snapshot_id: int | None,
        lineage_key: str,
        outcome: str,
        planned_entry_cost: Any,
        net_edge: Any,
        size: Any,
        fill_price: Any | None = None,
        fee: Any | None = None,
    ) -> int:
        row_id = _verify_immutable(
            "executed_ledger",
            lineage_key,
            {
                "market_id": market_id,
                "decision_ts": decision_ts.isoformat(),
                "snapshot_ts": snapshot_ts.isoformat(),
                "snapshot_id": snapshot_id,
                "outcome": outcome,
                "planned_entry_cost": planned_entry_cost,
                "net_edge": net_edge,
                "size": size,
                "fill_price": fill_price,
                "fee": fee,
            },
            self.conn,
        )
        if row_id:
            return row_id
        slippage = None
        if fill_price is not None:
            slippage = str(_as_dec(fill_price) - _as_dec(planned_entry_cost))
        cur = self.conn.execute(
            """
            INSERT INTO executed_ledger
              (lineage_key, market_id, decision_ts, snapshot_ts,
               snapshot_id, outcome,
               planned_entry_cost, net_edge, size, fill_price, fee,
               slippage, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                market_id,
                decision_ts.isoformat(),
                snapshot_ts.isoformat(),
                snapshot_id,
                outcome,
                str(_as_dec(planned_entry_cost)),
                str(_as_dec(net_edge)),
                str(_as_dec(size)),
                None if fill_price is None else str(_as_dec(fill_price)),
                None if fee is None else str(_as_dec(fee)),
                slippage,
                datetime.now(UTC).isoformat(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def settle_executed(
        self,
        *,
        executed_id: int,
        winning_outcome: str,
        realized_pnl: Any,
    ) -> None:
        row = self.conn.execute(
            "SELECT realized_pnl, size FROM executed_ledger WHERE id = ?",
            (executed_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown executed_id={executed_id}")
        if row["realized_pnl"] is not None:
            raise ValueError(
                f"executed {executed_id} already settled; double settlement "
                "fail-closed"
            )
        pnl = _as_dec(realized_pnl)
        size = _as_dec(row["size"])
        edge_realized = pnl / size if size > _ZERO else _ZERO
        self.conn.execute(
            "UPDATE executed_ledger SET realized_pnl = ?, edge_realized = ?,"
            " settled_at = ? WHERE id = ?",
            (
                str(pnl),
                str(edge_realized),
                datetime.now(UTC).isoformat(),
                executed_id,
            ),
        )
        self.conn.commit()

    def executed_records(self, **filters: Any) -> list[dict[str, Any]]:
        return self._records("executed_ledger", filters)

    # -- Live-gate shadow ledger (#658) ----------------------------------

    def next_live_gate_attempt(
        self, *, fixture_id: str, decided_at: str
    ) -> int:
        """First free-or-idempotent live-gate attempt ordinal.

        Mirrors the T-2 bundle convention (#284 P2-3): the same fixture
        may legitimately fire more than once inside the T-40~T-30 window
        (a */10 cron sees 1-2 ticks) — every occurrence leaves its OWN
        row; an idempotent retry of the SAME occurrence (same
        ``decided_at``) reuses its attempt so insert-or-verify republishes
        identical bytes instead of duplicating the sample.
        """
        row = self.conn.execute(
            "SELECT attempt FROM live_gate_ledger "
            "WHERE fixture_id = ? AND decided_at = ?",
            (fixture_id, decided_at),
        ).fetchone()
        if row is not None:
            return int(row["attempt"])
        latest = self.conn.execute(
            "SELECT MAX(attempt) FROM live_gate_ledger WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()
        return int(latest[0]) + 1 if latest and latest[0] is not None else 1

    def record_live_gate(
        self,
        *,
        lineage_key: str,
        attempt: int,
        fixture_id: str,
        kickoff_at: str,
        decided_at: str,
        baseline_at: str,
        action: str,
        reason: str,
        data_gaps: Sequence[str],
        triggered_conditions: Sequence[Mapping[str, Any]],
        confidence_delta: Any,
        delta: Mapping[str, Any],
        decision_source: str,
        schema_version: int,
        executed_price_hint: Any | None = None,
        market_id: str | None = None,
        competition_id: str | None = None,
        mode: str = "shadow",
    ) -> int:
        """Freeze one live-gate shadow decision bundle (idempotent upsert).

        Bookkeeping only — no order path exists anywhere in the live
        gate; the row's ``market_id`` (nullable until the decision-chain
        wiring PR binds the Polymarket market) is what the shadow-phase
        comparison joins the T-2 final ledger on.
        """
        data_gaps_json = json.dumps(list(data_gaps), sort_keys=True)
        triggered_json = json.dumps(
            [dict(item) for item in triggered_conditions], sort_keys=True
        )
        delta_json = json.dumps(dict(delta), sort_keys=True)
        row_id = _verify_immutable(
            "live_gate_ledger",
            lineage_key,
            {
                "attempt": attempt,
                "fixture_id": fixture_id,
                "market_id": market_id,
                "competition_id": competition_id,
                "kickoff_at": kickoff_at,
                "decided_at": decided_at,
                "baseline_at": baseline_at,
                "action": action,
                "reason": reason,
                "data_gaps_json": data_gaps_json,
                "triggered_conditions_json": triggered_json,
                "confidence_delta": str(_as_dec(confidence_delta)),
                "executed_price_hint": executed_price_hint,
                "delta_json": delta_json,
                "decision_source": decision_source,
                "mode": mode,
                "schema_version": schema_version,
                "settled_outcome": None,
                "settled_at": None,
            },
            self.conn,
        )
        if row_id:
            return row_id
        cur = self.conn.execute(
            """
            INSERT INTO live_gate_ledger
              (lineage_key, attempt, fixture_id, market_id, competition_id,
               kickoff_at, decided_at, baseline_at, action, reason,
               data_gaps_json, triggered_conditions_json, confidence_delta,
               executed_price_hint, delta_json, decision_source, mode,
               schema_version, settled_outcome, settled_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                attempt,
                fixture_id,
                market_id,
                competition_id,
                kickoff_at,
                decided_at,
                baseline_at,
                action,
                reason,
                data_gaps_json,
                triggered_json,
                str(_as_dec(confidence_delta)),
                None
                if executed_price_hint is None
                else str(_as_dec(executed_price_hint)),
                delta_json,
                decision_source,
                mode,
                schema_version,
                None,
                None,
                datetime.now(UTC).isoformat(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def settle_live_gate(
        self, *, live_gate_id: int, winning_outcome: str
    ) -> None:
        """Backfill the settled outcome (idempotent-guarded, like every
        other ledger). Shadow-phase accuracy comparison of the live final
        call vs the T-2 final call reads this; settlement wiring into the
        daily pipeline is deliberately NOT part of the #658 first slice."""
        row = self.conn.execute(
            "SELECT settled_outcome FROM live_gate_ledger WHERE id = ?",
            (live_gate_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown live_gate_id={live_gate_id}")
        if row["settled_outcome"] is not None:
            raise ValueError(
                f"live gate {live_gate_id} already settled to "
                f"{row['settled_outcome']}; double settlement fail-closed"
            )
        self.conn.execute(
            "UPDATE live_gate_ledger SET settled_outcome = ?, settled_at = ? "
            "WHERE id = ?",
            (
                winning_outcome,
                datetime.now(UTC).isoformat(),
                live_gate_id,
            ),
        )
        self.conn.commit()

    def live_gate_records(self, **filters: Any) -> list[dict[str, Any]]:
        return self._records("live_gate_ledger", filters)

    def unsettled_executed_ids(self, market_id: str) -> list[int]:
        rows = self.conn.execute(
            "SELECT id FROM executed_ledger WHERE market_id = ? "
            "AND realized_pnl IS NULL ORDER BY id",
            (market_id,),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    # -- shared -------------------------------------------------------------

    def unsettled_forecast_ids(self, market_id: str) -> list[int]:
        rows = self.conn.execute(
            "SELECT id FROM forecast_ledger WHERE market_id = ? "
            "AND outcome IS NULL ORDER BY id",
            (market_id,),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    # -- settled-id queries (#249 R2 P1-2) --------------------------------
    # The COMPLETE settled set per market, derived from ledger STATE
    # (not from a pre-settle diff). ``settle_v2_market`` builds its
    # settlement labels from these so a retried/partially-committed
    # settlement can never emit a label that omits ids committed by
    # an earlier round, and a fully-settled retry appends no second
    # (empty) label.

    def settled_forecast_ids(
        self, market_id: str, *, lineage_key: str | None = None
    ) -> list[int]:
        """#249 R3 P1-2: optional exact-``lineage_key`` filter — a
        settlement label for one bundle (one lineage) must never
        absorb ids recorded by a DIFFERENT lineage of the same
        market. ``None`` keeps the legacy market-wide query."""
        sql = (
            "SELECT id FROM forecast_ledger WHERE market_id = ? "
            "AND outcome IS NOT NULL"
        )
        params: list[Any] = [market_id]
        if lineage_key is not None:
            sql += " AND lineage_key = ?"
            params.append(lineage_key)
        sql += " ORDER BY id"
        return [int(r["id"]) for r in self.conn.execute(sql, params)]

    def settled_counterfactual_ids(
        self, market_id: str, *, lineage_key: str | None = None
    ) -> list[int]:
        """#249 R3 P1-2: counterfactual rows extend the decision
        lineage with the counterfactual outcome
        (``<run>:<market>:<outcome>``), so the lineage filter is
        "equal OR outcome-suffixed" — same as executed.

        #249 R4 P1-2: the suffix match is an EXACT enumeration of
        the outcome domain (home/draw/away), never a ``LIKE
        lineage || ':%'`` prefix — a prefix pattern would swallow
        arbitrarily deep descendants (``base:child:home``) and turn
        ``%``/``_`` inside the lineage itself into SQL wildcards.
        """
        sql = (
            "SELECT id FROM counterfactual_ledger WHERE market_id = ? "
            "AND settled_pnl IS NOT NULL"
        )
        params: list[Any] = [market_id]
        if lineage_key is not None:
            sql += (
                " AND lineage_key IN (?, ?, ?, ?)"
            )
            params.extend(_outcome_lineage_variants(lineage_key))
        sql += " ORDER BY id"
        return [int(r["id"]) for r in self.conn.execute(sql, params)]

    def settled_executed_ids(
        self, market_id: str, *, lineage_key: str | None = None
    ) -> list[int]:
        """#249 R3 P1-2: executed rows extend the decision lineage
        with the selected outcome (``<run>:<market>:<outcome>``), so
        the lineage filter is "equal OR outcome-suffixed" — never a
        bare prefix that could capture another market's lineage.

        #249 R4 P1-2: exact enumeration of the outcome domain
        (``base``, ``base:home``, ``base:draw``, ``base:away``) via
        ``IN`` — no LIKE, so no wildcard injection and no
        arbitrary-depth descendant absorption.
        """
        sql = (
            "SELECT id FROM executed_ledger WHERE market_id = ? "
            "AND realized_pnl IS NOT NULL"
        )
        params: list[Any] = [market_id]
        if lineage_key is not None:
            sql += (
                " AND lineage_key IN (?, ?, ?, ?)"
            )
            params.extend(_outcome_lineage_variants(lineage_key))
        sql += " ORDER BY id"
        return [int(r["id"]) for r in self.conn.execute(sql, params)]

    def _records(
        self, table: str, filters: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        if table not in {
            "forecast_ledger",
            "counterfactual_ledger",
            "executed_ledger",
            "live_gate_ledger",
        }:
            raise ValueError(f"unknown ledger table {table}")
        where: list[str] = []
        params: list[Any] = []
        for key, value in filters.items():
            where.append(f"{key} = ?")
            params.append(value)
        sql = f"SELECT * FROM {table}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id"
        rows = self.conn.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        json_fields = {
            "p_raw", "p_calibrated", "provenance", "q_mid", "best_bid",
            "best_ask", "spread", "p_trade",
            "data_gaps_json", "triggered_conditions_json", "delta_json",
        }
        for row in rows:
            record = dict(row)
            for field in json_fields:
                if record.get(field) is not None and isinstance(record[field], str):
                    record[field] = json.loads(record[field])
            out.append(record)
        return out
