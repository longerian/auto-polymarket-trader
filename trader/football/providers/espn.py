"""ESPN public soccer API adapter (issue #443: warehouse UCL/UEL 补源).

Free route (user ruling 2026-10-21, api-football paid plan rejected):
the ESPN *site* API — keyless, stable JSON, no scraping.

- ``https://site.api.espn.com/apis/site/v2/sports/soccer/<slug>/scoreboard``
  (fixtures + results; ``?dates=YYYYMMDD`` SINGLE date only — a
  ``YYYYMMDD-YYYYMMDD`` range is rejected with HTTP 400, so windowed
  backfills page one request per date);
- scope: the UEFA club cups the warehouse lacked (``ucl`` →
  ``uefa.champions``, ``uel`` → ``uefa.europa``), add-only.

Contract notes (same Phase A/B hard rules as every adapter here):

- **occurrence_key** = the event's stage slug from
  ``event.season.slug`` (e.g. ``league-phase``) — provider-NEUTRAL,
  kickoff-independent, and unique per pairing within one edition
  stage: the 2024+ Swiss League Phase plays each pairing at most
  once, and knockout legs reverse the home/away order (the canonical
  id carries the ordered pairing, so leg 1/leg 2 never collide).
  An event without a stage slug fails closed (identity stays
  unresolved rather than merged onto a guessed key).
- **Elo / recent form / H2H / standings**: NOT fetched. The #427
  saturated snapshot recomputes all four from ``final_score``
  observations already in the warehouse, so this adapter only feeds
  finished-match results (+ shots/SOT when ESPN reports them) into
  the same append-only pipeline Football-Data writes to. xG stays
  unavailable (no free euro xG source; missing ⇒ null, never
  fabricated — #427 contract).
- **five-big-league teams**: NEVER rewritten. An ESPN team name that
  canonicalizes onto an existing warehouse team keeps that domestic
  row untouched (country/name preserved) — their UCL fixtures are new
  rows under the ``ucl``/``uel`` cup competition, and the saturated
  builder automatically blends domestic + euro history (the #443
  league-fallback path).
- failures are isolated per competition/date by the orchestrator
  (#196 Understat pattern): an outage degrades ONE source to an
  observable ``fetch_failed`` outcome, never the whole ingest.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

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

PROVIDER = "espn"

#: Base URL of the ESPN site API (NOT site.web — see module docstring).
ESPN_SITE_API_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"

#: Canonical warehouse competition id → ESPN league slug (add-only;
#: unknown competitions fail closed rather than guessing a slug).
ESPN_COMPETITIONS: dict[str, str] = {
    "ucl": "uefa.champions",
    "uel": "uefa.europa",
}

#: Estimated full-time offset after kickoff (observed_at basis — same
#: honesty anchor as the Football-Data adapter: the result became
#: knowable at full time, ~kickoff + 2h).
_FULL_TIME_OFFSET_HOURS = 2

#: Country placeholder for teams whose only warehouse presence is a
#: euro cup (ESPN does not expose the club's home country on the
#: scoreboard payload). Informational only — never part of any
#: identity/alias decision (identity is the canonical name slug).
EURO_CUP_COUNTRY = "europe"

_SEASON_LABEL_RE = re.compile(r"(\d{4})\s*[-/]\s*(\d{2,4})")

_STAT_TOTAL_SHOTS = "totalShots"
_STAT_SHOTS_ON_TARGET = "shotsOnTarget"


def espn_slug(competition: str) -> str:
    """ESPN league slug for a canonical warehouse competition id.

    Fail-closed on unknown competitions (no slug guessing).
    """
    slug = ESPN_COMPETITIONS.get(competition)
    if slug is None:
        raise ValueError(
            f"competition {competition!r} not in the ESPN scope "
            f"{sorted(ESPN_COMPETITIONS)}; add it explicitly instead "
            "of guessing its slug"
        )
    return slug


def scoreboard_url(competition: str, date: str | None = None) -> str:
    """Scoreboard URL for one competition (optional single date)."""
    url = f"{ESPN_SITE_API_BASE}/{espn_slug(competition)}/scoreboard"
    if date is not None:
        url = f"{url}?dates={date}"
    return url


def fetch_espn_scoreboard(
    competition: str,
    *,
    date: str | None = None,
    fetch: Fetch | None = None,
) -> "str | bytes":
    """Fetch one scoreboard payload (raises ProviderFetchError)."""
    if fetch is None:
        from trader.football.providers.base import http_fetch_bytes

        fetch = http_fetch_bytes
    return fetch(scoreboard_url(competition, date))


def default_espn_dates(
    now: datetime | None = None,
    *,
    lookback_days: int = 3,
    lookahead_days: int = 4,
) -> list[str]:
    """Default date window: lookback + lookahead around today (UTC).

    Euro cup rounds spread over Tue/Wed/Thu evenings; a short lookback
    means the morning-after daily ingest still sees yesterday's
    finished results even when the default (dateless) scoreboard has
    rolled over. #512: the window ALSO looks FORWARD — midweek UCL/UEL
    fixtures (Tue-Thu) fall outside a lookback-only window on
    Monday/Tuesday mornings, leaving the warehouse without the week's
    euro fixtures exactly when the market list is full of them (the
    2026-11-03 v1s collapse: UEL Nov fixtures = 0). Returns
    ``YYYYMMDD`` strings, oldest first.
    """
    moment = now or datetime.now(timezone.utc)
    return [
        (moment + timedelta(days=fwd)).strftime("%Y%m%d")
        for fwd in range(-lookback_days, lookahead_days + 1)
    ]


def _season_label(payload: dict) -> str:
    """Edition label (``2026-27``) from the league season metadata."""
    leagues = payload.get("leagues") or []
    if not isinstance(leagues, list) or not leagues:
        raise ProviderDataError("espn scoreboard payload has no leagues")
    season = leagues[0].get("season") or {}
    display = str(season.get("displayName") or "")
    match = _SEASON_LABEL_RE.search(display)
    if match:
        start = int(match.group(1))
        end_raw = match.group(2)
        end = int(end_raw) if len(end_raw) == 4 else (start + 1) % 100
        return f"{start}-{end:02d}"
    year = season.get("year")
    if isinstance(year, int):
        return f"{year}-{(year + 1) % 100:02d}"
    raise ProviderDataError(
        f"espn scoreboard payload has no parsable season label "
        f"(displayName={display!r}, year={season.get('year')!r})"
    )


def _stat_value(competitor: dict, name: str) -> int | None:
    for stat in competitor.get("statistics") or []:
        if stat.get("name") == name:
            raw = stat.get("displayValue")
            if raw in (None, ""):
                return None
            try:
                return int(str(raw))
            except ValueError:
                return None
    return None


def _result_letter(home_goals: int, away_goals: int) -> str:
    if home_goals > away_goals:
        return "H"
    if home_goals < away_goals:
        return "A"
    return "D"


def parse_espn_scoreboard(payload: "str | bytes | dict") -> list[dict]:
    """Parse one scoreboard payload into normalized event dicts.

    Structural validation is fail-closed (:class:`ProviderDataError`)
    on the first malformed event; nothing is guessed. Each event:

    - ``event_id`` — ESPN event id (provider alias key);
    - ``kickoff_utc`` / ``stage`` / ``completed``;
    - ``home`` / ``away`` — ``espn_id``, ``name``, ``goals``,
      ``shots``, ``sot`` (goals/shots only meaningful once the
      match is completed; ``None`` before that).
    """
    if isinstance(payload, (str, bytes)):
        import json

        try:
            document = json.loads(payload_text(payload))
        except ValueError as exc:
            raise ProviderDataError(
                f"espn scoreboard payload is not valid JSON: {exc}"
            ) from exc
    else:
        document = payload
    if not isinstance(document, dict):
        raise ProviderDataError("espn scoreboard payload is not an object")
    season_label = _season_label(document)
    events: list[dict] = []
    for event in document.get("events") or []:
        if not isinstance(event, dict):
            raise ProviderDataError("espn scoreboard event is not an object")
        event_id = str(event.get("id") or "").strip()
        date_raw = str(event.get("date") or "").strip()
        stage = str((event.get("season") or {}).get("slug") or "").strip()
        if not (event_id and date_raw and stage):
            raise ProviderDataError(
                f"espn event missing id/date/season.slug "
                f"(id={event_id!r}, date={date_raw!r}, stage={stage!r})"
            )
        try:
            kickoff_utc = canonical_utc(date_raw)
        except (ValueError, TypeError) as exc:
            raise ProviderDataError(
                f"espn event {event_id} has unparsable date {date_raw!r}"
            ) from exc
        competitions = event.get("competitions") or []
        if not isinstance(competitions, list) or not competitions:
            raise ProviderDataError(
                f"espn event {event_id} has no competition block"
            )
        competition = competitions[0]
        competitors = competition.get("competitors") or []
        if not isinstance(competitors, list) or len(competitors) != 2:
            raise ProviderDataError(
                f"espn event {event_id} does not carry exactly two "
                f"competitors (got {len(competitors)})"
            )
        status_type = ((competition.get("status") or {}).get("type")) or {}
        completed = bool(status_type.get("completed"))
        parsed_sides: dict[str, dict] = {}
        for competitor in competitors:
            side = competitor.get("homeAway")
            team = competitor.get("team") or {}
            espn_id = str(team.get("id") or competitor.get("id") or "").strip()
            name = str(team.get("displayName") or "").strip()
            if side not in ("home", "away") or not (espn_id and name):
                raise ProviderDataError(
                    f"espn event {event_id} competitor missing "
                    f"homeAway/id/displayName (side={side!r})"
                )
            if side in parsed_sides:
                raise ProviderDataError(
                    f"espn event {event_id} has two {side} competitors"
                )
            goals: int | None = None
            shots: int | None = None
            sot: int | None = None
            if completed:
                score_raw = competitor.get("score")
                try:
                    goals = int(str(score_raw))
                except (TypeError, ValueError) as exc:
                    raise ProviderDataError(
                        f"espn event {event_id}: completed match with "
                        f"unparsable score {score_raw!r} for {name}"
                    ) from exc
                shots = _stat_value(competitor, _STAT_TOTAL_SHOTS)
                sot = _stat_value(competitor, _STAT_SHOTS_ON_TARGET)
            parsed_sides[side] = {
                "espn_id": espn_id,
                "name": name,
                "goals": goals,
                "shots": shots,
                "sot": sot,
            }
        if "home" not in parsed_sides or "away" not in parsed_sides:
            raise ProviderDataError(
                f"espn event {event_id} lacks a home/away competitor"
            )
        events.append(
            {
                "event_id": event_id,
                "kickoff_utc": kickoff_utc,
                "stage": stage,
                "season_label": season_label,
                "completed": completed,
                "home": parsed_sides["home"],
                "away": parsed_sides["away"],
            }
        )
    return events


def _resolve_existing_team(warehouse, name: str, slug: str) -> str | None:
    """Resolve an ESPN display name onto an EXISTING warehouse team.

    Two deterministic tiers only (mirrors the #126 cold-start
    contract — never a fuzzy guess at identity-creation time):

    1. exact canonical slug (``Liverpool`` → ``liverpool``);
    2. curated alias-group match (:func:`match_team` — 100 iff the
       normalized names are equal or share a curated group; a unique
       hit wins, ties/misses return ``None``).

    ``None`` ⇒ the name is a genuinely new euro team and the caller
    mints a fresh canonical id from the ESPN display name.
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


