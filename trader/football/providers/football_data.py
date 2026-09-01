"""Football-Data.co.uk adapter (issue #126 Phase B / #138 Stage 3).

Source: plain CSV season files, e.g.
``https://www.football-data.co.uk/mmz4281/<season>/<division>.csv``
where ``season`` is like ``2526`` and ``division`` like ``E0``.

Scope decisions (fail-closed, contract-constrained by Phase A):

- **Ingested (Fundamental Lane raw facts):** final score + core match
  statistics (shots / shots-on-target), as an append-only
  ``final_score`` fixture observation. The fact becomes knowable at
  full time; for historical backfill we stamp ``observed_at`` at the
  estimated full-time instant (kickoff + 2h) and ``fetched_at`` at the
  real fetch instant, so ``observed_at <= fetched_at`` honesty and PIT
  replay both hold.
- **NOT ingested:** every bookmaker odds column (``B365H`` … ``AvgA``,
  over/under, AH lines). Odds are benchmark-lane data (issue #126 Lane
  A/B separation); this layer refuses to persist them at all so they
  can never leak into a Fundamental-Lane snapshot.
- **occurrence_key:** a standard double round-robin league edition
  contains each ordered (home, away) pairing exactly once per season,
  so within a league season the pairing itself is a stable, kickoff-
  independent occurrence discriminator: ``league``. It is
  provider-neutral, season-scoped via the id's season segment, and
  never derived from kickoff (identity P0-5/P0-7).

Kickoff times (PR #141 review 5493798191 P0-1): the CSV ``Time``
column is the stadium's LOCAL wall time with no zone. Kickoffs are
converted to real UTC via a division→IANA timezone map
(:data:`FOOTBALL_DATA_DIVISION_TIMEZONES`, ``zoneinfo``), so DST
shifts (BST=UTC+1 summers, CEST=UTC+2) can never silently skew a
T-24/T-2 archive cutoff by an hour or two.

Missing ``Time`` (date-only rows): the date is usable for historical
identity and result attribution, but it MUST NOT fabricate a precise
kickoff. Such rows are stored with an explicit
``kickoff_precision='date_only'`` flag (anchored at the legacy 15:00
local estimate purely as a sortable date anchor) and the snapshot
archive layer refuses to derive precise T-24/T-2 cutoffs from them
(explicit skip, never a fabricated cutoff).
"""

from __future__ import annotations

