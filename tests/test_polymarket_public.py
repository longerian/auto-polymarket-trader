import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from trader.polymarket_public import (
    CLOB,
    GAMMA,
    GeoStatus,
    MarketRejected,
    PublicDataUnavailable,
    PublicPolymarket,
    DeterministicPublicDataError,
    verify_regulation_rules,
)

START = datetime(2026, 8, 1, tzinfo=UTC)
END = datetime(2026, 8, 3, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self.payload = payload
        self.status_code = status_code
        self.request = httpx.Request("GET", "https://example.test")

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=self.request,
                response=httpx.Response(self.status_code, request=self.request),
            )


class FakeHttp:
    def __init__(self, gamma_payload, clob_payload, *, failures=None):
        self.gamma_payload = gamma_payload
        self.clob_payload = clob_payload
        self.failures = list(failures or [])
        self.calls = []

    def get(self, url, *, params=None, follow_redirects=False):
        self.calls.append(("GET", url, params))
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, BaseException):
                raise failure
            return FakeResponse({"error": "temporary"}, status_code=failure)
        if url == f"{GAMMA}/sports":
            return FakeResponse(self.gamma_payload["sports"])
        if url == f"{GAMMA}/events":
            assert params["active"] == "true"
            assert params["closed"] == "false"
            if "series_slug" not in params:
                assert params["start_time_min"] == "2026-08-01T00:00:00Z"
                assert params["start_time_max"] == "2026-08-03T00:00:00Z"
                assert params["limit"] == "100"
            return FakeResponse(self.gamma_payload["events"])
        if url == f"{GAMMA}/events/event-ars-che-2026-08-02":
            return FakeResponse(self.gamma_payload["events"][0])
        if url == "https://polymarket.com/api/geoblock":
            return FakeResponse({"blocked": True, "country": "US", "region": "NY"})
        raise AssertionError(f"unexpected GET {url!r}")

    def post(self, url, *, json=None):
        self.calls.append(("POST", url, json))
        if url == f"{CLOB}/books":
            requested_ids = [item["token_id"] for item in json]
            books = [
                book
                for book in self.clob_payload["books"]
                if book["asset_id"] in requested_ids
            ]
            return FakeResponse(books)
        raise AssertionError(f"unexpected POST {url!r}")


def load_payloads():
    gamma = json.loads((FIXTURES / "gamma_soccer_event.json").read_text())
    clob = json.loads((FIXTURES / "clob_books.json").read_text())
    return gamma, clob


@pytest.fixture
def public_client_factory():
    def make_client(mutation=None):
        gamma, clob = load_payloads()
        if mutation == "missing_draw":
            gamma["events"][0]["markets"] = [
                market
                for market in gamma["events"][0]["markets"]
                if market["outcome"] != "draw"
            ]
        elif mutation == "empty_book":
            clob["books"] = [
                book for book in clob["books"] if book["asset_id"] != "yes-draw-token"
            ]
        elif mutation == "non_moneyline":
            gamma["events"][0]["markets"][0]["sportsMarketType"] = "spread"
        elif mutation == "unclear_rules":
            gamma["events"][0]["rules"] = "Winner of the match."
        elif mutation == "missing_outcome_fields":
            for market in gamma["events"][0]["markets"]:
                market.pop("outcome")
        elif mutation == "reordered_markets":
            markets = gamma["events"][0]["markets"]
            gamma["events"][0]["markets"] = [markets[1], markets[2], markets[0]]
        elif mutation is not None:
            raise AssertionError(f"unknown mutation {mutation!r}")
        http = FakeHttp(gamma, clob)
        return PublicPolymarket(http, sleep=lambda _: None)

    return make_client


def test_rule_verifier_rejects_ambiguous_rules():
    assert verify_regulation_rules("Winner of the match") is False
    assert (
        verify_regulation_rules(
            "Resolves on regulation time including stoppage time and extra time; "
            "penalties do not count."
        )
        is False
    )
    assert (
        verify_regulation_rules(
            "Resolves on regulation time including stoppage time; "
            "extra time and penalties do not count."
        )
        is True
    )


