"""Open-Meteo adapter (issue #126 Phase B / #138 Stage 3).

Keyless JSON endpoints:

- forward forecast: ``https://api.open-meteo.com/v1/forecast``
  (supports up to 16 days ahead — covers T-24/T-2 forecast capture);
- point-in-time archived forecasts:
  ``https://historical-forecast-api.open-meteo.com/v1/forecast``
  (returns the forecasts that were actually issued for past dates —
  the honest replay source, no hindsight reanalysis).

Scope decision: this adapter ingests ONE fixture-venue forecast as an
append-only ``weather`` fixture observation. The kickoff-hour hourly
value becomes the feature payload; missing hourly data is recorded as
``unavailable`` (explicit first-class state — never 0 / guessed).
Fetch failures are recorded as ``fetch_failed`` by the caller with
value null, per the Phase A contract.

Timezone: Open-Meteo is queried with ``timezone=UTC`` so hourly
timestamps align directly with the canonical kickoff instant; the
extracted hour is chosen as the hour containing the kickoff (hourly
values are valid for the following 60 minutes).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from trader.football.providers.base import (
    Fetch,
    IngestOutcome,
    ProviderFetchError,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.snapshot import canonical_json
from trader.football.timeutil import canonical_utc

PROVIDER = "open-meteo"

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HISTORICAL_FORECAST_URL = (
    "https://historical-forecast-api.open-meteo.com/v1/forecast"
)

_HOURLY_VARIABLES = (
    "temperature_2m",
    "precipitation",
    "wind_speed_10m",
    "relative_humidity_2m",
    "cloud_cover",
)

#: Small venue coordinate helper (add-only). Phase B smoke scope; new
#: venues are added explicitly rather than geocoded from anywhere.
VENUE_COORDINATES: dict[str, tuple[float, float]] = {
    "london": (51.5072, -0.1276),
    "manchester": (53.4808, -2.2426),
    "liverpool": (53.4084, -2.9916),
    "birmingham": (52.4862, -1.8904),
    "newcastle": (54.9783, -1.6178),
    "madrid": (40.4168, -3.7038),
    "barcelona": (41.3874, 2.1686),
    "munich": (48.1351, 11.5820),
    "dortmund": (51.5136, 7.4653),
    "milan": (45.4642, 9.1900),
    "rome": (41.9028, 12.4964),
    "turin": (45.0703, 7.6869),
    "paris": (48.8566, 2.3522),
    "lyon": (45.7640, 4.8357),
}


def build_forecast_url(
    latitude: float,
    longitude: float,
    *,
    start_date: str,
    end_date: str | None = None,
    historical: bool = False,
) -> str:
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": ",".join(_HOURLY_VARIABLES),
        "timezone": "UTC",
        "start_date": start_date,
        "end_date": end_date or start_date,
    }
    base = HISTORICAL_FORECAST_URL if historical else FORECAST_URL
    return f"{base}?{urlencode(params)}"


def fetch_forecast_payload(
    url: str, *, fetch: Fetch | None = None
) -> str:
    do_fetch = fetch or __import__(
        "trader.football.providers.base", fromlist=["http_fetch_text"]
    ).http_fetch_text
    return do_fetch(url)


def parse_forecast_payload(payload_text: str) -> dict:
    """Structural validation of an Open-Meteo response."""
    try:
        payload = json.loads(payload_text)
    except json.JSONDecodeError as exc:
        raise ProviderFetchError(f"open-meteo payload not JSON: {exc}") from exc
    if not isinstance(payload, dict) or "hourly" not in payload:
        raise ProviderFetchError(
            "open-meteo payload missing 'hourly' block "
            f"(keys={sorted(payload) if isinstance(payload, dict) else type(payload)})"
        )
    hourly = payload["hourly"]
    if not isinstance(hourly, dict) or "time" not in hourly:
        raise ProviderFetchError("open-meteo hourly block missing 'time'")
    return payload


def weather_at_kickoff(
    payload: dict, kickoff_at: str
) -> dict | None:
    """Hourly record containing the kickoff instant, or None.

    ``None`` means "the payload honestly does not cover the kickoff
    hour" — the caller records ``unavailable`` (issue #126 §五).
    """
    kickoff = datetime.fromisoformat(canonical_utc(kickoff_at))
    hour_start = kickoff.replace(minute=0, second=0, microsecond=0)
    hourly = payload["hourly"]
    times = hourly.get("time") or []
    for index, stamp in enumerate(times):
        stamp_dt = datetime.fromisoformat(stamp)
        if stamp_dt.tzinfo is None:  # Open-Meteo returns naive UTC stamps
            stamp_dt = stamp_dt.replace(tzinfo=UTC)
        if stamp_dt == hour_start:
            record = {"forecast_hour_utc": stamp}
            for variable in _HOURLY_VARIABLES:
                values = hourly.get(variable) or []
                if index < len(values) and values[index] is not None:
                    record[variable] = values[index]
            return record
    return None


def _observation_value(record: dict | None) -> tuple[dict | None, str]:
    if record is None or not any(
        k in record for k in _HOURLY_VARIABLES
    ):
        return None, "unavailable"
    return record, "fresh"


def ingest_weather_forecast(
    warehouse,
    payload_text: str,
    *,
    fixture_id: str,
    kickoff_at: str,
    fetched_at: str,
    source_url: str,
    now: str | None = None,
    raw_root=None,
) -> IngestOutcome:
    """Persist one venue forecast as a fixture ``weather`` observation.

    ``observed_at`` = ``fetched_at``: a forecast is knowable exactly
    when we read it from the provider (for the archived-forecast API
    this is still honest — we only learned the archived value at fetch
    time, and PIT replay of pre-cutoff decisions uses observations the
    system had actually acquired by then).
    """
    payload = parse_forecast_payload(payload_text)
    kickoff_utc = canonical_utc(kickoff_at)
    fetch_utc = canonical_utc(fetched_at)
    label = f"{fixture_id}@{kickoff_utc[:10]}"
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"forecast/{label}", status="fresh"
    )
    payload_hash = raw_payload_hash(payload_text)
    if raw_root is not None:
        outcome.raw_artifact = str(
            persist_raw_artifact(
                raw_root,
                PROVIDER,
                payload_text,
                name=f"forecast-{fixture_id}-{kickoff_utc[:10]}-{payload_hash[7:15]}.json",
            )
        )
    value, status = _observation_value(
        weather_at_kickoff(payload, kickoff_utc)
    )
    warehouse.record_observation(
        entity_type="fixture",
        entity_id=fixture_id,
        feature_key="weather",
        observed_at=fetch_utc,
        provider=PROVIDER,
        provider_entity_id=source_url,
        fetched_at=fetch_utc,
        provider_updated_at=None,
        source_status=status,
        raw_payload_hash=payload_hash,
        value_json=canonical_json(value) if value is not None else None,
    )
    outcome.status = status
    outcome.observations_recorded += 1
    if status == "unavailable":
        outcome.notes.append(
            f"forecast payload does not cover kickoff hour {kickoff_utc}"
        )
    return outcome


def record_weather_fetch_failure(
    warehouse,
    *,
    fixture_id: str,
    kickoff_at: str,
    fetched_at: str,
    source_url: str,
    error: str,
) -> IngestOutcome:
    """Explicit ``fetch_failed`` weather observation (fail-closed).

    Records the honest 'we do not know the weather for this fixture'
    state with the failure reason embedded in the outcome — never a
    fabricated value (#138 Stage 3 Done Gate: observable failure
    semantics).
    """
    fetch_utc = canonical_utc(fetched_at)
    # The "payload" of a failed fetch is the failure record itself —
    # hashed honestly so the audit trail points at real evidence.
    failure_hash = raw_payload_hash(
        canonical_json(
            {"error": error, "source_url": source_url,
             "fetched_at": fetch_utc}
        )
    )
    outcome = IngestOutcome(
        provider=PROVIDER,
        source=f"forecast/{fixture_id}@{kickoff_at[:10]}",
        status="fetch_failed",
        error=error,
    )
    warehouse.record_observation(
        entity_type="fixture",
        entity_id=fixture_id,
        feature_key="weather",
        observed_at=fetch_utc,
        provider=PROVIDER,
        provider_entity_id=source_url,
        fetched_at=fetch_utc,
        provider_updated_at=None,
        source_status="fetch_failed",
        raw_payload_hash=failure_hash,
        value_json=None,
    )
    outcome.observations_recorded += 1
    return outcome


def forecast_date_window(kickoff_at: str) -> tuple[str, str]:
    """(start_date, end_date) covering the kickoff day ±1 day."""
    kickoff = datetime.fromisoformat(canonical_utc(kickoff_at))
    start = (kickoff - timedelta(days=1)).strftime("%Y-%m-%d")
    end = (kickoff + timedelta(days=1)).strftime("%Y-%m-%d")
    return start, end


__all__ = [
    "FORECAST_URL",
    "HISTORICAL_FORECAST_URL",
    "VENUE_COORDINATES",
    "build_forecast_url",
    "fetch_forecast_payload",
    "forecast_date_window",
    "ingest_weather_forecast",
    "parse_forecast_payload",
    "record_weather_fetch_failure",
    "weather_at_kickoff",
]
