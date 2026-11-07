import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

import httpx
import logging

from trader.models import FootballMarket, MarketResolution, Outcome, OutcomeQuote

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

# Issue #522 (2026-11-07): gamma-api.polymarket.com returns 421 Misdirected on
# every path (CloudFront INFDEFI-3045 routing change). Endpoint replacement
# audit against surviving hosts:
#   - clob.polymarket.com/markets + /sampling-markets: 200 but server-side
#     filtering params (tag_id, active, closed, start_time_min, etc.) are
#     silently ignored — the same ascending-id page returns regardless — and
#     rows lack sportsMarketType / teams / event grouping / league tag ids,
#     so football-event discovery and events/{id} aggregation have NO CLOB
#     equivalent. clob /events is 404.
#   - data-api.polymarket.com/v2: /events and /sports are 404; v1 /events 410.
# Consequence: GAMMA calls below are retained and request_json emits a
# health-check warning whenever gamma answers unhealthy (redirects, 421, 410).

logger = logging.getLogger(__name__)

# Review #525 P2-2: follow_redirects must not widen trust to arbitrary hosts.
# A compromised/misrouted edge (the 2026-11-07 CloudFront 421 incident is the
# live precedent) redirecting a Polymarket endpoint elsewhere must be refused
# before its JSON feeds order/fee/identity paths. Shared with polymarket_live.
_POLYMARKET_ALLOWED_HOSTS = frozenset(
    {
        "gamma-api.polymarket.com",
        "data-api.polymarket.com",
        "clob.polymarket.com",
        "polymarket.com",
        "www.polymarket.com",
    }
)


def _assert_polymarket_host(response: Any, url: str) -> None:
    final_url = str(getattr(response, "url", url) or url)
    host = urlparse(final_url).hostname or urlparse(url).hostname or ""
    if host.lower() not in _POLYMARKET_ALLOWED_HOSTS:
        raise RuntimeError(
            f"redirect left the Polymarket host allowlist: {url} -> {final_url}"
        )

SUPPORTED_LEAGUES = {
    "epl",
    "lal",
    "bun",
    "sea",
    "fl1",
    "ucl",
    "uel",
    "fifa",
    "mls",
    "mex",
    "bra",
    "kor",
}

LEAGUE_ALIASES = {
    "world_cup": "fifa",
    "fifa_world_cup": "fifa",
    "la_liga": "lal",
    "laliga": "lal",
    "bundesliga": "bun",
    "serie_a": "sea",
    "ligue_1": "fl1",
    "ligue1": "fl1",
}

SERIES_SLUGS = {
    "fifa": "soccer-fifwc",
}


@dataclass(frozen=True)
class GeoStatus:
    blocked: bool
    country: str
    region: str


class MarketRejected(ValueError):
    pass


class PublicDataUnavailable(RuntimeError):
    pass


class DeterministicPublicDataError(RuntimeError):
    """Deterministic public-data error that is NOT retry-later.

    Issue #35 R3 (review P0/P1-4): non-retryable 4xx responses
    (401, 403, 404, etc.) fail immediately and do NOT cross the
    workflow boundary as retry-later. This distinct error type is
    NOT classified as retry-later by #49, so deterministic failures
    surface immediately without entering durable network recovery.
    """
    pass


def public_data_unavailable_error(
    retry_after_seconds: float | None = None,
) -> PublicDataUnavailable:
    """Exhausted safe-read error carrying the bounded Retry-After.

    Issue #35 R3 (review P0-1): when the venue provided a bounded
    ``Retry-After``, the value is embedded in the message as
    ``(retry_after=NNN)`` so the workflow persistence layer — which only
    ever sees the stringified ``last_error`` — can derive the durable
    ``next_retry_at`` (via ``extract_retry_after_seconds``). The value is
    also attached as the ``retry_after_seconds`` attribute. Without a
    server value the message stays exactly ``"public data unavailable"``.
    """
    message = "public data unavailable"
    if retry_after_seconds is not None:
        message += f" (retry_after={float(retry_after_seconds):g})"
    error = PublicDataUnavailable(message)
    error.retry_after_seconds = retry_after_seconds  # type: ignore[attr-defined]
    return error


