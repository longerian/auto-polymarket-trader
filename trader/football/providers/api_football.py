"""API-Football (api-sports.io v3) adapter — issue #126 Phase C.

The repo's FIRST secret-safe paid provider client. Everything the free
Phase B providers guarantee stays true here, plus two new hard rules:

**Secret safety.** The API key lives ONLY in the ``API_FOOTBALL_KEY``
environment variable (loaded from ``.env.local`` by the ingest script,
never committed). Resolving the key is fail-closed: missing/blank key
raises :class:`ApiFootballSecretMissingError` at construction time —
there is NO default-key code path and therefore no way to send an
unauthenticated (quota-burning 4xx) request by accident. The key is
passed per request via the ``x-apisports-key`` header; it never
appears in code, tests, logs, raw artifact names, observation rows,
or exception messages.

**Quota ledger (fail-closed).** The free tier allows 100 requests /
day. Every REAL request checks-and-reserves against a local
persistent counter (``data/football/api_football_quota.json``, keyed
by UTC day). A request that would exceed the daily limit is SKIPPED
before any network traffic — recorded observably, quota unspent. The
ledger rolls automatically at the UTC-day boundary and prunes entries
older than :data:`QUOTA_KEEP_DAYS`.

Endpoints (this phase):

- ``/fixtures/{id}/injuries`` — fixture-level injury/absence list.
  Value shape: ``[{player_id, player, team_id, team, type, reason}]``
  recorded as ONE append-only ``injuries`` fixture observation.
- ``/fixtures/{id}/lineups`` — starting XIs. Value shape:
  ``{home: {team_id, formation, starters}, away: {...}}`` recorded as
  ONE append-only ``lineups`` fixture observation.

PIT semantics — decision-time availability (the honesty contract):

- Neither endpoint carries a trustworthy per-record "updated at"
  timestamp (the injuries payload has no update field; the lineups
  payload exposes only coach/team metadata). We therefore stamp
  ``observed_at = fetched_at`` — the earliest instant we can PROVE
  the fact was knowable-by-us. Trade-off, stated plainly: this is
  potentially LATER than the provider's true publication instant
  (conservative direction — we may understate how early a fact was
  public, never overstate it), and the Phase A P0-1 acquisition
  boundary (``observed_at <= fetched_at <= cutoff``) still governs
  every historical cutoff.
- **Lineups are near-realtime data**: api-sports typically publishes
  confirmed lineups only ~20-40 minutes before kickoff. A T-2h
  decision window may therefore legitimately observe ``unavailable``
  (empty response) — that is the honest state, not a failure. Any
  consumer of ``lineups`` observations MUST treat decision-time
  availability as constrained: before roughly T-40min the feature is
  expected missing; only the T-minus near-realtime window can see a
  fresh lineup. Snapshotting code must never fabricate or forward-fill
  a lineup observed after a cutoff into that cutoff's world.

Fixture id mapping: API-Football's numeric fixture id maps onto our
canonical fixture id through the Phase A ``fixture_aliases`` table
(provider ``api-football``) — deliberately NOT a new warehouse table:
``fixture_aliases`` already carries exactly this contract (immutable,
fail-closed on re-alias drift). Mapping rows are established on first
ingest (``warehouse.alias_fixture``); an ingest whose payload claims
a different fixture id than the mapped one is rejected
(:class:`ApiFootballFixtureDriftError`).
"""

from __future__ import annotations

