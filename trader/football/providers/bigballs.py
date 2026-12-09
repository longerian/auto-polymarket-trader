"""BigBallsData free-tier adapter (issue #597 supply-diversification).

Source: https://api.bigballsdata.com — free registered API key
(BIGBALLS_API_KEY, 1000 req/day free tier; xG requires the paid Solo
plan so it is NOT collected here — missing is honest, never fabricated).

Collected features (three we never had from one free source):
- final_score  (fixture): live results, ~30 min after full time —
  faster than the football-data CSV morning refresh;
- team_stats   (fixture): shots/SOT/posession/corners/passes per side —
  finer than football-data CSV (adds shots_inside_box, saves, etc.);
- lineups      (fixture): starting XI per side with jersey/position —
  pre-match evidence the warehouse never had before.

Contract (same hard rules as every adapter):
- writes ONLY through the Phase A warehouse (append-only, PIT
  observed_at/fetched_at, raw artifact archive, immutable aliases);
- occurrence_key: "league" for domestic league matches (one pairing per
  league edition, matches the ESPN domestic pattern);
- failures isolated per league/date by the orchestrator (#196
  pattern): one outage degrades one source, never the whole ingest;
- the key is resolved fail-closed (BIGBALLS_API_KEY missing => the
  stage refuses to start — no unauthenticated request, ever) and never
  appears in reports/outcomes/errors.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers.base import (
    IngestOutcome,
    ProviderDataError,
    ProviderFetchError,
    payload_text,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.timeutil import canonical_utc

PROVIDER = "bigballs-data"

API_BASE = "https://api.bigballsdata.com/v1"

#: canonical warehouse competition id -> BigBallsData league key (add-only).
BIGBALLS_COMPETITIONS: dict[str, str] = {
    "eng.1": "epl",
    "esp.1": "laliga",
    "ita.1": "seriea",
    "ger.1": "bundesliga",
    "fra.1": "ligue1",
    "ucl": "ucl",
}

#: Country mnemonic per competition (league pair form 'eng' + tier 1
#: -> canonical 'eng.1'; the display name for team minting lives in
#: COMPETITION_COUNTRY_NAMES).
COMPETITION_COUNTRIES: dict[str, str] = {
    "eng.1": "eng",
    "esp.1": "esp",
    "ita.1": "ita",
    "ger.1": "ger",
    "fra.1": "fra",
    "ucl": "europe",
}

#: Display country name for genuinely-new team rows.
COMPETITION_COUNTRY_NAMES: dict[str, str] = {
    "eng.1": "england",
    "esp.1": "spain",
    "ita.1": "italy",
    "ger.1": "germany",
    "fra.1": "france",
    "ucl": "europe",
}

#: League kind: domestic leagues vs the UCL cup.
COMPETITION_KINDS: dict[str, str] = {
    "ucl": "cup",
}

#: Domestic league tier (schema v3: league kind requires country+tier).
COMPETITION_TIERS: dict[str, int] = {
    "eng.1": 1,
    "esp.1": 1,
    "ita.1": 1,
    "ger.1": 1,
    "fra.1": 1,
}

#: Full-time offset for PIT honesty on finished matches (same anchor
#: as the football-data/espn adapters: result knowable ~2h post kickoff).
_FULL_TIME_OFFSET_HOURS = 2

_OCCURRENCE_LEAGUE = "league"


class BigBallsSecretMissingError(RuntimeError):
    """BIGBALLS_API_KEY is not set; the stage refuses to start."""


def resolve_api_key(env=None) -> str:
    """Fail-closed secret resolution (never logged, never defaulted)."""
    import os

    source = os.environ if env is None else env
    key = (source.get("BIGBALLS_API_KEY") or "").strip()
    if not key:
        raise BigBallsSecretMissingError(
            "BIGBALLS_API_KEY is not set; bigballs-data provider refuses "
            "to start (fail-closed: no request is ever sent without a "
            "secret)"
        )
    return key


def matches_url(league_key: str, date: str) -> str:
    return f"{API_BASE}/matches?sport=football&league={league_key}&date={date}"


def _auth_headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def fetch_bigballs_matches(
    league_key: str,
    date: str,
    *,
    api_key: str,
    fetch=None,
):
    """Fetch one day of matches (raises ProviderFetchError)."""
    import httpx

    url = matches_url(league_key, date)
    try:
        response = httpx.get(
            url,
            timeout=20.0,
            headers=_auth_headers(api_key),
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ProviderFetchError(f"GET {url} failed: {exc}") from exc
    return response.content


def fetch_match_detail(path: str, *, api_key: str, fetch=None):
    """GET a /v1 sub-resource (statistics, lineups, events)."""
    import httpx

    url = f"{API_BASE}{path}"
    headers = _auth_headers(api_key)
    if fetch is not None:
        return fetch(url, headers)
    try:
        response = httpx.get(url, timeout=20.0, headers=headers)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ProviderFetchError(f"GET {url} failed: {exc}") from exc
    return response.content


def _season_label(date: str) -> str:
    """2026-27 style label from a match date (Aug-Jun split)."""
    d = datetime.strptime(date, "%Y-%m-%d")
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def _result_letter(home_goals, away_goals) -> str:
    if home_goals > away_goals:
        return "H"
    if home_goals < away_goals:
        return "A"
    return "D"


def _parse_matches(payload) -> list[dict]:
    """Parse /v1/matches into normalized event dicts (fail-closed)."""
    if isinstance(payload, (str, bytes)):
        try:
            document = json.loads(payload_text(payload))
        except ValueError as exc:
            raise ProviderDataError(f"bigballs payload not JSON: {exc}") from exc
    else:
        document = payload
    if not isinstance(document, dict) or not isinstance(document.get("data"), list):
        raise ProviderDataError("bigballs matches payload has no data list")
    events = []
    for m in document["data"]:
        try:
            kickoff = canonical_utc(m["kickoff_utc"])
            home = m["home"]
            away = m["away"]
            score = m.get("score")
            events.append(
                {
                    "match_id": str(m["id"]),
                    "kickoff_utc": kickoff,
                    "home_name": str(home["name"]),
                    "away_name": str(away["name"]),
                    "status": str(m.get("status") or ""),
                    "score": (
                        {
                            "home_goals": int(score["home"]),
                            "away_goals": int(score["away"]),
                        }
                        if isinstance(score, dict)
                        and score.get("home") is not None
                        else None
                    ),
                }
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderDataError(f"bigballs match malformed: {exc}") from exc
    return events


def ingest_bigballs_day(
    warehouse,
    payload,
    *,
    competition: str,
    date: str,
    api_key: str,
    fetched_at: str,
    now: str,
    raw_root=None,
    fetch=None,
) -> IngestOutcome:
    """Normalize + persist one day of one league (matches+stats+lineups)."""
    league_key = BIGBALLS_COMPETITIONS[competition]
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"{league_key}/{date}", status="fresh"
    )
    fetch_utc = canonical_utc(fetched_at)
    payload_bytes = payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
    payload_hash = raw_payload_hash(payload_bytes)
    if raw_root is not None:
        artifact = persist_raw_artifact(
            raw_root, PROVIDER, payload_bytes,
            name=f"{league_key}-{date}-{payload_hash[7:15]}.json",
        )
        outcome.raw_artifact = str(artifact)

    events = _parse_matches(payload_bytes)
    if competition in COMPETITION_TIERS:
        # league namespace: (country, tier) — 'eng.1' key form is a
        # convenience alias for the CLI, never passed through as a
        # non-league key (normalize_name would turn '.' into '-').
        country = COMPETITION_COUNTRIES[competition]
        competition_id = canonical_competition_id(
            country=country, tier=COMPETITION_TIERS[competition]
        )
    else:
        competition_id = canonical_competition_id(key=competition)
    country = COMPETITION_COUNTRIES[competition]
    kind = COMPETITION_KINDS.get(competition, "league")
    season_label = _season_label(date)

    warehouse.upsert_competition(
        competition_id,
        league_key,
        kind=kind,
        country=country,
        tier=COMPETITION_TIERS.get(competition),
        now=now,
    )
    # competition alias: country must be the mnemonic 'eng', not the
    # display 'england' — canonical_competition_id(country='eng', tier=1)
    # yields 'eng.1' (normalize keeps dots for the pair form only via
    # the pair constructor itself).
    warehouse.alias_competition(PROVIDER, league_key, competition_id)

    for ev in events:
        home_slug = canonical_team_id(ev["home_name"])
        away_slug = canonical_team_id(ev["away_name"])
        home_id = _resolve_existing_team(warehouse, ev["home_name"], home_slug) or home_slug
        away_id = _resolve_existing_team(warehouse, ev["away_name"], away_slug) or away_slug
        fixture_id = canonical_fixture_id(
            competition_id, home_id, away_id,
            season=season_label,
            occurrence_key=_OCCURRENCE_LEAGUE,
        )
        country_display = COMPETITION_COUNTRY_NAMES[competition]
        for team_id, name in ((home_id, ev["home_name"]), (away_id, ev["away_name"])):
            if not warehouse.team_exists(team_id):
                warehouse.upsert_team(team_id, name, country_display, now=now)
                outcome.teams_written += 1
            warehouse.alias_team(PROVIDER, _team_alias_key(ev["match_id"], name), team_id)
        warehouse.upsert_fixture(
            fixture_id, competition_id, ev["kickoff_utc"], home_id, away_id,
            provider=PROVIDER,
            provider_fixture_id=ev["match_id"],
            provider_observed_at=fetch_utc,
            now=now, season=season_label,
            occurrence_key=_OCCURRENCE_LEAGUE,
            kickoff_precision="exact",
        )
        warehouse.alias_fixture(PROVIDER, ev["match_id"], fixture_id)
        outcome.fixtures_written += 1

        if ev["score"] is None:
            continue  # unplayed: schedule identity only, never fabricated

        # finished: enrich with team stats + lineups (best-effort, isolated).
        # i603 merge rule: when the pre-match lineups window (#603,
        # scripts/bigballs_lineups_window.py) already captured a fresh
        # lineups observation for this fixture, the post-match fetch is
        # SKIPPED — same evidence, one request saved, no duplicate row.
        # The window is the primary path; this enrichment is the
        # backstop for fixtures the window missed (cron gap / provider
        # late publication), not a mandatory second copy.
        stats_home, stats_away = _fetch_stats(
            ev["match_id"], api_key=api_key, fetch=fetch
        )
        lineups = (
            None
            if _has_fresh_lineups(warehouse, fixture_id, now)
            else _fetch_lineups(ev["match_id"], api_key=api_key, fetch=fetch)
        )
        kickoff_dt = datetime.fromisoformat(ev["kickoff_utc"])
        observed_utc = canonical_utc(
            (kickoff_dt + timedelta(hours=_FULL_TIME_OFFSET_HOURS)).isoformat()
        )
        from trader.football.snapshot import canonical_json

        value = {
            **ev["score"],
            "result": _result_letter(ev["score"]["home_goals"], ev["score"]["away_goals"]),
        }
        if stats_home and stats_away:
            value["hs"] = stats_home.get("total_shots")
            value["as_"] = stats_away.get("total_shots")
            value["hst"] = stats_home.get("shots_on_target")
            value["ast"] = stats_away.get("shots_on_target")
        value = {k: v for k, v in value.items() if v is not None}
        warehouse.record_observation(
            entity_type="fixture",
            entity_id=fixture_id,
            feature_key="final_score",
            observed_at=observed_utc,
            provider=PROVIDER,
            provider_entity_id=ev["match_id"],
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=payload_hash,
            value_json=canonical_json(value),
        )
        outcome.observations_recorded += 1
        if stats_home and stats_away:
            warehouse.record_observation(
                entity_type="fixture",
                entity_id=fixture_id,
                feature_key="team_stats",
                observed_at=observed_utc,
                provider=PROVIDER,
                provider_entity_id=ev["match_id"],
                fetched_at=fetch_utc,
                provider_updated_at=None,
                source_status="fresh",
                raw_payload_hash=payload_hash,
                value_json=canonical_json(
                    {"home": stats_home, "away": stats_away}
                ),
            )
            outcome.observations_recorded += 1
        if lineups:
            # i603 P1-1 (review): persist in the SAME normalized shape
            # the window script writes ({side: {team, starters}}) — the
            # snapshot consumer's side matching requires the dict form
            # with a "team" name; the raw list form is read as
            # not-published. Partial lineups refused on the same
            # 11-starters rule as the window.
            try:
                normalized_lineups = _normalize_lineups(
                    lineups,
                    home_name=ev["home_name"],
                    away_name=ev["away_name"],
                )
            except ValueError:
                normalized_lineups = None
            if normalized_lineups is not None:
                warehouse.record_observation(
                    entity_type="fixture",
                    entity_id=fixture_id,
                    feature_key="lineups",
                    observed_at=canonical_utc(
                        ev["kickoff_utc"]
                    ),  # lineup publish ~pre-kickoff, PIT-honest
                    provider=PROVIDER,
                    provider_entity_id=ev["match_id"],
                    fetched_at=fetch_utc,
                    provider_updated_at=None,
                    source_status="fresh",
                    raw_payload_hash=payload_hash,
                    value_json=canonical_json(normalized_lineups),
                )
                outcome.observations_recorded += 1
    return outcome


def _has_fresh_lineups(warehouse, fixture_id: str, now: str) -> bool:
    """True when ANY fresh lineups observation exists for the fixture.

    i603 merge rule (P1-2: provider-scoped + same-UTC-day): the pre-match window writes PIT-honest
    (observed_at=fetched_at) lineups; once present, the post-match
    enrichment need not spend a second request on the same evidence.
    """
    day_start = canonical_utc(now)[:10] + "T00:00:00+00:00"
    row = warehouse.conn.execute(
        """
        SELECT 1 FROM feature_observations
        WHERE entity_type = 'fixture' AND entity_id = ?
          AND feature_key = 'lineups' AND source_status = 'fresh'
          AND provider = ?
          AND fetched_at >= ?
        LIMIT 1
        """,
        (fixture_id, PROVIDER, day_start),
    ).fetchone()
    return row is not None


def _normalize_lineups(
    lineups: dict, *, home_name: str, away_name: str
) -> dict:
    """Validate + normalize a raw bigballs lineups payload.

    Raw shape: {side: [players]}. Normalized shape (the snapshot
    consumer contract): {side: {"team": name, "starters": [...]}}.
    Raises ValueError on a partial lineup (not exactly 11 starters
    per side) — never record a partial lineup as confirmed evidence.

    Shared by the pre-match window (scripts/bigballs_lineups_window
    .py keeps its own copy pending a provider-level consolidation)
    and the post-match backstop here (i603 P1-1).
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