@dataclass(frozen=True)
class _ParsedOutcome:
    outcome: Outcome
    yes_token_id: str
    no_token_id: str


@dataclass(frozen=True)
class _ParsedMarket:
    market: FootballMarket
    outcomes: tuple[_ParsedOutcome, _ParsedOutcome, _ParsedOutcome]


def verify_regulation_rules(text: str) -> bool:
    value = " ".join(text.lower().split())
    regulation = "regulation time" in value or "90 minutes" in value
    stoppage = "stoppage" in value or "injury time" in value
    only_first_90 = (
        "only to the outcome within the first 90 minutes" in value
        and "regular play" in value
        and stoppage
    )
    includes_extra = bool(
        re.search(r"\b(including|includes|counting)\s+extra time\b", value)
    )
    excludes_extra = _explicitly_excludes(value, "extra time")
    excludes_penalties = _explicitly_excludes(value, r"penalt\w+")
    if includes_extra:
        return False
    if only_first_90:
        return True
    return regulation and stoppage and excludes_extra and excludes_penalties


class PublicPolymarket:
    def __init__(
        self,
        http: httpx.Client,
        *,
        sleep: Callable[[float], None] | None = None,
    ):
        self.http = http
        self.sleep = sleep
        self._market_events: dict[str, tuple[str, str]] = {}

    def check_geoblock(self) -> GeoStatus:
        data = self.request_json("https://polymarket.com/api/geoblock")
        return GeoStatus(
            bool(data["blocked"]), data.get("country", ""), data.get("region", "")
        )

    def request_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        """Safe public GET with issue #35 short bounded local retry.

        Classification is structural (real ``httpx`` exception classes plus
        transient status codes 429/502/503/504). A bounded ``Retry-After``
        from the venue is captured and attached to the exhaustion error so
        the owning workflow layer can persist a durable retry-later row
        with a server-informed ``next_retry_at``. Non-retryable 4xx fails
        immediately via DeterministicPublicDataError which does NOT cross
        the workflow boundary as retry-later (issue #35 R3 P0/P1-4). Total
        in-process delay budget stays in the single-digit-second range, never
        minutes.
        """
        from trader.net_retry import (
            is_retryable_exception,
            is_retryable_http_status,
        )

        delays = (0.25, 0.50)
        last_error: BaseException | None = None
        retry_after_seconds: float | None = None
        for attempt in range(3):
            try:
                response = self.http.get(
                    url, params=params, follow_redirects=True
                )
                _assert_polymarket_host(response, url)
                # Review #525 P3-1: retryable statuses (429/5xx) alert once
                # after the retry budget is exhausted, not on every attempt;
                # non-retryable anomalies still alert immediately.
                if is_retryable_http_status(response.status_code):
                    if attempt == 2:
                        _gamma_health_check(url, response)
                    header = getattr(response, "headers", None)
                    if header is not None:
                        raw_after = header.get("Retry-After")
                        if raw_after is not None:
                            try:
                                retry_after_seconds = max(
                                    retry_after_seconds or 0.0, float(raw_after)
                                )
                            except ValueError:
                                pass
                    raise _RetryableStatus(response.status_code)
                if response.status_code >= 400:
                    # Review #525 P3-1: non-retryable anomalies (421/410/4xx)
                    # alert immediately — they never enter the retry loop.
                    _gamma_health_check(url, response)
                    # Issue #35 R3 (review P0/P1-4): non-retryable 4xx
                    # (401, 403, 404, 422, etc.) fail immediately via a
                    # distinct error that is NOT classified as retry-later.
                    # This prevents deterministic failures from entering
                    # durable network recovery.
                    status_code = response.status_code
                    if status_code not in {429, 502, 503, 504, 500}:
                        reason = getattr(response, "reason_phrase", "") or ""
                        raise DeterministicPublicDataError(
                            f"HTTP {status_code}{': ' + reason if reason else ''}"
                        )
                    response.raise_for_status()
                return response.json()
            except _RetryableStatus as exc:
                last_error = exc
                if attempt == 2:
                    break
                self._delay(delays[attempt])
            except httpx.HTTPStatusError as exc:
                # Already raised above for non-retryable 4xx; this
                # catches any remaining HTTPStatusError from raise_for_status.
                reason = getattr(exc.response, "reason_phrase", "") or ""
                raise DeterministicPublicDataError(
                    f"HTTP {exc.response.status_code}{': ' + reason if reason else ''}"
                ) from exc
            except httpx.HTTPError as exc:
                # Review #525 P3-2: transport failures (DNS/reset/timeout)
                # never produce a response, so the response-based health
                # check is skipped; alert here too so monitoring keyed on
                # the health-check message cannot read 0 during a full
                # gamma outage.
                if url.startswith(GAMMA):
                    logger.warning(
                        "gamma health check failed: url=%s transport_error=%s "
                        "(issue #522: gamma transport-layer outage)",
                        url,
                        type(exc).__name__,
                    )
                if not is_retryable_exception(exc):
                    raise public_data_unavailable_error() from exc
                last_error = exc
                if attempt == 2:
                    break
                self._delay(delays[attempt])
        raise public_data_unavailable_error(retry_after_seconds) from last_error

    def scan(
        self,
        leagues: Iterable[str],
        starts_after: datetime,
        starts_before: datetime,
    ) -> list[FootballMarket]:
        sports = self.request_json(f"{GAMMA}/sports")
        requested: list[tuple[str, str]] = []
        seen: set[str] = set()
        for original in leagues:
            slug = _normalize_league(original)
            if slug not in seen:
                seen.add(slug)
                requested.append((slug, original))
        slug_tags = _league_tags(sports, {slug for slug, _ in requested})
        results: list[FootballMarket] = []
        for slug, _original in requested:
            events = self._scan_events(slug, slug_tags, starts_after, starts_before)
            for event in events:
                try:
                    parsed = self._parse_three_way_event(event, slug)
                    if parsed is None:
                        continue
                    kickoff = parsed.market.kickoff_at
                    if starts_after <= kickoff <= starts_before:
                        results.append(self._attach_books(parsed))
                except MarketRejected:
                    # A league tag may also contain props, period markets,
                    # futures, or incomplete books. Excluding that event is
                    # fail-closed; it must not suppress other valid fixtures.
                    continue
        return results

    def diagnose_leagues(
        self,
        leagues: Iterable[str],
        starts_after: datetime,
        starts_before: datetime,
    ) -> list[dict[str, Any]]:
        sports = self.request_json(f"{GAMMA}/sports")
        requested = [(_normalize_league(league), league) for league in leagues]
        slug_tags = _league_tags(sports, {slug for slug, _ in requested})
        rows = []
        for slug, original in requested:
            discovery = _discovery_label(slug, slug_tags)
            if discovery == "missing_sports_code":
                rows.append(_diagnosis_row(original, discovery, events=0, eligible=0))
                continue
            events = self._scan_events(slug, slug_tags, starts_after, starts_before)
            eligible = 0
            rejections: dict[str, int] = {}
            for event in events:
                try:
                    parsed = self._parse_three_way_event(event, slug)
                except MarketRejected as exc:
                    reason = str(exc)
                    rejections[reason] = rejections.get(reason, 0) + 1
                    continue
                kickoff = parsed.market.kickoff_at
                if starts_after <= kickoff <= starts_before:
                    eligible += 1
                else:
                    reason = "outside time window"
                    rejections[reason] = rejections.get(reason, 0) + 1
            rows.append(
                _diagnosis_row(
                    original,
                    discovery,
                    events=len(events),
                    eligible=eligible,
                    rejections=rejections,
                )
            )
        return rows

    def _scan_events(
        self,
        league: str,
        tags: dict[str, str],
        starts_after: datetime,
        starts_before: datetime,
    ) -> Any:
        if league in SERIES_SLUGS:
            return self.request_json(
                f"{GAMMA}/events",
                params={
                    "series_slug": SERIES_SLUGS[league],
                    "active": "true",
                    "closed": "false",
                    "limit": "100",
                },
            )
        if league not in tags:
            return []
        return self.request_json(
            f"{GAMMA}/events",
            params={
                "tag_id": tags[league],
                "active": "true",
                "closed": "false",
                "start_time_min": _gamma_timestamp(starts_after),
                "start_time_max": _gamma_timestamp(starts_before),
                "limit": "100",
            },
        )

    def refresh_market(
        self,
        market_id: str,
        *,
        event_id: str | None = None,
        league: str | None = None,
    ) -> FootballMarket:
        cached_event_id, cached_league = self._market_events.get(
            market_id, ("", "")
        )
        resolved_event_id = event_id or cached_event_id
        known_league = league or cached_league
        if not resolved_event_id:
            raise MarketRejected("event id unavailable")

        event = self.request_json(f"{GAMMA}/events/{resolved_event_id}")
        resolved_league = known_league or str(
            event.get("sport") or event.get("league") or event.get("competition") or ""
        )
        parsed = self._parse_three_way_event(event, resolved_league or "epl")
        if parsed is None:
            raise MarketRejected("requires exactly three outcomes")
        event_market_ids = {
            str(item.get("id")) for item in event.get("markets", ())
        }
        if market_id not in event_market_ids:
            raise MarketRejected("refreshed event does not contain requested market")
        market = self._attach_books(parsed).model_copy(update={"market_id": market_id})
        self._market_events[market_id] = (market.event_id, market.competition)
        return market

    def resolve_market(
        self,
        market_id: str,
        *,
        event_id: str | None = None,
        league: str | None = None,
    ) -> MarketResolution | None:
        cached_event_id, cached_league = self._market_events.get(
            market_id, ("", "")
        )
        resolved_event_id = event_id or cached_event_id
        known_league = league or cached_league
        if not resolved_event_id:
            raise MarketRejected("event id unavailable")
        event = self.request_json(f"{GAMMA}/events/{resolved_event_id}")
        parsed = self._parse_three_way_event(event, known_league or "epl")
        if parsed is None:
            raise MarketRejected("requires exactly three outcomes")
        raw_markets = tuple(event.get("markets", ()))
        if market_id not in {str(item.get("id")) for item in raw_markets}:
            raise MarketRejected("resolved event does not contain requested market")
        if event.get("closed") is not True or event.get("ended") is not True:
            return None
        if any(
            item.get("closed") is not True
            or str(item.get("umaResolutionStatus", "")).lower() != "resolved"
            for item in raw_markets
        ):
            return None

        winners: list[Outcome] = []
        resolved_times: list[datetime] = []
        for raw_market in raw_markets:
            outcome = _parse_outcome(
                raw_market, parsed.market.home_team, parsed.market.away_team
            )
            outcome_names = _json_array(raw_market.get("outcomes"))
            prices = _json_array(raw_market.get("outcomePrices"))
            if len(outcome_names) != 2 or len(prices) != 2:
                raise MarketRejected("requires an unambiguous final winner")
            normalized_names = [str(value).strip().lower() for value in outcome_names]
            if set(normalized_names) != {"yes", "no"}:
                raise MarketRejected("requires an unambiguous final winner")
            yes_index = normalized_names.index("yes")
            no_index = normalized_names.index("no")
            yes_price = Decimal(str(prices[yes_index]))
            no_price = Decimal(str(prices[no_index]))
            if (yes_price, no_price) not in {
                (Decimal("1"), Decimal("0")),
                (Decimal("0"), Decimal("1")),
            }:
                raise MarketRejected("requires an unambiguous final winner")
            if yes_price == 1:
                winners.append(outcome)
            closed_time = raw_market.get("closedTime")
            if not closed_time:
                raise MarketRejected("resolved market is missing close time")
            resolved_times.append(_parse_datetime(str(closed_time)))
        if len(winners) != 1:
            raise MarketRejected("requires an unambiguous final winner")
        return MarketResolution(
            market_id=market_id,
            resolved_at=max(resolved_times),
            winning_outcome=winners[0],
            source_payload=event,
        )

    def _parse_three_way_event(
        self, event: dict[str, Any], league: str
    ) -> _ParsedMarket | None:
        rules = _rules_text(event)
        if not verify_regulation_rules(rules):
            raise MarketRejected("90-minute rules not verified")
        if event.get("negRisk") is not True:
            raise MarketRejected("negative-risk event required")

        moneyline_markets = []
        for market in event.get("markets", ()):
            if market.get("sportsMarketType") != "moneyline":
                raise MarketRejected("unsupported sports market type")
            moneyline_markets.append(market)

        home_team = _team_by_ordering(event, "home") or _first_text(
            event, ("homeTeam", "home_team")
        )
        away_team = _team_by_ordering(event, "away") or _first_text(
            event, ("awayTeam", "away_team")
        )
        parsed_outcomes = tuple(
            self._parse_outcome_market(market, home_team, away_team)
            for market in moneyline_markets
        )
        parsed_values = {item.outcome for item in parsed_outcomes}
        if len(parsed_outcomes) != 3 or parsed_values != set(Outcome):
            raise MarketRejected("requires exactly three outcomes")

        ordered = tuple(
            next(item for item in parsed_outcomes if item.outcome == outcome)
            for outcome in Outcome
        )
        market = FootballMarket(
            market_id=str(moneyline_markets[0]["id"]),
            event_id=str(event.get("id") or event.get("eventId")),
            question=_first_text(event, ("title", "question")),
            competition=league,
            home_team=home_team,
            away_team=away_team,
            kickoff_at=_parse_datetime(
                _first_text(event, ("startTime", "endDate", "startDate"))
            ),
            rules=rules,
            rules_verified=True,
            quotes=tuple(
                OutcomeQuote(outcome=item.outcome, token_id=item.yes_token_id)
                for item in ordered
            ),
        )
        self._market_events[market.market_id] = (market.event_id, league)
        return _ParsedMarket(market=market, outcomes=ordered)

    def _parse_outcome_market(
        self, market: dict[str, Any], home_team: str, away_team: str
    ) -> _ParsedOutcome:
        outcome = _parse_outcome(market, home_team, away_team)
        token_ids = _token_ids(market.get("clobTokenIds"))
        if not isinstance(token_ids, list) or len(token_ids) != 2:
            raise MarketRejected("requires yes/no token ids")
        return _ParsedOutcome(
            outcome=outcome,
            yes_token_id=str(token_ids[0]),
            no_token_id=str(token_ids[1]),
        )

    def _attach_books(self, parsed: _ParsedMarket) -> FootballMarket:
        token_ids = [
            token_id
            for item in parsed.outcomes
            for token_id in (item.yes_token_id, item.no_token_id)
        ]
        books = self.request_books(token_ids)
        by_token = {str(book.get("asset_id")): book for book in books}
        if any(token_id not in by_token for token_id in token_ids):
            raise MarketRejected("missing order book")

        quotes = tuple(
            OutcomeQuote(
                outcome=item.outcome,
                token_id=item.yes_token_id,
                no_token_id=item.no_token_id,
                best_bid=_best_price(by_token[item.yes_token_id], "bids"),
                best_ask=_best_price(by_token[item.yes_token_id], "asks"),
                no_bid=_best_price(by_token[item.no_token_id], "bids"),
                no_ask=_best_price(by_token[item.no_token_id], "asks"),
                min_order_size=_decimal_field(
                    by_token[item.yes_token_id], "min_order_size"
                ),
                tick_size=_decimal_field(by_token[item.yes_token_id], "tick_size"),
            )
            for item in parsed.outcomes
        )
        return parsed.market.model_copy(update={"quotes": quotes})

    def _delay(self, seconds: float) -> None:
        if self.sleep is not None:
            self.sleep(seconds)

    def request_books(self, token_ids: list[str]) -> Any:
        """Safe POST for CLOB books with issue #35 short bounded local retry.

        Issue #35 R3 (review P0/P1-4): non-retryable 4xx (401, 403, 404, etc.)
        fail immediately via DeterministicPublicDataError which does NOT
        cross the workflow boundary as retry-later. This prevents deterministic
        failures from entering durable network recovery.
        """
        from trader.net_retry import (
            is_retryable_exception,
            is_retryable_http_status,
        )

        delays = (0.50, 1.00)
        last_error: BaseException | None = None
        for attempt in range(3):
            try:
                response = self.http.post(
                    f"{CLOB}/books",
                    json=[{"token_id": token_id} for token_id in token_ids],
                )
                status_code = response.status_code
                if is_retryable_http_status(status_code):
                    raise _RetryableStatus(status_code)
                if status_code >= 400:
                    # Issue #35 R3 (review P0/P1-4): non-retryable 4xx
                    # (401, 403, 404, 422, etc.) fail immediately via a
                    # distinct error that is NOT classified as retry-later.
                    reason = getattr(response, "reason_phrase", "") or ""
                    raise DeterministicPublicDataError(
                        f"HTTP {status_code}{': ' + reason if reason else ''}"
                    )
                data = response.json()
                # Verify books are not empty (bids/asks can be [] but book must exist)
                if not data or not isinstance(data, list):
                    raise _RetryableStatus(503)
                return data
            except _RetryableStatus as exc:
                last_error = exc
                if attempt == 2:
                    break
                self._delay(delays[attempt])
            except httpx.HTTPError as exc:
                if not is_retryable_exception(exc):
                    raise public_data_unavailable_error() from exc
                last_error = exc
                if attempt == 2:
                    break
                self._delay(delays[attempt])
        raise public_data_unavailable_error() from last_error


