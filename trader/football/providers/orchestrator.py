"""Free-provider ingest orchestration (issue #126 Phase B / #138 Stage 3).

One entry point, :func:`ingest_free_providers`, that runs each keyless
provider adapter and — critically for the #138 Stage 3 Done Gate —
NEVER lets one provider's failure block the others or the caller:

- every provider failure is caught, converted into an explicit
  observable state in :class:`FreeProviderIngestReport`
  (``fetch_failed`` + the error string);
- ClubElo failure additionally records per-team ``fetch_failed``
  ``elo`` observations for the teams already aliased to clubelo, so
  downstream snapshot builders see the honest state instead of a
  silently missing feature;
- weather failures record per-fixture ``fetch_failed`` weather
  observations (see :func:`open_meteo.record_weather_fetch_failure`).

Nothing here is wired into any cron/scheduler/routine (hard Phase B
rule): it is a library + one-shot manual entry point only. Real
scheduling is a separate, explicitly-reviewed decision.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from trader.football.providers import (
    api_football,
    clubelo,
    computed_elo,
    bigballs,
    espn,
    football_data,
    open_meteo,
    understat,
)
from trader.football.providers.api_football import (
    ApiFootballQuotaExhaustedError,
    ApiFootballSecretMissingError,
    QuotaLedger,
    resolve_api_key,
)
from trader.football.providers.base import (
    Fetch,
    IngestOutcome,
    ProviderFetchError,
)
from trader.football.snapshot import canonical_json
from trader.football.timeutil import canonical_utc
from trader.football.warehouse import (
    FeatureSnapshotDriftError,
    FixtureIdentityDriftError,
    KickoffRevisionDriftError,
    SnapshotAuditDriftError,
)

#: Warehouse append-only guard errors. A drift signal is EVIDENCE of
#: a provider contradiction (or an upstream semantics change) and is
#: recorded as a per-source observable failure — never an uncaught
#: crash that aborts the whole free-provider run (2026-09-14
#: understat kickoff drift incident: one fixture killed the daily
#: ingest for every other provider).
_DRIFT_ERRORS = (
    KickoffRevisionDriftError,
    FixtureIdentityDriftError,
    SnapshotAuditDriftError,
    FeatureSnapshotDriftError,
)


def _to_iso_date(date: str) -> str:
    """Normalize YYYYMMDD (espn default window) to ISO YYYY-MM-DD.

    BigBalls /v1/matches rejects compact dates with 400 ("Invalid date.
    Use 'today' or an ISO date like 2026-06-11"). The espn default window
    yields YYYYMMDD; BigBalls requires ISO. Idempotent on ISO input.
    """
    s = date.strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _season_year_from_label(season_label: str) -> int:
    first, _, _ = season_label.partition("-")
    try:
        return int(first[:4])
    except ValueError as exc:
        raise ValueError(
            f"season label {season_label!r} must look like '2025-26'"
        ) from exc


@dataclass
class FreeProviderIngestReport:
    """Aggregate observable report across all free providers."""

    fetched_at: str
    outcomes: list[IngestOutcome] = field(default_factory=list)

    @property
    def any_fetch_failed(self) -> bool:
        return any(o.status == "fetch_failed" for o in self.outcomes)

    def summary(self) -> str:
        lines = [
            f"free-provider ingest @ {self.fetched_at}: "
            f"{len(self.outcomes)} source outcomes"
        ]
        for o in self.outcomes:
            line = (
                f"  - {o.provider}/{o.source}: {o.status} "
                f"(fixtures={o.fixtures_written}, teams={o.teams_written}, "
                f"observations={o.observations_recorded})"
            )
            if o.raw_artifact:
                line += f" raw={o.raw_artifact}"
            if o.error:
                line += f" error={o.error!r}"
            lines.append(line)
        return "\n".join(lines)


def _record_elo_fetch_failures(warehouse, fetched_at: str, error: str) -> IngestOutcome:
    """Per-team fetch_failed elo observations for aliased clubelo teams."""
    rows = warehouse.conn.execute(
        """
        SELECT provider_team_id, canonical_team_id
        FROM team_aliases WHERE provider = ?
        """,
        (clubelo.PROVIDER,),
    ).fetchall()
    fetch_utc = canonical_utc(fetched_at)
    from trader.football.providers.base import raw_payload_hash

    failure_hash = raw_payload_hash(
        canonical_json({"error": error, "fetched_at": fetch_utc})
    )
    outcome = IngestOutcome(
        provider=clubelo.PROVIDER,
        source="ratings/fetch_failed",
        status="fetch_failed",
        error=error,
    )
    for provider_team_id, team_id in rows:
        warehouse.record_observation(
            entity_type="team",
            entity_id=team_id,
            feature_key="elo",
            observed_at=fetch_utc,
            provider=clubelo.PROVIDER,
            provider_entity_id=provider_team_id,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="fetch_failed",
            raw_payload_hash=failure_hash,
            value_json=None,
        )
        outcome.observations_recorded += 1
    return outcome


def ingest_free_providers(
    warehouse,
    *,
    fetched_at: str | None = None,
    now: str | None = None,
    season_label: str = "2025-26",
    divisions: Iterable[str] = ("E0",),
    clubelo_date: str | None = None,
    elo_source: str | None = "computed",
    weather_targets: Iterable[tuple[str, str, float, float]] = (),
    understat_leagues: Iterable[str] = (),
    understat_season_year: int | None = None,
    understat_runner=None,
    espn_competitions: Iterable[str] = (),
    espn_dates: Iterable[str] | None = None,
    bigballs_competitions: Iterable[str] = (),
    bigballs_dates: Iterable[str] | None = None,
    bigballs_api_key: str | None = None,
    raw_root=None,
    fetch: Fetch | None = None,
) -> FreeProviderIngestReport:
    """Run all keyless provider adapters; failures never propagate.

    ``weather_targets``: iterable of ``(fixture_id, kickoff_at,
    latitude, longitude)``. Historical clubelo replay passes
    ``clubelo_date`` (used as the as-of date for EITHER elo
    source); omit it for the current table.

    ``elo_source``: ``"computed"`` (default — self-compute Elo from
    the Football-Data results already in the warehouse, no network;
    the adaptive choice while the official ClubElo API is down) or
    ``"clubelo"`` (official API, network fetch). ``None`` skips the
    elo stage entirely (``--skip-clubelo`` equivalence). The two
    channels write observations with different provider lineage
    (``computed-elo`` vs ``clubelo``) and never pollute each other.

    ``understat_leagues``: optional Understat xG stage (issue #126
    Phase B). Default empty = OFF; when set (e.g. ``("EPL",)``) each
    league is fetched via the agent-browser CLI and ingested at the
    SAME cadence as this pass. ``understat_runner`` injects the
    browser transport (tests); each league is isolated — a fetch or
    data failure records a ``fetch_failed`` outcome and never blocks
    the remaining providers or leagues.

    ``espn_competitions``: optional ESPN euro-cup stage (issue #443;
    subset of ``espn.ESPN_COMPETITIONS``, e.g. ``("ucl", "uel")``).
    Default empty = OFF. Each competition × date scoreboard is one
    isolated source (#196 Understat pattern): a fetch/payload/drift
    failure records a ``fetch_failed`` outcome and never blocks the
    remaining providers. ``espn_dates`` defaults to
    :func:`espn.default_espn_dates` (today + 2-day lookback — euro
    rounds spread over Tue/Wed evenings and the morning-after ingest
    must still see yesterday's results).
    """
    fetched = canonical_utc(fetched_at or utc_now_iso())
    now_iso = now or fetched
    report = FreeProviderIngestReport(fetched_at=fetched)

    # -- Football-Data.co.uk (historical results + stats) ---------------
    for division in divisions:
        source = f"{division}/{season_label}"
        outcome = IngestOutcome(
            provider=football_data.PROVIDER, source=source, status="fresh"
        )
        try:
            csv_text = football_data.fetch_season_csv(
                division, season_label, fetch=fetch
            )
            outcome = football_data.ingest_football_data_season(
                warehouse,
                csv_text,
                division=division,
                season_label=season_label,
                fetched_at=fetched,
                now=now_iso,
                raw_root=raw_root,
            )
        except (ProviderFetchError, *_DRIFT_ERRORS) as exc:
            # A results outage (or an append-only drift contradiction
            # against recorded history) has no natural single entity
            # row; it is surfaced observably in the report (status +
            # error) and never blocks the other providers (#138
            # Stage 3 gate). The source is degraded for this run;
            # history stays append-only and untouched.
            outcome.fail(f"{type(exc).__name__}: {exc}")
        report.outcomes.append(outcome)

    # -- Elo ratings (computed local replay | official ClubElo) -----
    if elo_source is None:
        pass  # elo stage skipped entirely (--skip-clubelo)
    elif elo_source == "computed":
        # Pure DB computation — no network, cannot fetch-fail; still
        # isolated defensively so the stage can never block others.
        try:
            outcome = computed_elo.ingest_computed_elo_ratings(
                warehouse,
                fetched_at=fetched,
                now=now_iso,
                as_of_date=clubelo_date,
                raw_root=raw_root,
            )
        except Exception as exc:  # pragma: no cover - defensive
            outcome = IngestOutcome(
                provider=computed_elo.PROVIDER,
                source="ratings/current",
                status="fetch_failed",
            )
            outcome.fail(str(exc))
        report.outcomes.append(outcome)
    elif elo_source == "clubelo":
        try:
            csv_text = clubelo.fetch_clubelo_csv(clubelo_date, fetch=fetch)
            outcome = clubelo.ingest_clubelo_ratings(
                warehouse,
                csv_text,
                fetched_at=fetched,
                now=now_iso,
                as_of_date=clubelo_date,
                raw_root=raw_root,
            )
        except ProviderFetchError as exc:
            outcome = _record_elo_fetch_failures(warehouse, fetched, str(exc))
        report.outcomes.append(outcome)
    else:
        raise ValueError(
            f"elo_source must be 'clubelo', 'computed' or None, "
            f"got {elo_source!r}"
        )

    # -- Understat xG (optional; agent-browser transport) -------------
    if understat_leagues:
        season_year = understat_season_year or _season_year_from_label(
            season_label
        )
        for league in understat_leagues:
            outcome = IngestOutcome(
                provider=understat.PROVIDER,
                source=f"{league}/{season_label}",
                status="fresh",
            )
            if league not in understat.UNDERSTAT_LEAGUES:
                # unknown slug: observable failure, never a crash that
                # could block the remaining providers/leagues
                outcome.fail(
                    f"unknown understat league {league!r}; scope is "
                    f"{sorted(understat.UNDERSTAT_LEAGUES)}"
                )
                report.outcomes.append(outcome)
                continue
            try:
                payload = understat.fetch_understat_dates_data(
                    league, season_year, runner=understat_runner
                )
                outcome = understat.ingest_understat_league(
                    warehouse,
                    payload,
                    league=league,
                    season_year=season_year,
                    fetched_at=fetched,
                    now=now_iso,
                    raw_root=raw_root,
                )
            except (ProviderFetchError, *_DRIFT_ERRORS) as exc:
                # Same isolation gate as every other stage: an
                # agent-browser outage, a malformed payload, or an
                # append-only drift contradiction (e.g. kickoff
                # differing from a sibling provider at the same
                # acquisition instant) degrades ONLY this league's
                # source for this run — observable here, never an
                # uncaught crash that blocks anything else.
                outcome.fail(f"{type(exc).__name__}: {exc}")
            report.outcomes.append(outcome)

    # -- ESPN euro cups (optional; UCL/UEL warehouse 补源, #443) ------
    dates = (
        list(espn_dates)
        if espn_dates is not None
        else espn.default_espn_dates()
    )
    for competition in espn_competitions:
        try:
            espn_slug = espn.espn_slug(competition)
        except ValueError as exc:
            outcome = IngestOutcome(
                provider=espn.PROVIDER,
                source=str(competition),
                status="fetch_failed",
            )
            outcome.fail(f"ValueError: {exc}")
            report.outcomes.append(outcome)
            continue
        for date in dates:
            outcome = IngestOutcome(
                provider=espn.PROVIDER,
                source=f"{espn_slug}/{date}",
                status="fresh",
            )
            try:
                payload = espn.fetch_espn_scoreboard(
                    competition, date=date, fetch=fetch
                )
                outcome = espn.ingest_espn_scoreboard(
                    warehouse,
                    payload,
                    competition=competition,
                    fetched_at=fetched,
                    now=now_iso,
                    raw_root=raw_root,
                )
                outcome.source = f"{espn_slug}/{date}"
            except (ProviderFetchError, *_DRIFT_ERRORS) as exc:
                # Same isolation gate as every other stage (#196
                # Understat pattern): one competition-date outage
                # degrades ONLY this source — observable here, never
                # an uncaught crash blocking anything else.
                outcome.fail(f"{type(exc).__name__}: {exc}")
            report.outcomes.append(outcome)

    # -- BigBallsData free tier (optional; #597 supply diversification) --
    # Secret-safe: the key resolves fail-closed INSIDE this stage only;
    # a missing key with bigballs_competitions non-empty fails that
    # source observably without touching any other provider.
    if bigballs_competitions:
        try:
            bb_key = bigballs_api_key or bigballs.resolve_api_key()
        except bigballs.BigBallsSecretMissingError as exc:
            outcome = IngestOutcome(
                provider=bigballs.PROVIDER,
                source="api-key",
                status="fetch_failed",
            )
            outcome.fail(f"{type(exc).__name__}: {exc}")
            report.outcomes.append(outcome)
        else:
            bb_dates = (
                list(bigballs_dates)
                if bigballs_dates is not None
                else [_to_iso_date(d) for d in espn.default_espn_dates()]
            )
            for competition in bigballs_competitions:
                if competition not in bigballs.BIGBALLS_COMPETITIONS:
                    outcome = IngestOutcome(
                        provider=bigballs.PROVIDER,
                        source=str(competition),
                        status="fetch_failed",
                    )
                    outcome.fail(
                        f"ValueError: competition {competition!r} not in "
                        f"bigballs scope {sorted(bigballs.BIGBALLS_COMPETITIONS)}"
                    )
                    report.outcomes.append(outcome)
                    continue
                for date in bb_dates:
                    outcome = IngestOutcome(
                        provider=bigballs.PROVIDER,
                        source=(
                            f"{bigballs.BIGBALLS_COMPETITIONS[competition]}/{date}"
                        ),
                        status="fresh",
                    )
                    try:
                        payload = bigballs.fetch_bigballs_matches(
                            bigballs.BIGBALLS_COMPETITIONS[competition],
                            date,
                            api_key=bb_key,
                            fetch=fetch,
                        )
                        outcome = bigballs.ingest_bigballs_day(
                            warehouse,
                            payload,
                            competition=competition,
                            date=date,
                            api_key=bb_key,
                            fetched_at=fetched,
                            now=now_iso,
                            raw_root=raw_root,
                            fetch=fetch,
                        )
                    except (ProviderFetchError, *_DRIFT_ERRORS) as exc:
                        # Same isolation gate as every other stage (#196
                        # pattern): one league-date outage degrades ONLY
                        # this source — observable, never a crash.
                        outcome.fail(f"{type(exc).__name__}: {exc}")
                    report.outcomes.append(outcome)

    # -- Open-Meteo (T-24/T-2 style fixture weather) ---------------------
    for fixture_id, kickoff_at, latitude, longitude in weather_targets:
        start, end = open_meteo.forecast_date_window(kickoff_at)
        url = open_meteo.build_forecast_url(
            latitude, longitude, start_date=start, end_date=end
        )
        try:
            payload_text = open_meteo.fetch_forecast_payload(url, fetch=fetch)
            outcome = open_meteo.ingest_weather_forecast(
                warehouse,
                payload_text,
                fixture_id=fixture_id,
                kickoff_at=kickoff_at,
                fetched_at=fetched,
                source_url=url,
                now=now_iso,
                raw_root=raw_root,
            )
        except ProviderFetchError as exc:
            outcome = open_meteo.record_weather_fetch_failure(
                warehouse,
                fixture_id=fixture_id,
                kickoff_at=kickoff_at,
                fetched_at=fetched,
                source_url=url,
                error=str(exc),
            )
        report.outcomes.append(outcome)

    return report


@dataclass
class ApiFootballIngestReport:
    """Aggregate observable report for the secret-safe provider (Phase C).

    Deliberately a SEPARATE type from :class:`FreeProviderIngestReport`:
    the paid provider must never be mistaken for — or mixed into —
    the keyless free-provider channel (separate entry point, separate
    transaction batch, quota + secret concerns stay observable on
    their own report).
    """

    fetched_at: str
    outcomes: list[IngestOutcome] = field(default_factory=list)

    @property
    def any_fetch_failed(self) -> bool:
        return any(o.status == "fetch_failed" for o in self.outcomes)

    def summary(self) -> str:
        lines = [
            f"api-football ingest @ {self.fetched_at}: "
            f"{len(self.outcomes)} source outcomes"
        ]
        for o in self.outcomes:
            line = (
                f"  - {o.provider}/{o.source}: {o.status} "
                f"(observations={o.observations_recorded})"
            )
            if o.raw_artifact:
                line += f" raw={o.raw_artifact}"
            if o.error:
                line += f" error={o.error!r}"
            lines.append(line)
        return "\n".join(lines)


def ingest_api_football(
    warehouse,
    *,
    fixture_map: Iterable[tuple[str, str]],
    endpoints: Iterable[str] = ("injuries", "lineups"),
    fetched_at: str | None = None,
    api_key: str | None = None,
    quota_ledger_path=None,
    quota_limit: int = api_football.QUOTA_DAILY_LIMIT,
    raw_root=None,
    fetch=None,
) -> ApiFootballIngestReport:
    """Run the secret-safe API-Football provider (issue #126 Phase C).

    Deliberately NOT part of :func:`ingest_free_providers` — the
    quota-metered paid provider runs in its own invocation so a key/
    quota problem can never affect (or hide inside) the keyless
    channel, and vice versa. Nothing here is wired into any
    scheduler/cron/routine; ``football_ingest.py --api-football`` is
    an explicit, default-OFF manual entry only.

    ``fixture_map``: iterable of ``(provider_fixture_id,
    canonical_fixture_id)`` pairs; each pair is aliased immutably on
    first sight (drift fails closed). Every endpoint in ``endpoints``
    is fetched per fixture, each consuming ONE quota slot via the
    persistent UTC-day ledger (fail-closed skip at the limit).

    Fail-closed secret rule: the key is resolved from
    ``API_FOOTBALL_KEY`` (or passed explicitly by the CLI after
    .env.local loading); missing key raises BEFORE any request — no
    default-key path exists. The key is never included in the report,
    outcomes, or errors.
    """
    key = api_key or resolve_api_key()  # raises ApiFootballSecretMissingError
    fetched = canonical_utc(fetched_at or utc_now_iso())
    report = ApiFootballIngestReport(fetched_at=fetched)
    ledger = QuotaLedger(
        quota_ledger_path or api_football.default_quota_ledger_path(),
        limit=quota_limit,
        now=fetched,
    )
    for provider_fixture_id, canonical_fixture_id in fixture_map:
        for endpoint in endpoints:
            report.outcomes.append(
                api_football.fetch_and_ingest(
                    warehouse,
                    feature_key=endpoint,
                    provider_fixture_id=str(provider_fixture_id),
                    canonical_fixture_id=canonical_fixture_id,
                    fetched_at=fetched,
                    api_key=key,
                    ledger=ledger,
                    raw_root=raw_root,
                    fetch=fetch,
                )
            )
    return report


__all__ = [
    "ApiFootballIngestReport",
    "ApiFootballQuotaExhaustedError",
    "ApiFootballSecretMissingError",
    "FreeProviderIngestReport",
    "ingest_api_football",
    "ingest_free_providers",
    "utc_now_iso",
]
