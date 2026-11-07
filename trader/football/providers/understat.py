"""Understat xG adapter (issue #126 Phase B).

Source: https://understat.com — Expected Goals, goals and pre-match
forecast probabilities per match for the big-5 European leagues. The
site has no public API; the league page embeds the FULL season match
array as a JavaScript variable (``window.datesData``) rendered by the
page's own bundle. Acquisition therefore goes through the
``agent-browser`` CLI (headless-browser automation, globally
installed on this machine): ``open`` the league page, then ``eval``
``JSON.stringify(window.datesData)`` and capture the dumped JSON text
as the exact raw payload. Every transport-level failure (CLI missing,
non-zero exit, page variable absent, unparsable eval output) raises
:class:`ProviderFetchError` — fail-closed, no fabrication.

Hard Phase B rules (unchanged by this adapter):

- writes go ONLY through the Phase A warehouse (append-only
  observations, PIT ``observed_at``/``fetched_at``, immutable
  aliases, raw payload archive);
- nothing feeds production research ``input_refs`` (#138 Stage 3
  ban; Stage 4 gate not open); entry is a manual/ingest-orchestrated
  CLI flag at the SAME cadence as the Football-Data pass — no new
  high-frequency scraping.

Scope decisions (fail-closed, mirroring the sibling adapters):

- **Leagues:** the big-5 competitions Understat covers, mapped
  add-only to the canonical league namespace (country mnemonic +
  tier 1): ``EPL→eng.1``, ``La_liga→esp.1``, ``Bundesliga→ger.1``,
  ``Serie_A→ita.1``, ``Ligue_1→fra.1`` (schema v3 competition
  metadata: league requires country+tier — never pseudo values).
- **Season:** Understat addresses a season by its START year
  (``2025`` = the 2025/26 edition). The adapter converts to/from
  the warehouse's ``YYYY-YY`` season label deterministically.
- **Ingested (per match, all 380):** kickoff (converted from the
  page's naive datetime, which is the stadium's local STANDARD
  time without DST, to real UTC via the league country's fixed
  standard offset — see ``_kickoff_utc`` for the evidence chain), ``xg`` fixture observation for PLAYED matches
  (``isResult=true``: xG both sides + final goals), and a
  ``forecast`` fixture observation for EVERY match (Understat's
  pre-match win/draw/lose model probabilities). Unplayed matches
  contribute schedule identity only for ``xg`` (never fabricated) —
  the forecast is a pre-match model output and IS recorded for both
  played and future matches.
- **PIT honesty:** xG + goals became knowable at full time
  (kickoff + 2h estimate, same anchor as Football-Data); the
  forecast carries no provider-side knowable-earlier timestamp, so
  its ``observed_at`` is the honest acquisition instant
  (``observed_at == fetched_at``; never a fabricated pre-match
  instant that might postdate the fetch).
- **Team resolution:** EXACT match only (sibling ``football-data``
  alias → this provider's own prior alias → pre-existing canonical
  slug), fail-closed to ``provider_team_pending`` — Understat's
  titles ("Manchester United" vs Football-Data's "Man United")
  must be aliased by decision, never fuzzy-guessed; unmatched
  fixtures are recorded unresolved (pending + notes), not dropped.
- **occurrence_key=``league``:** same double-round-robin contract
  as the Football-Data season CSVs; the Understat match id lives in
  the immutable provider fixture alias
  (``<league>:<start_year>:<match_id>``).
"""

from __future__ import annotations

import datetime as _dt
import json
import time

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers.base import (
    IngestOutcome,
    ProviderDataError,
    ProviderFetchError,
    persist_raw_artifact,
    raw_payload_hash,
)
from trader.football.warehouse import KickoffRevisionDriftError
from trader.football.timeutil import canonical_utc

PROVIDER = "understat"

#: League slug (Understat URL segment) -> (country mnemonic, tier,
#: display name). Add-only; an unknown league fails closed.
UNDERSTAT_LEAGUES: dict[str, tuple[str, int, str]] = {
    "EPL": ("eng", 1, "Premier League"),
    "La_liga": ("esp", 1, "La Liga"),
    "Bundesliga": ("ger", 1, "Bundesliga"),
    "Serie_A": ("ita", 1, "Serie A"),
    "Ligue_1": ("fra", 1, "Ligue 1"),
}