import fcntl
import json
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trader.football.providers.base import (
    IngestOutcome,
    ProviderDataError,
    ProviderFetchError,
    payload_text,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.snapshot import canonical_json
from trader.football.timeutil import canonical_utc

PROVIDER = "api-football"

#: api-sports.io football v3 base URL (key travels in the
#: ``x-apisports-key`` header, never in the query string).
API_FOOTBALL_URL = "https://v3.football.api-sports.io"

#: Environment variable carrying the secret (loaded from .env.local
#: by the ingest script; never a code default).
API_KEY_ENV = "API_FOOTBALL_KEY"

#: Free-tier daily request allowance (api-sports.io).
QUOTA_DAILY_LIMIT = 100

#: Ledger retention: counters older than this many UTC days are
#: pruned on write (the ledger rolls, it never grows unboundedly).
QUOTA_KEEP_DAYS = 7

#: Injectable transport for the secret-safe client: (url, headers)
#: -> raw payload. Production uses :func:`_http_fetch`; hermetic
#: tests inject fakes so CI NEVER burns quota or sees the key on the
#: wire (the fake receives the header dict, the real network does not).
ApiFetch = Callable[[str, Mapping[str, str]], "str | bytes"]


class ApiFootballSecretMissingError(RuntimeError):
    """API_FOOTBALL_KEY absent/blank — provider refuses to start.

    Fail-closed by design: without a key every request would 4xx and
    still count against rate limits, so the adapter must not issue
    ANY request. There is no default-key fallback, ever.
    """


class ApiFootballQuotaExhaustedError(RuntimeError):
    """Daily request budget reached — request skipped, quota unspent."""


class ApiFootballFixtureDriftError(RuntimeError):
    """Payload claims a fixture inconsistent with the alias mapping."""


def resolve_api_key(env: Mapping[str, str] | None = None) -> str:
    """Fail-closed secret resolution (never logged, never defaulted)."""
    import os

    source = os.environ if env is None else env
    key = (source.get(API_KEY_ENV) or "").strip()
    if not key:
        raise ApiFootballSecretMissingError(
            f"{API_KEY_ENV} is not set; api-football provider refuses "
            "to start (fail-closed: no request is ever sent without a "
            "secret — an unauthenticated call would burn rate limit "
            "for zero data)"
        )
    return key


# -- quota ledger ---------------------------------------------------------


def utc_today(now: str | datetime | None = None) -> str:
    """UTC calendar day key for the quota ledger (injectable clock)."""
    if now is None:
        moment = datetime.now(UTC)
    elif isinstance(now, str):
        moment = datetime.fromisoformat(canonical_utc(now))
    else:
        moment = now if now.tzinfo else now.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%d")


def default_quota_ledger_path() -> Path:
    from trader.dbpaths import repo_root

    return repo_root() / "data" / "football" / "api_football_quota.json"


class QuotaLedger:
    """Persistent per-UTC-day request counter (append-then-flush).

    ``reserve()`` is the atomic gate: it checks today's usage BEFORE
    the network call and, when allowed, increments and persists the
    counter FIRST so a crash between reserve and response can only
    over-count (conservative — never under-count the spend). Days
    older than :data:`QUOTA_KEEP_DAYS` are pruned on every write, so
    the ledger rolls at each UTC-day boundary.

    Concurrency: cross-process safe via ``fcntl.flock`` on a sibling
    lock file (review P2-2) — injuries-daily and lineups-window are
    separate cron processes and may overlap on catch-up/manual runs;
    the flock serializes the read-modify-write so concurrent reserves
    can never last-write-wins under-count.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        limit: int = QUOTA_DAILY_LIMIT,
        keep_days: int = QUOTA_KEEP_DAYS,
        now: str | datetime | None = None,
    ):
        self.path = Path(path)
        self.limit = limit
        self.keep_days = keep_days
        self._today = utc_today(now)

    def _load(self) -> dict:
        if not self.path.exists():
            return {"version": 1, "days": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # A corrupt ledger fails CLOSED: treat as fully spent
            # rather than guessing a lower usage (issue #126 Phase C
            # review stance — never burn quota on lost bookkeeping).
            return {"version": 1, "days": {self._today: self.limit}}
        if not isinstance(data, dict) or not isinstance(
            data.get("days"), dict
        ):
            return {"version": 1, "days": {self._today: self.limit}}
        return data

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.tmp")
        tmp.write_text(
            json.dumps(data, indent=2, sort_keys=True), encoding="utf-8"
        )
        tmp.replace(self.path)

    @contextmanager
    def _locked(self):
        """Serialize the read-modify-write across processes (P2-2).

        The lock lives on a sibling ``.lock`` file — NOT the ledger
        itself, because ``_save`` atomically replaces the ledger's
        inode (tmp.replace) which would orphan an flock held on the
        old inode.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(f"{self.path.name}.lock")
        with open(lock_path, "a") as lock_fh:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_fh, fcntl.LOCK_UN)

    def used_today(self) -> int:
        days = self._load()["days"]
        value = days.get(self._today, 0)
        try:
            return int(value)
        except (TypeError, ValueError):
            return self.limit

    def reserve(self) -> None:
        """Atomically claim one request slot or refuse (fail-closed).

        Raises :class:`ApiFootballQuotaExhaustedError` BEFORE any
        network traffic when today's usage would exceed the limit.
        The check-and-increment is serialized by an exclusive flock
        so concurrent processes cannot both pass the same check.
        """
        with self._locked():
            data = self._load()
            days = data["days"]
            used = days.get(self._today, 0)
            try:
                used = int(used)
            except (TypeError, ValueError):
                used = self.limit
            if used >= self.limit:
                raise ApiFootballQuotaExhaustedError(
                    f"api-football daily quota reached ({used}/{self.limit} "
                    f"on UTC {self._today}); request skipped without network "
                    "traffic (quota unspent)"
                )
            days[self._today] = used + 1
            # rolling prune: the ledger keeps only a bounded window
            horizon = (
                datetime.strptime(self._today, "%Y-%m-%d").replace(tzinfo=UTC)
                - timedelta(days=self.keep_days)
            ).strftime("%Y-%m-%d")
            for day in [d for d in days if d < horizon]:
                del days[day]
            self._save(data)


