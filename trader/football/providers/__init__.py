"""Issue #126 Phase B (per #138 Stage 3): free provider ingestion.

Key-free, stable sources only (issue #126 §一: no scrapers):

- **Football-Data.co.uk** — historical/current results + match stats
  via plain CSV. Bookmaker odds columns are parsed but deliberately
  NEVER persisted as fundamental observations (benchmark lane only,
  #126 Lane A/B separation; the market-leakage validator guards the
  snapshot surface, and this layer refuses to persist them at all).
- **ClubElo** — current + historical point-in-time Elo ratings via
  plain CSV (``api.clubelo.com`` over plain HTTP — see the clubelo
  module transport note; no TLS endpoint exists).
- **Open-Meteo** — weather forecasts: the forward Forecast API for
  live capture and the Single Runs API for point-in-time archived
  forecasts anchored at an explicit decision cutoff. The stitched
  Historical Forecast API is NOT used (hindsight; P0-2), keyless JSON.

Hard rules (this package is contract-constrained by Phase A):

- every write goes through :class:`~trader.football.warehouse.FootballWarehouse`
  (append-only observations, PIT ``observed_at``/``fetched_at``,
  immutable aliases, identity drift fail-closed);
- network failures raise :class:`ProviderFetchError` — adapters are
  fail-closed and never fabricate data; callers that keep partial
  progress record explicit ``fetch_failed`` observations instead;
- nothing here is wired into any scheduler/cron/routine and nothing
  feeds production research ``input_refs`` (#138 Stage 3 ban; the
  Stage 4 baseline-freeze gate is not open).

Transport is injectable: every adapter takes a ``fetch`` callable
``url -> text``. Production uses :func:`http_fetch_text` (httpx);
tests inject hermetic fakes so CI never touches the network.
"""

from trader.football.providers.api_football import (
    API_KEY_ENV,
    PROVIDER as API_FOOTBALL_PROVIDER,
    QUOTA_DAILY_LIMIT,
    ApiFootballFixtureDriftError,
    ApiFootballQuotaExhaustedError,
    ApiFootballSecretMissingError,
    QuotaLedger,
    ingest_api_football_payload as ingest_api_football_payload,
    normalize_injuries,
    normalize_lineups,
    resolve_api_key,
)
from trader.football.providers.archive import (
    archive_upcoming_fixture_snapshots,
    build_and_persist_snapshot,
)
from trader.football.providers.base import (
    IngestOutcome,
    ProviderDataError,
    ProviderFetchError,
    RawArtifactConflictError,
    RAW_QUARANTINE_DIRNAME,
    http_fetch_bytes,
    http_fetch_text,
    persist_raw_artifact,
    quarantine_raw_artifacts,
    raw_artifact_name_hash,
    raw_payload_hash,
    scan_raw_integrity,
)
from trader.football.providers.clubelo import (
    ingest_clubelo_ratings,
    parse_clubelo_csv,
)
from trader.football.providers.computed_elo import (
    compute_elo_table,
    ingest_computed_elo_ratings,
)
from trader.football.providers.football_data import (
    FOOTBALL_DATA_DIVISIONS,
    ingest_football_data_season,
    parse_football_data_csv,
    season_code,
)
from trader.football.providers.football_data_fixtures import (
    FOOTBALL_DATA_FIXTURES_URL,
    fetch_fixtures_csv,
    ingest_football_data_fixtures,
)
from trader.football.providers.espn import (
    ESPN_COMPETITIONS,
    default_espn_dates,
    espn_slug,
    fetch_espn_scoreboard,
    ingest_espn_scoreboard,
    parse_espn_scoreboard,
    scoreboard_url,
)
from trader.football.providers.open_meteo import (
    FORECAST_URL,
    SINGLE_RUNS_URL,
    VENUE_COORDINATES,
    build_pit_forecast_url,
    ingest_weather_forecast,
    parse_forecast_payload,
    record_weather_fetch_failure,
    weather_at_kickoff,
)
from trader.football.providers.understat import (
    UNDERSTAT_LEAGUES,
    UNDERSTAT_LEAGUE_URL,
    fetch_understat_dates_data,
    ingest_understat_league,
    parse_understat_dates_data,
)
from trader.football.providers.orchestrator import (
    ApiFootballIngestReport,
    FreeProviderIngestReport,
    ingest_api_football,
    ingest_free_providers,
)

__all__ = [
    "API_FOOTBALL_PROVIDER",
    "API_KEY_ENV",
    "ApiFootballFixtureDriftError",
    "ApiFootballIngestReport",
    "ApiFootballQuotaExhaustedError",
    "QUOTA_DAILY_LIMIT",
    "QuotaLedger",
    "ApiFootballSecretMissingError",
    "FOOTBALL_DATA_DIVISIONS",
    "FOOTBALL_DATA_FIXTURES_URL",
    "FORECAST_URL",
    "ESPN_COMPETITIONS",
    "FreeProviderIngestReport",
    "IngestOutcome",
    "ProviderDataError",
    "ProviderFetchError",
    "RawArtifactConflictError",
    "RawArtifactIntegrityError",
    "RAW_QUARANTINE_DIRNAME",
    "SINGLE_RUNS_URL",
    "UNDERSTAT_LEAGUES",
    "UNDERSTAT_LEAGUE_URL",
    "VENUE_COORDINATES",
    "archive_upcoming_fixture_snapshots",
    "build_and_persist_snapshot",
    "build_pit_forecast_url",
    "compute_elo_table",
    "default_espn_dates",
    "espn_slug",
    "fetch_espn_scoreboard",
    "fetch_understat_dates_data",
    "http_fetch_bytes",
    "http_fetch_text",
    "ingest_api_football",
    "ingest_api_football_payload",
    "ingest_clubelo_ratings",
    "ingest_computed_elo_ratings",
    "ingest_espn_scoreboard",
    "ingest_football_data_fixtures",
    "ingest_football_data_season",
    "ingest_free_providers",
    "ingest_understat_league",
    "ingest_weather_forecast",
    "normalize_injuries",
    "normalize_lineups",
    "parse_clubelo_csv",
    "parse_football_data_csv",
    "parse_forecast_payload",
    "parse_espn_scoreboard",
    "parse_understat_dates_data",
    "persist_raw_artifact",
    "quarantine_raw_artifacts",
    "raw_artifact_name_hash",
    "raw_payload_hash",
    "scan_raw_integrity",
    "record_weather_fetch_failure",
    "resolve_api_key",
    "scoreboard_url",
    "season_code",
    "weather_at_kickoff",
]