#: Understat league page pattern; the season is its START year.
UNDERSTAT_LEAGUE_URL = "https://understat.com/league/{league}/{season_year}"

#: Sibling season-CSV provider whose alias universe we try first
#: (same competitions, mostly-identical name strings).
_SEASON_PROVIDER = "football-data"

#: Estimated full-time offset after kickoff (xG/goals observed_at
#: basis — same anchor as the Football-Data adapter).
_FULL_TIME_OFFSET_HOURS = 2

#: PR #494 review P1 guard rails: when per-fixture KickoffRevisionDrift
#: skips (issue #493 fail-closed path) become SYSTEMIC — a drifting
#: share of the payload above DRIFT_SKIP_MAX_RATIO (>5%) or an
#: absolute count above DRIFT_SKIP_MAX_COUNT (>10) — the outcome is
#: degraded to 'fetch_failed' with an explanatory error, so a
#: zero-write league can never report 'fresh' downstream. Basis: a
#: single-source data error like match 32010 hits a handful of
#: fixtures per league (~380-round season); systemic date drift
#: (the #493 scenario scaled league-wide) moves nearly ALL of them.
#: The two rails bracket that gap: >10 absolute or >5% is already
#: anomalous, and any drift-skip league with zero fixture writes is
#: degraded regardless of size (a payload that wrote nothing while
#: claiming 'fresh' is never acceptable).
DRIFT_SKIP_MAX_COUNT = 10
DRIFT_SKIP_MAX_RATIO = 0.05

#: Subprocess timeout per agent-browser invocation (seconds).
AGENT_BROWSER_TIMEOUT = 90.0

#: Injectable browser transport: argv -> stdout. The default runs
#: the real ``agent-browser`` CLI; tests inject hermetic fakes.
BrowserRunner = "callable"


def understat_league_url(league: str, season_year: int) -> str:
    if league not in UNDERSTAT_LEAGUES:
        raise ValueError(
            f"league {league!r} not in the Phase B scope "
            f"{sorted(UNDERSTAT_LEAGUES)}; add it explicitly instead "
            "of guessing its identity"
        )
    return UNDERSTAT_LEAGUE_URL.format(league=league, season_year=int(season_year))


def season_label_for(season_year: int) -> str:
    """Understat start year 2025 -> warehouse label ``2025-26``."""
    year = int(season_year)
    return f"{year}-{str(year + 1)[-2:]}"


def _season_year_for(season_label: str) -> int:
    first, _, last = season_label.partition("-")
    if not last:
        raise ValueError(
            f"season label {season_label!r} must look like '2025-26'"
        )
    return int(first[:4])


def _normalize_proxy_value(raw: str) -> str | None:
    """Normalize any proxy spec into a Chromium-safe ``--proxy`` value.

    Issue #207: agent-browser 0.37.1 forwards GNOME manual proxy (and
    URL-form env values) as ``--proxy-server=http://host:port/`` — a
    URL form Chromium rejects wholesale with
    ``net::ERR_NO_SUPPORTED_PROXIES``. We therefore resolve and format
    the proxy ourselves: ``http://127.0.0.1:7897/`` -> ``http://127.0.0.1:7897``.
    ``socks5``/``socks4`` schemes are preserved (Chromium supports them);
    anything else degrades to ``http://host:port``.
    """
    text = raw.strip()
    if not text:
        return None
    scheme, sep, rest = text.partition("://")
    scheme = scheme.lower()
    if scheme == "socks5h":
        # Chromium has no socks5h; socks5 (remote-DNS-capable) is the
        # closest supported mapping (review P3-2).
        scheme = "socks5"
    if not sep:
        # bare host[:port] — validate the shape so obvious garbage
        # (whitespace, non-digit ports) fails in the resolver instead
        # of at Chromium launch (review P3-3). A bare hostname without
        # a port is a valid Chromium --proxy-server value.
        candidate = text.rstrip("/")
        if any(ch.isspace() for ch in candidate):
            return None
        host, sep2, port = candidate.rpartition(":")
        if sep2 and (not host or not port.isdigit()):
            return None
        return candidate or None
    hostport = rest.strip("/").split("/")[0]
    if not hostport:
        return None
    if scheme in ("socks5", "socks4"):
        return f"{scheme}://{hostport}"
    return f"http://{hostport}"