def test_parse_three_way_moneyline(public_client_factory):
    client = public_client_factory()

    markets = client.scan(("epl",), START, END)

    assert len(markets) == 1
    market = markets[0]
    assert market.market_id == "market-ars-che-home"
    assert market.event_id == "event-ars-che-2026-08-02"
    assert market.question == "Arsenal vs Chelsea"
    assert market.competition == "epl"
    assert market.home_team == "Arsenal"
    assert market.away_team == "Chelsea"
    assert market.kickoff_at == datetime(2026, 8, 2, 15, tzinfo=UTC)
    assert market.rules_verified is True
    assert [quote.outcome.value for quote in market.quotes] == ["home", "draw", "away"]
    assert [quote.token_id for quote in market.quotes] == [
        "yes-home-token",
        "yes-draw-token",
        "yes-away-token",
    ]
    assert [quote.no_token_id for quote in market.quotes] == [
        "no-home-token",
        "no-draw-token",
        "no-away-token",
    ]
    assert [str(quote.best_bid) for quote in market.quotes] == ["0.61", "0.22", "0.16"]
    assert [str(quote.best_ask) for quote in market.quotes] == ["0.63", "0.24", "0.18"]
    assert [str(quote.no_ask) for quote in market.quotes] == ["0.39", "0.78", "0.84"]
    assert [str(quote.min_order_size) for quote in market.quotes] == ["5", "5", "5"]
    assert [str(quote.tick_size) for quote in market.quotes] == ["0.01", "0.01", "0.01"]


def test_scan_accepts_world_cup_alias_and_real_fifa_sport_code():
    gamma, clob = load_payloads()
    gamma["sports"] = [
        {"sport": "fifa", "tags": "1,64,102751,100639"},
    ]

    client = PublicPolymarket(FakeHttp(gamma, clob), sleep=lambda _: None)

    markets = client.scan(("world_cup",), START, END)

    assert len(markets) == 1
    assert markets[0].competition == "fifa"


def test_scan_parses_world_cup_series_events_with_kickoff_end_date():
    gamma, clob = load_payloads()
    gamma["sports"] = [{"sport": "fifa", "tags": "1,64,100639"}]
    gamma["events"][0].update(
        {
            "sport": "fifa",
            "seriesSlug": "soccer-fifwc",
            "title": "France vs. Spain",
            "startDate": "2026-07-11T10:03:23.216548Z",
            "endDate": "2026-08-02T15:00:00Z",
            "startTime": "2026-08-02T15:00:00Z",
            "rules": "",
            "description": "This event is for the upcoming FIFA World Cup game.",
            "teams": [
                {"name": "France", "ordering": "home"},
                {"name": "Spain", "ordering": "away"},
            ],
        }
    )
    for market, group_title, description in zip(
        gamma["events"][0]["markets"],
        ("France", "Draw (France vs. Spain)", "Spain"),
        (
            "This market refers only to the outcome within the first 90 minutes "
            "of regular play plus stoppage time.",
            "This market refers only to the outcome within the first 90 minutes "
            "of regular play plus stoppage time.",
            "This market refers only to the outcome within the first 90 minutes "
            "of regular play plus stoppage time.",
        ),
        strict=True,
    ):
        market["outcome"] = ""
        market["teamName"] = ""
        market["groupItemTitle"] = group_title
        market["description"] = description
        market["clobTokenIds"] = json.dumps(market["clobTokenIds"])

    client = PublicPolymarket(FakeHttp(gamma, clob), sleep=lambda _: None)

    markets = client.scan(("fifa",), START, END)

    assert len(markets) == 1
    assert markets[0].home_team == "France"
    assert markets[0].away_team == "Spain"
    assert markets[0].kickoff_at == datetime(2026, 8, 2, 15, tzinfo=UTC)


def test_normalize_league_maps_config_aliases_to_api_slugs():
    from trader.polymarket_public import _normalize_league

    assert _normalize_league("epl") == "epl"
    assert _normalize_league("ucl") == "ucl"
    assert _normalize_league("la_liga") == "lal"
    assert _normalize_league("bundesliga") == "bun"
    assert _normalize_league("serie_a") == "sea"
    assert _normalize_league("ligue_1") == "fl1"
    assert _normalize_league("world_cup") == "fifa"
    assert _normalize_league("fifa_world_cup") == "fifa"


