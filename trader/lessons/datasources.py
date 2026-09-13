"""Read-only data sources for lesson validation (#215 §2, §8, §10).

- Football warehouse: league match results (final_score observations
  joined to fixtures), strictly kickoff-bounded by the lesson's
  ``discovery_cutoff`` (#215 §5 anti data-leakage boundary).
- Strategy ledgers: settled forecast samples (calibration) and
  settled counterfactual P&L (trading edge).

Drift data sources match the lesson TYPE (#215 §8): league-rate
lessons read the WHOLE league population from the warehouse (never
only our traded sample — selection bias), calibration/edge lessons
read the ledgers.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.football.warehouse import resolve_football_db_path
from trader.ledgers import LedgerStore


@dataclass(frozen=True)
class LeagueMatch:
    fixture_id: str
    season: str
    kickoff_at: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int

    @property
    def is_draw(self) -> bool:
        return self.home_goals == self.away_goals


def _connect_readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def load_league_matches(
    football_db: str | Path,
    league: str,
    *,
    kickoff_before: str,
    kickoff_after: str | None = None,
) -> list[LeagueMatch]:
    """Final-score matches for one league, PIT-bounded (#215 §5).

    ``kickoff_before`` is the discovery cutoff: any fixture at/after
    it is excluded so validation data can never self-confirm the
    discovery window. Only fixtures with a persisted ``final_score``
    observation are returned.
    """
    p = Path(football_db)
    if not p.exists():
        return []
    conn = _connect_readonly(p)
    try:
        sql = (
            "SELECT f.canonical_fixture_id AS fid, f.season AS season, "
            "       f.kickoff_at AS kickoff, f.home_team_id AS home, "
            "       f.away_team_id AS away, o.value_json AS value, "
            "       o.observed_at AS obs_at, o.fetched_at AS fetched_at "
            "FROM fixtures f "
            "JOIN feature_observations o "
            "  ON o.entity_type = 'fixture' AND o.entity_id = f.canonical_fixture_id "
            " AND o.feature_key = 'final_score' "
            "WHERE f.competition_id = ? AND f.kickoff_at < ? "
        )
        params: list[Any] = [league, kickoff_before]
        if kickoff_after is not None:
            sql += "AND f.kickoff_at >= ? "
            params.append(kickoff_after)
        sql += "ORDER BY f.kickoff_at, f.canonical_fixture_id"
        latest: dict[str, tuple[str, str, sqlite3.Row]] = {}
        for row in conn.execute(sql, params):
            fid = row["fid"]
            # P2-3 (final review): de-dup one final_score per fixture by
            # OBSERVATION/ACQUISITION time (observed_at, then fetched_at
            # as deterministic tiebreak) — the same as-of semantics the
            # warehouse uses elsewhere. Comparing kickoff (as before)
            # is always equal within a fixture and kept the FIRST row
            # arbitrarily on ties.
            obs_key = (str(row["obs_at"]), str(row["fetched_at"]))
            prev = latest.get(fid)
            if prev is None or obs_key >= prev[0]:
                # de-dup: one final_score per fixture (latest observation wins)
                latest[fid] = (obs_key, row["fid"], row)
        matches: list[LeagueMatch] = []
        for fid in sorted(latest):
            row = latest[fid][2]
            value = row["value"]
            if not value:
                continue
            try:
                parsed = json.loads(value)
                matches.append(
                    LeagueMatch(
                        fixture_id=fid,
                        season=str(row["season"]),
                        kickoff_at=str(row["kickoff"]),
                        home_team=str(row["home"]),
                        away_team=str(row["away"]),
                        home_goals=int(parsed["home_goals"]),
                        away_goals=int(parsed["away_goals"]),
                    )
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
        return matches
    finally:
        conn.close()


def league_has_data(football_db: str | Path, league: str) -> bool:
    p = Path(football_db)
    if not p.exists():
        return False
    conn = _connect_readonly(p)
    try:
        row = conn.execute(
            "SELECT 1 FROM fixtures WHERE competition_id = ? LIMIT 1", (league,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


# -- ledgers ---------------------------------------------------------------


@dataclass(frozen=True)
class ForecastSample:
    market_id: str
    decision_ts: str
    selected_outcome: str
    p_selected: float  # calibrated probability of the selected outcome
    outcome: str | None  # winning outcome (None = unsettled)
    brier: float | None


def _canonicalize_by_market(samples: list[tuple[str, str, int, Any]]) -> list[Any]:
    """P2-4 (final review): one statistical unit per market.

    Repeated decisions on the SAME market (T-24 refresh, T-2 re-run,
    retries, lineage siblings) are NOT independent Bernoulli trials —
    counting them as separate n would be pseudo-replication. The
    canonical unit is one observation per ``market_id``: the LATEST
    decision (max decision_ts; ledger row order breaks ties
    deterministically) wins. Inputs are ``(market_id, decision_ts,
    row_index, sample)`` tuples.
    """
    best: dict[str, tuple[str, int, Any]] = {}
    for market_id, ts, idx, sample in samples:
        prev = best.get(market_id)
        if prev is None or (ts, idx) >= (prev[0], prev[1]):
            best[market_id] = (ts, idx, sample)
    return [best[m][2] for m in sorted(best)]


def load_settled_forecasts(
    ledgers_db: str | Path, *, decided_before: str | None = None
) -> list[ForecastSample]:
    """Settled forecast samples for calibration validation.

    ``decided_before`` bounds decision_ts (the discovery cutoff) so
    holdout/future rows cannot leak into validation (#215 §5).
    """
    p = Path(ledgers_db)
    if not p.exists():
        return []
    store = LedgerStore(p)
    rows = store.forecast_records()
    indexed: list[tuple[str, str, int, Any]] = []
    for i, row in enumerate(rows):
        if row.get("selected_outcome") is None or row.get("outcome") is None:
            continue
        ts = str(row["decision_ts"])
        if decided_before is not None and ts >= decided_before:
            continue
        indexed.append((str(row["market_id"]), ts, i, row))
    samples: list[ForecastSample] = []
    for row in _canonicalize_by_market(indexed):
        try:
            raw = row["p_calibrated"]
            probs = json.loads(raw) if isinstance(raw, str) else raw
            p_sel = float(probs[row["selected_outcome"]])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
        brier = None
        if row.get("brier_score") is not None:
            try:
                brier = float(row["brier_score"])
            except (TypeError, ValueError):
                brier = None
        samples.append(
            ForecastSample(
                market_id=str(row["market_id"]),
                decision_ts=str(row["decision_ts"]),
                selected_outcome=str(row["selected_outcome"]),
                p_selected=p_sel,
                outcome=str(row["outcome"]),
                brier=brier,
            )
        )
    return samples


@dataclass(frozen=True)
class EdgeSample:
    market_id: str
    decision_ts: str
    outcome: str
    entry_cost: float
    stake: float
    settled_pnl: float

    @property
    def roi(self) -> float:
        return self.settled_pnl / self.stake if self.stake > 0 else 0.0


def load_settled_counterfactuals(
    ledgers_db: str | Path, *, decided_before: str | None = None
) -> list[EdgeSample]:
    """Settled counterfactual entries for trading-edge validation."""
    p = Path(ledgers_db)
    if not p.exists():
        return []
    store = LedgerStore(p)
    rows = store.counterfactual_records()
    indexed: list[tuple[str, str, int, Any]] = []
    for i, row in enumerate(rows):
        if row.get("settled_pnl") is None:
            continue
        ts = str(row["decision_ts"])
        if decided_before is not None and ts >= decided_before:
            continue
        indexed.append((str(row["market_id"]), ts, i, row))
    samples: list[EdgeSample] = []
    for row in _canonicalize_by_market(indexed):
        try:
            samples.append(
                EdgeSample(
                    market_id=str(row["market_id"]),
                    decision_ts=str(row["decision_ts"]),
                    outcome=str(row["outcome"]),
                    entry_cost=float(str(row["entry_cost"])),
                    stake=float(str(row["counterfactual_stake"])),
                    settled_pnl=float(str(row["settled_pnl"])),
                )
            )
        except (TypeError, ValueError):
            continue
    return samples


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def default_football_db() -> Path:
    return resolve_football_db_path(None)


def default_ledgers_db() -> Path:
    from trader.ledgers import DEFAULT_LEDGERS_PATH

    return DEFAULT_LEDGERS_PATH
