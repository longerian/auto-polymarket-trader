"""FootballFeatureSnapshotV1 builder — issue #126 Phase D (first slice).

Default-OFF development slice: this module builds a **match-level
feature snapshot** (``FootballFeatureSnapshotV1`` payload) from the
``feature_observations`` in the football warehouse and persists it
append-only into ``football_feature_snapshots`` (schema v5). Nothing
wires it into scheduler / trader decision chains or any production
``input_refs`` — the production regime-B switch happens only after an
explicit user ruling (#126 Phase D gate; V1/V2 paper strategies will
share the frozen snapshot once that gate opens).

Feature set (v1 — deliberately small and stable):

- **elo** per side: PIT-latest ``elo`` observation (``observed_at <=
  decision_at`` AND ``fetched_at <= decision_at``), carrying the
  honest ``provider`` (``computed-elo`` vs ``clubelo``) plus
  ``source_breakpoints`` — the dates that team's visible elo
  observation history switched between the two channels (#126 P2-1:
  downstream time-series comparisons can detect, and bracket, source
  breaks instead of silently reading a rating jump as form).
- **recent_form** per side: aggregation over the team's most recent
  10 completed matches (W/D/L, goals for/against) from
  football-data ``final_score`` observations. Window boundary is
  PIT: only matches whose final-score observation is *visible* at
  ``decision_at`` count — a match that already kicked off but whose
  score was fetched after the cutoff is invisible (no hindsight).
- **injuries_count** per side: player count from the PIT-latest
  api-football ``injuries`` observation for THIS fixture (empty list
  is a legitimate fresh zero).
- **lineups_published** per side: whether a fresh (published)
  lineups payload was visible at ``decision_at``; ``unavailable``
  observations read as "not yet published", a missing observation
  reads as null + reason (we never looked, honest unknown).

PIT iron rule: every feature reads only observations with
``observed_at <= decision_at`` AND ``fetched_at <= decision_at``.
Features not knowable before the cutoff are explicitly null with a
reason — never fabricated, never zero-filled.

Determinism: same warehouse contents + same (fixture_id, decision_at)
=> byte-identical canonical JSON and identical payload hash. Snapshot
identity = canonical fixture id + decision_at + payload hash
(``sha256`` over the canonical payload with ``payload_hash`` nulled).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from trader.football.snapshot import canonical_json
from trader.football.timeutil import canonical_utc

#: Payload contract version for this builder's output.
FEATURE_SNAPSHOT_VERSION = 1

#: Recent-form window size (matches), v1 scope.
RECENT_FORM_WINDOW = 10

#: Providers that may own the elo lane (breakpoint detection domain).
_ELO_PROVIDERS = ("clubelo", "computed-elo")


class UnknownFixtureError(KeyError):
    """Raised when the fixture is not (yet) in the warehouse."""


def _pit_observations(
    warehouse,
    *,
    entity_type: str,
    entity_id: str,
    feature_key: str,
    cutoff_at: str,
) -> list[dict]:
    """All observations visible at the cutoff, deterministic order.

    Same PIT boundary as ``FootballWarehouse.observation_as_of``
    (observed_at <= cutoff AND fetched_at <= cutoff, canonical-UTC
    string comparison), but returns the FULL visible history ordered
    oldest-first — the basis for both as-of selection and the elo
    source-breakpoint scan.
    """
    cutoff = canonical_utc(cutoff_at)
    rows = warehouse.conn.execute(
        """
        SELECT observed_at, provider, provider_entity_id, fetched_at,
               provider_updated_at, source_status, raw_payload_hash,
               value_json
        FROM feature_observations
        WHERE entity_type = ? AND entity_id = ? AND feature_key = ?
          AND observed_at <= ?
          AND fetched_at <= ?
        ORDER BY observed_at ASC, fetched_at ASC, id ASC
        """,
        (entity_type, entity_id, feature_key, cutoff, cutoff),
    ).fetchall()
    return [
        {
            "observed_at": r[0],
            "provider": r[1],
            "provider_entity_id": r[2],
            "fetched_at": r[3],
            "provider_updated_at": r[4],
            "source_status": r[5],
            "raw_payload_hash": r[6],
            "value_json": r[7],
        }
        for r in rows
    ]


def _elo_source_breakpoints(history: list[dict]) -> list[dict]:
    """Dates the elo provider channel switched for this team (#126 P2-1).

    Scans the visible (PIT) elo observation history in observed_at
    order; every adjacent pair with a different provider yields one
    breakpoint ``{"observed_at", "from", "to"}``. Ties on observed_at
    keep the insertion order from the query (deterministic). Only the
    two legal elo-lane providers participate; other provider values
    are filtered out upstream (silently, by the caller's provider
    allow-list) — this function documents that behavior rather than
    raising: an unknown provider is treated as out-of-lane, not an
    error.
    """
    breakpoints: list[dict] = []
    previous: str | None = None
    for obs in history:
        provider = obs["provider"]
        if previous is not None and provider != previous:
            breakpoints.append(
                {
                    "observed_at": obs["observed_at"],
                    "from": previous,
                    "to": provider,
                }
            )
        previous = provider
    return breakpoints


def _elo_feature(
    warehouse, team_id: str, cutoff_at: str
) -> dict[str, Any]:
    history = _pit_observations(
        warehouse,
        entity_type="team",
        entity_id=team_id,
        feature_key="elo",
        cutoff_at=cutoff_at,
    )
    history = [obs for obs in history if obs["provider"] in _ELO_PROVIDERS]
    if not history:
        return {
            "value": None,
            "provider": None,
            "observed_at": None,
            "source_breakpoints": [],
            "reason": "no_elo_observation_visible_at_decision_at",
        }
    latest = history[-1]
    try:
        value = json.loads(latest["value_json"])["elo"]
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError(
            f"malformed elo payload for team {team_id!r} at "
            f"{latest['observed_at']}: {exc}"
        ) from exc
    return {
        "value": value,
        "provider": latest["provider"],
        "observed_at": latest["observed_at"],
        "source_breakpoints": _elo_source_breakpoints(history),
        "reason": None,
    }


def _recent_form_feature(
    warehouse, team_id: str, cutoff_at: str, season: str | None = None
) -> dict[str, Any]:
    """Aggregate the team's last ``RECENT_FORM_WINDOW`` visible results.

    PIT window boundary: a match counts only if a football-data
    ``final_score`` observation for it is visible at the cutoff
    (observed_at <= cutoff AND fetched_at <= cutoff). A match whose
    kickoff already passed but whose score was acquired after the
    cutoff is INVISIBLE — the score was not knowable at decision
    time and must not leak hindsight into the aggregation.

    Season boundary (#457 freshness fix): when ``season`` is
    given, only fixtures from the SAME season as the target fixture
    count. A window=10 over a new season's opening weeks otherwise
    mixes last season's May fixtures into "recent form" — a
    five-month-old match is not recent form. A short current season
    simply yields fewer than ``window`` matches (honest shortage,
    never cross-season padding).
    """
    cutoff = canonical_utc(cutoff_at)
    rows = warehouse.conn.execute(
        """
        SELECT f.canonical_fixture_id,
               f.kickoff_at,
               f.home_team_id,
               f.away_team_id,
               o.observed_at,
               o.value_json
        FROM feature_observations o
        JOIN fixtures f
          ON f.canonical_fixture_id = o.entity_id
        WHERE o.entity_type = 'fixture'
          AND o.feature_key = 'final_score'
          AND o.provider = 'football-data'
          AND o.source_status = 'fresh'
          AND o.value_json IS NOT NULL
          AND o.observed_at <= ?
          AND o.fetched_at <= ?
          AND (f.home_team_id = ? OR f.away_team_id = ?)
          AND (? IS NULL OR f.season = ?)
        ORDER BY f.kickoff_at DESC, f.canonical_fixture_id DESC,
                 o.observed_at DESC, o.fetched_at DESC, o.id DESC
        """,
        (cutoff, cutoff, team_id, team_id, season, season),
    ).fetchall()
    if not rows:
        return {
            "window": RECENT_FORM_WINDOW,
            "matches": [],
            "wins": None,
            "draws": None,
            "losses": None,
            "goals_for": None,
            "goals_against": None,
            "reason": "no_completed_match_visible_at_decision_at",
        }
    # one row per fixture: query order guarantees the latest
    # acquisition of a re-fetched final_score comes first
    seen: set[str] = set()
    matches: list[dict[str, Any]] = []
    for (
        fixture_id, kickoff, home_id, away_id, observed_at, value_json
    ) in rows:
        if fixture_id in seen:
            continue
        seen.add(fixture_id)
        try:
            value = json.loads(value_json)
            home_goals = int(value["home_goals"])
            away_goals = int(value["away_goals"])
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(
                f"malformed final_score payload for {fixture_id}: {exc}"
            ) from exc
        if home_id == team_id:
            gf, ga = home_goals, away_goals
        else:
            gf, ga = away_goals, home_goals
        matches.append(
            {
                "fixture_id": fixture_id,
                "kickoff_at": kickoff,
                "observed_at": observed_at,
                "goals_for": gf,
                "goals_against": ga,
                "result": "W" if gf > ga else ("D" if gf == ga else "L"),
            }
        )
        if len(matches) == RECENT_FORM_WINDOW:
            break
    return {
        "window": RECENT_FORM_WINDOW,
        "matches": matches,
        "wins": sum(1 for m in matches if m["result"] == "W"),
        "draws": sum(1 for m in matches if m["result"] == "D"),
        "losses": sum(1 for m in matches if m["result"] == "L"),
        "goals_for": sum(m["goals_for"] for m in matches),
        "goals_against": sum(m["goals_against"] for m in matches),
        "reason": None,
    }


def _fixture_feature(
    warehouse,
    *,
    fixture_id: str,
    feature_key: str,
    cutoff_at: str,
) -> dict | None:
    """PIT-latest observation for THIS fixture's feature key."""
    history = _pit_observations(
        warehouse,
        entity_type="fixture",
        entity_id=fixture_id,
        feature_key=feature_key,
        cutoff_at=cutoff_at,
    )
    return history[-1] if history else None


def _injuries_feature(
    warehouse, *, fixture_id: str, home_name: str, away_name: str,
    cutoff_at: str,
) -> dict[str, Any]:
    obs = _fixture_feature(
        warehouse, fixture_id=fixture_id,
        feature_key="injuries", cutoff_at=cutoff_at,
    )
    if obs is None:
        return {
            "home_count": None,
            "away_count": None,
            "unattributed_count": None,
            "observed_at": None,
            "reason": "no_injuries_observation_visible_at_decision_at",
        }
    # Review P1: degradation rows (unavailable / fetch_failed) carry
    # value_json=None. Reading them as 0/0/0 would fabricate "no
    # injuries" AND silently overwrite earlier fresh data. Fail to
    # explicit nulls + reason instead.
    if obs["source_status"] != "fresh" or obs["value_json"] is None:
        return {
            "home_count": None,
            "away_count": None,
            "unattributed_count": None,
            "observed_at": obs["observed_at"],
            "reason": (
                "injuries_observation_not_fresh_at_decision_at:"
                f"{obs['source_status']}"
            ),
        }
    records: list[dict] = []
    if obs["value_json"] is not None:
        try:
            parsed = json.loads(obs["value_json"])
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"malformed injuries payload for {fixture_id}: {exc}"
            ) from exc
        if isinstance(parsed, list):
            records = [r for r in parsed if isinstance(r, dict)]
    names = {
        home_name.lower(): "home",
        away_name.lower(): "away",
    }
    counts = {"home": 0, "away": 0, "unattributed": 0}
    for record in records:
        side = names.get(str(record.get("team") or "").lower())
        if side is None:
            # PR discipline: never guess attribution — an unmatched
            # provider team name is counted, but separately.
            side = "unattributed"
        counts[side] += 1
    return {
        "home_count": counts["home"],
        "away_count": counts["away"],
        "unattributed_count": counts["unattributed"],
        "observed_at": obs["observed_at"],
        "reason": None,
    }


def _lineups_feature(
    warehouse, *, fixture_id: str, home_name: str, away_name: str,
    cutoff_at: str,
) -> dict[str, Any]:
    obs = _fixture_feature(
        warehouse, fixture_id=fixture_id,
        feature_key="lineups", cutoff_at=cutoff_at,
    )
    if obs is None:
        return {
            "home_published": None,
            "away_published": None,
            "observed_at": None,
            "reason": "no_lineups_observation_visible_at_decision_at",
        }
    # Review P2-1: fetch_failed is a transport failure, not a
    # "checked, not yet published" probe — do not disguise it as
    # published=False. unavailable stays the legitimate pre-publication
    # signal (published=False, reason=None).
    if obs["source_status"] == "fetch_failed":
        return {
            "home_published": None,
            "away_published": None,
            "observed_at": obs["observed_at"],
            "reason": "lineups_fetch_failed_at_decision_at",
        }
    published = (
        obs["source_status"] == "fresh" and obs["value_json"] is not None
    )
    sides: set[str] = set()
    if published:
        try:
            value = json.loads(obs["value_json"])
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"malformed lineups payload for {fixture_id}: {exc}"
            ) from exc
        names = {
            str((side or {}).get("team") or "").lower(): key
            for key, side in (value or {}).items()
            if isinstance(side, dict)
        }
        if home_name.lower() in names:
            sides.add("home")
        if away_name.lower() in names:
            sides.add("away")
    return {
        "home_published": ("home" in sides) if published else False,
        "away_published": ("away" in sides) if published else False,
        "observed_at": obs["observed_at"],
        "reason": None,
    }