class _RetryableStatus(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


# Issue #522: gamma has no surviving equivalent host for /sports and
# /events (CLOB and data-api lack league filtering, teams, event grouping,
# and sportsMarketType), so gamma remains the source of truth. But gamma is
# currently unstable (domain-wide 421 / redirects), so every response from
# gamma is health-checked and anomalies are logged as actionable warnings —
# silent degraded scans must not go unnoticed until a cron fails.
_GAMMA_HEALTHY_STATUSES = frozenset({200})


def _gamma_health_check(url: str, response: Any) -> None:
    if not url.startswith(GAMMA):
        return
    status_code = getattr(response, "status_code", None)
    if status_code in _GAMMA_HEALTHY_STATUSES:
        return
    history = getattr(response, "history", None) or ()
    redirect_chain = " -> ".join(
        str(getattr(redirect, "status_code", "?")) for redirect in history
    )
    logger.warning(
        "gamma health check failed: url=%s status=%s redirects=%s "
        "(issue #522: gamma-api domain-wide degradation; /sports and /events "
        "have no CLOB/data-api equivalent — see polymarket_public.py header)",
        url,
        status_code,
        redirect_chain or "none",
    )


def _first_text(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = data.get(key)
        if value is not None:
            return str(value)
    return ""


def _rules_text(event: dict[str, Any]) -> str:
    values = [_first_text(event, ("rules", "description", "resolutionSource"))]
    values.extend(
        str(market.get("description") or "") for market in event.get("markets", ())
    )
    return " ".join(value for value in values if value)


def _team_by_ordering(event: dict[str, Any], ordering: str) -> str:
    for team in event.get("teams", ()):
        if str(team.get("ordering", "")).lower() == ordering:
            return str(team.get("name") or "")
    return ""


def _token_ids(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _json_array(value: Any) -> list[Any]:
    parsed = _token_ids(value)
    return parsed if isinstance(parsed, list) else []


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _explicitly_excludes(value: str, term_pattern: str) -> bool:
    term_before_negation = (
        rf"\b{term_pattern}\b(?:\s+and\s+penalt\w+)?\s+"
        r"(?:do|does|will|shall)?\s*not\s+(?:count|be included)"
    )
    negation_before_term = (
        rf"\b(?:do|does|will|shall)?\s*not\s+include\s+{term_pattern}\b"
    )
    return bool(
        re.search(term_before_negation, value)
        or re.search(negation_before_term, value)
        or re.search(rf"\bexcluding\s+{term_pattern}\b", value)
        or re.search(rf"\b{term_pattern}\b\s+(?:is|are)?\s*excluded\b", value)
    )


def _parse_outcome(market: dict[str, Any], home_team: str, away_team: str) -> Outcome:
    raw = str(market.get("outcome", "")).strip().lower()
    if raw in {item.value for item in Outcome}:
        return Outcome(raw)

    team = str(market.get("teamName", "")).strip().lower()
    group_title = str(market.get("groupItemTitle", "")).strip().lower()
    question = str(market.get("question", "")).strip().lower()
    home = home_team.strip().lower()
    away = away_team.strip().lower()
    if team == "draw" or "draw" in group_title or "draw" in question:
        return Outcome.DRAW
    if (team and team == home) or (group_title and group_title == home):
        return Outcome.HOME
    if (team and team == away) or (group_title and group_title == away):
        return Outcome.AWAY
    if home and question.startswith(home):
        return Outcome.HOME
    if away and question.startswith(away):
        return Outcome.AWAY
    raise MarketRejected("requires exactly three outcomes")


def _normalize_league(value: str) -> str:
    return LEAGUE_ALIASES.get(value, value)


def _gamma_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Gamma timestamps must be timezone-aware")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _league_tags(
    sports_rows: Iterable[dict[str, Any]], requested_slugs: set[str]
) -> dict[str, str]:
    """Map each requested sport slug to its most specific tag id.

    Gamma's ``/sports`` returns a comma-separated tag chain per sport whose
    trailing entries are shared/generic (universe, soccer, ...) while the
    league-specific tag sits earlier in the chain. Taking the last tag (as
    earlier versions did) resolves to a generic tag that blends every
    league's events under one query. Instead, count how many sports reference
    each tag and pick the one shared with the fewest other sports — the
    league-specific tag — tie-broken by earliest position. This survives
    Polymarket renumbering the generic tag ids.
    """
    frequency: dict[str, int] = {}
    for row in sports_rows:
        for tag in (row.get("tags") or "").split(","):
            tag = tag.strip()
            if tag:
                frequency[tag] = frequency.get(tag, 0) + 1
    selected: dict[str, str] = {}
    for row in sports_rows:
        slug = row.get("sport")
        if slug not in requested_slugs or slug not in SUPPORTED_LEAGUES:
            continue
        tags = [tag for tag in (row.get("tags") or "").split(",") if tag.strip()]
        if not tags:
            continue
        selected[slug] = min(
            tags, key=lambda tag: (frequency.get(tag, 0), tags.index(tag))
        )
    return selected


def _discovery_label(league: str, tags: dict[str, str]) -> str:
    if league in SERIES_SLUGS:
        return f"series:{SERIES_SLUGS[league]}"
    if league in tags:
        return f"tag:{tags[league]}"
    return "missing_sports_code"


def _diagnosis_row(
    league: str,
    discovery: str,
    *,
    events: int,
    eligible: int,
    rejections: dict[str, int] | None = None,
) -> dict[str, Any]:
    return {
        "league": league,
        "discovery": discovery,
        "events": events,
        "eligible": eligible,
        "rejections": rejections or {},
    }


def _best_price(book: dict[str, Any], side: str) -> Decimal | None:
    levels = book.get(side)
    if not levels:
        return None
    prices = [Decimal(str(level["price"])) for level in levels]
    if side == "bids":
        return max(prices)
    return min(prices)


def _decimal_field(book: dict[str, Any], field: str) -> Decimal:
    return Decimal(str(book[field]))
