"""Open-Meteo adapter (issue #126 Phase B / #138 Stage 3).

Keyless JSON endpoints:

- forward forecast: ``https://api.open-meteo.com/v1/forecast``
  (supports up to 16 days ahead — covers T-24/T-2 forecast capture);
- point-in-time archived forecasts: the **Single Runs API**
  (``https://single-runs-api.open-meteo.com/v1/forecast``), which
  returns the complete forecast horizon of ONE historical model run
  selected by its UTC initialisation time (``&run=...``). This is
  the honest decision-time replay primitive (PR #141 review
  5493798191 P0-2).

  The Historical Forecast API
  (``historical-forecast-api.open-meteo.com``) is deliberately NOT
  used: it returns a seamless hourly series stitched from the first
  hours of successive model runs — close to what ACTUALLY happened,
  not what had been FORECAST at a past decision cutoff. Using it as a
  "historical forecast" would inject hindsight. It is therefore not
  reachable from this adapter at all (``build_forecast_url`` refuses
  ``historical=True``).

PIT guarantees (single run): the response's ``hourly.time[0]`` IS the
run's initialisation instant (verified live). But initialisation is
NOT public availability (re-review 5494972393 P0-2): per the official
Single Runs docs, ``run=`` is the model initialisation time and global
models typically need 4-6 hours of computation/distribution before a
run is publicly accessible; exact ``last_run_availability_time`` is
tracked separately on the model-updates/metadata interface and is not
queryable per historical run. The adapter therefore pins ONE explicit
model and applies a conservative documented availability lag
(fail-closed direction) when selecting the PIT run: a run is only
usable at a decision cutoff once ``initialisation + lag <= cutoff``.
Real-time forward captures remain honest via ``fetched_at``.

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
    ProviderDataError,
    ProviderFetchError,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.snapshot import canonical_json
from trader.football.timeutil import canonical_utc, to_utc

PROVIDER = "open-meteo"

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
#: Single Runs API (P0-2): one archived model run, selected by its UTC
#: initialisation time via ``&run=``. This — not the stitched
#: historical-forecast series — is the decision-time replay primitive.
SINGLE_RUNS_URL = "https://single-runs-api.open-meteo.com/v1/forecast"

#: Canonical model initialisation hours (UTC) used by the global
#: models behind the default Open-Meteo blend.
MODEL_RUN_INIT_HOURS = (0, 6, 12, 18)

#: P0-2 (re-review 5494972393): the explicitly pinned weather model.
#: GFS initialises at 00/06/12/18 UTC — matching
#: ``MODEL_RUN_INIT_HOURS`` — so the run grid and the pin agree.
WEATHER_MODEL = "gfs_seamless"

#: P0-2 (re-review 5494972393): conservative availability lag applied
#: between a run's initialisation and when it is publicly accessible.
#: Open-Meteo's Single Runs docs state global models typically need
#: 4-6 hours of computation/distribution after initialisation; exact
#: per-run ``last_run_availability_time`` lives on the model-updates
#: interface and cannot be proven for historical runs, so we take the
#: documented upper bound (6h) — the fail-closed direction: we may
#: miss the freshest run, but never claim one that was not yet
#: publicly available at the decision cutoff.
MODEL_RUN_AVAILABILITY_LAG_HOURS = 6.0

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
    if historical:
        # PR #141 review P0-2: the historical-forecast-api series is
        # stitched near-actual data, NOT a forecast known at a past
        # decision cutoff. The PIT primitive is the Single Runs API.
        raise ValueError(
            "historical-forecast-api is not a decision-time forecast "
            "(stitched near-actual series — hindsight); use "
            "build_pit_forecast_url() (Single Runs API) instead"
        )
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": ",".join(_HOURLY_VARIABLES),
        "timezone": "UTC",
        "start_date": start_date,
        "end_date": end_date or start_date,
    }
    return f"{FORECAST_URL}?{urlencode(params)}"


def previous_model_run_instant(decision_cutoff_at: str) -> str:
    """Latest canonical model run INIT at/before the cutoff.

    Pure initialisation arithmetic — this is NOT a public-availability
    selector (re-review 5494972393 P0-2): a run initialised before the
    cutoff may still have been computationally/distributionally
    unavailable at it. PIT selection must use
    :func:`latest_available_model_run_instant`.
    """
    cutoff = to_utc(canonical_utc(decision_cutoff_at))
    best = None
    for hour in MODEL_RUN_INIT_HOURS:
        candidate = cutoff.replace(hour=hour, minute=0, second=0, microsecond=0)
        if candidate <= cutoff:
            best = candidate if best is None or candidate > best else best
    if best is None:  # before 00:00 of its own day — impossible, but
        # keep the guarantee airtight rather than guessing.
        best = cutoff.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    return best.strftime("%Y-%m-%dT%H:%M")


def latest_available_model_run_instant(decision_cutoff_at: str) -> str:
    """Latest run PUBLICLY AVAILABLE at the cutoff (P0-2 re-review).

    A run counts as available only once
    ``initialisation + MODEL_RUN_AVAILABILITY_LAG_HOURS <= cutoff``.
    Fails closed with :class:`ValueError` when no run of the pinned
    model satisfies the bound (only possible within hours of the very
    first init in the supported window) — we never manufacture an
    issuance time from a not-yet-available initialisation.
    """
    cutoff = to_utc(canonical_utc(decision_cutoff_at))
    lag = timedelta(hours=MODEL_RUN_AVAILABILITY_LAG_HOURS)
    best = None
    for hour in MODEL_RUN_INIT_HOURS:
        candidate = cutoff.replace(
            hour=hour, minute=0, second=0, microsecond=0
        )
        if candidate + lag <= cutoff:
            best = candidate if best is None or candidate > best else best
    if best is None:
        raise ValueError(
            f"no {WEATHER_MODEL} model run is publicly available by "
            f"cutoff {cutoff.isoformat()} under the documented "
            f"{MODEL_RUN_AVAILABILITY_LAG_HOURS}h availability lag; "
            "failing closed instead of manufacturing an issuance time"
        )
    return best.strftime("%Y-%m-%dT%H:%M")


def build_pit_forecast_url(
    latitude: float,
    longitude: float,
    *,
    kickoff_at: str,
    decision_cutoff_at: str,
) -> tuple[str, str]:
    """(url, run_init) for the Single Runs PIT forecast (P0-2).

    Anchors the replay at an EXPLICIT decision cutoff: the model run
    selected is the latest run of the PINNED model that is PUBLICLY
    AVAILABLE by that cutoff (initialisation + documented lag <=
    cutoff — see :func:`latest_available_model_run_instant`), and the
    horizon covers the kickoff day. The returned URL's ``run``
    parameter is the initialisation anchor the adapter later verifies
    against the payload's own ``hourly.time[0]``.
    """
    run_init = latest_available_model_run_instant(decision_cutoff_at)
    kickoff = to_utc(canonical_utc(kickoff_at))
    # Horizon from run init must cover kickoff + slack; the API takes
    # whole forecast_days from the run init.
    days = int((kickoff - datetime.strptime(run_init, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC)).total_seconds() // 86400) + 2
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": ",".join(_HOURLY_VARIABLES),
        "timezone": "UTC",
        "models": WEATHER_MODEL,
        "run": run_init,
        "forecast_days": max(1, min(days, 16)),
    }
    return f"{SINGLE_RUNS_URL}?{urlencode(params)}", run_init


def fetch_forecast_payload(
    url: str, *, fetch: Fetch | None = None
) -> "str | bytes":
    """Fetch one forecast payload as exact raw bytes (P1-1)."""
    do_fetch = fetch or __import__(
        "trader.football.providers.base", fromlist=["http_fetch_bytes"]
    ).http_fetch_bytes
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


def run_initialised_at(payload: dict) -> str:
    """Model-run INITIALISATION instant as claimed by the payload.

    For Single Runs responses ``hourly.time[0]`` IS the run init (the
    horizon starts at initialisation — verified against the live
    API). This is deliberately NOT named "issued"/:func:`available`:
    initialisation is when observations were assimilated, not when
    the run became publicly accessible (re-review 5494972393 P0-2);
    availability is governed by
    :func:`latest_available_model_run_instant`. A payload whose
    horizon does not start at the requested ``run`` is NOT a
    single-run forecast and is rejected by
    :func:`pit_weather_at_kickoff`.
    """
    times = payload["hourly"].get("time") or []
    if not times:
        raise ProviderDataError(
            "open-meteo single-run payload has an empty hourly horizon"
        )
    first = datetime.fromisoformat(times[0])
    if first.tzinfo is None:
        first = first.replace(tzinfo=UTC)
    return canonical_utc(first.isoformat())


def pit_weather_at_kickoff(
    payload: dict, kickoff_at: str, *, decision_cutoff_at: str, run_init: str
) -> dict | None:
    """Kickoff-hour record from a single run AVAILABLE at cutoff (P0-2).

    Fail-closed anti-hindsight guard: the payload's own horizon start
    must EQUAL the requested run init, that initialisation instant
    must be ``<= decision_cutoff_at``, AND — the re-review 5494972393
    fix — the run must be PUBLICLY AVAILABLE at the cutoff
    (``initialisation + MODEL_RUN_AVAILABILITY_LAG_HOURS <= cutoff``).
    A stitched near-actual series (e.g. the historical-forecast-api)
    does not carry a run anchor at all — any payload that claims
    initialisation or availability after the cutoff, or a different
    run than requested, is rejected instead of masquerading as a
    decision-time forecast. Returns None when the honest run's horizon
    does not cover the kickoff hour (explicit ``unavailable``).
    """
    issued = run_initialised_at(payload)
    requested = canonical_utc(
        datetime.fromisoformat(run_init).replace(tzinfo=UTC).isoformat()
    )
    if issued != requested:
        raise ProviderDataError(
            f"open-meteo single-run payload horizon starts {issued}, "
            f"not at the requested run init {requested}; refusing to "
            "treat a non-single-run series as a decision-time forecast"
        )
    cutoff_utc = canonical_utc(decision_cutoff_at)
    if issued > cutoff_utc:
        raise ProviderDataError(
            f"selected model run issued {issued} which is AFTER the "
            f"decision cutoff {decision_cutoff_at}; a forecast cannot "
            "be issued in the future of the decision (hindsight)"
        )
    available_from = (
        datetime.fromisoformat(run_init).replace(tzinfo=UTC)
        + timedelta(hours=MODEL_RUN_AVAILABILITY_LAG_HOURS)
    )
    if canonical_utc(available_from.isoformat()) > cutoff_utc:
        raise ProviderDataError(
            f"model run initialised {issued} of {WEATHER_MODEL} was not "
            f"yet publicly available at decision cutoff "
            f"{decision_cutoff_at} (initialisation + "
            f"{MODEL_RUN_AVAILABILITY_LAG_HOURS}h documented "
            "computation/distribution lag); run initialisation time is "
            "not availability time — refusing hindsight replay"
        )
    record = weather_at_kickoff(payload, kickoff_at)
    if record is not None:
        record = {"model_run_initialised_at": issued, **record}
    return record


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
    payload_text: "str | bytes",
    *,
    fixture_id: str,
    kickoff_at: str,
    fetched_at: str,
    source_url: str,
    now: str | None = None,
    raw_root=None,
    decision_cutoff_at: str | None = None,
    run_init: str | None = None,
) -> IngestOutcome:
    """Persist one venue forecast as a fixture ``weather`` observation.

    Forward mode (no ``decision_cutoff_at``): ``observed_at`` =
    ``fetched_at`` — a forecast is knowable exactly when we read it
    from the provider.

    PIT replay mode (``decision_cutoff_at`` + ``run_init``, P0-2): the
    payload is verified to be the SINGLE model run initialised at
    ``run_init`` and PUBLICLY AVAILABLE by ``decision_cutoff_at``
    (see :func:`pit_weather_at_kickoff`); ``observed_at`` = the run's
    initialisation instant and the value stamps
    ``model_run_initialised_at``. The Phase A P0-1 acquisition
    boundary still governs replay: the observation is invisible at
    cutoffs before its ``fetched_at``, so backfilled PIT forecasts
    cannot leak into historical decisions.
    """
    text = (
        payload_text
        if isinstance(payload_text, str)
        else payload_text.decode("utf-8", errors="replace")
    )
    payload = parse_forecast_payload(text)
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
    if decision_cutoff_at is not None:
        if run_init is None:
            raise ValueError(
                "PIT weather ingest requires run_init together with "
                "decision_cutoff_at (Single Runs anchor)"
            )
        record = pit_weather_at_kickoff(
            payload,
            kickoff_utc,
            decision_cutoff_at=decision_cutoff_at,
            run_init=run_init,
        )
        observed_utc = run_initialised_at(payload)
    else:
        record = weather_at_kickoff(payload, kickoff_utc)
        observed_utc = fetch_utc
    value, status = _observation_value(record)
    warehouse.record_observation(
        entity_type="fixture",
        entity_id=fixture_id,
        feature_key="weather",
        observed_at=observed_utc,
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
    "MODEL_RUN_AVAILABILITY_LAG_HOURS",
    "MODEL_RUN_INIT_HOURS",
    "SINGLE_RUNS_URL",
    "VENUE_COORDINATES",
    "WEATHER_MODEL",
    "build_forecast_url",
    "build_pit_forecast_url",
    "fetch_forecast_payload",
    "forecast_date_window",
    "ingest_weather_forecast",
    "latest_available_model_run_instant",
    "parse_forecast_payload",
    "pit_weather_at_kickoff",
    "previous_model_run_instant",
    "record_weather_fetch_failure",
    "run_initialised_at",
    "weather_at_kickoff",
]