def test_league_tags_picks_most_specific_tag_not_generic():
    from trader.polymarket_public import _league_tags

    # Mirrors the real Gamma /sports shape: every football sport shares the
    # trailing generic tags (1, 100639, 100350) and carries one or two
    # league-specific tags. The selector must return the league-specific tag,
    # not the generic trailing one.
    sports = [
        {"sport": "epl", "tags": "1,82,306,100639,100350"},
        {"sport": "lal", "tags": "1,780,100639,100350"},
        {"sport": "bun", "tags": "1,1494,100639,100350"},
        {"sport": "ucl", "tags": "1,100977,100639,1234,100350"},
        {"sport": "mls", "tags": "1,100100,100639,100350"},
        {"sport": "mex", "tags": "1,102448,100639,100350"},
        {"sport": "bra", "tags": "1,102648,100639,100350"},
        {"sport": "kor", "tags": "1,101121,100639,100350"},
    ]
    tags = _league_tags(
        sports, {"epl", "lal", "bun", "ucl", "mls", "mex", "bra", "kor"}
    )

    assert tags["epl"] == "82"
    assert tags["lal"] == "780"
    assert tags["bun"] == "1494"
    assert tags["ucl"] == "100977"
    assert tags["mls"] == "100100"
    assert tags["mex"] == "102448"
    assert tags["bra"] == "102648"
    assert tags["kor"] == "101121"
    assert "100350" not in tags.values()


def test_diagnose_leagues_reports_discovery_and_rejections():
    gamma, clob = load_payloads()
    gamma["sports"] = [
        {"sport": "epl", "tags": "1,82,306,100639,100350"},
        {"sport": "lal", "tags": "1,780,100639,100350"},
        {"sport": "kor", "tags": "1,101121,100639,100350"},
        {"sport": "fifa", "tags": "1,64,100639"},
    ]
    gamma["events"].append(
        {
            "id": "bad-fifa-event",
            "title": "France vs. Spain - Player Props",
            "startTime": "2026-08-02T15:00:00Z",
            "endDate": "2026-08-02T15:00:00Z",
            "description": (
                "This market refers only to the outcome within the first 90 "
                "minutes of regular play plus stoppage time."
            ),
            "negRisk": False,
            "markets": [],
        }
    )
    client = PublicPolymarket(FakeHttp(gamma, clob), sleep=lambda _: None)

    rows = client.diagnose_leagues(
        ("epl", "la_liga", "kor", "mls", "fifa"),
        starts_after=START,
        starts_before=END,
    )

    by_league = {row["league"]: row for row in rows}
    # epl resolves to its league-specific tag (82), not the generic 100350.
    assert by_league["epl"]["discovery"] == "tag:82"
    assert by_league["epl"]["events"] == 2
    assert by_league["epl"]["eligible"] == 1
    # la_liga is an alias for the real "lal" slug, so it now resolves.
    assert by_league["la_liga"]["discovery"] == "tag:780"
    # K League 1 is an explicitly supported trial competition.
    assert by_league["kor"]["discovery"] == "tag:101121"
    # An unsupported/absent league still reports missing_sports_code.
    assert by_league["mls"]["discovery"] == "missing_sports_code"
    assert by_league["fifa"]["discovery"] == "series:soccer-fifwc"
    assert by_league["fifa"]["rejections"]["negative-risk event required"] == 1


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_draw",
        "empty_book",
        "non_moneyline",
        "unclear_rules",
    ],
)
def test_invalid_events_are_excluded_fail_closed(public_client_factory, mutation):
    client = public_client_factory(mutation)

    assert client.scan(("epl",), START, END) == []


def test_invalid_tag_event_does_not_suppress_valid_fixture():
    gamma, clob = load_payloads()
    invalid = copy.deepcopy(gamma["events"][0])
    invalid["id"] = "unsupported-prop-event"
    invalid["rules"] = "Winner of the match."
    gamma["events"].insert(0, invalid)
    client = PublicPolymarket(FakeHttp(gamma, clob), sleep=lambda _: None)

    markets = client.scan(("epl",), START, END)

    assert len(markets) == 1
    assert markets[0].event_id == "event-ars-che-2026-08-02"