def _team_names(warehouse, *team_ids: str) -> dict[str, str]:
    names: dict[str, str] = {}
    for team_id in team_ids:
        row = warehouse.conn.execute(
            "SELECT name FROM teams WHERE canonical_team_id = ?",
            (team_id,),
        ).fetchone()
        names[team_id] = row[0] if row else team_id
    return names


def build_feature_snapshot_v1(
    warehouse,
    *,
    fixture_id: str,
    decision_at: str,
) -> dict[str, Any]:
    """Build the match-level feature snapshot payload (deterministic).

    Pure function of (warehouse contents visible at ``decision_at``,
    fixture_id, decision_at). Returns the payload dict including the
    stamped ``payload_hash`` (sha256 over the canonical JSON of the
    payload with ``payload_hash`` nulled). Same inputs => identical
    bytes => identical hash. Missing-but-checkable features are
    null + reason; nothing is fabricated.

    Known rebuild-drift boundary (accepted, fail-closed): recent-form
    ordering and team-name attribution read the fixtures/teams tables'
    CURRENT revisions, not PIT revisions; a post-decision reschedule,
    side flip, or rename changes rebuild output and raises
    FeatureSnapshotDriftError rather than silently diverging.
    """
    fixture = warehouse.get_fixture(fixture_id)
    if fixture is None:
        raise UnknownFixtureError(
            f"unknown fixture {fixture_id!r} in warehouse"
        )
    cutoff = canonical_utc(decision_at)
    kickoff_at = warehouse.kickoff_as_of(fixture_id, cutoff)
    if kickoff_at is None:
        raise UnknownFixtureError(
            f"no kickoff revision visible for fixture {fixture_id!r} "
            f"at decision_at {cutoff!r}"
        )
    home_id = fixture["home_team_id"]
    away_id = fixture["away_team_id"]
    names = _team_names(warehouse, home_id, away_id)

    fixture_season = fixture.get("season")

    def _team_block(team_id: str) -> dict[str, Any]:
        return {
            "team_id": team_id,
            "elo": _elo_feature(warehouse, team_id, cutoff),
            "recent_form": _recent_form_feature(
                warehouse, team_id, cutoff, season=fixture_season
            ),
        }

    injuries = _injuries_feature(
        warehouse,
        fixture_id=fixture_id,
        home_name=names[home_id],
        away_name=names[away_id],
        cutoff_at=cutoff,
    )
    lineups = _lineups_feature(
        warehouse,
        fixture_id=fixture_id,
        home_name=names[home_id],
        away_name=names[away_id],
        cutoff_at=cutoff,
    )
    payload: dict[str, Any] = {
        "schema_version": FEATURE_SNAPSHOT_VERSION,
        "fixture_id": fixture_id,
        "decision_at": cutoff,
        "kickoff_at": kickoff_at,
        "home": _team_block(home_id),
        "away": _team_block(away_id),
        "injuries": injuries,
        "lineups": lineups,
    }
    payload["payload_hash"] = feature_snapshot_hash(payload)
    return payload