# -- transport ------------------------------------------------------------


def _http_fetch(url: str, headers: Mapping[str, str]) -> bytes:
    """Real-network transport; the ONLY place the secret goes on wire."""
    import httpx

    from trader.football.providers.base import PROVIDER_USER_AGENT

    try:
        response = httpx.get(
            url,
            timeout=20.0,
            follow_redirects=True,
            headers={**headers, "User-Agent": PROVIDER_USER_AGENT},
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        # NOTE: never interpolate headers into the message (secret).
        raise ProviderFetchError(f"GET {url} failed: {exc}") from exc
    return response.content


def injuries_url(provider_fixture_id: str) -> str:
    return f"{API_FOOTBALL_URL}/fixtures/{provider_fixture_id}/injuries"


def lineups_url(provider_fixture_id: str) -> str:
    return f"{API_FOOTBALL_URL}/fixtures/{provider_fixture_id}/lineups"


def api_football_fetch(
    url: str,
    *,
    api_key: str,
    ledger: QuotaLedger,
    fetch=None,
) -> bytes:
    """One quota-reserved authenticated request -> exact raw bytes.

    The key travels ONLY in the ``x-apisports-key`` header. The quota
    slot is reserved before the request fires; a quota refusal raises
    :class:`ApiFootballQuotaExhaustedError` without network traffic.
    """
    ledger.reserve()
    do_fetch = fetch or _http_fetch
    payload = do_fetch(
        url,
        {"x-apisports-key": api_key},
    )
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return bytes(payload)


# -- payload parsing -------------------------------------------------------


def parse_api_football_payload(payload: "str | bytes") -> dict:
    """Structural validation of an api-sports v3 JSON envelope."""
    text = payload_text(payload)
    try:
        envelope = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderFetchError(
            f"api-football payload not JSON: {exc}"
        ) from exc
    if not isinstance(envelope, dict) or "response" not in envelope:
        raise ProviderFetchError(
            "api-football payload missing 'response' envelope"
        )
    if not isinstance(envelope["response"], list):
        raise ProviderFetchError(
            "api-football 'response' is not a list"
        )
    return envelope


def _fixture_id_from_payload(envelope: dict) -> str | None:
    parameters = envelope.get("parameters")
    if isinstance(parameters, dict):
        value = parameters.get("fixture")
        if value is not None:
            return str(value)
    if envelope.get("response"):
        first = envelope["response"][0]
        if isinstance(first, dict) and isinstance(first.get("fixture"), dict):
            fid = first["fixture"].get("id")
            if fid is not None:
                return str(fid)
    return None


def _drift_check(envelope: dict, provider_fixture_id: str) -> None:
    claimed = _fixture_id_from_payload(envelope)
    if claimed is not None and claimed != str(provider_fixture_id):
        raise ApiFootballFixtureDriftError(
            f"api-football payload claims fixture {claimed} but the "
            f"requested/mapped provider fixture id is "
            f"{provider_fixture_id}; refusing inconsistent evidence"
        )


def normalize_injuries(envelope: dict) -> list[dict]:
    """``response`` -> canonical injury records (whole-payload pass)."""
    records: list[dict] = []
    for item in envelope["response"]:
        if not isinstance(item, dict):
            raise ProviderDataError(
                f"api-football injuries row not an object: {item!r}"
            )
        player = item.get("player") or {}
        team = item.get("team") or {}
        try:
            records.append(
                {
                    "player_id": player.get("id"),
                    "player": player.get("name"),
                    "team_id": team.get("id"),
                    "team": team.get("name"),
                    "type": player.get("type"),
                    "reason": player.get("reason"),
                }
            )
        except (TypeError, ValueError) as exc:
            raise ProviderDataError(
                f"api-football injuries row malformed: {exc}"
            ) from exc
    return records


def normalize_lineups(envelope: dict) -> dict | None:
    """``response`` -> {side: {...formation, starters}} or None.

    ``None`` means the provider has NOT published lineups yet —
    api-sports typically makes confirmed XIs available only ~20-40
    minutes before kickoff, so an empty response is the honest
    ``unavailable`` state at a T-2h decision window, never a failure
    and never a fabricated empty lineup (decision-time availability
    constraint, see module docstring PIT section).
    """
    if not envelope["response"]:
        return None
    sides: dict[str, dict] = {}
    for item in envelope["response"]:
        if not isinstance(item, dict):
            raise ProviderDataError(
                f"api-football lineups row not an object: {item!r}"
            )
        team = item.get("team") or {}
        team_id = team.get("id")
        team_name = team.get("name")
        side_key = str(team_id) if team_id is not None else (team_name or "")
        if not side_key:
            raise ProviderDataError(
                f"api-football lineups row without team identity: {item!r}"
            )
        start_xi = item.get("startXI") or []
        starters = []
        for entry in start_xi:
            player = (entry or {}).get("player") or {}
            starters.append(
                {
                    "player_id": player.get("id"),
                    "player": player.get("name"),
                    "number": entry.get("number"),
                    "position": entry.get("pos"),
                }
            )
        if len(starters) != 11:
            raise ProviderDataError(
                f"api-football lineup for team {side_key} has "
                f"{len(starters)} starters, expected 11; refusing a "
                "partial lineup as confirmed evidence"
            )
        sides[side_key] = {
            "team_id": team_id,
            "team": team_name,
            "formation": item.get("formation"),
            "starters": starters,
        }
    if not sides:
        return None
    return sides


# -- ingestion ------------------------------------------------------------


def _record_observation(
    warehouse,
    *,
    canonical_fixture_id: str,
    provider_fixture_id: str,
    feature_key: str,
    observed_utc: str,
    fetch_utc: str,
    source_status: str,
    payload_hash: str,
    value,
) -> None:
    warehouse.record_observation(
        entity_type="fixture",
        entity_id=canonical_fixture_id,
        feature_key=feature_key,
        observed_at=observed_utc,
        provider=PROVIDER,
        provider_entity_id=provider_fixture_id,
        fetched_at=fetch_utc,
        provider_updated_at=None,
        source_status=source_status,
        raw_payload_hash=payload_hash,
        value_json=(
            canonical_json(value) if value is not None else None
        ),
    )


def ingest_api_football_payload(
    warehouse,
    payload: "str | bytes",
    *,
    feature_key: str,
    provider_fixture_id: str,
    canonical_fixture_id: str,
    fetched_at: str,
    raw_root=None,
    now: str | None = None,  # reserved; unused (no identity writes)
) -> IngestOutcome:
    """Persist one injuries/lineups payload as a fixture observation.

    Establishes the provider->canonical fixture alias on first sight
    (``fixture_aliases`` is immutable; a conflicting re-alias raises
    ValueError fail-closed — see module docstring) and rejects a
    payload whose own fixture claim contradicts the mapping
    (:class:`ApiFootballFixtureDriftError`).

    PIT stamp: ``observed_at = fetched_at`` — neither endpoint
    publishes a trustworthy per-record update instant, so the fetch
    time is the earliest PROVABLY knowable instant (conservative;
    see module docstring). Lineups payloads that the provider has
    not published yet (empty ``response``) are recorded as the
    explicit ``unavailable`` state (near-realtime feature), while an
    empty injuries list is a legitimate ``fresh`` empty value (no
    known absences is information, not absence of information).
    """
    envelope = parse_api_football_payload(payload)
    _drift_check(envelope, provider_fixture_id)
    warehouse.alias_fixture(
        PROVIDER, str(provider_fixture_id), canonical_fixture_id
    )
    mapped = warehouse.resolve_fixture(PROVIDER, str(provider_fixture_id))
    if mapped != canonical_fixture_id:
        raise ApiFootballFixtureDriftError(
            f"api-football fixture {provider_fixture_id} maps to "
            f"{mapped!r}, not {canonical_fixture_id!r}"
        )

    fetch_utc = canonical_utc(fetched_at)
    payload_hash = raw_payload_hash(payload)
    outcome = IngestOutcome(
        provider=PROVIDER,
        source=f"{feature_key}/{provider_fixture_id}",
        status="fresh",
    )
    if raw_root is not None:
        outcome.raw_artifact = str(
            persist_raw_artifact(
                raw_root,
                PROVIDER,
                payload,
                name=(
                    f"{feature_key}-{provider_fixture_id}-"
                    f"{payload_hash[7:15]}.json"
                ),
            )
        )

    if feature_key == "injuries":
        value: object = normalize_injuries(envelope)
        status = "fresh"  # empty list == no known absences
    elif feature_key == "lineups":
        value = normalize_lineups(envelope)
        status = "fresh" if value is not None else "unavailable"
        if value is None:
            outcome.notes.append(
                "lineups not yet published by provider (typically "
                "available only ~20-40min before kickoff; honest "
                "decision-time availability constraint)"
            )
    else:
        raise ValueError(
            f"unsupported api-football feature_key {feature_key!r} "
            "(expected 'injuries' or 'lineups')"
        )

    _record_observation(
        warehouse,
        canonical_fixture_id=canonical_fixture_id,
        provider_fixture_id=str(provider_fixture_id),
        feature_key=feature_key,
        observed_utc=fetch_utc,
        fetch_utc=fetch_utc,
        source_status=status,
        payload_hash=payload_hash,
        value=value if status == "fresh" else None,
    )
    outcome.status = status
    outcome.observations_recorded += 1
    return outcome


def fetch_and_ingest(
    warehouse,
    *,
    feature_key: str,
    provider_fixture_id: str,
    canonical_fixture_id: str,
    fetched_at: str,
    api_key: str,
    ledger: QuotaLedger,
    raw_root=None,
    fetch=None,
) -> IngestOutcome:
    """Quota-gated fetch + ingest of ONE endpoint for ONE fixture.

    Quota/key failures never touch the warehouse: an exhausted or
    corrupt ledger, or any transport failure, returns an observable
    ``unavailable`` (quota) / ``fetch_failed`` (transport) outcome —
    the honest state — without spending anything not actually sent.
    """
    url = (
        injuries_url(provider_fixture_id)
        if feature_key == "injuries"
        else lineups_url(provider_fixture_id)
    )
    try:
        payload = api_football_fetch(
            url, api_key=api_key, ledger=ledger, fetch=fetch
        )
    except ApiFootballQuotaExhaustedError as exc:
        outcome = IngestOutcome(
            provider=PROVIDER,
            source=f"{feature_key}/{provider_fixture_id}",
            status="unavailable",
            error=str(exc),
        )
        outcome.notes.append("quota-exhausted: request skipped, unspent")
        # Review P2-1: make the quota skip observable in the warehouse
        # (same pattern as the free channel's fetch_failed rows).
        fetch_utc = canonical_utc(fetched_at)
        warehouse.record_observation(
            entity_type="fixture",
            entity_id=canonical_fixture_id,
            feature_key=feature_key,
            observed_at=fetch_utc,
            provider=PROVIDER,
            provider_entity_id=provider_fixture_id,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="unavailable",
            raw_payload_hash=raw_payload_hash(
                canonical_json(
                    {
                        "quota": "exhausted",
                        "feature_key": feature_key,
                        "provider_fixture_id": provider_fixture_id,
                        "fetched_at": fetch_utc,
                    }
                )
            ),
            value_json=None,
        )
        outcome.observations_recorded += 1
        return outcome
    except ProviderFetchError as exc:
        return IngestOutcome(
            provider=PROVIDER,
            source=f"{feature_key}/{provider_fixture_id}",
            status="fetch_failed",
            error=str(exc),
        ).fail(str(exc))
    try:
        return ingest_api_football_payload(
            warehouse,
            payload,
            feature_key=feature_key,
            provider_fixture_id=provider_fixture_id,
            canonical_fixture_id=canonical_fixture_id,
            fetched_at=fetched_at,
            raw_root=raw_root,
        )
    except (
        ProviderDataError,
        ApiFootballFixtureDriftError,
        ValueError,
    ) as exc:
        # Review P1: one malformed payload / alias drift must fail its
        # own source only — never abort the whole paid channel
        # (#138 Stage 3 per-source isolation). The remaining fixtures
        # keep running and the spent quota stays observable per-source.
        return IngestOutcome(
            provider=PROVIDER,
            source=f"{feature_key}/{provider_fixture_id}",
            status="fetch_failed",
            error=str(exc),
        ).fail(str(exc))


__all__ = [
    "API_FOOTBALL_URL",
    "API_KEY_ENV",
    "ApiFootballFixtureDriftError",
    "ApiFootballQuotaExhaustedError",
    "ApiFootballSecretMissingError",
    "PROVIDER",
    "QUOTA_DAILY_LIMIT",
    "QUOTA_KEEP_DAYS",
    "QuotaLedger",
    "api_football_fetch",
    "default_quota_ledger_path",
    "fetch_and_ingest",
    "ingest_api_football_payload",
    "injuries_url",
    "lineups_url",
    "normalize_injuries",
    "normalize_lineups",
    "parse_api_football_payload",
    "resolve_api_key",
    "utc_today",
]
