"""Computed-Elo adapter (issue #126): self-computed Elo, swappable with ClubElo.

Why: the official ClubElo HTTP API (``api.clubymelo.com``'s only
transport is plain HTTP; see the clubelo module transport note) has
outage windows. While it is down we still have complete, PIT-honest
match results in the warehouse from the Football-Data lane — which is
everything needed to *compute* an Elo table locally. This adapter
replays those results in kickoff order and writes a team→rating table
with exactly the same warehouse shape as the clubelo adapter, so the
two are drop-in replacements for each other (``elo_source`` switch in
``ingest_free_providers``; when the official API recovers, flip back
with zero migration cost).

Lineage honesty (hard rule): ``PROVIDER = "computed-elo"`` — the
observations are NEVER stamped ``clubelo``. A rating we computed
ourselves is not a ClubElo publication, and the append-only
observation trail must say so.

Algorithm — World Football Elo formula (eloratings.net), the same
family ClubElo implements:

    E_home = 1 / (1 + 10^(-(R_home + H - R_away) / 400))
    R'_home = R_home + K * G * (actual_home - E_home)

- home advantage ``H = 65`` (the conventional club-level figure used
  across the World Football Elo family; eloratings.net uses 100 for
  internationals, ClubElo's model uses ~65 for domestic club matches);
- goal-difference multiplier ``G`` (World Football Elo table):
  margin <= 1 -> 1.0; margin == 2 -> 1.5; margin >= 3 -> (11+N)/8;
- K = 20 — the lowest weight tier in the World Football Elo Ratings
  K table (http://eloratings.net/about, friendlies = 20). Domestic
  league matches sit outside eloratings.net's scope, so we take the
  conservative low tier (K in [20, 40] per that table) and fix it at
  20 for determinism; it is a constant, not a tuned parameter.

Determinism (hard requirement): all arithmetic is
:class:`decimal.Decimal` at fixed context precision; matches are
replayed in a total order (``kickoff_at, canonical_fixture_id``);
teams are emitted sorted by canonical id. Same DB content in, same
ratings table out — no floats, no randomness, no dict-ordering
dependence.

Point-in-time semantics, aligned with the clubelo adapter's
contract: an as-of date ``D`` replays only matches whose kickoff is
strictly before ``D T00:00:00Z`` (kickoff < D, per spec — note the
slight optimism vs ClubElo's "completed before D": a late D-1
evening kickoff may not be full-time by D 00:00; documented here
rather than silently diverging), and the resulting table is stamped
``observed_at = D T00:00:00Z``. The "current" table replays every
completed match in the warehouse and stamps
``observed_at = fetched_at``. In both cases ``observed_at <=
fetched_at`` holds; the Phase A P0-1 boundary (a historical date
computed TODAY is invisible at historical cutoffs before that
computation) is preserved by the append-only observation trail.

Team canonization reuses the existing **clubelo alias space** (no
new alias provider is minted): the elo feature lane is keyed by the
shared clubelo alias table, so downstream consumers that enumerate
elo-covered teams via ``team_aliases WHERE provider='clubelo'`` see
computed-elo-rated teams too. This is an alias-space sharing
decision only — the observations themselves carry
``provider='computed-elo'`` so the two rating channels never
pollute each other's evidence.

Source data: Football-Data ``final_score`` fixture observations
already in the warehouse. When several acquisition rows exist for
the same fixture (re-fetches), the latest ``fetched_at`` wins (tie:
highest observation id) — deterministic across replays.
"""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP, getcontext
from typing import Any

