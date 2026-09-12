#!/usr/bin/env python
"""One-shot manual ingestion entry point (issue #126 Phase B).

NOT wired into any cron/scheduler/routine — deliberate Phase B rule:
this is a manual smoke / accumulation tool only. Real scheduling is a
separate, explicitly-reviewed decision (see #138 Stage 3).

Examples (all writes go to the DB resolved via
AUTO_POLYMARKET_FOOTBALL_DB_PATH / --db; never the live repo
football.db under pytest):

    # one Football-Data season + current ClubElo, then archive snapshots
    python scripts/football_ingest.py --season 2025-26 --divisions E0 \
        --archive-snapshots --runs-dir runs

    # historical point-in-time ClubElo replay for one date
    python scripts/football_ingest.py --clubelo-date 2026-03-01

    # weather forecast for a known fixture/venue
    python scripts/football_ingest.py \
        --weather-fixture fx-eng-1-2025-26-arsenal-vs-chelsea-league \
        --kickoff "2026-04-11T15:00:00+01:00" --venue london
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.providers import (  # noqa: E402
    VENUE_COORDINATES,
    archive_upcoming_fixture_snapshots,
    ingest_free_providers,
)
from trader.football.providers.orchestrator import utc_now_iso  # noqa: E402
from trader.football.warehouse import (  # noqa: E402
    FootballWarehouse,
    backup_football_database,
)


def resolve_raw_root(db_path: str | Path, raw_dir: str | None = None) -> str:
    """Raw artifact root: explicit flag wins, else derived from the DB.

    PR #141 review P1-2: defaulting to a CWD-relative
    ``data/football/raw`` while ``--db`` points at a tmp/smoke DB
    polluted the repo's long-lived evidence directory. The default
    now follows the DB (``<db parent>/raw``) — identical to the old
    default for the canonical DB location, harmless for tmp DBs.
    """
    if raw_dir:
        return raw_dir
    return str(Path(db_path).parent / "raw")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default=None,
        help="football.db path (default: AUTO_POLYMARKET_FOOTBALL_DB_PATH "
        "or data/football/football.db)",
    )
    parser.add_argument(
        "--raw-dir",
        default=None,
        help="raw payload archive root (default: derived from the DB "
        "path — <db parent>/raw — so a tmp/smoke DB never pollutes "
        "the repo's long-lived data/football/raw; PR #141 P1-2)",
    )
    parser.add_argument(
        "--season", default="2025-26", help="season label e.g. 2025-26"
    )
    parser.add_argument(
        "--divisions",
        default="E0",
        help="comma-separated Football-Data divisions (default E0)",
    )
    parser.add_argument(
        "--skip-football-data", action="store_true"
    )
    parser.add_argument(
        "--clubelo-date",
        default=None,
        help="historical ClubElo as-of date YYYY-MM-DD (omit for current)",
    )
    parser.add_argument("--skip-clubelo", action="store_true")
    parser.add_argument(
        "--elo-source",
        choices=("computed", "clubelo"),
        default="computed",
        help="elo rating channel: 'computed' (default — self-compute "
        "from Football-Data results already in the warehouse, no "
        "network; adaptive choice while the official ClubElo API is "
        "down) or 'clubelo' (official API fetch). Zero-cost switch "
        "back when the API recovers",
    )
    parser.add_argument(
        "--weather-fixture",
        default=None,
        help="canonical fixture id for a weather forecast capture",
    )
    parser.add_argument(
        "--kickoff",
        default=None,
        help="kickoff ISO timestamp for --weather-fixture",
    )
    parser.add_argument(
        "--venue",
        default=None,
        help="venue key for coordinates, one of: "
        + ", ".join(sorted(VENUE_COORDINATES)),
    )
    parser.add_argument(
        "--latitude", type=float, default=None
    )
    parser.add_argument("--longitude", type=float, default=None)
    parser.add_argument(
        "--archive-snapshots",
        action="store_true",
        help="archive T-24h/T-2h snapshots for upcoming fixtures",
    )
    parser.add_argument(
        "--horizon-hours", type=float, default=48.0
    )
    parser.add_argument("--runs-dir", default="runs")
    parser.add_argument("--run-id", default=None)
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="skip the post-ingest timestamped backup (default: backup "
        "after every run, 14-day rolling retention, mirroring "
        "trader.db local-backup-only policy, issue #126)",
    )
    parser.add_argument(
        "--backup-dir",
        default=None,
        help="backup directory (default: <db parent>/backups)",
    )
    args = parser.parse_args(argv)

    db_path = args.db or os.environ.get(
        "AUTO_POLYMARKET_FOOTBALL_DB_PATH"
    ) or "data/football/football.db"
    warehouse = FootballWarehouse.open(db_path)
    # PR #141 review P1-2: raw artifacts follow the DB, not the cwd.
    raw_root = resolve_raw_root(db_path, args.raw_dir)

    weather_targets = []
    if args.weather_fixture:
        if not args.kickoff:
            parser.error("--weather-fixture requires --kickoff")
        if args.venue:
            lat, lon = VENUE_COORDINATES[
                args.venue.replace(" ", "-").lower()
            ]
        elif args.latitude is not None and args.longitude is not None:
            lat, lon = args.latitude, args.longitude
        else:
            parser.error(
                "--weather-fixture requires --venue or "
                "--latitude/--longitude"
            )
        weather_targets.append(
            (args.weather_fixture, args.kickoff, lat, lon)
        )

    fetched_at = utc_now_iso()
    report = ingest_free_providers(
        warehouse,
        fetched_at=fetched_at,
        now=fetched_at,
        season_label=args.season,
        divisions=(
            ()
            if args.skip_football_data
            else [d.strip() for d in args.divisions.split(",") if d.strip()]
        ),
        clubelo_date=None if args.skip_clubelo else args.clubelo_date,
        elo_source=None if args.skip_clubelo else args.elo_source,
        weather_targets=weather_targets,
        raw_root=raw_root,
    )
    print(report.summary())

    if args.archive_snapshots:
        run_id = args.run_id or f"football-smoke-{fetched_at[:10]}"
        archive = archive_upcoming_fixture_snapshots(
            warehouse,
            cutoff_at=fetched_at,
            horizon_hours=args.horizon_hours,
            runs_dir=args.runs_dir,
            run_id=run_id,
            now=fetched_at,
        )
        print(
            f"snapshot archive: {len(archive.written)} persisted, "
            f"{len(archive.skipped)} skipped"
        )
        for result in archive.written:
            print(f"  - {result.fixture_id} @ {result.decision_cutoff_at}")
            print(f"    hash={result.snapshot_hash}")
            print(f"    artifact={result.artifact_path}")
        for note in archive.skipped:
            print(f"  ! {note}")

    if not args.no_backup:
        backup_dir = Path(
            args.backup_dir or (Path(db_path).parent / "backups")
        )
        backup = backup_football_database(
            Path(db_path), backup_dir
        )
        print(
            f"football db backup: {backup.destination.name} "
            f"({backup.bytes_copied} bytes, pruned={backup.pruned})"
        )

    warehouse.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