def ingest_espn_scoreboard(
    warehouse,
    payload: "str | bytes | dict",
    *,
    competition: str,
    fetched_at: str,
    now: str,
    raw_root=None,
) -> IngestOutcome:
    """Normalize + persist one ESPN scoreboard payload (#443).

    Writes through the Phase A warehouse contract only: cup
    competition, teams (new euro teams only — existing five-league
    rows are NEVER rewritten), immutable ESPN aliases, canonical
    fixtures keyed by the stage occurrence discriminator, and
    append-only ``final_score`` observations (score + shots/SOT)
    stamped PIT-honest (``observed_at`` = full time ≈ kickoff + 2h,
    ``fetched_at`` = the real fetch instant). Unplayed fixtures
    persist schedule identity with NO result observation (never
    fabricated). Re-ingesting identical bytes is idempotent.
    """
    espn_slug(competition)  # fail-closed scope check
    outcome = IngestOutcome(
        provider=PROVIDER,
        source=espn_slug(competition),
        status="fresh",
    )
    fetch_utc = canonical_utc(fetched_at)
    competition_id = canonical_competition_id(key=competition)
    if isinstance(payload, dict):
        document = payload
        from trader.football.snapshot import canonical_json

        payload_bytes = canonical_json(payload).encode("utf-8")
    else:
        payload_bytes = payload if isinstance(payload, bytes) else str(
            payload
        ).encode("utf-8")
        # parse ONCE here (review P3): malformed bytes defer to
        # parse_espn_scoreboard below, which raises the contract
        # ProviderDataError.
        try:
            import json as _json

            document = _json.loads(payload_text(payload_bytes))
        except ValueError:
            document = None
    payload_hash = raw_payload_hash(payload_bytes)
    if raw_root is not None:
        artifact = persist_raw_artifact(
            raw_root,
            PROVIDER,
            payload_bytes,
            name=(
                f"{espn_slug(competition)}-{payload_hash[7:15]}.json"
            ),
        )
        outcome.raw_artifact = str(artifact)

    events = parse_espn_scoreboard(document if document is not None else payload)

    # -- pass 1: normalize the whole payload, no writes yet ----------
    normalized: list[dict] = []
    for event in events:
        home = event["home"]
        away = event["away"]
        home_slug = canonical_team_id(home["name"])
        away_slug = canonical_team_id(away["name"])
        home_id = _resolve_existing_team(warehouse, home["name"], home_slug)
        away_id = _resolve_existing_team(warehouse, away["name"], away_slug)
        if home_id is None:
            home_id = home_slug
        if away_id is None:
            away_id = away_slug
        fixture_id = canonical_fixture_id(
            competition_id,
            home_id,
            away_id,
            season=event["season_label"],
            occurrence_key=event["stage"],
        )
        value = None
        if event["completed"]:
            value = {
                "home_goals": home["goals"],
                "away_goals": away["goals"],
                "result": _result_letter(home["goals"], away["goals"]),
            }
            if home["shots"] is not None and away["shots"] is not None:
                value["hs"] = home["shots"]
                value["as"] = away["shots"]
            if home["sot"] is not None and away["sot"] is not None:
                value["hst"] = home["sot"]
                value["ast"] = away["sot"]
        normalized.append(
            {
                "home": home,
                "away": away,
                "home_id": home_id,
                "away_id": away_id,
                "fixture_id": fixture_id,
                "event": event,
                "value": value,
            }
        )

    # -- pass 2: write the fully validated payload ---------------------
    leagues = (document or {}).get("leagues") or [] if isinstance(document, dict) else []
    league_name = str(leagues[0].get("name") or "") or None if leagues else None
    warehouse.upsert_competition(
        competition_id,
        league_name or competition_id.upper(),
        kind="cup",
        now=now,
    )
    warehouse.alias_competition(PROVIDER, espn_slug(competition), competition_id)

    for entry in normalized:
        event = entry["event"]
        home = entry["home"]
        away = entry["away"]
        # Five-league fallback (#443): an ESPN name that canonicalizes
        # onto an EXISTING warehouse team keeps that domestic row
        # byte-untouched (no country rewrite, no rename); only genuinely
        # new euro teams are minted here.
        for team_id, team, slug in (
            (entry["home_id"], home, canonical_team_id(home["name"])),
            (entry["away_id"], away, canonical_team_id(away["name"])),
        ):
            if not warehouse.team_exists(team_id):
                warehouse.upsert_team(
                    team_id, team["name"], EURO_CUP_COUNTRY, now=now
                )
                outcome.teams_written += 1
            elif team_id != slug:
                # resolved onto an EXISTING canonical team through the
                # curated groups — domestic row stays byte-untouched
                outcome.notes.append(
                    f"{team['name']!r} resolved onto existing "
                    f"canonical team {team_id!r} (curated alias group)"
                )
            warehouse.alias_team(PROVIDER, team["espn_id"], team_id)
        warehouse.upsert_fixture(
            entry["fixture_id"],
            competition_id,
            event["kickoff_utc"],
            entry["home_id"],
            entry["away_id"],
            provider=PROVIDER,
            provider_fixture_id=event["event_id"],
            provider_observed_at=fetch_utc,
            now=now,
            season=event["season_label"],
            occurrence_key=event["stage"],
            kickoff_precision="exact",
        )
        warehouse.alias_fixture(PROVIDER, event["event_id"], entry["fixture_id"])
        outcome.fixtures_written += 1

        value = entry["value"]
        if value is None:
            # unplayed fixture: schedule identity only — no result
            # observation is ever fabricated (#126 §五).
            continue
        kickoff_dt = datetime.fromisoformat(event["kickoff_utc"])
        observed = kickoff_dt + timedelta(hours=_FULL_TIME_OFFSET_HOURS)
        observed_utc = canonical_utc(observed.isoformat())
        from trader.football.snapshot import canonical_json

        warehouse.record_observation(
            entity_type="fixture",
            entity_id=entry["fixture_id"],
            feature_key="final_score",
            observed_at=observed_utc,
            provider=PROVIDER,
            provider_entity_id=event["event_id"],
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=payload_hash,
            value_json=canonical_json(value),
        )
        outcome.observations_recorded += 1
    return outcome


__all__ = [
    "ESPN_COMPETITIONS",
    "ESPN_SITE_API_BASE",
    "EURO_CUP_COUNTRY",
    "PROVIDER",
    "default_espn_dates",
    "espn_slug",
    "fetch_espn_scoreboard",
    "ingest_espn_scoreboard",
    "parse_espn_scoreboard",
    "scoreboard_url",
]