def _team_alias_key(match_id: str, name: str) -> str:
    """Stable provider-side team alias (name-based; ids are per-match)."""
    return canonical_team_id(name)


def _fetch_stats(match_id: str, *, api_key: str, fetch=None):
    try:
        raw = fetch_match_detail(
            f"/matches/{match_id}/statistics", api_key=api_key, fetch=fetch
        )
        doc = json.loads(payload_text(raw))
        data = doc.get("data") or {}
        home, away = data.get("home"), data.get("away")
        if home and away:
            return home, away
        return None, None
    except (ProviderFetchError, ValueError):
        return None, None  # fail-soft enrichment, never blocks the score


def _fetch_lineups(match_id: str, *, api_key: str, fetch=None):
    try:
        raw = fetch_match_detail(
            f"/stored/matches/{match_id}/lineups", api_key=api_key, fetch=fetch
        )
        doc = json.loads(payload_text(raw))
        data = doc.get("data") or {}
        home, away = data.get("home"), data.get("away")
        if home and away:
            return {"home": home, "away": away}
        return None
    except (ProviderFetchError, ValueError):
        return None


def _resolve_existing_team(warehouse, name: str, slug: str):
    """Resolve onto an EXISTING warehouse team (ESPN #443 pattern).

    Two deterministic tiers only: exact canonical slug, then the
    curated alias-group match (:func:`match_team`). ``None`` means a
    genuinely new team — the caller mints a fresh canonical id.
    Existing rows are NEVER rewritten.
    """
    if warehouse.team_exists(slug):
        return slug
    from trader.football.team_aliases import match_team

    rows = warehouse.conn.execute(
        "SELECT canonical_team_id, name FROM teams"
    ).fetchall()
    matched, _candidates = match_team(
        name, [(str(row[0]), str(row[1])) for row in rows]
    )
    return matched


__all__ = [
    "BIGBALLS_COMPETITIONS",
    "BigBallsSecretMissingError",
    "PROVIDER",
    "fetch_bigballs_matches",
    "ingest_bigballs_day",
    "resolve_api_key",
]

