#!/usr/bin/env python
"""One-shot manual ingestion entry point (issue #126 Phase B).

NOT wired into any cron/scheduler/routine — deliberate Phase B rule:
this is a manual smoke / accumulation tool only. Real scheduling is a
separate, explicitly-reviewed decision (see #138 Stage 3).

Examples (all writes go to the DB resolved via
AUTO_POLYMARKET_FOOTBALL_DB_PATH / --db; never the live repo
football.db under pytest):

    # one Football-Data season + current ClubElo, then archive snapshots
    python scripts/football_ingest.py --divisions E0 \
        --archive-snapshots --runs-dir runs

    # historical point-in-time ClubElo replay for one date
    python scripts/football_ingest.py --clubelo-date 2026-03-01

    # weather forecast for a known fixture/venue
    python scripts/football_ingest.py \
        --weather-fixture fx-eng-1-2025-26-arsenal-vs-chelsea-league \
        --kickoff "2026-04-11T15:00:00+01:00" --venue london

    (#473) the fixtures.csv upcoming-fixtures feed is ON by default;
    opt out with --no-fixtures-feed (manual smokes that don't need it).

    # secret-safe API-Football injuries+lineups for mapped fixtures
    # (default OFF; requires API_FOOTBALL_KEY via .env.local or env;
    #  quota-metered: 100 requests/day free tier, fail-closed skip)
    python scripts/football_ingest.py --api-football \
        --api-football-fixture 1035049=fx-eng-1-2025-26-arsenal-vs-chelsea-league-1723 \
        --skip-football-data --skip-clubelo
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.providers import (  # noqa: E402
    UNDERSTAT_LEAGUES,
    VENUE_COORDINATES,
    archive_upcoming_fixture_snapshots,
    fetch_fixtures_csv,
    ingest_football_data_fixtures,
    ingest_free_providers,
    quarantine_raw_artifacts,
    scan_raw_integrity,
)
from trader.football.providers.orchestrator import (  # noqa: E402
    ingest_api_football,
    utc_now_iso,
)
from trader.football.providers.api_football import (  # noqa: E402
    ApiFootballSecretMissingError,
)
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


def _load_env_local_key() -> str | None:
    """Resolve API_FOOTBALL_KEY from .env.local (never logged).

    Phase C secret-safe rule: the ingest script — not library code —
    bridges .env.local into the process env so the provider stays
    environment-driven and testable. Existing process env always
    wins; .env.local only fills the gap.
    """
    import os

    if os.environ.get("API_FOOTBALL_KEY"):
        return os.environ["API_FOOTBALL_KEY"]
    env_path = Path(__file__).resolve().parents[1] / ".env.local"
    if not env_path.exists():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped.removeprefix("export ").strip()
        name, separator, value = stripped.partition("=")
        if separator and name.strip() == "API_FOOTBALL_KEY":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]
            if value:
                os.environ["API_FOOTBALL_KEY"] = value
            return value or None
    return None




def _load_bigballs_key() -> str | None:
    """Resolve BIGBALLS_API_KEY from .env.local (same secret-safe rule)."""
    import os

    if os.environ.get("BIGBALLS_API_KEY"):
        return os.environ["BIGBALLS_API_KEY"]
    env_path = Path(__file__).resolve().parents[1] / ".env.local"
    if not env_path.exists():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped.removeprefix("export ").strip()
        name, separator, value = stripped.partition("=")
        if separator and name.strip() == "BIGBALLS_API_KEY":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]
            if value:
                os.environ["BIGBALLS_API_KEY"] = value
            return value or None
    return None

#: Fixed default path for the per-source outcomes diagnostic JSON
#: (issue #247). The 09:35 daily ingest cron runs from the repo root,
#: so a CWD-relative default lands next to the other runs/ artifacts.
DEFAULT_OUTCOMES_JSON = "runs/ingest-outcomes.json"


def outcome_to_json(outcome) -> dict:
    """Serialize one :class:`IngestOutcome` into the report-JSON shape
    consumed by ``scripts/verify_ingest_outcomes.py`` (issue #233)."""
    return {
        "provider": outcome.provider,
        "source": outcome.source,
        "status": outcome.status,
        "fixtures_written": int(outcome.fixtures_written),
        "teams_written": int(outcome.teams_written),
        "observations_recorded": int(outcome.observations_recorded),
        "error": outcome.error,
    }


def write_outcomes_json(
    path: str | Path,
    fetched_at: str,
    reports: list,
    generated_at: str | None = None,
) -> Path:
    """Persist per-source outcomes diagnostic JSON (issue #247).

    Combines every report's outcomes into the exact report-JSON shape
    ``verify_ingest_outcomes.py`` accepts (``{"fetched_at", "outcomes"}``),
    written atomically (tmp file + ``os.replace``) so the 09:50 verify
    cron never reads a half-written artifact.

    ``generated_at`` (review P3) records when THIS artifact was written
    — the verify cron prefers it over file mtime for freshness (mtime
    is brittle: copies/rsync/checkouts can touch it without new data).
    A failed atomic write cleans up its tmp residue (review P3).
    """
    outcomes: list[dict] = []
    for report in reports:
        for o in report.outcomes:
            outcomes.append(outcome_to_json(o))
    payload = {
        "fetched_at": fetched_at,
        "generated_at": generated_at or utc_now_iso(),
        "outcomes": outcomes,
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, target)
    except BaseException:
        # review P3: never leave a .tmp residue behind on a failed
        # atomic write (a later verify run could mistake it for an
        # artifact, and it accumulates as garbage).
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def current_season_label(now: datetime | None = None) -> str:
    """Derive the in-progress European football season label from the
    calendar date (ref #223).

    European leagues run Aug→Jun across the year boundary: from
    August 1st the new season has started (2026-08-15 → ``2026-27``),
    before that the previous season is still the in-progress one
    (2026-07-31 → ``2025-26``). This replaces the hardcoded
    ``2025-26`` default whose failure to roll over kept production
    ingesting a finished season for a month.
    """
    moment = now or datetime.now(timezone.utc)
    start_year = moment.year if moment.month >= 8 else moment.year - 1
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def _build_parser() -> argparse.ArgumentParser:
    """#473: extracted so tests can assert CLI defaults."""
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
        "--season",
        default=None,
        help=(
            "season label e.g. 2026-27 (default: derived from the "
            "current date — the in-progress European season, ref #223)"
        ),
    )
    parser.add_argument(
        "--divisions",
        default="E0",
        help="comma-separated Football-Data divisions (default E0)",
    )
    parser.add_argument(
        "--fixtures-feed",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="ingest the Football-Data upcoming-fixtures feed "
        "(fixtures.csv — future schedule identity for Phase D "
        "snapshots; honors --season/--divisions). Default ON "
        "(#473: without the feed, future-horizon fixtures are "
        "missing from the warehouse and feature_snapshot fails "
        "with fixture_unresolved). Use --no-fixtures-feed to skip.",
    )
    parser.add_argument(
        "--only-fixtures-feed",
        action="store_true",
        help="implies --fixtures-feed and short-circuits after it "
        "(feed-only run; does not fall through to the season/elo/"
        "weather pass — review P2-2/P2-3)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="with --fixtures-feed: full parse/normalize/team-resolution "
        "report, but no DB writes and no raw archive (idempotent by "
        "construction — nothing is touched; ported from #189)",
    )
    parser.add_argument(
        "--list-pending-teams",
        action="store_true",
        help="print the provider_team_pending parking lot (review "
        "P2-1) and exit; resolve rows via alias_team wiring",
    )
    parser.add_argument(
        "--understat-leagues",
        default="EPL,La_liga,Bundesliga,Serie_A,Ligue_1",
        metavar="LEAGUE[,LEAGUE...]",
        help="ingest Understat xG/goals/forecast via the agent-browser "
        "CLI for the given league slugs (one of: "
        + ", ".join(sorted(UNDERSTAT_LEAGUES))
        + "); default: all five Phase B leagues. Pass an empty "
        "string to disable the stage. Runs inside the free-provider "
        "pass at the SAME cadence as Football-Data; each league is "
        "failure-isolated",
    )
    parser.add_argument(
        "--understat-season-year",
        type=int,
        default=None,
        help="Understat season START year (e.g. 2025 = 2025/26; "
        "default: derived from --season)",
    )
    parser.add_argument(
        "--espn-competitions",
        default=None,
        metavar="COMP[,COMP...]",
        help="ingest the ESPN public euro-cup scoreboards for the "
        "given canonical competitions (one of: ucl, uel; issue "
        "#443). Default: DISABLED — matches the orchestrator default "
        "(OFF) so existing scheduled ingests are not silently "
        "switched onto the new stage (review P3); pass ucl,uel "
        "explicitly to enable. Each competition x date is failure-"
        "isolated inside the free-provider pass",
    )
    parser.add_argument(
        "--espn-dates",
        default=None,
        metavar="YYYYMMDD[,YYYYMMDD...]",
        help="explicit ESPN scoreboard dates (single dates only — the "
        "API rejects ranges; default: today + 2-day lookback)",
    )
    parser.add_argument(
        "--bigballs-competitions",
        default=None,
        metavar="COMP[,COMP...]",
        help=(
            "ingest the BigBallsData free tier (final_score + team "
            "stats + lineups) for the given canonical competitions "
            "(any of: eng.1, esp.1, ita.1, ger.1, fra.1, ucl; issue "
            "#597 supply diversification). Default: DISABLED - pass "
            "eng.1,esp.1,ita.1,ger.1,fra.1 explicitly to enable. Each "
            "league x date is failure-isolated. Requires "
            "BIGBALLS_API_KEY in .env.local (fail-closed)"
        ),
    )
    parser.add_argument(
        "--bigballs-dates",
        default=None,
        metavar="YYYY-MM-DD[,YYYY-MM-DD...]",
        help="explicit BigBallsData match dates (default: today + 2-day "
        "lookback, same window as ESPN)",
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
    # #457/#597: explicit full elo-stage skip (the historical semantics
    # --skip-clubelo used to imply). Computed-elo is local + free, so
    # there is little reason to use this, but the escape hatch stays.
    # ORDER MATTERS: this must be registered AFTER --elo-source —
    # argparse applies action defaults in registration order, so a
    # same-dest action with default None registered first would
    # permanently shadow --elo-source's default 'computed' (the #597
    # computed-elo outage root cause: the daily cron's
    # --skip-clubelo run silently sent elo_source=None to the
    # orchestrator and NO elo outcome ever appeared).
    parser.add_argument(
        "--skip-elo",
        dest="elo_source",
        action="store_const",
        const=None,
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
        "--api-football",
        action="store_true",
        help="run the secret-safe API-Football provider (default OFF; "
        "requires API_FOOTBALL_KEY from env or .env.local; "
        "quota-metered, fail-closed at 100 requests/day UTC)",
    )
    parser.add_argument(
        "--api-football-fixture",
        action="append",
        default=[],
        metavar="PROVIDER_ID=CANONICAL_ID",
        help="fixture mapping for --api-football; repeatable, format "
        "'<api-football fixture id>=<canonical fixture id>' (aliased "
        "immutably on first run; drift fails closed)",
    )
    parser.add_argument(
        "--api-football-endpoints",
        default="injuries,lineups",
        help="comma-separated api-football endpoints (default "
        "'injuries,lineups')",
    )
    parser.add_argument(
        "--skip-free-providers",
        action="store_true",
        help="with --api-football: skip the free-provider ingest pass "
        "(keeps the secret-safe channel on its own invocation)",
    )
    parser.add_argument(
        "--build-features",
        default=None,
        metavar="FIXTURE_ID=DECISION_AT",
        help="build + append-only persist a FootballFeatureSnapshotV1 "
        "for one (fixture, decision instant) and exit (#126 Phase D; "
        "manual trigger only — no cron, no production wiring)",
    )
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
        "--outcomes-json",
        default=DEFAULT_OUTCOMES_JSON,
        metavar="PATH",
        help="persist the per-source outcomes diagnostic JSON to this "
        "fixed path (issue #247; consumed by the 09:50 "
        "verify_ingest_outcomes cron). Pass an empty string to "
        "disable. Default: " + DEFAULT_OUTCOMES_JSON,
    )
    parser.add_argument(
        "--verify-raw",
        action="store_true",
        help="scan raw artifacts for name-hash vs on-disk-bytes "
        "integrity violations (issue #205) and exit non-zero if any "
        "are found; performs no raw-artifact writes",
    )
    parser.add_argument(
        "--quarantine-mismatched-raw",
        action="store_true",
        help="EXPLICIT repair path (issue #205): quarantine raw "
        "artifacts whose bytes no longer match their name hash into "
        "<provider>/.quarantine/<label>/ (never deleted), so the "
        "subsequent ingest re-persists canonical upstream bytes under "
        "the original names; when no violations are found this flag "
        "has no effect and the run proceeds as a normal ingest",
    )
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
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    # ref #223: derive the in-progress season from the calendar date
    # unless explicitly pinned (tests/smokes may pin a season).
    season_label = args.season or current_season_label()

    db_path = args.db or os.environ.get(
        "AUTO_POLYMARKET_FOOTBALL_DB_PATH"
    ) or "data/football/football.db"
    # PR #141 review P1-2: raw artifacts follow the DB, not the cwd.
    raw_root = resolve_raw_root(db_path, args.raw_dir)

    # -- issue #205: explicit integrity verify / quarantine repair -----
    # (runs BEFORE FootballWarehouse.open so --verify-raw never
    # creates/migrates the football DB — review P3-1)
    if args.verify_raw or args.quarantine_mismatched_raw:
        report = scan_raw_integrity(raw_root)
        violations = [
            (p, stamped, actual)
            for p, stamped, actual, ok in report
            if not ok
        ]
        for path, stamped, actual in violations:
            print(
                f"INTEGRITY_VIOLATION {path} name_hash8={stamped} "
                f"actual_hash8={actual}",
                file=sys.stderr,
            )
        print(
            f"raw-integrity: {len(report)} artifacts scanned, "
            f"{len(violations)} violations"
        )
        if args.quarantine_mismatched_raw and violations:
            from datetime import UTC, datetime

            label = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            moved = quarantine_raw_artifacts(
                raw_root, [p for p, _, _ in violations], label=label
            )
            for dest in moved:
                print(f"QUARANTINED -> {dest}")
            print(f"REPAIRED_FROM_QUARANTINE {len(moved)}")
        if violations:
            if not args.quarantine_mismatched_raw:
                return 1
            print(
                "violations quarantined; continuing so this ingest "
                "re-persists canonical upstream bytes"
            )
        elif args.verify_raw:
            return 0
    # -- end issue #205 ----------------------------------------------

    warehouse = FootballWarehouse.open(db_path)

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
    if args.skip_free_providers and not (
        args.api_football or args.only_fixtures_feed
    ):
        parser.error(
            "--skip-free-providers requires --api-football "
            "or --only-fixtures-feed"
        )

    if args.only_fixtures_feed:
        if args.fixtures_feed is False:
            parser.error(
                "--only-fixtures-feed conflicts with "
                "--no-fixtures-feed"
            )
        args.fixtures_feed = True

    if args.list_pending_teams:
        rows = warehouse.conn.execute(
            "SELECT provider, provider_team_id, suggested_slug, reason, "
            "occurrences, first_seen_at, last_seen_at "
            "FROM provider_team_pending ORDER BY occurrences DESC"
        ).fetchall()
        print(f"provider_team_pending: {len(rows)} row(s)")
        for row in rows:
            print(
                f"  {row['occurrences']}x {row['provider']}:"
                f"{row['provider_team_id']} -> "
                f"{row['suggested_slug']!r} ({row['reason']}) "
                f"first={row['first_seen_at']} last={row['last_seen_at']}"
            )
        warehouse.close()
        return 0

    if args.build_features:
        from trader.football.features import (
            build_feature_snapshot_v1,
            persist_feature_snapshot_v1,
        )

        target, separator, instant = args.build_features.partition("=")
        if not separator or not target.strip() or not instant.strip():
            parser.error(
                f"bad --build-features {args.build_features!r}; expected "
                "FIXTURE_ID=DECISION_AT"
            )
        # Review P3-3: fail fast with a readable message on a
        # malformed decision timestamp instead of a deep error from
        # canonical_utc inside the snapshot builder.
        from trader.football.snapshot import canonical_utc
        try:
            canonical_utc(instant.strip())
        except (ValueError, TypeError) as exc:
            parser.error(
                f"bad DECISION_AT {instant.strip()!r} in --build-features: "
                f"{exc} (expected ISO-8601 instant, e.g. "
                "2026-03-15T11:00:00+00:00)"
            )
        payload = build_feature_snapshot_v1(
            warehouse,
            fixture_id=target.strip(),
            decision_at=instant.strip(),
        )
        persist_feature_snapshot_v1(warehouse, payload, now=fetched_at)
        print(f"feature snapshot built: {payload['fixture_id']}")
        print(f"  decision_at={payload['decision_at']}")
        print(f"  payload_hash={payload['payload_hash']}")
        warehouse.close()
        return 0


    outcome_reports: list = []

    if args.fixtures_feed:
        if args.dry_run:
            # r2 P2-1: read-only guard must cover EVERY mutating path,
            # not just the season/elo pass.
            problems = []
            if not (
                args.skip_football_data and args.skip_clubelo
            ):
                problems.append(
                    "combine --skip-football-data --skip-clubelo"
                )
            if args.archive_snapshots:
                problems.append("skip --archive-snapshots")
            if args.weather_fixture:
                problems.append("skip --weather-fixture")
            if args.build_features:
                problems.append("skip --build-features")
            if args.api_football:
                problems.append("skip --api-football")
            if problems:
                parser.error(
                    "--dry-run mutates nothing; " + "; ".join(problems)
                )
        try:
            feed_payload = fetch_fixtures_csv()
            feed_report = ingest_football_data_fixtures(
                warehouse,
                feed_payload,
                season_label=season_label,
                fetched_at=fetched_at,
                now=fetched_at,
                divisions=tuple(
                    d.strip()
                    for d in args.divisions.split(",")
                    if d.strip()
                ),
                raw_root=raw_root,
                dry_run=args.dry_run,
            )
        except Exception as exc:  # #474 review P1: fail-soft — a
            # fixtures.csv outage must never take down the season/
            # elo/understat pass that the daily cron still delivers.
            print(f"fixtures feed FAILED (continuing): {exc!r}")
            feed_report = None
            if args.only_fixtures_feed:
                # feed-only run: nothing else executes, surface it
                warehouse.close()
                return 1
        if feed_report is not None:
            line = (
                f"fixtures feed ({feed_report.provider}/{feed_report.source}): "
                f"{feed_report.status} fixtures={feed_report.fixtures_written} "
                f"teams={feed_report.teams_written} "
                f"observations={feed_report.observations_recorded}"
            )
            if feed_report.raw_artifact:
                line += f" raw={feed_report.raw_artifact}"
            print(line)
            pending_rows = warehouse.conn.execute(
                "SELECT COUNT(*) FROM provider_team_pending"
            ).fetchone()[0]
            print(
                f"  pending teams (parking lot): {pending_rows} "
                f"(inspect via --list-pending-teams)"
            )
            for note in feed_report.notes:
                print(f"  ! {note}")
            if feed_report.error:
                print(f"  ! error={feed_report.error!r}")
            outcome_reports.append(SimpleNamespace(outcomes=[feed_report]))

    if args.only_fixtures_feed:
        # Review P2-2/P2-3: feed-only run short-circuits here — it
        # never falls through to the season/elo/weather pass, and a
        # fixtures.csv failure above cannot block that pass either
        # (run them as separate invocations).
        if args.outcomes_json:
            write_outcomes_json(
                args.outcomes_json, fetched_at, outcome_reports
            )
        warehouse.close()
        return 0

    if not args.skip_free_providers:
        if args.bigballs_competitions:
            # secret-safe: bridge .env.local -> process env BEFORE the pass
            _load_bigballs_key()
        report = ingest_free_providers(
            warehouse,
            fetched_at=fetched_at,
            now=fetched_at,
            season_label=season_label,
            divisions=(
                ()
                if args.skip_football_data
                else [d.strip() for d in args.divisions.split(",") if d.strip()]
            ),
            # #457 freshness fix: --skip-clubelo historically skipped
            # the WHOLE elo stage — including the computed-elo channel,
            # which is a pure local DB replay with zero network. The
            # daily 09:35 cron runs with --skip-clubelo (ClubElo API
            # outage-era flag), so no elo observation has been recorded
            # since 2026-09-13 and every snapshot rode a month-stale
            # rating. Now --skip-clubelo only skips the OFFICIAL
            # ClubElo fetch; the computed channel (default) still runs.
            # Use --elo-source clubelo or --skip-elo to change that.
            clubelo_date=None if args.skip_clubelo else args.clubelo_date,
            elo_source=(
                None
                if (args.skip_clubelo and args.elo_source == "clubelo")
                else args.elo_source
            ),
            weather_targets=weather_targets,
            understat_leagues=(
                ()
                if not args.understat_leagues
                else [
                    l.strip()
                    for l in args.understat_leagues.split(",")
                    if l.strip()
                ]
            ),
            understat_season_year=args.understat_season_year,
            espn_competitions=(
                ()
                if not args.espn_competitions
                else [
                    c.strip()
                    for c in args.espn_competitions.split(",")
                    if c.strip()
                ]
            ),
            espn_dates=(
                None
                if not args.espn_dates
                else [
                    d.strip()
                    for d in args.espn_dates.split(",")
                    if d.strip()
                ]
            ),
            bigballs_competitions=(
                ()
                if not args.bigballs_competitions
                else [
                    c.strip()
                    for c in args.bigballs_competitions.split(",")
                    if c.strip()
                ]
            ),
            bigballs_dates=(
                None
                if not args.bigballs_dates
                else [
                    d.strip()
                    for d in args.bigballs_dates.split(",")
                    if d.strip()
                ]
            ),
            raw_root=raw_root,
        )
        print(report.summary())
        outcome_reports.append(report)

    if args.api_football:
        if not args.api_football_fixture:
            parser.error(
                "--api-football requires at least one "
                "--api-football-fixture PROVIDER_ID=CANONICAL_ID"
            )
        fixture_map = []
        for pair in args.api_football_fixture:
            provider_fid, separator, canonical_fid = pair.partition("=")
            if not separator or not provider_fid.strip() or not canonical_fid.strip():
                parser.error(
                    f"bad --api-football-fixture {pair!r}; expected "
                    "PROVIDER_ID=CANONICAL_ID"
                )
            fixture_map.append((provider_fid.strip(), canonical_fid.strip()))
        # Secret-safe entry: resolve the key BEFORE any request; a
        # missing key aborts the paid channel (fail-closed) while the
        # free pass above — if it ran — is already committed.
        _load_env_local_key()
        try:
            api_report = ingest_api_football(
                warehouse,
                fixture_map=fixture_map,
                endpoints=[
                    e.strip()
                    for e in args.api_football_endpoints.split(",")
                    if e.strip()
                ],
                fetched_at=fetched_at,
                raw_root=raw_root,
            )
        except ApiFootballSecretMissingError as exc:
            # Review P2-3: clean CLI exit instead of a bare traceback.
            parser.error(str(exc))
            return  # unreachable; parser.error exits
        print(api_report.summary())
        outcome_reports.append(api_report)

    if args.outcomes_json:
        written = write_outcomes_json(
            args.outcomes_json, fetched_at, outcome_reports
        )
        print(f"outcomes diagnostic json: {written}")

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

    if not args.no_backup and not args.dry_run:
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
