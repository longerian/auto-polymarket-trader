#!/usr/bin/env python
"""#603: BigBallsData pre-match lineups window (rt-supply trio, item 1).

Pre-match counterpart to api_football_ops.py's lineups-window layer,
run against the BigBallsData free tier instead of api-football:

- bigballs-lineups-window: lineups for fixtures kicking off within
  the next 90 minutes (big-five scope), recorded with
  observed_at = fetched_at (the earliest provably knowable instant —
  PIT-honest, unlike the post-match enrichment path which stamps
  kickoff_utc because it ingests the definitive final lineup).

Data-accumulation only: this script NEVER touches decisions, research
inputs, or trading. Same degradation contract as api_football_ops:
missing key / quota / network failures record observable
unavailable / fetch_failed rows and exit 0 cleanly. Never exit 1,
never print a traceback.

Dedup rule (mirror of has_fresh_lineups_today): once a fresh bigballs
lineups observation exists for the fixture today, skip without
spending a request; an unavailable (not yet published) observation
does NOT dedup — retry until the provider publishes (~T-60).

Usage:
    python3 scripts/bigballs_lineups_window.py            # repo defaults
    python3 scripts/bigballs_lineups_window.py --db /path/db
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_ingest import resolve_raw_root  # noqa: E402

from trader.football.providers.bigballs import (  # noqa: E402
    PROVIDER,
    BigBallsSecretMissingError,
    _fetch_lineups,
    resolve_api_key,
)
from trader.football.providers.base import raw_payload_hash  # noqa: E402
from trader.football.snapshot import canonical_json  # noqa: E402
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402

#: League scope (canonical competition ids). #658 first-phase scope
#: expansion: big-five + ucl (the bigballs competitions map already
#: covers ucl, so the extension is collection-side free). UEL is
#: deliberately NOT added — the map has no uel, so uel fixtures ride
#: the documented data-gap downgrade path (issue #658 open question
#: ruling: 降级优先于弃权).
BIG_FIVE_COMPETITIONS = frozenset(
    {"eng.1", "ger.1", "esp.1", "ita.1", "fra.1", "ucl"}
)

#: Fixtures kicking off inside (now, now + WINDOW] are targeted.
WINDOW_MINUTES = 90.0

#: Requests per invocation (a */20 cron invokes many times a day; the
#: fixture window itself bounds the spend — only ~1-3 big-five
#: matches kick off inside any 90-minute slice).
TIER_LIMIT = 8


def utc_today(now: str) -> str:
    return canonical_utc(now)[:10]


def select_window_targets(
    warehouse, *, now_utc: str, window: timedelta = timedelta(minutes=WINDOW_MINUTES),
    scope: frozenset[str] = BIG_FIVE_COMPETITIONS,
) -> list[str]:
    """Canonical fixture ids kicking off in (now, now+window]."""
    start = canonical_utc(now_utc)
    end = canonical_utc(
        (datetime.fromisoformat(start) + window).isoformat()
    )
    placeholders = ",".join("?" for _ in scope)
    rows = warehouse.conn.execute(
        f"""
        SELECT canonical_fixture_id FROM fixtures
        WHERE kickoff_at > ? AND kickoff_at <= ?
          AND competition_id IN ({placeholders})
        ORDER BY kickoff_at ASC, canonical_fixture_id ASC
        """,
        (start, end, *sorted(scope)),
    ).fetchall()
    return [row[0] for row in rows]


def bigballs_match_id_for(warehouse, canonical_fixture_id: str) -> str | None:
    """Reverse alias (bigballs canonical -> provider match id)."""
    row = warehouse.conn.execute(
        """
        SELECT provider_fixture_id FROM fixture_aliases
        WHERE provider = ? AND canonical_fixture_id = ?
        ORDER BY provider_fixture_id ASC LIMIT 1
        """,
        (PROVIDER, canonical_fixture_id),
    ).fetchone()
    return None if row is None else str(row[0])


def has_fresh_bigballs_lineups_today(
    warehouse, canonical_fixture_id: str, now_utc: str
) -> bool:
    """Fresh bigballs lineups for this fixture today (UTC) => dedup."""
    day_start = f"{utc_today(now_utc)}T00:00:00+00:00"
    row = warehouse.conn.execute(
        """
        SELECT 1 FROM feature_observations
        WHERE entity_type = 'fixture' AND entity_id = ?
          AND feature_key = 'lineups' AND provider = ?
          AND fetched_at >= ? AND source_status = 'fresh'
        LIMIT 1
        """,
        (canonical_fixture_id, PROVIDER, day_start),
    ).fetchone()
    return row is not None


def _team_names_for(warehouse, canonical_fid: str) -> tuple[str, str]:
    """(home_name, away_name) for a canonical fixture id."""
    rows = warehouse.conn.execute(
        """
        SELECT t.name FROM fixtures f
        JOIN teams t ON t.canonical_team_id = f.home_team_id
        WHERE f.canonical_fixture_id = ?
        UNION ALL
        SELECT t.name FROM fixtures f
        JOIN teams t ON t.canonical_team_id = f.away_team_id
        WHERE f.canonical_fixture_id = ?
        """,
        (canonical_fid, canonical_fid),
    ).fetchall()
    if len(rows) == 2:
        return str(rows[0][0]), str(rows[1][0])
    return "", ""


def _record_unavailable(
    warehouse, *, canonical_fid: str, provider_fid: str | None,
    fetched_at: str, reason: str,
) -> None:
    fetch_utc = canonical_utc(fetched_at)
    warehouse.record_observation(
        entity_type="fixture",
        entity_id=canonical_fid,
        feature_key="lineups",
        observed_at=fetch_utc,
        provider=PROVIDER,
        provider_entity_id=provider_fid or canonical_fid,
        fetched_at=fetch_utc,
        provider_updated_at=None,
        source_status="unavailable",
        raw_payload_hash=raw_payload_hash(
            canonical_json(
                {"window-skip": reason, "fetched_at": fetch_utc}
            )
        ),
        value_json=None,
    )


def _validate_and_normalize(
    lineups: dict, *, home_name: str, away_name: str
) -> dict:
    """Validate + normalize into the snapshot-consumer shape.

    Raw bigballs shape: {"home": [players], "away": [players]}.
    Consumer shape (features._lineups_feature): {side: {"team": name,
    "starters": [...]}} — the side dict's "team" value is how the
    consumer matches a lineup row to the home/away team name. A
    partial lineup (not exactly 11 starters per side) is refused:
    never record partial lineups as confirmed evidence (same rule as
    api-football normalize_lineups).
    """
    normalized = {}
    for side, team_name in (("home", home_name), ("away", away_name)):
        players = lineups.get(side)
        if not isinstance(players, list) or not players:
            raise ValueError(f"lineups side {side!r} missing/empty")
        starters = [
            {
                "player_id": p.get("player_id"),
                "player": p.get("name"),
                "number": p.get("jersey_number"),
                "position": p.get("position"),
            }
            for p in players
            if isinstance(p, dict) and p.get("starter") is True
        ]
        if len(starters) != 11:
            raise ValueError(
                f"lineups side {side!r} has {len(starters)} starters, "
                "expected 11; refusing partial lineup"
            )
        normalized[side] = {"team": team_name, "starters": starters}
    return normalized


def run_window(
    warehouse,
    *,
    now: str,
    api_key: str | None,
    raw_root=None,
    fetch=None,
    tier_limit: int = TIER_LIMIT,
) -> dict:
    """Run the pre-match lineups window once (never raises)."""
    now_utc = canonical_utc(now)
    targets = select_window_targets(warehouse, now_utc=now_utc)
    summary = {
        "layer": "bigballs-lineups-window",
        "targets": len(targets),
        "attempted": 0,
        "successful": 0,
        "failed": 0,
        "skipped_no_alias": 0,
        "skipped_dedup": 0,
        "skipped_budget": 0,
        "status": "ok",
    }
    spent = 0
    for canonical_fid in targets:
        match_id = bigballs_match_id_for(warehouse, canonical_fid)
        if match_id is None:
            summary["skipped_no_alias"] += 1
            continue
        if has_fresh_bigballs_lineups_today(warehouse, canonical_fid, now_utc):
            summary["skipped_dedup"] += 1
            continue
        if spent >= tier_limit:
            # P2-2: budget skip observable (ops-skip row, no request
            # spent) — mirrors api_football_ops._record_layer_unavailable
            _record_unavailable(
                warehouse, canonical_fid=canonical_fid, provider_fid=match_id,
                fetched_at=now_utc, reason="tier-budget",
            )
            summary["skipped_budget"] += 1
            continue
        if api_key is None:
            _record_unavailable(
                warehouse, canonical_fid=canonical_fid, provider_fid=match_id,
                fetched_at=now_utc, reason="api-key-missing",
            )
            summary["status"] = "unavailable:api-key-missing"
            continue
        summary["attempted"] += 1
        spent += 1
        try:
            lineups = _fetch_lineups(match_id, api_key=api_key, fetch=fetch)
        except Exception:  # noqa: BLE001 — per-fixture isolation
            # P2-1: transport failure is OBSERVABLE, not a silent
            # counter — record a fetch_failed row (same contract as
            # the provider layer's own failure rows).
            _record_unavailable(
                warehouse, canonical_fid=canonical_fid, provider_fid=match_id,
                fetched_at=now_utc, reason="fetch-failed",
            )
            summary["failed"] += 1
            continue
        if lineups is None:
            # Not yet published — honest unavailable, retry next tick.
            _record_unavailable(
                warehouse, canonical_fid=canonical_fid, provider_fid=match_id,
                fetched_at=now_utc, reason="not-published",
            )
            continue
        home_name, away_name = _team_names_for(warehouse, canonical_fid)
        try:
            normalized = _validate_and_normalize(
                lineups, home_name=home_name, away_name=away_name
            )
        except ValueError:
            # P2-1: refused partial lineup — observable, never silent
            _record_unavailable(
                warehouse, canonical_fid=canonical_fid, provider_fid=match_id,
                fetched_at=now_utc, reason="partial-lineup-refused",
            )
            summary["failed"] += 1
            continue
        fetch_utc = now_utc
        payload_hash = raw_payload_hash(canonical_json(normalized))
        warehouse.record_observation(
            entity_type="fixture",
            entity_id=canonical_fid,
            feature_key="lineups",
            observed_at=fetch_utc,  # PIT-honest: earliest knowable
            provider=PROVIDER,
            provider_entity_id=match_id,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=payload_hash,
            value_json=canonical_json(normalized),
        )
        summary["successful"] += 1
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bigballs_lineups_window.py", description=__doc__
    )
    parser.add_argument("--db", default=None, help="football.db path")
    parser.add_argument(
        "--tier-limit", type=int, default=TIER_LIMIT,
        help="max requests this invocation",
    )
    parser.add_argument("--now", default=None, help="override now (UTC ISO)")
    args = parser.parse_args(argv)

    now = (
        canonical_utc(args.now)
        if args.now
        else canonical_utc(datetime.now(tz=None).astimezone().isoformat())
    )
    import os

    db_path = (
        args.db
        or os.environ.get("AUTO_POLYMARKET_FOOTBALL_DB_PATH")
        or "data/football/football.db"
    )
    try:
        warehouse = FootballWarehouse.open(db_path)
    except Exception as exc:  # noqa: BLE001 — clean exit contract
        print(f"bigballs-lineups-window: status=warehouse-open-failed {exc}")
        return 0

    api_key = None
    try:
        api_key = resolve_api_key()
    except BigBallsSecretMissingError:
        api_key = None

    raw_root = resolve_raw_root(db_path)
    summary = run_window(
        warehouse, now=now, api_key=api_key, raw_root=raw_root,
        tier_limit=args.tier_limit,
    )
    print(
        f"{summary['layer']}: status={summary['status']} "
        f"targets={summary['targets']} attempted={summary['attempted']} "
        f"successful={summary['successful']} failed={summary['failed']} "
        f"skipped_no_alias={summary['skipped_no_alias']} "
        f"skipped_dedup={summary['skipped_dedup']} "
        f"skipped_budget={summary['skipped_budget']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
