#!/usr/bin/env python
"""#603 rt-supply item 3: pre-match short-range weather refresh.

T-90m weather refresh for fixtures kicking off inside the next 90
minutes: a forecast pulled 1 hour before kickoff is materially more
accurate than the T-24/T-2 pull (Open-Meteo free, no key, no quota).

Venue resolution is CITY-level (the VENUE_COORDINATES table is city
granularity; every ground sits inside its city — good enough for
rain/snow/wind signals). A fixture whose teams resolve to no known
city is skipped and counted (fail-closed, no fabrication).

observed_at = fetched_at (forward mode: a forecast is knowable
exactly when we read it). Append-only; earlier T-24 observations are
never touched — the snapshot consumer picks the PIT-latest one.

Degradation contract as everywhere: per-fixture failure isolated,
clean exit 0, never a traceback.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trader.football.providers import open_meteo  # noqa: E402
from trader.football.providers.base import ProviderFetchError  # noqa: E402
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402

#: #658 scope expansion: big-five + ucl, aligned with
#: bigballs_lineups_window.py (open-meteo is league-agnostic; the ucl
#: venue set is whatever TEAM_CITY_HINTS resolves, the rest honestly
#: skips as no-city). UEL stays out (same ruling as lineups window).
BIG_FIVE_COMPETITIONS = frozenset(
    {"eng.1", "ger.1", "esp.1", "ita.1", "fra.1", "ucl"}
)

WINDOW_MINUTES = 90.0

#: team-name substring -> VENUE_COORDINATES city key. Add-only.
#: Substring match against the warehouse team display name,
#: lowercase. First hit (home team first) wins.
TEAM_CITY_HINTS: dict[str, str] = {
    # eng.1
    "arsenal": "london",
    "chelsea": "london",
    "tottenham": "london",
    "west ham": "london",
    "fulham": "london",
    "brentford": "london",
    "crystal palace": "london",
    "wolves": "birmingham",
    "aston villa": "birmingham",
    "manchester city": "manchester",
    "man city": "manchester",
    "manchester united": "manchester",
    "man united": "manchester",
    "liverpool": "liverpool",
    "everton": "liverpool",
    "newcastle": "newcastle",
    "sunderland": "newcastle",
    # esp.1
    "real madrid": "madrid",
    "atletico": "madrid",
    "atletico madrid": "madrid",
    "getafe": "madrid",
    "rayo": "madrid",
    "barcelona": "barcelona",
    "espanyol": "barcelona",
    "girona": "barcelona",
    # ita.1 (city granularity — milan/rome/turin absent from the
    # table today; those fixtures are skipped and counted until the
    # coordinates table grows)
    # ger.1
    "bayern": "munich",
    "bayern munich": "munich",
    "1860 munich": "munich",
    # fra.1
    "paris": "paris",
    "psg": "paris",
}


def select_window_fixtures(
    warehouse, *, now_utc: str, scope: frozenset[str] = BIG_FIVE_COMPETITIONS,
) -> list[tuple[str, str, str]]:
    """(fixture_id, kickoff_at, home_team_name) inside the window."""
    start = canonical_utc(now_utc)
    end = canonical_utc(
        (datetime.fromisoformat(start) + timedelta(minutes=WINDOW_MINUTES)).isoformat()
    )
    placeholders = ",".join("?" for _ in scope)
    rows = warehouse.conn.execute(
        f"""
        SELECT f.canonical_fixture_id, f.kickoff_at, t.name
        FROM fixtures f
        JOIN teams t ON t.canonical_team_id = f.home_team_id
        WHERE f.kickoff_at > ? AND f.kickoff_at <= ?
          AND f.competition_id IN ({placeholders})
        ORDER BY f.kickoff_at ASC
        """,
        (start, end, *sorted(scope)),
    ).fetchall()
    return [(str(r[0]), str(r[1]), str(r[2])) for r in rows]


def _resolve_city(warehouse, fixture_id: str, home_name: str) -> str | None:
    """Home-team-name -> city key (first substring hit wins)."""
    lowered = (home_name or "").lower()
    for hint, city in TEAM_CITY_HINTS.items():
        if hint in lowered:
            return city
    return None


def _has_fresh_weather_near_kickoff(
    warehouse, fixture_id: str, kickoff_at: str
) -> bool:
    """Skip only when a fresh weather row was ALREADY pulled close to
    kickoff (within the 2h pre-kickoff zone) — the whole point of this
    window is a near-kickoff refresh, so an earlier same-UTC-day row
    (T-24/T-12 daily collection, manual --weather-fixture) must NOT
    suppress it (review P1-3).
    """
    from datetime import datetime, timedelta

    cutoff = canonical_utc(
        (
            datetime.fromisoformat(canonical_utc(kickoff_at))
            - timedelta(hours=2)
        ).isoformat()
    )
    row = warehouse.conn.execute(
        """
        SELECT 1 FROM feature_observations
        WHERE entity_type='fixture' AND entity_id = ?
          AND feature_key='weather' AND fetched_at >= ?
          AND source_status='fresh'
        LIMIT 1
        """,
        (fixture_id, cutoff),
    ).fetchone()
    return row is not None


def run_window(
    warehouse, *, now: str, raw_root=None, fetch=None
) -> dict:
    now_utc = canonical_utc(now)
    fixtures = select_window_fixtures(warehouse, now_utc=now_utc)
    summary = {
        "layer": "rt-weather-window",
        "targets": len(fixtures),
        "successful": 0,
        "failed": 0,
        "skipped_no_city": 0,
        "skipped_dedup": 0,
        "status": "ok",
    }
    for fixture_id, kickoff_at, home_name in fixtures:
        if _has_fresh_weather_near_kickoff(warehouse, fixture_id, kickoff_at):
            summary["skipped_dedup"] += 1
            continue
        city = _resolve_city(warehouse, fixture_id, home_name)
        if city is None:
            summary["skipped_no_city"] += 1
            continue
        coords = open_meteo.VENUE_COORDINATES.get(city)
        if coords is None:  # hint without coordinates: skip, not fail
            summary["skipped_no_city"] += 1
            continue
        lat, lon = coords
        start, end = open_meteo.forecast_date_window(kickoff_at)
        url = open_meteo.build_forecast_url(
            lat, lon, start_date=start, end_date=end
        )
        try:
            payload_text = open_meteo.fetch_forecast_payload(url, fetch=fetch)
            outcome = open_meteo.ingest_weather_forecast(
                warehouse,
                payload_text,
                fixture_id=fixture_id,
                kickoff_at=kickoff_at,
                fetched_at=now_utc,
                source_url=url,
                raw_root=raw_root,
            )
            if outcome.status == "fresh":
                summary["successful"] += 1
            else:
                summary["failed"] += 1
        except ProviderFetchError as exc:
            # P2-1: failure observable via the provider's own
            # fetch-failure row, not a silent counter
            try:
                open_meteo.record_weather_fetch_failure(
                    warehouse,
                    fixture_id=fixture_id,
                    kickoff_at=kickoff_at,
                    fetched_at=now_utc,
                    source_url=url,
                    error=str(exc),
                )
            except Exception:  # noqa: BLE001 — never abort the loop
                pass
            summary["failed"] += 1
        except Exception:  # noqa: BLE001 — per-fixture isolation
            summary["failed"] += 1
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rt_weather_window.py", description=__doc__
    )
    parser.add_argument("--db", default=None)
    parser.add_argument("--now", default=None)
    args = parser.parse_args(argv)

    import os

    now = (
        canonical_utc(args.now)
        if args.now
        else canonical_utc(datetime.now(tz=None).astimezone().isoformat())
    )
    db_path = (
        args.db
        or os.environ.get("AUTO_POLYMARKET_FOOTBALL_DB_PATH")
        or "data/football/football.db"
    )
    try:
        warehouse = FootballWarehouse.open(db_path)
    except Exception as exc:  # noqa: BLE001
        print(f"rt-weather-window: status=warehouse-open-failed {exc}")
        return 0

    raw_root = None
    try:
        from football_ingest import resolve_raw_root

        raw_root = resolve_raw_root(db_path)
    except Exception:  # noqa: BLE001 — raw archive optional here
        raw_root = None

    summary = run_window(warehouse, now=now, raw_root=raw_root)
    print(
        f"{summary['layer']}: status={summary['status']} "
        f"targets={summary['targets']} successful={summary['successful']} "
        f"failed={summary['failed']} skipped_no_city={summary['skipped_no_city']} "
        f"skipped_dedup={summary['skipped_dedup']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