import csv
import io
import zoneinfo

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers.base import (
    Fetch,
    IngestOutcome,
    ProviderDataError,
    ProviderFetchError,
    payload_text,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.timeutil import canonical_utc

PROVIDER = "football-data"

#: Division code -> (country mnemonic, tier) for the leagues in scope
#: (add-only; unknown divisions fail closed rather than guessing).
FOOTBALL_DATA_DIVISIONS: dict[str, tuple[str, int]] = {
    "E0": ("eng", 1),
    "E1": ("eng", 2),
    "D1": ("ger", 1),
    "SP1": ("esp", 1),
    "I1": ("ita", 1),
    "F1": ("fra", 1),
}

#: Country mnemonic -> IANA timezone of the division's stadia
#: (PR #141 review P0-1: provider-local ``Time`` is wall time; kickoffs
#: must be converted to real UTC so DST can never skew T-24/T-2
#: archive cutoffs). Add-only, mirrors FOOTBALL_DATA_DIVISIONS.
_COUNTRY_TIMEZONES: dict[str, str] = {
    "eng": "Europe/London",
    "ger": "Europe/Berlin",
    "esp": "Europe/Madrid",
    "ita": "Europe/Rome",
    "fra": "Europe/Paris",
}


def division_timezone(division: str) -> str:
    """IANA zone for a division's stadia (fail-closed on unknown)."""
    country = FOOTBALL_DATA_DIVISIONS.get(division)
    if country is None:
        raise ValueError(
            f"division {division!r} not in the Phase B scope "
            f"{sorted(FOOTBALL_DATA_DIVISIONS)}; add it explicitly "
            "instead of guessing its identity"
        )
    return _COUNTRY_TIMEZONES[country[0]]

#: Base URL pattern (issue #126 §一: stable direct CSV, no scraping).
FOOTBALL_DATA_CSV_URL = "https://www.football-data.co.uk/mmz4281"

#: Columns that ARE fundamental-lane raw facts (score + core stats).
_INGESTED_STAT_COLUMNS = (
    "FTHG",
    "FTAG",
    "FTR",
    "HS",
    "AS",
    "HST",
    "AST",
)

#: Estimated full-time offset after kickoff (observed_at basis).
_FULL_TIME_OFFSET_HOURS = 2

#: Fallback kickoff hour when the CSV carries no Time column.
_DEFAULT_KICKOFF_HOUR = 15


def season_code(season_label: str) -> str:
    """``2025-26`` -> ``2526`` (Football-Data URL convention)."""
    parts = season_label.split("-")
    if len(parts) != 2:
        raise ValueError(
            f"season label {season_label!r} must look like '2025-26'"
        )
    return f"{parts[0][-2:]}{parts[1][-2:]}"


def football_data_csv_url(division: str, season_label: str) -> str:
    if division not in FOOTBALL_DATA_DIVISIONS:
        raise ValueError(
            f"division {division!r} not in the Phase B scope "
            f"{sorted(FOOTBALL_DATA_DIVISIONS)}; add it explicitly "
            "instead of guessing its identity"
        )
    return f"{FOOTBALL_DATA_CSV_URL}/{season_code(season_label)}/{division}.csv"


def parse_football_data_csv(csv_text: str) -> list[dict[str, str]]:
    """Parse a Football-Data season CSV into raw row dicts.

    Only structural validation happens here (required identity columns
    present); every value is passed through untouched — normalization
    happens in :func:`ingest_football_data_season` under the Phase A
    identity contract. The source ships a UTF-8 BOM on season files;
    it is stripped before parsing. Rows carrying identity but blank
    scores are UNPLAYED fixtures (kept — they create schedule
    identity, no result observation); blank/partial rows are skipped.
    """
    csv_text = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(csv_text))
    required = {"Div", "Date", "HomeTeam", "AwayTeam"}
    missing = required - set(reader.fieldnames or [])
    if missing:
        raise ProviderFetchError(
            f"football-data CSV missing required columns {sorted(missing)}"
        )
    rows: list[dict[str, str]] = []
    for row in reader:
        div = (row.get("Div") or "").strip()
        date = (row.get("Date") or "").strip()
        home = (row.get("HomeTeam") or "").strip()
        away = (row.get("AwayTeam") or "").strip()
        fthg = (row.get("FTHG") or "").strip()
        ftag = (row.get("FTAG") or "").strip()
        if not (div and date and home and away):
            continue  # blank/partial tail rows are skipped, not faked
        row["FTHG"] = fthg
        row["FTAG"] = ftag
        rows.append(row)
    return rows


def _parse_date(date: str) -> tuple[int, int, int]:
    # Football-Data uses dd/mm/yyyy (sometimes dd/mm/yy).
    # PR #141 review P0-1: check the 2-digit-year form BEFORE zfill —
    # zfill(4) first turned '25' into '0025' and the dd/mm/yy path
    # was dead code (it is now the only correct expansion path).
    day, month, year = date.split("/")
    if len(year) == 2:
        year = ("19" + year) if int(year) > 50 else ("20" + year)
    elif len(year) != 4:
        raise ProviderDataError(
            f"unparsable football-data date {date!r}: year must be "
            "2 or 4 digits"
        )
    return int(year), int(month), int(day)