def _resolve_browser_proxy() -> str | None:
    """Resolve an explicit, Chromium-safe proxy for agent-browser.

    Issue #207 ruling (2026-09-13): Understat is reachable DIRECTLY,
    so the default is no proxy at all — we inject ``--proxy-bypass *``
    to deterministically override the GNOME manual proxy that
    agent-browser would otherwise inherit in URL form (Chromium:
    ``net::ERR_NO_SUPPORTED_PROXIES``). Only an explicit
    ``AGENT_BROWSER_PROXY`` / ``https_proxy`` (either case) /
    ``http_proxy`` env var opts into a proxied launch (normalized to
    Chromium-safe form).
    """
    import os

    for key in (
        "AGENT_BROWSER_PROXY",
        "https_proxy",
        "HTTPS_PROXY",
        "http_proxy",
        "HTTP_PROXY",
    ):
        value = _normalize_proxy_value(os.environ.get(key, ""))
        if value:
            return value
    return None


def _resolve_browser_bypass() -> str | None:
    """Pass NO_PROXY through when a proxy is injected (review P2-2).

    Without this, ``http_proxy`` + ``NO_PROXY=understat.com`` would
    inject ``--proxy`` while silently dropping the bypass intent.
    """
    import os

    for key in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def default_browser_runner(argv: list[str]) -> str:
    """Run one ``agent-browser`` CLI invocation; return its stdout.

    Fail-closed: a missing binary, non-zero exit, or empty output
    raises :class:`ProviderFetchError` (never returns fabricated
    text). PATH may not include npm's global bin on this machine, so
    the binary is resolved via ``shutil.which`` first, then the
    ``npm prefix -g`` fallback.
    """
    import shutil
    import subprocess

    binary = shutil.which("agent-browser")
    if binary is None:
        # PATH may omit npm's global bin on this machine; resolve via
        # `npm prefix -g` (never a guess — only an executable candidate
        # that actually exists and is executable is accepted).
        try:
            import os

            prefix = subprocess.run(
                ["npm", "prefix", "-g"],
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout.strip()
            candidate = f"{prefix}/bin/agent-browser"
            if prefix and os.access(candidate, os.X_OK):
                binary = candidate
        except Exception:  # noqa: BLE001 - resolution fallback only
            binary = None
    if binary is None:
        try:
            import subprocess as _sp

            prefix = _sp.run(
                ["npm", "prefix", "-g"],
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout.strip()
            candidate = f"{prefix}/bin/agent-browser"
            import os

            if prefix and os.access(candidate, os.X_OK):
                binary = candidate
        except Exception:  # noqa: BLE001 - resolution fallback only
            binary = None
    if binary is None:
        raise ProviderFetchError(
            "agent-browser CLI not found on PATH (or via npm prefix -g); "
            "install it before ingesting understat data"
        )
    try:
        command = [binary, *argv]
        # Issue #207: never let agent-browser re-derive a URL-form proxy
        # from GNOME settings (ERR_NO_SUPPORTED_PROXIES). Explicit env
        # proxy -> clean --proxy (+ NO_PROXY passthrough); otherwise
        # force DIRECT with --proxy-bypass * (Understat verified
        # reachable without proxy). Injected right after the
        # subcommand; caller-supplied flags win. argv without a
        # subcommand (len==1) is a degenerate call — no injection
        # point exists, all real call sites pass one (review P3-4).
        if "--proxy" not in command and "--proxy-bypass" not in command:
            proxy = _resolve_browser_proxy()
            if proxy and len(command) > 1:
                inject = ["--proxy", proxy]
                bypass = _resolve_browser_bypass()
                if bypass:
                    inject += ["--proxy-bypass", bypass]
                command = [
                    command[0], command[1], *inject, *command[2:]
                ]
            elif len(command) > 1:
                command = [
                    command[0],
                    command[1],
                    "--proxy-bypass",
                    "*",
                    *command[2:],
                ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=AGENT_BROWSER_TIMEOUT,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ProviderFetchError(
            f"agent-browser {' '.join(argv)} failed: {exc}"
        ) from exc
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        raise ProviderFetchError(
            f"agent-browser {' '.join(argv)} exited "
            f"{result.returncode}: {stderr[:400]}"
        )
    return result.stdout


def _parse_eval_output(output: str) -> str:
    """Extract the JSON text from one ``eval`` invocation's stdout.

    ``agent-browser eval`` prints the JS expression result. Robust to
    both renderings: the raw JSON text, or a JS-string-literal
    wrapping (leading/trailing double quotes) of it. Anything else —
    ``undefined``, ``null``, empty — is a missing page variable and
    fails closed.
    """
    text = output.strip()
    if not text or text in ("undefined", "null"):
        raise ProviderFetchError(
            "understat page variable datesData is missing/undefined — "
            "refusing to fabricate a payload"
        )
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            unwrapped = json.loads(text)
        except ValueError:
            raise ProviderFetchError(
                "understat eval output is a quoted string that is not "
                "valid JSON — refusing to guess a payload"
            ) from None
        if not isinstance(unwrapped, str):
            raise ProviderFetchError(
                "understat eval output unwrapped to a non-string — "
                "unexpected datesData shape"
            )
        text = unwrapped
    return text



#: Explicit ``open`` timeout (ms) for agent-browser (issue #493).
#: The CLI default wait policy intermittently times out under
#: daemon contention/slow loads (exit 1: "Operation timed out");
#: 20000ms is the manually-verified stable setting.
OPEN_TIMEOUT_MS = 20000

#: Bounded retries for a failed ``open`` invocation (issue #493):
#: 2 retries (3 attempts total), fixed interval. Retry exhaustion
#: still fails closed with :class:`ProviderFetchError` — never a
#: fabricated/degraded payload.
OPEN_RETRY_MAX = 2
OPEN_RETRY_INTERVAL_S = 2.0

#: Bounded wait for the page JS to define ``datesData`` (issue #213).
#: ``open`` returns at load, but Understat renders the page variable
#: via inline script afterwards — an immediate ``eval`` races it and
#: reads ``undefined`` (3-5s render delay observed in the wild).
DATES_DATA_WAIT_TIMEOUT_S = 15.0
DATES_DATA_POLL_INTERVAL_S = 1.5

#: Issue #523 (2026-11-07): Understat answers EVERY league URL with a
#: 26KB "We will come back soon" SVG placeholder page (HTTP 200, title
#: "Understat.com", no datesData, no data-bearing scripts). This is a
#: site-wide maintenance/shutdown — NOT a parser break and NOT the
#: issue #213 render race. Detect it right after ``open`` and fail
#: immediately with an explicit source_down diagnosis instead of
#: burning the 15s poll loop and reporting a misleading
#: "datesData is missing/undefined" (which reads like OUR bug).
MAINTENANCE_MARKER = "We will come back soon"


def _eval_output_missing(output: "str | None") -> bool:
    """True when an eval result indicates the variable is not (yet)
    defined — the retryable case (issue #213)."""
    text = (output or "").strip()
    return not text or text in ("undefined", "null", '"undefined"', '"null"')


def fetch_understat_dates_data(
    league: str,
    season_year: int,
    *,
    runner=None,
) -> str:
    """Fetch one league-season ``datesData`` as raw JSON text.

    Drives the agent-browser CLI: ``open`` the league page (waits
    for load), then ``eval JSON.stringify(window.datesData)``. The
    captured JSON text IS the raw payload for hashing/archiving.
    """
    do_run = runner or default_browser_runner
    url = understat_league_url(league, season_year)
    try:
        # Issue #493: explicit --timeout (the CLI default wait
        # intermittently times out under daemon contention) plus a
        # bounded retry — exhaustion still fails closed below.
        open_error: Exception | None = None
        for _attempt in range(OPEN_RETRY_MAX + 1):
            try:
                do_run(["open", url, "--timeout", str(OPEN_TIMEOUT_MS)])
                open_error = None
                break
            except ProviderFetchError as exc:
                open_error = exc
                if _attempt < OPEN_RETRY_MAX:
                    time.sleep(OPEN_RETRY_INTERVAL_S)
        if open_error is not None:
            raise open_error
        # Issue #523: site-wide maintenance placeholder page — fail
        # fast with the true diagnosis; retrying/polling is pointless.
        body_text = do_run(
            [
                "eval",
                "(document.body && document.body.innerText || "
                "\"\").slice(0, 2000)",
            ]
        )
        if MAINTENANCE_MARKER in (body_text or ""):
            raise ProviderFetchError(
                f"understat source is DOWN (maintenance placeholder "
                f"\"{MAINTENANCE_MARKER}\" served for every league URL; "
                f"confirmed site-wide since 2026-11-02) — not a parser "
                f"issue, not a render race; refusing to poll/retry "
                f"({league}/{season_year})"
            )
        deadline = time.monotonic() + DATES_DATA_WAIT_TIMEOUT_S
        while True:
            output = do_run(["eval", "JSON.stringify(window.datesData)"])
            if not _eval_output_missing(output):
                break
            if time.monotonic() >= deadline:
                raise ProviderFetchError(
                    "understat page variable datesData is missing/undefined "
                    f"— refusing to fabricate a payload ({league}/{season_year} "
                    f"waited {DATES_DATA_WAIT_TIMEOUT_S}s after load)"
                )
            time.sleep(DATES_DATA_POLL_INTERVAL_S)
        payload = _parse_eval_output(output)
        # Validate at the fetch boundary so a malformed dump fails
        # closed HERE (transport/parse layer), never mid-ingest.
        parse_understat_dates_data(payload)
    except ProviderFetchError:
        raise
    except Exception as exc:  # transport outage (CLI died, timeout…)
        raise ProviderFetchError(
            f"agent-browser understat fetch for {league}/{season_year} "
            f"failed: {exc}"
        ) from exc
    return payload


def parse_understat_dates_data(payload_text: str) -> list[dict]:
    """Parse + structurally validate the ``datesData`` JSON array.

    Each item must carry the match identity core (``id``, ``h``/``a``
    with ``title``, ``datetime``, ``isResult``). Value normalization
    (xG floats, goals ints, forecast) happens in the ingest two-pass
    so a malformed VALUE fails the whole provider atomically (P0-3
    sibling contract). Malformed JSON or a non-list top level raise
    :class:`ProviderFetchError` (transport/parse boundary).
    """
    try:
        data = json.loads(payload_text)
    except ValueError as exc:
        raise ProviderFetchError(
            f"understat datesData is not parsable JSON: {exc}"
        ) from exc
    if not isinstance(data, list):
        raise ProviderFetchError(
            "understat datesData parsed to a non-list "
            f"({type(data).__name__}) — unexpected page shape"
        )
    for item in data:
        if not isinstance(item, dict):
            raise ProviderDataError(
                f"understat datesData item is not an object: {item!r}"
            )
        for key in ("id", "h", "a", "datetime", "isResult"):
            if key not in item:
                raise ProviderDataError(
                    f"understat match item missing key {key!r}: "
                    f"{sorted(item)}"
                )
        for side in ("h", "a"):
            team = item.get(side) or {}
            if not isinstance(team, dict) or not (team.get("title") or "").strip():
                raise ProviderDataError(
                    f"understat match {item.get('id')!r}: side {side!r} "
                    "missing a non-empty team title"
                )
    return data


#: Country mnemonic -> fixed standard-time UTC offset (hours),
#: used to canonicalize understat naive datetimes. Understat
#: ``datetime`` is stadium-local STANDARD time (no DST); England's
# standard time equals UTC (GMT), the four continental leagues sit
# on CET/GMT+1 year-round in this data.
_LEAGUE_STANDARD_UTC_OFFSET: dict[str, int] = {
    "eng": 0,
    "esp": 1,
    "ger": 1,
    "ita": 1,
    "fra": 1,
}


def _kickoff_utc(match: dict, league: str) -> str:
    """Canonicalize the page's naive ``datetime`` from stadium-local
    STANDARD time (DST never applied) to UTC.

    Evidence chain (2026-09-14 drift incident + R1 review, raw
    snapshots under ``data/football/raw``):

    * EPL looks "already UTC" only because England's standard time
      (GMT) equals UTC — a coincidence. Arsenal vs Coventry
      2026-08-21: understat ``19:00:00``, football-data E0-2627
      ``20:00`` UK wall (BST) = 19:00Z standard time. Same for
      Liverpool vs Bournemouth 2025-08-15.
    * The continental leagues expose the real semantics — naive is
      local standard time (CET, GMT+1), one hour behind summer wall
      time and one hour ahead of UTC:

        - La Liga  30770 Alaves vs Getafe     naive ``17:30`` vs
          football-data SP1 15/08/2026 ``18:30`` CEST = 16:30Z
        - Bundesliga 32247 Bayern vs Stuttgart naive ``18:30`` vs
          D1 28/08/2026 ``19:30`` CEST = 17:30Z
        - Serie A  31560 Inter vs Monza       naive ``16:30`` vs
          I1 22/08/2026 ``17:30`` CEST = 15:30Z
        - Ligue 1  31941 Lens vs Auxerre      naive ``15:15`` vs
          F1 22/08/2026 ``16:15`` CEST = 14:15Z

    So the naive stamp needs a FIXED per-country standard offset
    (``_LEAGUE_STANDARD_UTC_OFFSET``) — ``eng`` +0, ``esp``/``ger``/
    ``ita``/``fra`` +1 — subtracted to reach UTC. The ``league``
    argument selects the offset via ``UNDERSTAT_LEAGUES``'s country
    mnemonic. No DST zone rules: applying them (the pre-#220 bug)
    re-skewed every summer fixture and collided with football-data
    at the same acquisition instant (``KickoffRevisionDriftError``).
    Winter fixtures never exposed this because UK/EU wall time
    equals standard time then.
    """
    try:
        country, _tier, _display = UNDERSTAT_LEAGUES[league]
    except KeyError:
        raise ProviderDataError(
            f"understat match {match.get('id')!r}: unknown league "
            f"{league!r}; expected one of {sorted(UNDERSTAT_LEAGUES)}"
        ) from None
    offset_hours = _LEAGUE_STANDARD_UTC_OFFSET[country]
    tz = _dt.timezone(_dt.timedelta(hours=offset_hours))
    raw = str(match["datetime"]).strip()
    try:
        naive = _dt.datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise ProviderDataError(
            f"understat match {match['id']!r}: unparsable datetime "
            f"{raw!r}: {exc}"
        ) from exc
    return canonical_utc(naive.replace(tzinfo=tz).astimezone(_dt.timezone.utc).isoformat())


def _resolve_team(warehouse, name: str) -> "str | None":
    """Exact-match resolution (fixtures-feed pattern, P0-5).

    Order: sibling ``football-data`` alias → this provider's own
    prior alias → pre-existing canonical slug. ``None`` parks the
    name in ``provider_team_pending`` instead of guessing.
    """
    via_fd = warehouse.resolve_team(_SEASON_PROVIDER, name)
    if via_fd is not None:
        return via_fd
    via_own = warehouse.resolve_team(PROVIDER, name)
    if via_own is not None:
        return via_own
    slug = canonical_team_id(name)
    if warehouse.team_exists(slug):
        return slug
    return None


def ingest_understat_league(
    warehouse,
    payload: str,
    *,
    league: str,
    season_year: int,
    fetched_at: str,
    now: str,
    raw_root=None,
) -> IngestOutcome:
    """Normalize + persist one league-season ``datesData`` payload.

    Two-pass (P0-3 sibling contract): the ENTIRE payload is parsed
    and value-normalized BEFORE any warehouse write, so a malformed
    match can never leave a half-committed batch behind. Writes:
    league competition (country+tier), resolved teams + immutable
    aliases, canonical fixtures (occurrence_key ``league``) with
    kickoff revisions, and append-only ``xg`` (played) +
    ``forecast`` (all) fixture observations. Re-ingesting identical
    bytes is fully idempotent (Phase A duplicate-NOOP semantics).
    """
    if league not in UNDERSTAT_LEAGUES:
        raise ValueError(
            f"league {league!r} not in the Phase B scope "
            f"{sorted(UNDERSTAT_LEAGUES)}"
        )
    country, tier, display = UNDERSTAT_LEAGUES[league]
    season_label = season_label_for(season_year)
    competition_id = canonical_competition_id(country, tier)
    outcome = IngestOutcome(
        provider=PROVIDER, source=f"{league}/{season_label}", status="fresh"
    )
    payload_hash = raw_payload_hash(payload)
    if raw_root is not None:
        outcome.raw_artifact = str(
            persist_raw_artifact(
                raw_root,
                PROVIDER,
                payload,
                name=f"{league}-{season_year}-{payload_hash[7:15]}.json",
            )
        )
    fetch_utc = canonical_utc(fetched_at)
    matches = parse_understat_dates_data(payload)

    # -- pass 1: normalize the whole payload, no writes yet ----------
    normalized: list[dict] = []
    pending_names: dict[str, str] = {}
    for match in matches:
        home_name = (match["h"]["title"] or "").strip()
        away_name = (match["a"]["title"] or "").strip()
        provider_fixture_id = f"{league}:{season_year}:{match['id']}"
        entry = {
            "match_id": str(match["id"]),
            "home_name": home_name,
            "away_name": away_name,
            "is_result": bool(match["isResult"]),
            "kickoff": _kickoff_utc(match, league),
            "provider_fixture_id": provider_fixture_id,
            "xg_value": None,
            "forecast_value": None,
        }
        # -- xG + goals (played matches only) --------------------------
        if entry["is_result"]:
            try:
                goals = match.get("goals") or {}
                xg = match.get("xG") or {}
                entry["xg_value"] = {
                    "home_goals": int(goals["h"]),
                    "away_goals": int(goals["a"]),
                    "home_xg": float(xg["h"]),
                    "away_xg": float(xg["a"]),
                }
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderDataError(
                    f"understat match {match['id']!r}: malformed "
                    f"goals/xG values: {exc}"
                ) from exc
        # -- pre-match forecast (knowable pre-kickoff; observed at the
        #    honest acquisition instant, never a fabricated earlier one)
        forecast = match.get("forecast")
        if isinstance(forecast, dict):
            try:
                entry["forecast_value"] = {
                    "home_win": float(forecast["w"]),
                    "draw": float(forecast["d"]),
                    "away_win": float(forecast["l"]),
                }
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderDataError(
                    f"understat match {match['id']!r}: malformed "
                    f"forecast values: {exc}"
                ) from exc
        # -- team resolution (exact match only, P0-5) ------------------
        home_id = _resolve_team(warehouse, home_name)
        away_id = _resolve_team(warehouse, away_name)
        for name, resolved in ((home_name, home_id), (away_name, away_id)):
            if resolved is None:
                pending_names.setdefault(name, canonical_team_id(name))
        if home_id is None or away_id is None:
            entry["fixture_id"] = None  # unresolved: parked, not dropped
        else:
            entry["home_id"] = home_id
            entry["away_id"] = away_id
            entry["fixture_id"] = canonical_fixture_id(
                competition_id,
                home_id,
                away_id,
                season=season_label,
                occurrence_key="league",
            )
        normalized.append(entry)

    # -- pass 2: write the fully validated payload ---------------------
    warehouse.upsert_competition(
        competition_id,
        f"{display} {season_label}",
        kind="league",
        country=country,
        tier=tier,
        now=now,
    )
    warehouse.alias_competition(PROVIDER, league, competition_id)
    outcome.teams_written += 1
    from trader.football.snapshot import canonical_json

    for entry in normalized:
        home_name, away_name = entry["home_name"], entry["away_name"]
        if entry["fixture_id"] is None:
            outcome.notes.append(
                f"{entry['provider_fixture_id']} ({home_name} vs "
                f"{away_name}): team name unresolved — fixture parked "
                "in provider_team_pending, not ingested"
            )
            continue
        fixture_id = entry["fixture_id"]
        try:
            warehouse.upsert_fixture(
                fixture_id,
                competition_id,
                entry["kickoff"],
                entry["home_id"],
                entry["away_id"],
                provider=PROVIDER,
                provider_fixture_id=entry["provider_fixture_id"],
                provider_observed_at=fetch_utc,
                now=now,
                season=season_label,
                occurrence_key="league",
                kickoff_precision="exact",
            )
        except KickoffRevisionDriftError as exc:
            # Issue #493: Understat itself is the contradicting source
            # (e.g. match 32010 Toulouse vs Troyes — understat date is
            # one day early vs the football-data settled row). Fail
            # closed for THIS fixture only: record the honest skip,
            # keep the rest of the payload ingesting, never rewrite
            # the recorded kickoff, never fabricate a revision.
            # PR #494 review P3-1 (accepted cost): the `continue` sits
            # before the alias/xG/forecast writes, so a skipped
            # fixture also forgoes its alias_team/alias_fixture rows
            # and observations this payload — fail-closed by design,
            # the next agreeing payload re-establishes them.
            outcome.notes.append(
                f"{entry['provider_fixture_id']} ({home_name} vs "
                f"{away_name}): kickoff drift vs already-recorded "
                f"acquisition — fixture skipped (fail-closed): {exc}"
            )
            continue
        warehouse.alias_team(PROVIDER, home_name, entry["home_id"])
        warehouse.alias_team(PROVIDER, away_name, entry["away_id"])
        warehouse.alias_fixture(
            PROVIDER, entry["provider_fixture_id"], fixture_id
        )
        outcome.fixtures_written += 1
        outcome.teams_written += 2
        if entry["xg_value"] is not None:
            # xG + goals became knowable at full time (~kickoff + 2h)
            # and we fetched at fetch_utc: honest PIT for backfill.
            kickoff_dt = _dt.datetime.fromisoformat(entry["kickoff"])
            observed_utc = canonical_utc(
                (
                    kickoff_dt
                    + _dt.timedelta(hours=_FULL_TIME_OFFSET_HOURS)
                ).isoformat()
            )
            warehouse.record_observation(
                entity_type="fixture",
                entity_id=fixture_id,
                feature_key="xg",
                observed_at=observed_utc,
                provider=PROVIDER,
                provider_entity_id=entry["provider_fixture_id"],
                fetched_at=fetch_utc,
                provider_updated_at=None,
                source_status="fresh",
                raw_payload_hash=payload_hash,
                value_json=canonical_json(entry["xg_value"]),
            )
            outcome.observations_recorded += 1
        if entry["forecast_value"] is not None:
            # The forecast carries no provider-side knowable-earlier
            # timestamp; observed_at = the honest acquisition instant.
            warehouse.record_observation(
                entity_type="fixture",
                entity_id=fixture_id,
                feature_key="forecast",
                observed_at=fetch_utc,
                provider=PROVIDER,
                provider_entity_id=entry["provider_fixture_id"],
                fetched_at=fetch_utc,
                provider_updated_at=None,
                source_status="fresh",
                raw_payload_hash=payload_hash,
                value_json=canonical_json(entry["forecast_value"]),
            )
            outcome.observations_recorded += 1
    # PR #494 review P1 drift-skip guard rails (see the constants'
    # rationale): > DRIFT_SKIP_MAX_COUNT skips, > DRIFT_SKIP_MAX_RATIO
    # of the validated payload, or ANY drift skip in a league with
    # zero fixture writes degrades this source to 'fetch_failed' —
    # a "nothing ingested but status=fresh" outcome is never allowed
    # to pass the downstream freshness checks silently.
    validated = len(normalized)
    drift_skips = sum(
        1 for n in outcome.notes if "kickoff drift" in n
    )
    if drift_skips and (
        drift_skips > DRIFT_SKIP_MAX_COUNT
        or (validated and drift_skips / validated > DRIFT_SKIP_MAX_RATIO)
        or outcome.fixtures_written == 0
    ):
        outcome.status = "fetch_failed"
        outcome.error = (
            f"KickoffRevisionDriftError: kickoff drift skipped "
            f"{drift_skips}/{validated} fixtures "
            f"(> {DRIFT_SKIP_MAX_COUNT} absolute, > {DRIFT_SKIP_MAX_RATIO:.0%} "
            f"ratio, or league zero-write) — systemic source drift "
            "suspected, outcome degraded from 'fresh' (PR #494 review P1)"
        )
        outcome.notes.append(outcome.error)
    for name, suggested in sorted(pending_names.items()):
        warehouse.record_pending_team(
            PROVIDER,
            name,
            suggested_slug=suggested,
            reason="no exact alias/slug match for understat team title",
            now=now,
        )
        outcome.notes.append(
            f"pending team {name!r} (suggested slug {suggested!r}): "
            "matches skipped until the alias is decided"
        )
    return outcome


__all__ = [
    "AGENT_BROWSER_TIMEOUT",
    "PROVIDER",
    "UNDERSTAT_LEAGUES",
    "UNDERSTAT_LEAGUE_URL",
    "default_browser_runner",
    "fetch_understat_dates_data",
    "ingest_understat_league",
    "parse_understat_dates_data",
    "season_label_for",
    "understat_league_url",
]