def test_refresh_market_refetches_single_event(public_client_factory):
    client = public_client_factory()
    market_id = client.scan(("epl",), START, END)[0].market_id

    market = client.refresh_market(market_id)

    assert market.event_id == "event-ars-che-2026-08-02"
    assert [quote.token_id for quote in market.quotes] == [
        "yes-home-token",
        "yes-draw-token",
        "yes-away-token",
    ]


def test_refresh_market_uses_explicit_event_identity_without_prior_scan(
    public_client_factory,
):
    client = public_client_factory()

    market = client.refresh_market(
        "market-ars-che-home",
        event_id="event-ars-che-2026-08-02",
        league="epl",
    )

    assert market.market_id == "market-ars-che-home"
    assert market.event_id == "event-ars-che-2026-08-02"


def test_refresh_market_preserves_saved_market_id_when_event_legs_reorder(
    public_client_factory,
):
    client = public_client_factory("reordered_markets")

    market = client.refresh_market(
        "market-ars-che-home",
        event_id="event-ars-che-2026-08-02",
        league="epl",
    )

    assert market.market_id == "market-ars-che-home"
    assert [quote.outcome.value for quote in market.quotes] == [
        "home",
        "draw",
        "away",
    ]


def test_refresh_market_fails_closed_without_any_event_identity(
    public_client_factory,
):
    client = public_client_factory()

    with pytest.raises(MarketRejected, match="event id unavailable"):
        client.refresh_market("market-ars-che-home")


def test_resolve_market_accepts_exactly_one_resolved_three_way_winner(
    public_client_factory,
) -> None:
    client = public_client_factory()
    event = client.http.gamma_payload["events"][0]
    event.update({"closed": True, "ended": True})
    prices = (("0", "1"), ("0", "1"), ("1", "0"))
    for index, (market, outcome_prices) in enumerate(
        zip(event["markets"], prices, strict=True), start=1
    ):
        market.update(
            {
                "closed": True,
                "closedTime": f"2026-08-02T17:0{index}:00Z",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": json.dumps(outcome_prices),
                "umaResolutionStatus": "resolved",
            }
        )

    resolution = client.resolve_market(
        "market-ars-che-home",
        event_id="event-ars-che-2026-08-02",
        league="epl",
    )

    assert resolution is not None
    assert resolution.market_id == "market-ars-che-home"
    assert resolution.winning_outcome.value == "away"
    assert resolution.resolved_at == datetime(2026, 8, 2, 17, 3, tzinfo=UTC)
    assert resolution.source_payload["id"] == "event-ars-che-2026-08-02"


def test_resolve_market_returns_none_while_event_or_leg_is_open(
    public_client_factory,
) -> None:
    client = public_client_factory()

    assert (
        client.resolve_market(
            "market-ars-che-home",
            event_id="event-ars-che-2026-08-02",
            league="epl",
        )
        is None
    )


@pytest.mark.parametrize(
    "prices",
    [
        (("1", "0"), ("1", "0"), ("0", "1")),
        (("0.5", "0.5"), ("0", "1"), ("0", "1")),
    ],
)
def test_resolve_market_rejects_ambiguous_final_prices(
    public_client_factory, prices
) -> None:
    client = public_client_factory()
    event = client.http.gamma_payload["events"][0]
    event.update({"closed": True, "ended": True})
    for market, outcome_prices in zip(event["markets"], prices, strict=True):
        market.update(
            {
                "closed": True,
                "closedTime": "2026-08-02T17:00:00Z",
                "outcomes": '["Yes", "No"]',
                "outcomePrices": json.dumps(outcome_prices),
                "umaResolutionStatus": "resolved",
            }
        )

    with pytest.raises(MarketRejected, match="unambiguous final winner"):
        client.resolve_market(
            "market-ars-che-home",
            event_id="event-ars-che-2026-08-02",
            league="epl",
        )


def test_parse_three_way_moneyline_without_fixture_only_outcome_labels(
    public_client_factory,
):
    client = public_client_factory("missing_outcome_fields")

    market = client.scan(("epl",), START, END)[0]

    assert [quote.outcome.value for quote in market.quotes] == ["home", "draw", "away"]


def test_check_geoblock_returns_public_status():
    gamma, clob = load_payloads()
    client = PublicPolymarket(FakeHttp(gamma, clob), sleep=lambda _: None)

    assert client.check_geoblock() == GeoStatus(blocked=True, country="US", region="NY")


