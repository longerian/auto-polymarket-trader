"""ClubElo adapter (issue #126 Phase B / #138 Stage 3).

Source: plain CSV, keyless.

- current ratings: ``https://api.clubelo.com/`` (today's table);
- point-in-time ratings for any date ``D``:
  ``https://api.clubelo.com/YYYY-MM-DD`` — ratings as computed from
  matches completed **before** D, which is exactly the
  point-in-time replay primitive we want.

Point-in-time honesty: the ratings for date ``D`` were knowable at
``D 00:00 UTC`` (they aggregate results through the end of ``D-1``),
so dated fetches stamp ``observed_at = D T00:00:00Z`` while
``fetched_at`` is the real acquisition instant, and
``observed_at <= fetched_at`` holds. Note the Phase A P0-1 hard
boundary still governs replay: a historical date fetched TODAY is
INVISIBLE at historical cutoffs before that fetch (the system had
not acquired it then) — dated replays must be fetched before the
cutoff they serve, which is exactly what continuous accumulation
does. The "current" fetch stamps ``observed_at = fetched_at`` (we
know it exactly when we read it).

Teams are canonized by name slug (Phase A identity) with an immutable
``clubelo`` alias on the provider's own Club string; the club's
country comes from the provider's Country column.
"""

from __future__ import annotations

import csv
import io

from trader.football.identity import canonical_team_id
from trader.football.providers.base import (
    Fetch,
    IngestOutcome,
    ProviderFetchError,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.timeutil import canonical_utc

PROVIDER = "clubelo"

CLUBELO_API_URL = "https://api.clubelo.com"

#: Date-stamped ratings were computable from results through D-1, so
#: D 00:00 UTC is the earliest honest observed_at for date D.
_DATE_OBSERVED_HOUR = 0


def clubelo_url(date_iso: str | None = None) -> str:
    """``None`` -> current table; ``2026-03-14`` -> historical as-of."""
    if date_iso is None:
        return CLUBELO_API_URL + "/"
    return f"{CLUBELO_API_URL}/{date_iso}"


def parse_clubelo_csv(csv_text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(csv_text))
    required = {"Club", "Country", "Elo", "From", "To"}
    missing = required - set(reader.fieldnames or [])
    if missing:
        raise ProviderFetchError(
            f"clubelo CSV missing required columns {sorted(missing)}"
        )
    rows = []
    for row in reader:
        club = (row.get("Club") or "").strip()
        elo = (row.get("Elo") or "").strip()
        if not club or not elo:
            continue
        rows.append(row)
    return rows


def _observed_at_for(date_iso: str | None, fetched_utc: str) -> str:
    if date_iso is None:
        return fetched_utc
    return canonical_utc(f"{date_iso}T{_DATE_OBSERVED_HOUR:02d}:00:00+00:00")


def ingest_clubelo_ratings(
    warehouse,
    csv_text: str,
    *,
    fetched_at: str,
    now: str,
    as_of_date: str | None = None,
    raw_root=None,
) -> IngestOutcome:
    """Persist one ClubElo table as team-level ``elo`` observations.

    Each row becomes ONE append-only ``elo`` observation on the
    canonical team, with PIT provenance per the module docstring.
    Re-ingesting identical bytes for the same as-of date is fully
    idempotent (Phase A duplicate-NOOP semantics).
    """
    label = as_of_date or "current"
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"ratings/{label}", status="fresh"
    )
    payload_hash = raw_payload_hash(csv_text)
    if raw_root is not None:
        outcome.raw_artifact = str(
            persist_raw_artifact(
                raw_root,
                PROVIDER,
                csv_text,
                name=f"ratings-{label}-{payload_hash[7:15]}.csv",
            )
        )
    fetch_utc = canonical_utc(fetched_at)
    observed_utc = _observed_at_for(as_of_date, fetch_utc)
    from trader.football.snapshot import canonical_json

    for row in parse_clubelo_csv(csv_text):
        club = row["Club"].strip()
        country = (row.get("Country") or "").strip() or "unknown"
        team_id = canonical_team_id(club)
        warehouse.upsert_team(team_id, club, country, now=now)
        warehouse.alias_team(PROVIDER, club, team_id)
        value = {"elo": int(row["Elo"].strip())}
        rank = (row.get("Rank") or "").strip()
        if rank:
            value["rank"] = int(rank)
        level = (row.get("Level") or "").strip()
        if level:
            value["level"] = int(level)
        warehouse.record_observation(
            entity_type="team",
            entity_id=team_id,
            feature_key="elo",
            observed_at=observed_utc,
            provider=PROVIDER,
            provider_entity_id=club,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=payload_hash,
            value_json=canonical_json(value),
        )
        outcome.teams_written += 1
        outcome.observations_recorded += 1
    return outcome


def fetch_clubelo_csv(
    date_iso: str | None = None, *, fetch: Fetch | None = None
) -> str:
    do_fetch = fetch or __import__(
        "trader.football.providers.base", fromlist=["http_fetch_text"]
    ).http_fetch_text
    return do_fetch(clubelo_url(date_iso))


__all__ = [
    "CLUBELO_API_URL",
    "clubelo_url",
    "fetch_clubelo_csv",
    "ingest_clubelo_ratings",
    "parse_clubelo_csv",
]
