"""Issue #110 Phase B: Forecast / Shadow / Executed ledgers.

Three append-only ledgers (issue #110 §六):

- Forecast ledger — EVERY valid research forecast becomes a sample
  (p_raw / p_calibrated / provenance). R1 (PR #118 P0-4): the
  decision-time market benchmark q_mid — plus bid/ask/spread, the real
  snapshot timestamp and the decision-time ``selected_outcome`` — is
  FROZEN into the row at Market Join time. Settlement may only write
  the winning outcome and score fields; it can never inject or modify
  a market quote, so decision-time provenance of every benchmark used
  by Brier Skill / market-relative metrics is structural, not
  customary.
- Shadow ledger — every priceable candidate outcome at decision time
  (q_mid / bid / ask / entry cost / edges / counterfactual sizing and
  P&L). Solves decision→execution sample censoring without forcing
  economically meaningless exploration orders.
- Executed ledger — only candidates that truly passed the v2
  executable-edge + risk gates: planned vs actual fill, slippage,
  fee, realized P&L and edge realization.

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
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader.provenance import REPO_ROOT

DEFAULT_LEDGERS_PATH = REPO_ROOT / "data" / "strategy-v2" / "ledgers.db"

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
CREATE TABLE IF NOT EXISTS shadow_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lineage_key TEXT NOT NULL UNIQUE,
    market_id TEXT NOT NULL,
    decision_ts TEXT NOT NULL,
    snapshot_ts TEXT NOT NULL,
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
"""


def _as_dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _probs(mapping: Mapping[str, Any]) -> dict[str, str]:
    return {k: str(_as_dec(v)) for k, v in mapping.items()}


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
        row = self.conn.execute(
            "SELECT id FROM forecast_ledger WHERE lineage_key = ?",
            (lineage_key,),
        ).fetchone()
        if row is not None:
            return int(row["id"])
        cur = self.conn.execute(
            """
            INSERT INTO forecast_ledger
              (lineage_key, market_id, decision_ts, snapshot_ts,
               p_raw, p_calibrated, calibration_version, provenance,
               q_mid, best_bid, best_ask, spread, selected_outcome)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                market_id,
                decision_ts.isoformat(),
                snapshot_ts.isoformat(),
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

    # -- Shadow ledger --------------------------------------------------------

    def record_shadow(
        self,
        *,
        market_id: str,
        decision_ts: datetime,
        snapshot_ts: datetime,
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
        row = self.conn.execute(
            "SELECT id FROM shadow_ledger WHERE lineage_key = ?",
            (lineage_key,),
        ).fetchone()
        if row is not None:
            return int(row["id"])
        cur = self.conn.execute(
            """
            INSERT INTO shadow_ledger
              (lineage_key, market_id, decision_ts, snapshot_ts, outcome,
               q_mid, best_bid, best_ask, entry_cost, p_raw, p_trade,
               forecast_edge, net_edge, counterfactual_size,
               counterfactual_stake)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                market_id,
                decision_ts.isoformat(),
                snapshot_ts.isoformat(),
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

    def settle_shadow(self, *, shadow_id: int, winning_outcome: str) -> None:
        row = self.conn.execute(
            "SELECT settled_pnl, counterfactual_size, counterfactual_stake,"
            " outcome FROM shadow_ledger WHERE id = ?",
            (shadow_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown shadow_id={shadow_id}")
        if row["settled_pnl"] is not None:
            raise ValueError(
                f"shadow {shadow_id} already settled; double settlement "
                "fail-closed"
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
            "UPDATE shadow_ledger SET settled_pnl = ?, settled_at = ? "
            "WHERE id = ?",
            (str(pnl), datetime.now(UTC).isoformat(), shadow_id),
        )
        self.conn.commit()

    def shadow_records(self, **filters: Any) -> list[dict[str, Any]]:
        return self._records("shadow_ledger", filters)

    def unsettled_shadow_ids(self, market_id: str) -> list[int]:
        rows = self.conn.execute(
            "SELECT id FROM shadow_ledger WHERE market_id = ? "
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
        lineage_key: str,
        outcome: str,
        planned_entry_cost: Any,
        net_edge: Any,
        size: Any,
        fill_price: Any | None = None,
        fee: Any | None = None,
    ) -> int:
        row = self.conn.execute(
            "SELECT id FROM executed_ledger WHERE lineage_key = ?",
            (lineage_key,),
        ).fetchone()
        if row is not None:
            return int(row["id"])
        slippage = None
        if fill_price is not None:
            slippage = str(_as_dec(fill_price) - _as_dec(planned_entry_cost))
        cur = self.conn.execute(
            """
            INSERT INTO executed_ledger
              (lineage_key, market_id, decision_ts, snapshot_ts, outcome,
               planned_entry_cost, net_edge, size, fill_price, fee,
               slippage, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lineage_key,
                market_id,
                decision_ts.isoformat(),
                snapshot_ts.isoformat(),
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

    def _records(
        self, table: str, filters: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        if table not in {
            "forecast_ledger",
            "shadow_ledger",
            "executed_ledger",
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
        }
        for row in rows:
            record = dict(row)
            for field in json_fields:
                if record.get(field) is not None and isinstance(record[field], str):
                    record[field] = json.loads(record[field])
            out.append(record)
        return out