def test_timeout_retries_three_times_and_raises_public_data_unavailable():
    gamma, clob = load_payloads()
    http = FakeHttp(
        gamma,
        clob,
        failures=[
            httpx.TimeoutException("timeout"),
            httpx.TimeoutException("timeout"),
            httpx.TimeoutException("timeout"),
        ],
    )
    client = PublicPolymarket(http, sleep=lambda _: None)

    with pytest.raises(PublicDataUnavailable, match="public data unavailable"):
        client.scan(("epl",), START, END)

    assert len(http.calls) == 3


def test_http_500_retries_three_times_before_raising():
    gamma, clob = load_payloads()
    http = FakeHttp(gamma, clob, failures=[500, 502, 503])
    client = PublicPolymarket(http, sleep=lambda _: None)

    with pytest.raises(PublicDataUnavailable, match="public data unavailable"):
        client.scan(("epl",), START, END)

    assert len(http.calls) == 3


def test_http_404_is_not_retried():
    gamma, clob = load_payloads()
    http = FakeHttp(gamma, clob, failures=[404])
    client = PublicPolymarket(http, sleep=lambda _: None)

    # Issue #35 R3 (review P0/P1-4): 404 raises DeterministicPublicDataError,
    # which is NOT classified as retry-later by #49
    with pytest.raises(DeterministicPublicDataError, match="HTTP 404"):
        client.scan(("epl",), START, END)

    assert len(http.calls) == 1


def test_books_request_includes_all_yes_and_no_tokens(public_client_factory):
    client = public_client_factory()

    client.scan(("epl",), START, END)

    books_call = [
        call for call in client.http.calls if call[0:2] == ("POST", f"{CLOB}/books")
    ].pop()
    assert [item["token_id"] for item in books_call[2]] == [
        "yes-home-token",
        "no-home-token",
        "yes-draw-token",
        "no-draw-token",
        "yes-away-token",
        "no-away-token",
    ]


def test_best_prices_do_not_depend_on_book_level_order(public_client_factory):
    gamma, clob = load_payloads()
    for book in clob["books"]:
        book["bids"] = [{"price": "0.01", "size": "1"}, *book["bids"]]
        book["asks"] = [{"price": "0.99", "size": "1"}, *book["asks"]]
    client = PublicPolymarket(FakeHttp(gamma, clob), sleep=lambda _: None)

    market = client.scan(("epl",), START, END)[0]

    assert [str(quote.best_bid) for quote in market.quotes] == ["0.61", "0.22", "0.16"]
    assert [str(quote.best_ask) for quote in market.quotes] == ["0.63", "0.24", "0.18"]


def test_parse_does_not_mutate_fixture(public_client_factory):
    gamma, _ = load_payloads()
    original = copy.deepcopy(gamma)

    public_client_factory().scan(("epl",), START, END)

    assert gamma == original


def test_gamma_unhealthy_response_logs_health_warning(caplog):
    """Issue #522: gamma /sports and /events have no CLOB/data-api
    equivalent, so gamma stays the source of truth — but unhealthy gamma
    responses (421, redirects, 410) must surface as health-check warnings
    instead of failing silently."""
    import logging as _logging

    gamma, clob = load_payloads()
    http = FakeHttp(gamma, clob)
    client = PublicPolymarket(http, sleep=lambda _: None)
    # Simulate the 421 response on the sports call by monkeypatching the
    # transport return through the shared FakeHttp.
    http.get = lambda url, params=None, follow_redirects=False: FakeResponse(
        {"error": "misdirected"}, status_code=421
    )
    with caplog.at_level(_logging.WARNING, logger="trader.polymarket_public"):
        with pytest.raises(Exception):
            client.request_json(f"{GAMMA}/sports")
    assert any("gamma health check failed" in record.message for record in caplog.records)


def test_gamma_healthy_response_emits_no_warning(caplog):
    import logging as _logging

    gamma, clob = load_payloads()
    http = FakeHttp(gamma, clob)
    client = PublicPolymarket(http, sleep=lambda _: None)
    with caplog.at_level(_logging.WARNING, logger="trader.polymarket_public"):
        client.request_json(f"{GAMMA}/sports")
    assert not caplog.records
