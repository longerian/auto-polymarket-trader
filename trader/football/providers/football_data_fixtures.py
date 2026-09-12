"""Football-Data.co.uk upcoming-fixtures feed adapter (issue #126).

Phase D prerequisite: the season CSVs (``mmz4281/<season>/<div>.csv``)
only ever contain rows for matches already played, so
``build_feature_snapshot_v1`` had no fixture row for an upcoming
match and always degraded to ``build_failed``. Football-Data also
publishes a **fixtures feed** — ``https://www.football-data.co.uk/
fixtures.csv`` — one CSV with the next ~7 days of scheduled matches
across ALL divisions, using the exact same ``Div`` codes, ``Date``
(dd/mm/yyyy), ``Time`` (stadium-local wall time), and team-name
strings as the season files.

Source evaluation (fail-closed, tested 2026-09-12):

- football-data fixtures.csv: zero key, identical naming/Div codes to
  the already-ingested season CSVs (exact-match team resolution
  works), times included → **selected**;
- openfootball/football.json: exists for 2026-27 (CC0, GitHub raw)
  but uses suffixed names (``Arsenal FC``) and slower update cadence;
- TheSportsDB: free key registration + different name universe.

Scope decisions (mirror :mod:`football_data`, fail-closed):

- **Ingested:** schedule identity only — one canonical fixture per
  (division, season, ordered pairing) with kickoff in
  ``fixture_kickoff_revisions``. No result observation is ever
  fabricated from this feed (it carries no scores we trust — odds
  columns are benchmark lane and are never persisted).
- **Season attribution:** the feed has no season column. Rows are
  attributed to the caller-supplied ``season_label`` ONLY when their
  date falls inside that edition's window ([Jul 1 of the first year,
  Jun 30 of the last year]); anything outside is skipped with a note
  — never guessed (identity P0-5: season is part of the static
  fixture identity, a wrong label mints a wrong id).
- **Team resolution:** EXACT match only, fail-closed to a pending
  table (``provider_team_pending``) — (1) the sibling
  ``football-data`` alias (identical name universe), (2) this
  provider's own prior alias, (3) a pre-existing canonical slug.
  No fuzzy matching, no auto-create: an unresolved name parks in
  pending for a human/script decision and the fixture is skipped.
- **occurrence_key=``league``**: same double-round-robin contract as
  the season CSVs — each ordered pairing exactly once per edition.
"""

from __future__ import annotations

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers.base import (
    Fetch,
    IngestOutcome,
    ProviderDataError,
    persist_raw_artifact,
    payload_text,
    raw_payload_hash,
)
from trader.football.providers.football_data import (
    FOOTBALL_DATA_DIVISIONS,
    _kickoff_utc,
    parse_football_data_csv,
    season_code,
)

PROVIDER = "football-data-fixtures"

#: The upcoming-fixtures feed (one CSV, all divisions, ~7 day horizon).
FOOTBALL_DATA_FIXTURES_URL = "https://www.football-data.co.uk/fixtures.csv"

#: Sibling season-CSV provider whose alias universe we reuse (same
#: site, same team-name strings — an exact alias hit there is an
#: exact hit here).
_SEASON_PROVIDER = "football-data"

#: European season edition window: [Jul 1 first year .. Jun 30 last].
_SEASON_START_MONTH = 7