def _kickoff_utc(
    row: dict[str, str], division: str
) -> tuple[str, str]:
    """(kickoff_utc, kickoff_precision) for one CSV row (P0-1).

    ``Time`` present → real UTC via the division's IANA zone (DST
    handled by ``zoneinfo``), precision ``'exact'``.
    ``Time`` absent → ``'date_only'``: the row keeps the legacy 15:00
    *local* anchor as a sortable date anchor, explicitly flagged so
    the archive layer never derives a precise T-24/T-2 cutoff from it.
    """
    year, month, day = _parse_date(row["Date"].strip())
    tz = zoneinfo.ZoneInfo(division_timezone(division))
    time_raw = (row.get("Time") or "").strip()
    if time_raw:
        try:
            hour, minute = (int(p) for p in time_raw.split(":")[:2])
        except ValueError as exc:
            raise ProviderDataError(
                f"unparsable football-data Time {time_raw!r} for "
                f"{row['HomeTeam']} vs {row['AwayTeam']}: {exc}"
            ) from exc
        precision = "exact"
    else:
        hour, minute = _DEFAULT_KICKOFF_HOUR, 0
        precision = "date_only"
    from datetime import datetime

    local = datetime(year, month, day, hour, minute, tzinfo=tz)
    return canonical_utc(local.isoformat()), precision


