"""Read-only generic shadow-experiment views for the dashboard (#664).

Issue #664 display layer. The first beneficiary is the #658 live gate,
but NOTHING here is keyed on it: every row of the
``live_gate_ledger`` shadow-decision table is projected into a generic
decision record

    {experiment_key, arm, decision_point, fixture_id, market_id,
     kickoff_at, decided_at, attempt, action, reason, data_gaps,
     triggered_conditions, source, mode, settled_outcome, created_at}

where ``experiment_key`` / ``decision_point`` are derived from the
lineage convention ``<point>:<fixture>:<attempt>`` (first segment). A
future shadow experiment that writes isomorphic rows under its own
lineage prefix appears on the page automatically — no schema, code, or
page change (the generality test does exactly this with a made-up
second prefix).

Comparison caliber (shadow 假设盈亏 vs 主臂 T-2 实际) mirrors
``scripts/live_gate_shadow_report.py`` — the cron report stays the
canonical promotion artifact; this module recomputes the same
deterministic numbers live so the page never serves a stale file:

- per share of the T-2 selection (USDC/share), never cash P&L;
- ``abstain`` rows are excluded from P&L cohorts (system failure);
- stake factor = clamp(1 + confidence_delta, 0, 1);
- the same shadow-clock cut: final calls decided before
  :data:`trader.ledgers.SHADOW_CLOCK_EPOCH` (single source, shared
  with the cron report) never enter ``progress.n`` or the comparison
  cohort — the report's ``pre_epoch`` rows.

Read-only red line: the ledgers connection opens ``mode=ro`` with
``PRAGMA query_only = ON``; the trader connection is the dashboard's
already read-only one. No method here writes anything.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from trader.dashboard_read import _timestamp
from trader.football.timeutil import canonical_utc, to_utc
from trader.ledgers import SHADOW_CLOCK_EPOCH

#: Display normalization from the raw lineage prefix to the canonical
#: experiment/decision-point key. "live" is the #658 lineage convention
#: (``live:<fixture>:<attempt>``); "livegate" is the frozen lifecycle
#: stage slot key (#664). Unknown prefixes pass through UNCHANGED — a
#: second experiment needs no registration here.
_KEY_ALIASES = {"live": "livegate"}

#: The framework-wide minimum-sample gate every shadow experiment is
#: promoted against (same 30 used by the dashboard's existing "样本
#: <30，仅观察" copy); progress is reported as n/target.
PROGRESS_TARGET = 30

#: Cap on recent-decision rows per request (bounded like every other
#: dashboard endpoint).
MAX_DECISION_ROWS = 200

_ACTIONS = ("confirm", "downgrade", "abstain")


def _as_dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _stake_factor(action: str, confidence_delta: Any) -> Decimal:
    """Same clamp as the shadow report: abstain exits, else 1+delta."""
    if action == "abstain":
        return Decimal("0")
    delta = _as_dec(confidence_delta)
    if delta is None:
        delta = Decimal("0")
    factor = Decimal("1") + delta
    if factor < Decimal("0"):
        return Decimal("0")
    if factor > Decimal("1"):
        return Decimal("1")
    return factor


#: Parsed shadow-clock boundary (single source:
#: :data:`trader.ledgers.SHADOW_CLOCK_EPOCH`, shared with the cron
#: report) — final calls decided before the epoch are the report's
#: ``pre_epoch`` rows: visible in the display aggregates, never
#: counted toward the promotion cohort.
_SHADOW_EPOCH_AT = to_utc(canonical_utc(SHADOW_CLOCK_EPOCH))


def _pre_epoch(decided_at: Any) -> bool:
    """True when a final call predates the shadow-clock epoch. Missing
    or unparseable instants fail closed (excluded, never counted)."""
    if not decided_at:
        return True
    try:
        return to_utc(canonical_utc(str(decided_at))) < _SHADOW_EPOCH_AT
    except (TypeError, ValueError):
        return True


class ShadowDashboardStore:
    """Read-only accessor for the shadow-experiment decision ledger."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        trader_conn: sqlite3.Connection | None = None,
    ):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self.trader_conn = trader_conn

    @classmethod
    def open(
        cls, path: Path, *, trader_conn: sqlite3.Connection | None = None
    ) -> "ShadowDashboardStore":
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
        conn.execute("PRAGMA busy_timeout = 5000")
        return cls(conn, trader_conn=trader_conn)

    def __enter__(self) -> "ShadowDashboardStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    # -- raw rows -----------------------------------------------------------

    def _table_exists(self) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' "
            "AND name = 'live_gate_ledger'"
        ).fetchone()
        return row is not None

    def _rows(
        self,
        *,
        experiment: str | None = None,
        decision_point: str | None = None,
        fixture_id: str | None = None,
        market_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """All generic decision records, id ascending.

        experiment / decision_point filters accept EITHER the raw
        lineage prefix or the aliased canonical key, so callers never
        need to know the alias table.
        """
        if not self._table_exists():
            return []
        rows = self.conn.execute(
            "SELECT * FROM live_gate_ledger ORDER BY id"
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            record = self._decision_record(row)
            if not _key_matches(
                experiment, record["experiment_key"]
            ):
                continue
            if not _key_matches(
                decision_point, record["decision_point"]
            ):
                continue
            if fixture_id is not None and record["fixture_id"] != fixture_id:
                continue
            if market_id is not None and record["market_id"] != market_id:
                continue
            out.append(record)
        return out

    @staticmethod
    def _decision_record(row: sqlite3.Row) -> dict[str, Any]:
        lineage = str(row["lineage_key"] or "")
        prefix = lineage.split(":", 1)[0] or "unknown"
        key = _KEY_ALIASES.get(prefix, prefix)
        data_gaps = _json_list(row["data_gaps_json"])
        triggered = _json_list(row["triggered_conditions_json"])
        mode = str(row["mode"] or "shadow")
        return {
            # generic shadow-experiment contract (#664)
            "experiment_key": key,
            "arm": mode,
            "decision_point": key,
            "fixture_id": row["fixture_id"],
            "market_id": row["market_id"],
            "kickoff_at": row["kickoff_at"],
            "decided_at": row["decided_at"],
            "attempt": int(row["attempt"]),
            "action": row["action"],
            "reason": row["reason"],
            "data_gaps": data_gaps,
            "triggered_conditions": [
                item for item in triggered if isinstance(item, dict)
            ],
            "confidence_delta": row["confidence_delta"],
            "source": row["decision_source"],
            "mode": mode,
            "settled_outcome": row["settled_outcome"],
            "created_at": row["created_at"],
            # the main-arm binding frozen at decision time — the
            # comparison prefers this exact strategy (report caliber)
            "t2_revision_strategy_id": _t2_revision_strategy_id(
                row["delta_json"]
            ),
        }

    # -- comparison (main arm T-2) -------------------------------------------

    def _t2_index(self, market_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        """One query: the main arm's T-2 result rows per market (newest
        strategy first), mirroring ``_t2_result_for`` in
        scripts/live_gate_shadow_report.py. The per-decision preferred
        strategy (the frozen ``t2_revision`` binding) is applied by
        :meth:`_comparison_for`."""
        index: dict[str, list[dict[str, Any]]] = {}
        unique = sorted({m for m in market_ids if m})
        if not unique or self.trader_conn is None:
            return index
        placeholders = ", ".join("?" for _ in unique)
        try:
            rows = self.trader_conn.execute(
                f"""
                SELECT sr.strategy_id, sr.market_id, sr.winning_outcome,
                       sr.decision_hit, sr.decision_return_per_share,
                       sr.execution_status, sr.realized_pnl,
                       s.created_at, s.payload_json AS strategy_payload
                FROM strategy_results sr
                JOIN strategies s ON s.id = sr.strategy_id
                WHERE sr.market_id IN ({placeholders})
                  AND s.decision_phase = 'T2'
                ORDER BY s.created_at DESC
                """,
                unique,
            ).fetchall()
        except sqlite3.Error:
            return index
        for row in rows:
            covered: str | None = None
            try:
                payload = json.loads(row["strategy_payload"] or "{}")
                outcomes = payload.get("covered_outcomes")
                if isinstance(outcomes, list) and outcomes:
                    covered = str(outcomes[0])
            except (TypeError, ValueError):
                covered = None
            index.setdefault(str(row["market_id"]), []).append(
                {
                    "strategy_id": str(row["strategy_id"]),
                    "winning_outcome": row["winning_outcome"],
                    "decision_hit": None
                    if row["decision_hit"] is None
                    else bool(row["decision_hit"]),
                    "return_per_share": row["decision_return_per_share"],
                    "execution_status": row["execution_status"],
                    "realized_pnl": row["realized_pnl"],
                    "covered_outcome": covered,
                }
            )
        return index

    def _comparison_for(
        self,
        record: dict[str, Any],
        t2_rows: list[dict[str, Any]] | None,
    ) -> dict[str, Any] | None:
        """Shadow-vs-main-arm per-share comparison for one decision."""
        if not t2_rows or not record.get("market_id"):
            return None
        preferred = record.get("t2_revision_strategy_id")
        chosen = t2_rows[0]
        if preferred:
            for row in t2_rows:
                if row["strategy_id"] == preferred:
                    chosen = row
                    break
        settled = record.get("settled_outcome") or chosen.get(
            "winning_outcome"
        )
        if not settled:
            # not_settled (report caliber): neither the ledger settlement
            # nor the T-2 winning outcome exists — excluded from every
            # cohort (unreachable today; guards future silent drift)
            return None
        entry: dict[str, Any] = {
            "t2_strategy_ids": [r["strategy_id"] for r in t2_rows],
            "t2_strategy_id": chosen["strategy_id"],
            "t2_covered_outcome": chosen.get("covered_outcome"),
            "t2_hit": chosen.get("decision_hit"),
            "t2_return_per_share": chosen.get("return_per_share"),
            "settled_outcome": settled,
        }
        t2_return = _as_dec(chosen.get("return_per_share"))
        if record.get("action") == "abstain" or t2_return is None:
            # abstain rows never enter P&L cohorts (report caliber)
            return entry
        factor = _stake_factor(
            str(record.get("action")), record.get("confidence_delta")
        )
        shadow_return = t2_return * factor
        entry["stake_factor"] = str(factor)
        entry["shadow_return_per_share"] = str(shadow_return)
        entry["incremental_per_share"] = str(shadow_return - t2_return)
        return entry

    # -- public payloads ------------------------------------------------------

    def shadow_experiments(
        self,
        now: datetime,
        *,
        experiment: str | None = None,
        decision_point: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List + aggregate view: one block per discovered experiment."""
        rows = self._rows(
            experiment=experiment, decision_point=decision_point
        )
        now_utc = now.astimezone(UTC)
        limit = max(1, min(limit, MAX_DECISION_ROWS))

        # final call per (experiment, fixture, kickoff) = max attempt
        final: dict[tuple[str, str, str], dict[str, Any]] = {}
        for record in rows:
            key = (
                record["experiment_key"],
                str(record["fixture_id"]),
                str(record["kickoff_at"]),
            )
            current = final.get(key)
            if current is None or record["attempt"] > current["attempt"]:
                final[key] = record

        t2_index = self._t2_index(
            [str(r.get("market_id")) for r in final.values()]
        )

        experiments: dict[str, dict[str, Any]] = {}
        for record in rows:
            key = record["experiment_key"]
            block = experiments.setdefault(
                key,
                {
                    "experiment_key": key,
                    "decision_point": record["decision_point"],
                    "decisions_total": 0,
                    "arms": {},
                    "by_source": {},
                    "latest_decided_at": None,
                    "final_by_action": {a: 0 for a in _ACTIONS},
                    "fixtures_n": 0,
                    "comparison": None,
                },
            )
            block["decisions_total"] += 1
            block["arms"][record["arm"]] = (
                block["arms"].get(record["arm"], 0) + 1
            )
            source = record["source"] or "unknown"
            block["by_source"][source] = block["by_source"].get(source, 0) + 1
            decided = record.get("decided_at") or ""
            if decided and (
                block["latest_decided_at"] is None
                or decided > block["latest_decided_at"]
            ):
                block["latest_decided_at"] = decided

        compared: dict[str, list[dict[str, Any]]] = {
            key: [] for key in experiments
        }
        for (_, _fid, _kick), record in sorted(final.items()):
            block = experiments.get(record["experiment_key"])
            if block is None:
                continue
            block["final_by_action"][str(record["action"])] = (
                block["final_by_action"].get(str(record["action"]), 0) + 1
            )
            block["fixtures_n"] += 1
            if _pre_epoch(record.get("decided_at")):
                # shadow clock (#662): pre-epoch final calls stay in the
                # display aggregates above but never count toward
                # progress.n / the comparison cohort (report pre_epoch)
                continue
            t2 = t2_index.get(str(record.get("market_id") or ""))
            comparison = self._comparison_for(record, t2)
            if comparison and "incremental_per_share" in comparison:
                compared[record["experiment_key"]].append(comparison)

        for key, block in experiments.items():
            block["progress"] = {
                "n": len(compared[key]),
                "target": PROGRESS_TARGET,
            }
            block["comparison"] = _comparison_summary(compared[key])

        total = len(rows)
        window = rows[
            max(0, offset) : max(0, offset) + limit
        ]
        decisions: list[dict[str, Any]] = []
        for record in reversed(window):
            item = dict(record)
            t2 = t2_index.get(str(record.get("market_id") or ""))
            comparison = self._comparison_for(record, t2)
            if comparison is not None:
                item["comparison"] = comparison
            decisions.append(item)

        return {
            "generated_at": _timestamp(now_utc),
            "available": True,
            "experiments": sorted(
                experiments.values(), key=lambda b: b["experiment_key"]
            ),
            "decisions": decisions,
            "decisions_total": total,
            "count": len(decisions),
            "total": total,
            "offset": max(0, offset),
            "limit": limit,
        }

    def shadow_fixture(self, fixture_id: str) -> dict[str, Any]:
        """All shadow decisions (every experiment, every attempt) for one
        fixture, plus the main-arm T-2 rows the comparison joins on."""
        rows = self._rows(fixture_id=fixture_id)
        if not rows:
            return {"found": False, "fixture_id": fixture_id}
        t2_index = self._t2_index(
            [str(r.get("market_id")) for r in rows]
        )
        decisions: list[dict[str, Any]] = []
        for record in sorted(
            rows,
            key=lambda r: (
                r["experiment_key"],
                r["kickoff_at"],
                r["attempt"],
            ),
        ):
            item = dict(record)
            comparison = self._comparison_for(
                record, t2_index.get(str(record.get("market_id") or ""))
            )
            if comparison is not None:
                item["comparison"] = comparison
            decisions.append(item)
        return {
            "found": True,
            "fixture_id": fixture_id,
            "decisions": decisions,
            "t2": t2_index,
        }

    def shadow_decisions_for_market(self, market_id: str) -> list[dict[str, Any]]:
        """Generic decision records bound to one market (lifecycle page)."""
        return self._rows(market_id=market_id)


def _t2_revision_strategy_id(delta_json: Any) -> str | None:
    """The main-arm strategy id frozen in the decision's delta bundle
    (``delta.t2_revision.strategy_id``) — preferred by the comparison."""
    delta = _json_dict(delta_json)
    revision = delta.get("t2_revision")
    if isinstance(revision, dict):
        value = revision.get("strategy_id")
        if isinstance(value, str) and value:
            return value
    return None


def _json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _unalias(key: str) -> str:
    """Inverse display normalization: canonical key -> raw prefix."""
    for prefix, canonical in _KEY_ALIASES.items():
        if key == canonical:
            return prefix
    return key


def _key_matches(filter_value: str | None, record_key: str) -> bool:
    """A key filter accepts either the aliased canonical key or the raw
    lineage prefix, so callers never need to know the alias table."""
    if filter_value is None:
        return True
    # record_key arrives ALIASED, so the filter must be normalized
    # through the alias table too (filter "live" -> records aliased to
    # "livegate") — otherwise an aliased experiment ignores its own
    # raw-prefix filter.
    return record_key in (
        filter_value,
        _unalias(filter_value),
        _KEY_ALIASES.get(filter_value, filter_value),
    )


def _json_list(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(str(raw))
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _comparison_summary(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not entries:
        return None
    on_hit = [e for e in entries if e.get("t2_hit") is True]
    on_miss = [e for e in entries if e.get("t2_hit") is not True]
    incremental_sum = _sum_of(entries, "incremental_per_share")
    return {
        "unit": "USDC per share of the main-arm T-2 selection",
        "compared_n": len(entries),
        "t2_sum": str(_sum_of(entries, "t2_return_per_share")),
        "shadow_sum": str(_sum_of(entries, "shadow_return_per_share")),
        "incremental_sum": str(incremental_sum),
        "incremental_mean": str(incremental_sum / len(entries)),
        "on_t2_hit": {
            "n": len(on_hit),
            "note": "downgrade cost on main-arm hits",
            "incremental_sum": str(_sum_of(on_hit, "incremental_per_share")),
        },
        "on_t2_miss": {
            "n": len(on_miss),
            "note": "avoided loss on main-arm misses",
            "incremental_sum": str(_sum_of(on_miss, "incremental_per_share")),
        },
    }


def _sum_of(entries: list[dict[str, Any]], key: str) -> Decimal:
    # NB: Decimal("0.00") is FALSY — never use `or` on parsed decimals
    # here or legitimate zero increments lose their scale.
    total = Decimal("0")
    for entry in entries:
        value = _as_dec(entry.get(key))
        if value is not None:
            total += value
    return total