from trader.football.providers.base import (
    IngestOutcome,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.timeutil import canonical_utc

PROVIDER = "computed-elo"

#: World Football Elo family constants — see module docstring.
HOME_ADVANTAGE = Decimal(65)
K_FACTOR = Decimal(20)
INITIAL_RATING = Decimal(1500)
_QUANTUM = Decimal("0.01")

#: Date-stamped tables use matches kicking off strictly before
#: D 00:00 UTC — matches clubelo's "computed from results through
#: D-1" replay primitive at day granularity.
_DATE_OBSERVED_HOUR = 0

#: Deterministic arithmetic: fixed precision, never float.
getcontext().prec = 28


def goal_multiplier(home_goals: int, away_goals: int) -> Decimal:
    """World Football Elo goal-difference multiplier ``G``."""
    margin = abs(home_goals - away_goals)
    if margin <= 1:
        return Decimal(1)
    if margin == 2:
        return Decimal("1.5")
    return (Decimal(11) + Decimal(margin)) / Decimal(8)


def expected_home_score(rating_home: Decimal, rating_away: Decimal) -> Decimal:
    """``E_home`` of the World Football Elo formula (Decimal)."""
    diff = rating_home + HOME_ADVANTAGE - rating_away
    exponent = -diff / Decimal(400)
    return Decimal(1) / (Decimal(1) + Decimal(10) ** exponent)


def actual_home_score(home_goals: int, away_goals: int) -> Decimal:
    if home_goals > away_goals:
        return Decimal(1)
    if home_goals == away_goals:
        return Decimal("0.5")
    return Decimal(0)


def _completed_matches(warehouse) -> list[dict[str, Any]]:
    """Every Football-Data completed match, deterministic total order.

    One row per canonical fixture (latest acquisition wins), ordered
    by ``(kickoff_at, canonical_fixture_id)`` — the replay order is a
    total order so the computation is reproducible.
    """
    rows = warehouse.conn.execute(
        """
        SELECT f.kickoff_at,
               f.canonical_fixture_id,
               f.home_team_id,
               f.away_team_id,
               o.fetched_at,
               o.id AS observation_id,
               o.value_json
        FROM fixtures f
        JOIN feature_observations o
          ON o.entity_type = 'fixture'
         AND o.entity_id = f.canonical_fixture_id
         AND o.feature_key = 'final_score'
         AND o.provider = 'football-data'
         AND o.value_json IS NOT NULL
        ORDER BY f.kickoff_at, f.canonical_fixture_id, o.fetched_at, o.id
        """
    ).fetchall()
    latest: dict[str, dict[str, Any]] = {}
    for (
        kickoff,
        fixture_id,
        home_id,
        away_id,
        fetched_at,
        observation_id,
        value_json,
    ) in rows:
        try:
            value = json.loads(value_json)
            home_goals = int(value["home_goals"])
            away_goals = int(value["away_goals"])
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(
                f"{PROVIDER}: malformed final_score payload for "
                f"{fixture_id}: {exc}"
            ) from exc
        # ORDER BY guarantees later rows here are later acquisitions;
        # last write wins = latest fetched_at (tie: highest id).
        latest[fixture_id] = {
            "fixture_id": fixture_id,
            "kickoff": kickoff,
            "home_id": home_id,
            "away_id": away_id,
            "home_goals": home_goals,
            "away_goals": away_goals,
        }
    return sorted(
        latest.values(), key=lambda m: (m["kickoff"], m["fixture_id"])
    )


def compute_elo_table(
    warehouse, *, as_of_date: str | None = None
) -> dict[str, Decimal]:
    """Replay completed matches and return ``team_id -> rating``.

    ``as_of_date``: only matches with kickoff strictly before
    ``as_of_date T00:00:00Z`` are replayed; ``None`` replays all.
    Deterministic: same warehouse content + same as-of date ->
    identical table (Decimal arithmetic, total replay order, sorted
    emission).
    """
    cutoff: str | None = None
    if as_of_date is not None:
        cutoff = canonical_utc(
            f"{as_of_date}T{_DATE_OBSERVED_HOUR:02d}:00:00+00:00"
        )
    ratings: dict[str, Decimal] = {}

    def rating(team_id: str) -> Decimal:
        return ratings.setdefault(team_id, INITIAL_RATING)

    for match in _completed_matches(warehouse):
        if cutoff is not None and match["kickoff"] >= cutoff:
            break
        rating_home = rating(match["home_id"])
        rating_away = rating(match["away_id"])
        expected = expected_home_score(rating_home, rating_away)
        actual = actual_home_score(match["home_goals"], match["away_goals"])
        delta = K_FACTOR * goal_multiplier(
            match["home_goals"], match["away_goals"]
        ) * (actual - expected)
        ratings[match["home_id"]] = rating_home + delta
        ratings[match["away_id"]] = rating_away - delta
    return ratings


def ingest_computed_elo_ratings(
    warehouse,
    *,
    fetched_at: str,
    now: str,
    as_of_date: str | None = None,
    raw_root=None,
) -> IngestOutcome:
    """Persist one locally computed team-level ``elo`` table.

    Writes ONE append-only ``elo`` observation per rated team with
    ``provider='computed-elo'`` (lineage honesty: never 'clubelo'),
    the same observed_at/stamp PIT semantics as the clubelo adapter,
    and team canonization through the shared clubelo alias space (see
    module docstring). Pure DB computation — no network. Re-ingesting
    the same ratings for the same as-of date is fully idempotent.
    """
    label = as_of_date or "current"
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"ratings/{label}", status="fresh"
    )
    from trader.football.snapshot import canonical_json

    fetch_utc = canonical_utc(fetched_at)
    table = compute_elo_table(warehouse, as_of_date=as_of_date)
    if not table:
        outcome.notes.append(
            "no completed Football-Data matches in warehouse; "
            "empty computed elo table"
        )
        return outcome
    observed_utc = (
        canonical_utc(
            f"{as_of_date}T{_DATE_OBSERVED_HOUR:02d}:00:00+00:00"
        )
        if as_of_date is not None
        else fetch_utc
    )
    rows = [
        {
            "team_id": team_id,
            # quantize at the emission boundary only — replay
            # arithmetic stays full-precision Decimal end to end
            "elo": float(
                rating.quantize(_QUANTUM, rounding=ROUND_HALF_UP)
            ),
        }
        for team_id, rating in sorted(table.items())
    ]
    payload = canonical_json(rows)
    payload_hash = raw_payload_hash(payload)
    if raw_root is not None:
        outcome.raw_artifact = str(
            persist_raw_artifact(
                raw_root,
                PROVIDER,
                payload,
                name=f"ratings-{label}-{payload_hash[7:15]}.json",
            )
        )
    names = dict(
        warehouse.conn.execute(
            "SELECT canonical_team_id, name FROM teams"
        ).fetchall()
    )
    for row in rows:
        team_id = row["team_id"]
        name = names.get(team_id) or team_id
        # Shared elo-lane alias space (see module docstring): the
        # clubelo alias table enumerates "teams the elo feature lane
        # covers". Aliasing here does NOT claim ClubElo published
        # this rating — the observation below carries the honest
        # provider='computed-elo' lineage.
        warehouse.alias_team("clubelo", name, team_id)
        warehouse.record_observation(
            entity_type="team",
            entity_id=team_id,
            feature_key="elo",
            observed_at=observed_utc,
            provider=PROVIDER,
            provider_entity_id=team_id,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=payload_hash,
            value_json=canonical_json({"elo": row["elo"]}),
        )
        outcome.teams_written += 1
        outcome.observations_recorded += 1
    return outcome


__all__ = [
    "HOME_ADVANTAGE",
    "INITIAL_RATING",
    "K_FACTOR",
    "PROVIDER",
    "compute_elo_table",
    "goal_multiplier",
    "expected_home_score",
    "actual_home_score",
    "ingest_computed_elo_ratings",
]