def feature_snapshot_hash(payload: dict[str, Any]) -> str:
    """sha256 over canonical JSON with ``payload_hash`` nulled."""
    data = dict(payload)
    data["payload_hash"] = None
    return "sha256:" + hashlib.sha256(
        canonical_json(data).encode("utf-8")
    ).hexdigest()


def persist_feature_snapshot_v1(
    warehouse,
    payload: dict[str, Any],
    *,
    now: str,
) -> str:
    """Append-only insert-or-verify into ``football_feature_snapshots``.

    Idempotent for identical (fixture_id, decision_at, hash) rebuilds
    (zero duplicate rows); hash drift for the same audit key raises
    :class:`~trader.football.warehouse.FeatureSnapshotDriftError`
    instead of rewriting evidence.
    """
    payload_hash = payload["payload_hash"]
    payload_json = canonical_json(payload)
    warehouse.record_feature_snapshot(
        fixture_id=payload["fixture_id"],
        decision_at=payload["decision_at"],
        payload_hash=payload_hash,
        payload_json=payload_json,
        now=canonical_utc(now),
    )
    return payload_hash


__all__ = [
    "FEATURE_SNAPSHOT_VERSION",
    "RECENT_FORM_WINDOW",
    "UnknownFixtureError",
    "build_feature_snapshot_v1",
    "feature_snapshot_hash",
    "persist_feature_snapshot_v1",
]