def ingest_football_data_season(
    warehouse,
    csv_text: "str | bytes",
    *,
    division: str,
    season_label: str,
    fetched_at: str,
    now: str,
    raw_root=None,
) -> IngestOutcome:
    """Normalize + persist one Football-Data season CSV (Phase B).

    Writes ONLY through the Phase A warehouse contract: league
    competition (country+tier kind), teams, immutable provider aliases,
    one canonical fixture per (division, season, ordered pairing), and
    an append-only ``final_score`` fixture observation per match with
    full PIT provenance. Odds columns are never persisted (benchmark
    lane). Re-ingesting identical bytes is fully idempotent.

    PR #141 review P0-3: normalization is two-pass — the ENTIRE payload
    is parsed/normalized (raising :class:`ProviderDataError` on the
    first malformed row) BEFORE any warehouse write, so a bad row can
    never leave a half-committed batch of rows 1..N-1 behind.
    """
    if division not in FOOTBALL_DATA_DIVISIONS:
        raise ValueError(
            f"division {division!r} not in {sorted(FOOTBALL_DATA_DIVISIONS)}"
        )
    country, tier = FOOTBALL_DATA_DIVISIONS[division]
    competition_id = canonical_competition_id(country, tier)
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"{division}/{season_label}", status="fresh"
    )
    payload_hash = raw_payload_hash(csv_text)
    if raw_root is not None:
        artifact = persist_raw_artifact(
            raw_root,
            PROVIDER,
            csv_text,
            name=f"{division}-{season_code(season_label)}-{payload_hash[7:15]}.csv",
        )
        outcome.raw_artifact = str(artifact)
    rows = parse_football_data_csv(payload_text(csv_text))
    fetch_utc = canonical_utc(fetched_at)

    # -- pass 1: normalize the whole payload, no writes yet (P0-3) ----
    normalized: list[dict] = []
    for row in rows:
        home_name = row["HomeTeam"].strip()
        away_name = row["AwayTeam"].strip()
        home_id = canonical_team_id(home_name)
        away_id = canonical_team_id(away_name)
        fixture_id = canonical_fixture_id(
            competition_id,
            home_id,
            away_id,
            season=season_label,
            occurrence_key="league",
        )
        kickoff, precision = _kickoff_utc(row, division)
        if precision == "date_only":
            outcome.notes.append(
                f"{fixture_id}: date-only CSV row; kickoff stored as a "
                "flagged date anchor (kickoff_precision='date_only'), "
                "never used to derive precise T-24/T-2 cutoffs"
            )
        provider_fixture_id = (
            f"{division}:{season_code(season_label)}:{home_id}:{away_id}"
        )
        value = None
        if row["FTHG"] and row["FTAG"]:
            try:
                value = {
                    "home_goals": int(row["FTHG"]),
                    "away_goals": int(row["FTAG"]),
                    "result": row["FTR"].strip(),
                }
                for column in _INGESTED_STAT_COLUMNS:
                    raw = (row.get(column) or "").strip()
                    if column in ("FTHG", "FTAG", "FTR") or raw == "":
                        continue
                    value[column.lower()] = int(raw)
            except ValueError as exc:
                raise ProviderDataError(
                    f"football-data row {home_name} vs {away_name} "
                    f"({row['Date']}): malformed stat value: {exc}"
                ) from exc
        normalized.append(
            {
                "home_name": home_name,
                "away_name": away_name,
                "home_id": home_id,
                "away_id": away_id,
                "fixture_id": fixture_id,
                "kickoff": kickoff,
                "precision": precision,
                "provider_fixture_id": provider_fixture_id,
                "value": value,
            }
        )

    # -- pass 2: write the fully validated payload ---------------------
    warehouse.upsert_competition(
        competition_id,
        f"{division} {season_label}",
        kind="league",
        country=country,
        tier=tier,
        now=now,
    )
    outcome.teams_written += 1  # competition row counts as entity write

    for entry in normalized:
        home_name = entry["home_name"]
        away_name = entry["away_name"]
        home_id = entry["home_id"]
        away_id = entry["away_id"]
        fixture_id = entry["fixture_id"]
        warehouse.upsert_team(home_id, home_name, country, now=now)
        warehouse.upsert_team(away_id, away_name, country, now=now)
        # See module docstring: a league edition contains each ordered
        # pairing exactly once — 'league' is the stable, kickoff-free
        # occurrence discriminator for this scope (identity P0-7).
        warehouse.upsert_fixture(
            fixture_id,
            competition_id,
            entry["kickoff"],
            home_id,
            away_id,
            provider=PROVIDER,
            provider_fixture_id=entry["provider_fixture_id"],
            provider_observed_at=fetch_utc,
            now=now,
            season=season_label,
            occurrence_key="league",
            kickoff_precision=entry["precision"],
        )
        warehouse.alias_team(PROVIDER, home_name, home_id)
        warehouse.alias_team(PROVIDER, away_name, away_id)
        warehouse.alias_competition(
            PROVIDER, division, competition_id
        )
        warehouse.alias_fixture(
            PROVIDER, entry["provider_fixture_id"], fixture_id
        )
        outcome.fixtures_written += 1
        outcome.teams_written += 2

        value = entry["value"]
        if value is None:
            # unplayed fixture: schedule identity only — no result
            # observation is ever fabricated (#126 §五).
            continue
        # The result became knowable at full time (~kickoff + 2h) and
        # we fetched it at fetch_utc: honest PIT even for backfill.
        import datetime as _dt

        from trader.football.snapshot import canonical_json

        kickoff_dt = _dt.datetime.fromisoformat(entry["kickoff"])
        observed = kickoff_dt + _dt.timedelta(hours=_FULL_TIME_OFFSET_HOURS)
        observed_utc = canonical_utc(observed.isoformat())
        warehouse.record_observation(
            entity_type="fixture",
            entity_id=fixture_id,
            feature_key="final_score",
            observed_at=observed_utc,
            provider=PROVIDER,
            provider_entity_id=provider_fixture_id,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=payload_hash,
            value_json=canonical_json(value),
        )
        outcome.observations_recorded += 1
    return outcome


def fetch_season_csv(
    division: str,
    season_label: str,
    *,
    fetch: Fetch | None = None,
) -> "str | bytes":
    """Fetch one season CSV (raises :class:`ProviderFetchError`).

    The real network path returns the response's exact raw bytes so
    downstream hashing/provenance is byte-exact (PR #141 P1-1);
    injected fakes may return ``str``.
    """
    do_fetch = fetch or __import__(
        "trader.football.providers.base", fromlist=["http_fetch_bytes"]
    ).http_fetch_bytes
    return do_fetch(football_data_csv_url(division, season_label))


__all__ = [
    "FOOTBALL_DATA_CSV_URL",
    "FOOTBALL_DATA_DIVISIONS",
    "division_timezone",
    "fetch_season_csv",
    "football_data_csv_url",
    "ingest_football_data_season",
    "parse_football_data_csv",
    "season_code",
]
