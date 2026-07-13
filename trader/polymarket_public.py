from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx

from trader.models import FootballMarket, Outcome, OutcomeQuote

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

SUPPORTED_LEAGUES = {
    "epl",
    "la_liga",
    "bundesliga",
    "serie_a",
    "ligue_1",
    "ucl",
    "uel",
    "fifa_world_cup",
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
    excludes_extra = "extra time" in value and (
        "does not" in value or "not include" in value or "do not count" in value
    )
    excludes_penalties = "penalt" in value and (
        "does not" in value or "not include" in value or "do not count" in value
    )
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

    def check_geoblock(self) -> GeoStatus:
        data = self.request_json("https://polymarket.com/api/geoblock")
        return GeoStatus(
            bool(data["blocked"]), data.get("country", ""), data.get("region", "")
        )

    def request_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        delays = (0.25, 0.50)
        last_error: BaseException | None = None
        for attempt in range(3):
            try:
                response = self.http.get(url, params=params)
                if response.status_code == 429 or response.status_code >= 500:
                    raise _RetryableStatus(response.status_code)
                if response.status_code >= 400:
                    response.raise_for_status()
                return response.json()
            except (httpx.TimeoutException, _RetryableStatus) as exc:
                last_error = exc
                if attempt == 2:
                    break
                self._delay(delays[attempt])
            except httpx.HTTPError as exc:
                raise PublicDataUnavailable("public data unavailable") from exc
        raise PublicDataUnavailable("public data unavailable") from last_error

    def scan(
        self,
        leagues: Iterable[str],
        starts_after: datetime,
        starts_before: datetime,
    ) -> list[FootballMarket]:
        sports = self.request_json(f"{GAMMA}/sports")
        requested_leagues = tuple(leagues)
        tags = {
            row["sport"]: row["tags"].split(",")[-1]
            for row in sports
            if row["sport"] in requested_leagues and row["sport"] in SUPPORTED_LEAGUES
        }
        results: list[FootballMarket] = []
        for league, tag_id in tags.items():
            events = self.request_json(
                f"{GAMMA}/events",
                params={
                    "tag_id": tag_id,
                    "active": "true",
                    "closed": "false",
                    "start_date_min": starts_after.isoformat(),
                    "start_date_max": starts_before.isoformat(),
                },
            )
            for event in events:
                parsed = self._parse_three_way_event(event, league)
                if parsed is not None:
                    results.append(self._attach_books(parsed))
        return results

    def refresh_market(self, market_id: str) -> FootballMarket:
        event = self.request_json(f"{GAMMA}/events/{market_id}")
        league = str(
            event.get("sport") or event.get("league") or event.get("competition") or ""
        )
        parsed = self._parse_three_way_event(event, league or "epl")
        if parsed is None:
            raise MarketRejected("requires exactly three outcomes")
        return self._attach_books(parsed)

    def _parse_three_way_event(
        self, event: dict[str, Any], league: str
    ) -> _ParsedMarket | None:
        rules = _first_text(event, ("rules", "description", "resolutionSource"))
        if not verify_regulation_rules(rules):
            raise MarketRejected("90-minute rules not verified")
        if event.get("negRisk") is not True:
            raise MarketRejected("negative-risk event required")

        moneyline_markets = []
        for market in event.get("markets", ()):
            if market.get("sportsMarketType") != "moneyline":
                raise MarketRejected("unsupported sports market type")
            moneyline_markets.append(market)

        parsed_outcomes = tuple(
            self._parse_outcome_market(market) for market in moneyline_markets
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
            home_team=_first_text(event, ("homeTeam", "home_team")),
            away_team=_first_text(event, ("awayTeam", "away_team")),
            kickoff_at=_parse_datetime(_first_text(event, ("startDate", "startTime"))),
            rules=rules,
            rules_verified=True,
            quotes=tuple(
                OutcomeQuote(outcome=item.outcome, token_id=item.yes_token_id)
                for item in ordered
            ),
        )
        return _ParsedMarket(market=market, outcomes=ordered)

    def _parse_outcome_market(self, market: dict[str, Any]) -> _ParsedOutcome:
        outcome = _parse_outcome(market)
        token_ids = market.get("clobTokenIds")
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
        books = self.request_json(
            f"{CLOB}/books", params={"token_ids": ",".join(token_ids)}
        )
        by_token = {str(book.get("asset_id")): book for book in books}
        if any(token_id not in by_token for token_id in token_ids):
            raise MarketRejected("missing order book")

        quotes = tuple(
            OutcomeQuote(
                outcome=item.outcome,
                token_id=item.yes_token_id,
                best_bid=_best_price(by_token[item.yes_token_id], "bids"),
                best_ask=_best_price(by_token[item.yes_token_id], "asks"),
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


class _RetryableStatus(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _first_text(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = data.get(key)
        if value is not None:
            return str(value)
    return ""


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_outcome(market: dict[str, Any]) -> Outcome:
    raw = str(market.get("outcome", "")).strip().lower()
    if raw in {item.value for item in Outcome}:
        return Outcome(raw)

    team = str(market.get("teamName", "")).strip().lower()
    question = str(market.get("question", "")).strip().lower()
    if team == "draw" or "draw" in question:
        return Outcome.DRAW
    if team and team in question:
        if " to win" in question or question.startswith(team):
            return Outcome.HOME
    raise MarketRejected("requires exactly three outcomes")


def _best_price(book: dict[str, Any], side: str) -> Decimal | None:
    levels = book.get(side)
    if not levels:
        return None
    return Decimal(str(levels[0]["price"]))


def _decimal_field(book: dict[str, Any], field: str) -> Decimal:
    return Decimal(str(book[field]))
