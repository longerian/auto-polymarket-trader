"""ClubElo adapter (issue #126 Phase B / #138 Stage 3).

Source: plain CSV, keyless.

- current ratings: ``http://api.clubelo.com/`` (today's table);
- point-in-time ratings for any date ``D``:
  ``http://api.clubelo.com/YYYY-MM-DD`` — ratings as computed from
  matches completed **before** D, which is exactly the
  point-in-time replay primitive we want.

Transport note (PR #141 review 5493798191 P0-3): the ClubElo API is
served over plain **HTTP only** — the official ecosystem clients
(e.g. soccerdata, the reference ClubElo tooling) all use
``http://api.clubelo.com``; there is no TLS endpoint. This adapter
aligns with the official client protocol. The implication is
documented here explicitly: the transport carries **no server
authentication** (no TLS = no channel integrity/authentication
boundary); the trust boundary is the payload's self-consistency plus
our append-only evidence trail (raw artifacts + payload hashes). If
that trade-off is ever judged unacceptable, the correct action is to
mark ClubElo unsupported — NOT to silently swap the URL scheme.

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
    ProviderDataError,
    ProviderFetchError,
    payload_text,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.timeutil import canonical_utc

PROVIDER = "clubelo"

#: Plain HTTP on purpose — see the module docstring transport note
#: (P0-3): the official clients use http://api.clubelo.com and no TLS
#: endpoint exists; swapping the scheme silently is forbidden.
CLUBELO_API_URL = "http://api.clubelo.com"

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


def _normalize_clubelo_rows(
    rows: list[dict[str, str]],
) -> list[dict]:
    """Pass 1 (P0-3): normalize the WHOLE payload before any write.

    Elo is a float (provider publishes e.g. ``1950.37``; integer
    truncation loses precision). ``Rank``/``Level`` are optional in
    provider semantics and may be absent/blank OR the literal string
    ``"None"`` — the provider's real missing-value format (the
    maintained soccerdata client maps ``"None"`` to NaN before
    casting; re-review 5494972393 P0-3 residual). Any other malformed
    value raises :class:`ProviderDataError` — provider-scoped,
    fail-closed, raised BEFORE a single warehouse write so a bad row
    can never leave a half-committed batch behind.
    """
    normalized: list[dict] = []
    for row in rows:
        club = row["Club"].strip()
        try:
            value = {"elo": float(row["Elo"].strip())}
            rank = (row.get("Rank") or "").strip()
            if rank and rank != "None":
                value["rank"] = int(rank)
            level = (row.get("Level") or "").strip()
            if level and level != "None":
                value["level"] = int(level)
        except ValueError as exc:
            raise ProviderDataError(
                f"clubelo row for {club!r}: malformed value: {exc}"
            ) from exc
        normalized.append(
            {
                "club": club,
                "country": (row.get("Country") or "").strip() or "unknown",
                "value": value,
            }
        )
    return normalized


def _observed_at_for(date_iso: str | None, fetched_utc: str) -> str:
    if date_iso is None:
        return fetched_utc
    return canonical_utc(f"{date_iso}T{_DATE_OBSERVED_HOUR:02d}:00:00+00:00")


def ingest_clubelo_ratings(
    warehouse,
    csv_text: "str | bytes",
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
    idempotent (Phase A duplicate-NOOP semantics). Two-pass
    (P0-3): the full payload is normalized first; a malformed row
    fails the WHOLE provider atomically with :class:`ProviderDataError`
    — no half-written batches.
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

    records = _normalize_clubelo_rows(
        parse_clubelo_csv(payload_text(csv_text))
    )
    for record in records:
        club = record["club"]
        team_id = canonical_team_id(club)
        warehouse.upsert_team(team_id, club, record["country"], now=now)
        warehouse.alias_team(PROVIDER, club, team_id)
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
            value_json=canonical_json(record["value"]),
        )
        outcome.teams_written += 1
        outcome.observations_recorded += 1
    return outcome


def fetch_clubelo_csv(
    date_iso: str | None = None, *, fetch: Fetch | None = None
) -> "str | bytes":
    """Fetch one ClubElo table as exact raw bytes (P1-1)."""
    do_fetch = fetch or __import__(
        "trader.football.providers.base", fromlist=["http_fetch_bytes"]
    ).http_fetch_bytes
    return do_fetch(clubelo_url(date_iso))


__all__ = [
    "CLUBELO_API_URL",
    "clubelo_url",
    "fetch_clubelo_csv",
    "ingest_clubelo_ratings",
    "parse_clubelo_csv",
]