def _season_window(season_label: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Inclusive (start, end) calendar-date window for one edition."""
    first, _, last = season_label.partition("-")
    if not first or not last:
        raise ValueError(
            f"season label {season_label!r} must look like '2026-27'"
        )
    y1, y2 = int(first[:4]), int("20" + last[-2:])
    if y2 != y1 + 1:
        raise ValueError(
            f"season label {season_label!r} must span consecutive years"
        )
    return (
        (y1, _SEASON_START_MONTH, 1),
        (y2, _SEASON_START_MONTH - 1, 30),
    )


def _row_date_ymd(row: dict[str, str]) -> tuple[int, int, int]:
    # dd/mm/yyyy (or dd/mm/yy) — same convention as the season CSVs.
    day, month, year = row["Date"].strip().split("/")
    if len(year) == 2:
        year = ("19" + year) if int(year) > 50 else ("20" + year)
    return int(year), int(month), int(day)


def _resolve_team(
    warehouse, name: str
) -> "str | None":
    """Exact-match resolution against already-known identity.

    Order: sibling ``football-data`` alias (same name universe) →
    this provider's own prior alias → pre-existing canonical slug.
    Returns ``None`` when nothing matches exactly — the caller parks
    the name in ``provider_team_pending`` instead of guessing.
    """
    via_alias = warehouse.resolve_team(_SEASON_PROVIDER, name)
    if via_alias is not None:
        return via_alias
    via_own = warehouse.resolve_team(PROVIDER, name)
    if via_own is not None:
        return via_own
    slug = canonical_team_id(name)
    if warehouse.team_exists(slug):
        return slug
    return None


def ingest_football_data_fixtures(
    warehouse,
    csv_text: "str | bytes",
    *,
    season_label: str,
    fetched_at: str,
    now: str,
    divisions: "tuple[str, ...] | None" = None,
    raw_root=None,
    dry_run: bool = False,
) -> IngestOutcome:
    """Normalize + persist the fixtures feed (schedule identity only).

    Two-pass like the season adapter (P0-3): the ENTIRE payload is
    normalized before any warehouse write, so a malformed row can
    never leave a half-committed batch behind. Team names resolve by
    exact match only; unresolved names land in
    ``provider_team_pending`` and their fixtures are skipped
    (counted in ``notes``), never force-ingested.

    ``dry_run=True`` runs pass 1 only: full parse/normalize/resolution
    and report, but no warehouse writes and no raw artifact persisted
    (idempotent across runs by construction — nothing is touched).
    """
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"fixtures.csv/{season_label}", status="fresh"
    )
    payload_hash = raw_payload_hash(csv_text)
    if raw_root is not None and not dry_run:
        artifact = persist_raw_artifact(
            raw_root,
            PROVIDER,
            csv_text,
            name=f"fixtures-{season_code(season_label)}-{payload_hash[7:15]}.csv",
        )
        outcome.raw_artifact = str(artifact)
    rows = parse_football_data_csv(payload_text(csv_text))
    scope = tuple(divisions) if divisions else tuple(FOOTBALL_DATA_DIVISIONS)
    unknown_scope = [d for d in scope if d not in FOOTBALL_DATA_DIVISIONS]
    if unknown_scope:
        raise ValueError(
            f"divisions {unknown_scope} not in the Phase B scope "
            f"{sorted(FOOTBALL_DATA_DIVISIONS)}"
        )
    window_start, window_end = _season_window(season_label)
    from trader.football.timeutil import canonical_utc

    fetch_utc = canonical_utc(fetched_at)

    # -- pass 1: normalize the whole payload, no writes yet ----------
    normalized: list[dict] = []
    competitions: dict[str, tuple[str, tuple[str, int]]] = {}
    pending_names: dict[str, str] = {}
    for row in rows:
        division = row["Div"]
        if division not in scope:
            continue  # out-of-scope division: not an error, just skip
        ymd = _row_date_ymd(row)
        if not (window_start <= ymd <= window_end):
            outcome.notes.append(
                f"{division} {row['Date']} {row['HomeTeam']} vs "
                f"{row['AwayTeam']}: date outside the {season_label} "
                "edition window — skipped (season attribution is never "
                "guessed)"
            )
            continue
        home_name = row["HomeTeam"].strip()
        away_name = row["AwayTeam"].strip()
        home_id = _resolve_team(warehouse, home_name)
        away_id = _resolve_team(warehouse, away_name)
        for name, resolved in ((home_name, home_id), (away_name, away_id)):
            if resolved is None:
                pending_names.setdefault(
                    name,
                    canonical_team_id(name),
                )
        if home_id is None or away_id is None:
            continue  # parked in pending below; fixture not ingested
        country, tier = FOOTBALL_DATA_DIVISIONS[division]
        competition_id = canonical_competition_id(country, tier)
        competitions[division] = (competition_id, (country, tier))
        fixture_id = canonical_fixture_id(
            competition_id,
            home_id,
            away_id,
            season=season_label,
            occurrence_key="league",
        )
        kickoff, precision = _kickoff_utc(row, division)
        normalized.append(
            {
                "division": division,
                "competition_id": competition_id,
                "home_name": home_name,
                "away_name": away_name,
                "home_id": home_id,
                "away_id": away_id,
                "fixture_id": fixture_id,
                "kickoff": kickoff,
                "precision": precision,
                "provider_fixture_id": (
                    f"{division}:{season_code(season_label)}:"
                    f"{home_id}:{away_id}"
                ),
            }
        )

    # -- pass 2: write the fully validated payload, ATOMICALLY -----
    #
    # PR #189 review P1-1: pass 1 alone cannot make the batch atomic —
    # a mid-batch warehouse error (e.g. a kickoff drift raised by row
    # N) used to leave rows 1..N-1 already committed by their own
    # per-method commits. The whole write sequence now runs inside one
    # warehouse.batch() savepoint: it lands whole or not at all. (The
    # raw artifact written above is content-hash idempotent, so a
    # rolled-back batch can never leave contradictory evidence.)
    #
    # (dry-run: pass 1 already validated the whole payload; report
    # what WOULD happen — fixture count, pending names — and return
    # without a single warehouse mutation.)
    if dry_run:
        outcome.status = "dry-run"
        outcome.fixtures_written = len(normalized)
        outcome.teams_written = len(competitions)
        for name, suggested in sorted(pending_names.items()):
            outcome.notes.append(
                f"pending team {name!r} (suggested slug {suggested!r}): "
                "fixture(s) would be skipped until the alias is decided"
            )
        outcome.notes.append(
            f"dry-run: {len(normalized)} fixture(s) validated, 0 written; "
            "raw payload NOT archived"
        )
        return outcome
    with warehouse.batch():
        for division, (competition_id, (country, tier)) in competitions.items():
            warehouse.upsert_competition(
                competition_id,
                f"{division} {season_label}",
                kind="league",
                country=country,
                tier=tier,
                now=now,
            )
            warehouse.alias_competition(PROVIDER, division, competition_id)
            outcome.teams_written += 1
        for entry in normalized:
            warehouse.upsert_fixture(
                entry["fixture_id"],
                entry["competition_id"],
                entry["kickoff"],
                entry["home_id"],
                entry["away_id"],
                provider=PROVIDER,
                provider_fixture_id=entry["provider_fixture_id"],
                provider_observed_at=fetch_utc,
                now=now,
                season=season_label,
                occurrence_key="league",
                kickoff_precision=entry["precision"],
            )
            warehouse.alias_team(PROVIDER, entry["home_name"], entry["home_id"])
            warehouse.alias_team(PROVIDER, entry["away_name"], entry["away_id"])
            warehouse.alias_fixture(
                PROVIDER, entry["provider_fixture_id"], entry["fixture_id"]
            )
            outcome.fixtures_written += 1
        for name, suggested in sorted(pending_names.items()):
            warehouse.record_pending_team(
                PROVIDER,
                name,
                suggested_slug=suggested,
                reason="no exact alias/slug match for fixtures-feed name",
                now=now,
            )
            outcome.notes.append(
                f"pending team {name!r} (suggested slug {suggested!r}): "
                "fixture(s) skipped until the alias is decided"
            )
    return outcome


def fetch_fixtures_csv(
    *,
    fetch: Fetch | None = None,
) -> "str | bytes":
    """Fetch the fixtures feed (raises :class:`ProviderFetchError`)."""
    do_fetch = fetch or __import__(
        "trader.football.providers.base", fromlist=["http_fetch_bytes"]
    ).http_fetch_bytes
    return do_fetch(FOOTBALL_DATA_FIXTURES_URL)


__all__ = [
    "FOOTBALL_DATA_FIXTURES_URL",
    "PROVIDER",
    "fetch_fixtures_csv",
    "ingest_football_data_fixtures",
]
