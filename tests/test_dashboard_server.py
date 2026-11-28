import http.client
import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trader.dashboard_server import create_dashboard_server
from trader.storage import Storage

NOW = datetime(2026, 7, 19, 8, 0, tzinfo=UTC)


def _database(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO workflow_runs(
                id, source, status, stage, daily_run_id, run_dir,
                pending_action, consecutive_failures, last_error,
                created_at, updated_at
            ) VALUES (
                'wf-1', 'interactive', 'waiting', 'awaiting_trade_approval',
                'run-1', 'runs/run-1', 'approve the current strategy', 0, NULL,
                '2026-07-19T07:00:00Z', '2026-07-19T07:59:00Z'
            )
            """
        )
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (
                'market-99', 'event-99', 'test', 'Home vs Away',
                '2026-07-20T12:00:00Z', '90-minute result', 1, 0, '{}'
            );
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES (
                'research-99', 'market-99', 'T24',
                '2026-07-19T07:00:00Z', '{}'
            );
            INSERT INTO strategies(
                id, research_id, market_id, mode, status, valid_until,
                payload_json, created_at
            ) VALUES (
                'strategy-99', 'research-99', 'market-99', 'conservative',
                'candidate', '2026-07-20T10:00:00Z', '{}',
                '2026-07-19T07:05:00Z'
            );
            INSERT INTO orders(
                id, idempotency_key, strategy_id, remote_order_id, status,
                created_at, updated_at, payload_json
            ) VALUES (
                99, 'order-key-99', 'strategy-99', 'remote-99', 'live',
                '2026-07-19T07:10:00Z', '2026-07-19T07:10:00Z', '{}'
            );
            """
        )
    storage.close()
    return path


@contextmanager
def _running(db_path: Path) -> Iterator[object]:
    server = create_dashboard_server(db_path)
    server.dashboard_clock = lambda: NOW
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
def running_dashboard(tmp_path):
    with _running(_database(tmp_path)) as server:
        yield server


def _request(server, method: str, path: str):
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_address[1], timeout=2
    )
    connection.request(method, path)
    response = connection.getresponse()
    body = response.read().decode("utf-8")
    headers = dict(response.getheaders())
    connection.close()
    return response.status, headers, body


def test_server_rejects_non_loopback_binding(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        create_dashboard_server(tmp_path / "trader.db", host="0.0.0.0")


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_api_is_get_only(running_dashboard, method):
    status, headers, body = _request(running_dashboard, method, "/api/overview")

    assert status == 405
    assert headers["Content-Type"].startswith("application/json")
    assert json.loads(body)["error"] == "method_not_allowed"


def test_head_is_not_an_alternate_read_route(running_dashboard):
    status, headers, body = _request(running_dashboard, "HEAD", "/api/overview")

    assert status == 405
    assert headers["Content-Type"].startswith("application/json")
    assert body == ""


def test_overview_route_returns_json_and_security_headers(running_dashboard):
    status, headers, body = _request(running_dashboard, "GET", "/api/overview")

    assert status == 200
    assert headers["Content-Type"].startswith("application/json")
    assert headers["Content-Security-Policy"] == "default-src 'self'"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    assert json.loads(body)["generated_at"] == "2026-07-19T08:00:00Z"


@pytest.mark.parametrize(
    ("path", "content_type", "marker"),
    [
        ("/", "text/html", '<nav aria-label="主导航">'),
        ("/styles.css", "text/css", "--primary: #e60023"),
        ("/app.js", "text/javascript", "const routes ="),
        ("/favicon.svg", "image/svg+xml", "<svg"),
    ],
)
def test_fixed_static_routes_serve_packaged_assets(
    running_dashboard, path, content_type, marker
):
    status, headers, body = _request(running_dashboard, "GET", path)

    assert status == 200
    assert headers["Content-Type"].startswith(content_type)
    assert headers["Content-Security-Policy"] == "default-src 'self'"
    assert marker in body


@pytest.mark.parametrize(
    ("path", "expected_key"),
    [
        ("/api/meta", "schema_version"),
        ("/api/overview", "upcoming_matches"),
        ("/api/workflows/wf-1", "next_action"),
        ("/api/performance", "groups"),
        ("/api/diagnostics", "open_items"),
    ],
)
def test_json_routes_dispatch_to_read_store(running_dashboard, path, expected_key):
    status, _, body = _request(running_dashboard, "GET", path)

    assert status == 200
    assert expected_key in json.loads(body)


def test_unknown_and_missing_api_resources_return_json_404(running_dashboard):
    for path in (
        "/api",
        "/api/missing",
        "/api/workflows/missing",
        "/api/orders/98/timeline",
    ):
        status, headers, body = _request(running_dashboard, "GET", path)

        assert status == 404
        assert headers["Content-Type"].startswith("application/json")
        assert json.loads(body) == {"error": "not_found"}


@pytest.mark.parametrize(
    "path",
    [
        "/api/orders//timeline",
        "/api/orders/0/timeline",
        "/api/orders/%2099/timeline",
        "/api/orders/+99/timeline",
        "/api/orders/-99/timeline",
        "/api/orders/not-an-integer/timeline",
        "/api/orders/1.5/timeline",
    ],
)
def test_malformed_order_id_returns_json_400(running_dashboard, path):
    status, _, body = _request(running_dashboard, "GET", path)

    assert status == 400
    assert json.loads(body) == {"error": "invalid_id"}


def test_canonical_positive_order_id_is_preserved(running_dashboard):
    status, _, body = _request(
        running_dashboard, "GET", "/api/orders/99/timeline"
    )

    assert status == 200
    assert json.loads(body)["order_id"] == 99


def test_sqlite_schema_failure_is_a_stable_503(tmp_path):
    path = tmp_path / "incomplete.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE unrelated(value TEXT)")

    with _running(path) as server:
        status, _, body = _request(server, "GET", "/api/overview")

    assert status == 503
    assert json.loads(body) == {"error": "dashboard_data_unavailable"}


def test_invalid_database_value_is_a_stable_503(tmp_path):
    path = _database(tmp_path)
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE workflow_runs SET updated_at = 'not-a-timestamp'")

    with _running(path) as server:
        status, _, body = _request(server, "GET", "/api/overview")

    assert status == 503
    assert json.loads(body) == {"error": "dashboard_data_unavailable"}


def test_invalid_decimal_is_sanitized_as_dashboard_unavailable(tmp_path):
    path = _database(tmp_path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (
                '2026-07-19T07:59:00Z', '1', '2', 'TOP_SECRET', '0'
            )
            """
        )

    with _running(path) as server:
        status, _, body = _request(server, "GET", "/api/overview")

    assert status == 503
    assert json.loads(body) == {"error": "dashboard_data_unavailable"}
    assert "TOP_SECRET" not in body


def test_diagnostics_api_recursively_redacts_adversarial_secret_keys(tmp_path):
    path = _database(tmp_path)
    evidence = {
        "apiKey": "LEAK_API_KEY",
        "Authorization": "LEAK_AUTHORIZATION",
        "password": "LEAK_PASSWORD",
        "auth": "LEAK_AUTH",
        "authentication": "LEAK_AUTHENTICATION",
        "access-token": "LEAK_ACCESS_TOKEN",
        "client_secret": "LEAK_CLIENT_SECRET",
        "passphrase": "LEAK_PASSPHRASE",
        "privateKey": "LEAK_PRIVATE_KEY",
        "mnemonic": "LEAK_MNEMONIC",
        "bearerToken": "LEAK_BEARER",
        "remote_order_id": "remote-99",
        "token_id": "public-token-id",
        "nested": [{"refreshToken": "LEAK_REFRESH_TOKEN"}],
    }
    with sqlite3.connect(path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO diagnostics(
                code, severity, scope_type, scope_id, status,
                approval_required, evidence_json, recommendation,
                first_seen_at, last_seen_at, occurrence_count, resolved_at
            ) VALUES (
                'adversarial_evidence', 'blocker', 'order', '99', 'open',
                0, ?, 'Return to Codex', '2026-07-19T07:30:00Z',
                '2026-07-19T07:59:00Z', 1, NULL
            )
            """,
            (json.dumps(evidence),),
        )
        conn.execute(
            """
            INSERT INTO diagnostic_events(
                diagnostic_id, occurred_at, event_type, prior_state_json,
                evidence_json, new_state_json
            ) VALUES (?, '2026-07-19T07:59:00Z', 'opened', NULL, ?, NULL)
            """,
            (
                int(cursor.lastrowid),
                json.dumps({"nested": [{"password": "LEAK_EVENT_PASSWORD"}]}),
            ),
        )

    with _running(path) as server:
        status, _, body = _request(server, "GET", "/api/diagnostics")

    assert status == 200
    for secret in (
        "LEAK_API_KEY",
        "LEAK_AUTHORIZATION",
        "LEAK_PASSWORD",
        "LEAK_AUTH",
        "LEAK_AUTHENTICATION",
        "LEAK_ACCESS_TOKEN",
        "LEAK_CLIENT_SECRET",
        "LEAK_PASSPHRASE",
        "LEAK_PRIVATE_KEY",
        "LEAK_MNEMONIC",
        "LEAK_BEARER",
        "LEAK_REFRESH_TOKEN",
        "LEAK_EVENT_PASSWORD",
    ):
        assert secret not in body
    item = json.loads(body)["open_items"][0]
    assert item["evidence"]["remote_order_id"] == "remote-99"
    assert item["evidence"]["token_id"] == "public-token-id"
    assert item["evidence"]["apiKey"] == "[redacted]"
    assert item["events"][0]["evidence"]["nested"][0]["password"] == "[redacted]"


def test_request_log_contains_only_method_path_and_status(running_dashboard, caplog):
    caplog.set_level("INFO", logger="trader.dashboard_server")

    status, _, _ = _request(
        running_dashboard, "GET", "/api/workflows/wf-1?payload=do-not-log"
    )

    assert status == 200
    assert [record.getMessage() for record in caplog.records] == [
        "dashboard_request method=GET path=/api/workflows/wf-1 status=200"
    ]


@pytest.mark.parametrize(
    "path", ["/../schema.sql", "/%2e%2e/schema.sql", "/dashboard_static/../schema.sql"]
)
def test_static_path_traversal_is_not_served(running_dashboard, path):
    status, _, _ = _request(running_dashboard, "GET", path)

    assert status == 404


def _research_database(tmp_path: Path) -> Path:
    path = tmp_path / "trader-research.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES
                ('market-r1', 'event-r1', 'epl', 'Alpha vs Beta',
                 '2026-07-20T12:00:00Z', '90-minute result', 1, 0, '{}'),
                ('market-r2', 'event-r2', 'ucl', 'Gamma vs Delta',
                 '2026-07-21T12:00:00Z', '90-minute result', 1, 0, '{}'),
                ('market-r3', 'event-r3', 'epl', 'Epsilon vs Zeta',
                 '2026-07-22T12:00:00Z', '90-minute result', 1, 0, '{}');
            """
        )
        assessments = {
            "research-r1-t24": (
                "market-r1",
                "T24",
                "2026-07-19T07:00:00Z",
                {
                    "ranking": ["home", "draw", "away"],
                    "confidence": "high",
                    "market_consistency": "aligned",
                    "evidence": [
                        {
                            "claim": "home form strong",
                            "source_url": "https://a.example/1",
                            "source_name": "Example A",
                            "published_at": "2026-07-18T10:00:00Z",
                            "supports": "home",
                            "reliability_note": "official stats",
                        },
                        {
                            "claim": "away keeper injured",
                            "source_url": "https://b.example/2",
                            "source_name": "Example B",
                            "published_at": "2026-07-18T11:00:00Z",
                            "supports": "home",
                            "reliability_note": "press report",
                        },
                    ],
                    "limitations": ["no lineups"],
                },
            ),
            "research-r1-t2": (
                "market-r1",
                "T2",
                "2026-07-20T09:00:00Z",
                {
                    "ranking": ["draw", "home", "away"],
                    "confidence": "low",
                    "market_consistency": "aligned",
                    "evidence": [
                        {
                            "claim": "odds drift",
                            "source_url": "https://a.example/1",
                            "source_name": "Example A",
                            "published_at": "2026-07-20T08:00:00Z",
                            "supports": "draw",
                            "reliability_note": "odds aggregator",
                        }
                    ],
                    "feature_snapshot": {
                        "status": "build_failed:fixture_unresolved"
                    },
                },
            ),
            "research-r2-t24": (
                "market-r2",
                "T24",
                "2026-07-20T07:00:00Z",
                {
                    "ranking": ["home", "draw", "away"],
                    "confidence": "medium",
                    "market_consistency": "aligned",
                    "evidence": [],
                },
            ),
            "research-r3-t2": (
                "market-r3",
                "T2",
                "2026-07-21T09:00:00Z",
                {
                    "ranking": ["away", "draw", "home"],
                    "confidence": "medium",
                    "market_consistency": "aligned",
                    "evidence": [
                        {
                            "claim": "neutral venue",
                            "source_url": "https://c.example/3",
                            "source_name": "Example C",
                            "published_at": "2026-07-21T08:00:00Z",
                            "supports": "away",
                            "reliability_note": "official",
                        }
                    ],
                },
            ),
        }
        conn.executescript(
            """
            INSERT INTO market_resolutions(
                market_id, resolved_at, winning_outcome, source, payload_json
            ) VALUES
                ('market-r1', '2026-07-20T14:00:00Z', 'home', 'official', '{}'),
                ('market-r2', '2026-07-21T14:00:00Z', 'away', 'official', '{}');
            """
        )
        conn.executemany(
            "INSERT INTO research_runs("
            " id, market_id, phase, created_at, assessment_json)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (rid, market_id, phase, created_at, json.dumps(assessment))
                for rid, (market_id, phase, created_at, assessment) in (
                    (rid, values) for rid, values in assessments.items()
                )
            ],
        )
    storage.close()
    return path


@pytest.fixture
def running_research_dashboard(tmp_path):
    with _running(_research_database(tmp_path)) as server:
        yield server


def test_research_page_groups_markets_with_phase_views(running_research_dashboard):
    status, _, body = _request(running_research_dashboard, "GET", "/api/research")
    data = json.loads(body)

    assert status == 200
    assert data["total_markets"] == 3
    assert [m["market_id"] for m in data["markets"]] == [
        "market-r3",
        "market-r2",
        "market-r1",
    ]
    r1 = data["markets"][2]
    assert r1["league"] == "epl"
    assert r1["title"] == "Alpha vs Beta"
    assert r1["winning_outcome"] == "home"
    assert [p["phase"] for p in r1["phases"]] == ["T24", "T2"]
    t24 = r1["phases"][0]
    assert t24["ranking"] == ["home", "draw", "away"]
    assert t24["confidence"] == "high"
    assert t24["evidence_count"] == 2
    # PR #557 P2-1: the paginated list view must not inline the evidence
    # corpus — only counts/flags/summary fields.
    assert t24["evidence"] == []
    assert t24["zero_evidence"] is False
    assert t24["single_source"] is False
    assert t24["low_confidence"] is False
    assert t24["limitations"] == ["no lineups"]
    assert t24["feature_snapshot_status"] is None
    t2 = r1["phases"][1]
    assert t2["single_source"] is True
    assert t2["low_confidence"] is True
    assert t2["feature_snapshot_status"] == "build_failed:fixture_unresolved"


def test_research_detail_inlines_full_evidence(running_research_dashboard):
    status, _, body = _request(
        running_research_dashboard, "GET", "/api/research/market-r1"
    )
    data = json.loads(body)

    assert status == 200
    # The single-market detail view keeps the full evidence payload.
    t24 = data["market"]["phases"][0]
    assert t24["evidence_count"] == 2
    assert len(t24["evidence"]) == 2
    assert t24["evidence"][0]["claim"] == "home form strong"


def test_research_page_phase_and_date_filters(running_research_dashboard):
    for query, expected in (
        ("?phase=T2", 2),
        ("?phase=T24", 2),
        ("?date=2026-07-20", 1),
        ("?phase=T24&date=2026-07-20", 1),
    ):
        status, _, body = _request(
            running_research_dashboard, "GET", f"/api/research{query}"
        )
        assert status == 200
        assert json.loads(body)["total_markets"] == expected

    status, _, body = _request(
        running_research_dashboard, "GET", "/api/research?offset=1&limit=1"
    )
    assert status == 200
    data = json.loads(body)
    assert data["offset"] == 1
    assert data["limit"] == 1
    assert [m["market_id"] for m in data["markets"]] == ["market-r2"]


@pytest.mark.parametrize(
    "query",
    [
        "?phase=T48",
        "?date=not-a-date",
        "?offset=-1",
        "?limit=0",
        "?limit=1000",
        "?limit=abc",
    ],
)
def test_research_page_rejects_invalid_query(running_research_dashboard, query):
    status, _, body = _request(
        running_research_dashboard, "GET", f"/api/research{query}"
    )

    assert status == 400
    assert json.loads(body)["error"].startswith("invalid_")


def test_research_detail_returns_full_assessments(running_research_dashboard):
    status, _, body = _request(
        running_research_dashboard, "GET", "/api/research/market-r1"
    )
    data = json.loads(body)

    assert status == 200
    assert data["market"]["market_id"] == "market-r1"
    assert len(data["assessments"]) == 2
    t24 = data["assessments"][0]
    assert t24["research_id"] == "research-r1-t24"
    assert t24["assessment"]["evidence"][0]["claim"] == "home form strong"
    assert t24["assessment"]["evidence"][0]["source_name"] == "Example A"


def test_research_detail_missing_market_returns_404(running_research_dashboard):
    status, _, body = _request(
        running_research_dashboard, "GET", "/api/research/missing-market"
    )

    assert status == 404
    assert json.loads(body) == {"error": "not_found"}


def test_predictions_join_hits_and_aggregates(running_research_dashboard):
    status, _, body = _request(running_research_dashboard, "GET", "/api/predictions")
    data = json.loads(body)

    assert status == 200
    assert data["sample_count"] == 3
    assert data["hit_count"] == 1
    assert data["hit_rate"] == pytest.approx(1 / 3)
    assert data["unresolved_count"] == 1
    by_phase = {entry["phase"]: entry for entry in data["by_phase"]}
    assert by_phase["T24"]["sample_count"] == 2
    assert by_phase["T24"]["hit_count"] == 1
    assert by_phase["T2"]["sample_count"] == 1
    assert by_phase["T2"]["hit_count"] == 0
    leagues = {
        (entry["league"], entry["phase"]): entry for entry in data["by_league"]
    }
    assert leagues[("epl", "T2")]["sample_count"] == 1
    assert leagues[("epl", "T2")]["hit_count"] == 0
    assert leagues[("ucl", "T24")]["hit_count"] == 0
    rows = {row["research_id"]: row for row in data["rows"]}
    assert rows["research-r1-t24"]["predicted_top"] == "home"
    assert rows["research-r1-t24"]["winning_outcome"] == "home"
    assert rows["research-r1-t24"]["hit"] is True
    assert rows["research-r1-t2"]["hit"] is False
    assert rows["research-r3-t2"]["hit"] is None


def test_research_endpoints_reject_write_methods(running_research_dashboard):
    for path in ("/api/research", "/api/predictions", "/api/research/market-r1"):
        status, _, body = _request(running_research_dashboard, "POST", path)
        assert status == 405
        assert json.loads(body)["error"] == "method_not_allowed"


def _dedup_database(tmp_path: Path) -> Path:
    """market-99 with three T24 research runs (two older + one latest) whose
    rankings differ so the dedup choice is observable, plus one resolved
    outcome."""
    path = tmp_path / "trader-dedup.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (
                'market-99', 'event-99', 'epl', 'Old vs New',
                '2026-07-20T12:00:00Z', '90-minute result', 1, 0, '{}'
            );
            INSERT INTO market_resolutions(
                market_id, resolved_at, winning_outcome, source, payload_json
            ) VALUES (
                'market-99', '2026-07-20T14:00:00Z', 'away', 'official', '{}'
            );
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES
                ('research-older-1', 'market-99', 'T24',
                 '2026-07-19T07:00:00Z',
                 '{"ranking": ["draw", "home", "away"]}'),
                ('research-older-2', 'market-99', 'T24',
                 '2026-07-19T09:00:00Z',
                 '{"ranking": ["home", "draw", "away"]}'),
                ('research-latest', 'market-99', 'T24',
                 '2026-07-19T11:00:00Z',
                 '{"ranking": ["away", "draw", "home"]}'),
                ('research-t2-nopred', 'market-99', 'T2',
                 '2026-07-20T09:00:00Z',
                 '{"confidence": "medium"}');
            """
        )
    storage.close()
    return path


@pytest.fixture
def running_dedup_dashboard(tmp_path):
    with _running(_dedup_database(tmp_path)) as server:
        yield server


def test_predictions_dedups_same_market_phase_runs(running_dedup_dashboard):
    """PR #557 P1-1: three T24 runs for the same market must contribute a
    single accuracy sample, taken from the latest run."""
    status, _, body = _request(running_dedup_dashboard, "GET", "/api/predictions")
    data = json.loads(body)

    assert status == 200
    # One (market, phase) observation per phase — not one per run.
    assert data["total_runs"] == 2
    assert data["sample_count"] == 1
    # The latest T24 run (research-latest) predicted "away" and "away" won.
    assert data["hit_count"] == 1
    assert data["hit_rate"] == pytest.approx(1.0)
    assert data["unresolved_count"] == 0
    # The T2 run has no ranking: counted separately, never in the rate.
    assert data["no_prediction_count"] == 1
    rows = {row["research_id"]: row for row in data["rows"]}
    assert "research-older-1" not in rows
    assert "research-older-2" not in rows
    assert rows["research-latest"]["predicted_top"] == "away"
    assert rows["research-latest"]["hit"] is True


def test_predictions_rows_are_bounded(tmp_path):
    """PR #557 P2-2: the detail table payload is capped while aggregates
    stay full-population."""
    import trader.dashboard_read as dashboard_read

    path = tmp_path / "trader-rows.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (
                'market-bulk', 'event-bulk', 'epl', 'Bulk',
                '2026-07-20T12:00:00Z', '90-minute result', 1, 0, '{}'
            );
            """
        )
        conn.executemany(
            "INSERT INTO markets("
            " market_id, event_id, league, title, starts_at, rules,"
            " rules_verified, neg_risk, payload_json)"
            " VALUES (?, ?, 'epl', 'Bulk', '2026-07-20T12:00:00Z',"
            " '90-minute result', 1, 0, '{}')",
            [(f"market-{i}", f"event-{i}") for i in range(150)],
        )
        conn.executemany(
            "INSERT INTO research_runs("
            " id, market_id, phase, created_at, assessment_json)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (
                    f"research-{i}",
                    f"market-{i}",
                    "T24",
                    f"2026-07-19T{10 + i // 60:02d}:{i % 60:02d}:00Z",
                    '{"ranking": ["home", "draw", "away"]}',
                )
                for i in range(150)
            ],
        )
    storage.close()
    try:
        original = dashboard_read.DashboardReadStore._PREDICTION_ROW_LIMIT
        dashboard_read.DashboardReadStore._PREDICTION_ROW_LIMIT = 100
        with _running(path) as server:
            status, _, body = _request(server, "GET", "/api/predictions")
        data = json.loads(body)
        assert status == 200
        assert data["total_runs"] == 150
        assert data["rows_returned"] == 100
        assert len(data["rows"]) == 100
    finally:
        dashboard_read.DashboardReadStore._PREDICTION_ROW_LIMIT = original


# ---- Issue #556 module 6 P2: system operations ----


def _system_database(tmp_path: Path) -> Path:
    """automation_runs fixtures across kinds/statuses/elapsed windows."""
    path = tmp_path / "trader-system.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            """
            INSERT INTO workflow_runs(
                id, source, status, stage, daily_run_id, run_dir,
                pending_action, consecutive_failures, last_error,
                created_at, updated_at
            ) VALUES (
                'wf-sys', 'interactive', 'waiting', 'reporting',
                'run-sys', 'runs/run-sys', 'none', 0, NULL,
                '2026-07-18T00:00:00Z', '2026-07-18T00:05:00Z'
            );
            """
        )
        conn.executemany(
            "INSERT INTO automation_runs("
            " id, kind, workflow_id, scope_key, scheduled_for, started_at,"
            " completed_at, status, finding_json, claimed_at,"
            " lease_expires_at, claim_count, failure_count)"
            " VALUES (?, ?, 'wf-sys', ?, ?, ?, ?, ?, '{}', NULL, NULL, 1, ?)",
            [
                # Recent (inside the 7-day window relative to NOW)
                ("auto-recent-ok", "base", "scan", "2026-07-18T06:00:00Z",
                 "2026-07-18T06:00:05Z", "2026-07-18T06:01:05Z", "completed", 0),
                ("auto-recent-fail", "t2", "mkt-1", "2026-07-18T12:00:00Z",
                 "2026-07-18T12:00:10Z", "2026-07-18T12:03:10Z", "failed", 2),
                ("auto-recent-missed", "t2", "mkt-2", "2026-07-19T02:00:00Z",
                 None, None, "missed", 1),
                ("auto-recent-sched", "t2", "mkt-3", "2026-07-19T06:00:00Z",
                 None, None, "scheduled", 0),
                # Old (outside the window, still in the timeline)
                ("auto-old-ok", "base", "scan", "2026-07-01T06:00:00Z",
                 "2026-07-01T06:00:05Z", "2026-07-01T06:00:35Z", "completed", 0),
            ],
        )
    storage.close()
    return path


def _delegation_tree(tmp_path: Path) -> Path:
    data_root = tmp_path / "data"
    (data_root / "evolution").mkdir(parents=True)
    (data_root / "hindsight-gaps").mkdir(parents=True)
    (data_root / "evolution" / "delegations.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "task_id": "task-1",
                        "phase": "evolution_review",
                        "subject_id": "evo-1",
                        "requested_model": "kimi/kimi-for-coding",
                        "effective_model": "zai/glm-5.2",
                        "status": "completed_valid",
                        "fallback_used": True,
                        "fallback_layer": "native_provider",
                        "fallback_reason": "provider_error",
                        "validation_result": "valid",
                        "started_at": "2026-07-18T10:00:00Z",
                        "elapsed_seconds": 120.0,
                    }
                ),
                json.dumps(
                    {
                        "task_id": "task-2",
                        "phase": "evolution_review",
                        "subject_id": "evo-2",
                        "requested_model": "kimi/kimi-for-coding",
                        "effective_model": "kimi/kimi-for-coding",
                        "status": "completed_valid",
                        "fallback_used": False,
                        "fallback_layer": "none",
                        "started_at": "2026-07-17T09:00:00Z",
                        "elapsed_seconds": 90.0,
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (data_root / "hindsight-gaps" / "delegations-2026-07-15.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "task_id": "task-3",
                        "phase": "hindsight_attribution",
                        "subject_id": "mkt-9",
                        "requested_model": "kimi/k3",
                        "effective_model": "kimi/k3",
                        "status": "timed_out",
                        "fallback_used": False,
                        "started_at": "2026-07-15T13:00:00Z",
                        "elapsed_seconds": None,
                    }
                ),
                "this line is not json and must be skipped",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return data_root


@pytest.fixture
def running_system_dashboard(tmp_path):
    db_path = _system_database(tmp_path)
    data_root = _delegation_tree(tmp_path)
    manifest = tmp_path / "cron-manifest.yaml"
    manifest.write_text(
        "\n".join(
            [
                "# test manifest",
                '- name: "Test dispatcher lane A"',
                '  id: "test-lane-a"',
                "  schedule:",
                "    kind: cron",
                '    expr: "*/15 * * * *"',
                "    tz: Asia/Shanghai",
                "  sessionTarget: isolated",
                "  delivery:",
                "    mode: announce",
                "    channel: discord",
                '    to: "1234567890"',
                "  deleteAfterRun: false",
                "  timeoutSeconds: 900",
                "  prompt_file: prompts/t2-dispatch.md",
                "  failureAlert:",
                "    after: 2",
                "    channel: discord",
                '    to: "1234567890"',
                "    cooldownMs: 3600000",
                '- name_template: "retired one-shot"',
                "  schedule_template:",
                "    kind: at",
                '    at: "{match}"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = data_root
        server.dashboard_store.cron_manifest_path = manifest
        yield server


def test_automation_page_timeline_and_aggregates(running_system_dashboard):
    status, _, body = _request(running_system_dashboard, "GET", "/api/automation")
    data = json.loads(body)

    assert status == 200
    assert data["total_runs"] == 5
    rows = {row["id"]: row for row in data["rows"]}
    # Newest first.
    assert data["rows"][0]["id"] == "auto-recent-sched"
    # Elapsed is derived from started/completed.
    assert rows["auto-recent-ok"]["elapsed_seconds"] == 60.0
    assert rows["auto-recent-fail"]["elapsed_seconds"] == 180.0
    assert rows["auto-recent-missed"]["elapsed_seconds"] is None
    assert rows["auto-recent-fail"]["failure_count"] == 2
    assert rows["auto-recent-ok"]["scope_key"] == "scan"
    # 7-day window (NOW = 2026-07-19T08:00:00Z): the 07-01 row is out.
    aggregates = {entry["kind"]: entry for entry in data["last_7_days"]}
    assert aggregates["t2"]["window_runs"] == 3
    assert aggregates["t2"]["window_failures"] == 1
    assert aggregates["t2"]["window_fail_closed"] == 1
    assert aggregates["base"]["window_runs"] == 1
    assert aggregates["base"]["window_completed"] == 1


def test_automation_page_filters_and_paging(running_system_dashboard):
    status, _, body = _request(
        running_system_dashboard,
        "GET",
        "/api/automation?kind=t2&status=failed",
    )
    data = json.loads(body)
    assert status == 200
    assert data["total_runs"] == 1
    assert data["rows"][0]["id"] == "auto-recent-fail"

    status, _, body = _request(
        running_system_dashboard, "GET", "/api/automation?limit=2&offset=2"
    )
    data = json.loads(body)
    assert status == 200
    assert data["offset"] == 2
    assert len(data["rows"]) == 2
    assert data["rows"][0]["id"] == "auto-recent-fail"

    for query in ("kind=zzz", "status=exploded", "limit=0", "limit=201", "offset=-1"):
        status, _, body = _request(
            running_system_dashboard, "GET", f"/api/automation?{query}"
        )
        assert status == 400
        assert json.loads(body)["error"] in {
            "invalid_kind", "invalid_status", "invalid_paging"
        }


def test_delegations_page_aggregates_and_fallback(running_system_dashboard):
    status, _, body = _request(running_system_dashboard, "GET", "/api/delegations")
    data = json.loads(body)

    assert status == 200
    assert data["total_delegations"] == 3
    # Malformed line skipped, file still a live source.
    assert len(data["sources"]) == 2
    assert data["skipped_sources"] == []
    # Newst first: task-1 (07-18) before task-2 (07-17).
    assert data["rows"][0]["task_id"] == "task-1"
    assert data["rows"][0]["requested_model"] == "kimi/kimi-for-coding"
    assert data["rows"][0]["effective_model"] == "zai/glm-5.2"
    assert data["rows"][0]["fallback_used"] is True
    assert data["rows"][0]["fallback_layer"] == "native_provider"
    assert data["rows"][0]["elapsed_seconds"] == 120.0
    # Aggregates.
    assert data["completed_valid_count"] == 2
    assert data["completed_valid_rate"] == pytest.approx(2 / 3)
    assert data["fallback_count"] == 1
    by_status = {entry["status"]: entry for entry in data["by_status"]}
    assert by_status["timed_out"]["count"] == 1
    by_phase = {entry["phase"]: entry for entry in data["by_phase"]}
    assert by_phase["evolution_review"]["count"] == 2
    assert by_phase["evolution_review"]["fallback_count"] == 1
    assert by_phase["hindsight_attribution"]["count"] == 1
    pairs = {
        (entry["requested_model"], entry["effective_model"]): entry["count"]
        for entry in data["by_model_pair"]
    }
    assert pairs[("kimi/kimi-for-coding", "zai/glm-5.2")] == 1
    assert pairs[("kimi/kimi-for-coding", "kimi/kimi-for-coding")] == 1


def test_delegations_page_paging(running_system_dashboard):
    status, _, body = _request(
        running_system_dashboard, "GET", "/api/delegations?limit=1&offset=1"
    )
    data = json.loads(body)
    assert status == 200
    assert data["total_delegations"] == 3
    assert [row["task_id"] for row in data["rows"]] == ["task-2"]

    status, _, body = _request(
        running_system_dashboard, "GET", "/api/delegations?limit=0"
    )
    assert status == 400
    assert json.loads(body)["error"] == "invalid_paging"


def test_cron_manifest_renders_jobs_and_skips_retired(running_system_dashboard):
    status, _, body = _request(running_system_dashboard, "GET", "/api/cron")
    data = json.loads(body)

    assert status == 200
    assert data["source"] == "ok"
    assert len(data["jobs"]) == 1
    job = data["jobs"][0]
    assert job["name"] == "Test dispatcher lane A"
    assert job["job_id"] == "test-lane-a"
    assert job["schedule_expr"] == "*/15 * * * *"
    assert job["schedule_tz"] == "Asia/Shanghai"
    assert job["delivery_channel"] == "discord"
    assert job["delivery_target"] == "1234567890"
    assert job["timeout_seconds"] == 900
    assert job["prompt_file"] == "prompts/t2-dispatch.md"
    assert job["failure_alert_after"] == 2
    assert "gateway runtime" in (data["note"] or "")


def test_cron_manifest_missing_reports_data_gap(tmp_path):
    db_path = _system_database(tmp_path)
    # No manifest at the default relative path in the tmp working dir.
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = tmp_path
        server.dashboard_store.cron_manifest_path = tmp_path / "missing.yaml"
        status, _, body = _request(server, "GET", "/api/cron")
    data = json.loads(body)
    assert status == 200
    assert data["source"] == "missing"
    assert data["jobs"] == []
    assert "missing.yaml" in data["note"]


def test_system_endpoints_reject_write_methods(running_system_dashboard):
    for path in ("/api/automation", "/api/delegations", "/api/cron"):
        status, _, body = _request(running_system_dashboard, "POST", path)
        assert status == 405
        assert json.loads(body)["error"] == "method_not_allowed"




# ---- PR #558 adversarial review fixes ----


def test_invalid_params_keep_connection_usable(running_system_dashboard):
    """P2-2 regression: a 400 must not write a second response.

    Keep-alive: after a bad-params request the same connection must still
    serve a valid 200 - the old double-_json pattern polluted the stream
    (BrokenPipe / 200-with-None follow-up).
    """
    import http.client

    server = running_system_dashboard
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_address[1], timeout=2
    )
    try:
        for path in (
            "/api/automation?limit=999",
            "/api/automation?kind=zzz",
            "/api/delegations?limit=0",
            "/api/delegations?offset=-1",
        ):
            connection.request("GET", path)
            response = connection.getresponse()
            body = response.read()
            error = json.loads(body)["error"]
            assert response.status == 400
            assert error in {"invalid_paging", "invalid_kind"}
        connection.request("GET", "/api/automation")
        response = connection.getresponse()
        body = response.read()
        assert response.status == 200
        assert json.loads(body)["total_runs"] == 5
    finally:
        connection.close()


def test_delegations_truncated_tailed_read(tmp_path, monkeypatch):
    """P2-1/P3-2: a file over _MAX_FILE_BYTES is tail-truncated."""
    import trader.delegation_traces as traces

    path = tmp_path / "delegations.jsonl"
    # old records: long lines that cannot fit in a 200-byte tail
    old_line = json.dumps(
        {"task_id": "old-" + "x" * 300, "status": "completed_valid",
         "started_at": "2026-07-01T00:00:00Z"}
    )
    tail_line = json.dumps(
        {"task_id": "new-tail", "status": "completed_valid",
         "started_at": "2026-07-18T00:00:00Z"}
    )
    path.write_text("\n".join([old_line] * 20 + [tail_line]) + "\n", encoding="utf-8")
    monkeypatch.setattr(traces, "_MAX_FILE_BYTES", 200)
    result = traces.parse_delegations_file(path)
    assert result.truncated is True
    assert [r["task_id"] for r in result.records] == ["new-tail"]
    # a torn partial line at the head of the tail is dropped, not counted
    assert result.malformed == 0


def test_delegations_record_cap_counts_and_skips(tmp_path, monkeypatch):
    """P3-2: hitting _MAX_RECORDS_PER_FILE stops parsing without crash."""
    import trader.delegation_traces as traces

    path = tmp_path / "delegations.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"task_id": f"t-{i}", "status": "completed_valid"})
            for i in range(10)
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(traces, "_MAX_RECORDS_PER_FILE", 3)
    result = traces.parse_delegations_file(path)
    assert len(result.records) == 3
    assert [r["task_id"] for r in result.records] == ["t-0", "t-1", "t-2"]


def test_delegations_bad_lines_counted_not_crashed(tmp_path):
    """P3-2: non-JSON and non-dict lines are counted malformed, no crash."""
    import trader.delegation_traces as traces

    path = tmp_path / "delegations.jsonl"
    path.write_text(
        "\n".join(
            [
                "not json at all",
                json.dumps([1, 2, 3]),
                json.dumps({"task_id": "ok-1", "status": "completed_valid"}),
                "   ",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    result = traces.parse_delegations_file(path)
    assert result.malformed == 2
    assert [r["task_id"] for r in result.records] == ["ok-1"]


def test_delegations_response_carries_denominator_note(running_system_dashboard):
    """P3-3: the API response labels the completed_valid_rate denominator."""
    status, _, body = _request(running_system_dashboard, "GET", "/api/delegations")
    data = json.loads(body)
    assert status == 200
    note = data.get("completed_valid_rate_note") or ""
    assert "total" in note
    assert "skipped_lines" in data
    assert "skipped_files" in data


def test_delegations_parse_cache_reuses_until_mtime_change(
    running_system_dashboard, tmp_path
):
    """P3-4: second call is served from cache; append invalidates it."""
    store = running_system_dashboard.dashboard_store
    path = store.delegation_data_root / "evolution" / "delegations.jsonl"

    first = store._cached_parse(path)
    assert len(first[0]) == 2
    second = store._cached_parse(path)
    assert second[0] is first[0]
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "task_id": "task-late",
                    "status": "completed_valid",
                    "started_at": "2026-07-19T07:00:00Z",
                }
            )
            + "\n"
        )
    third = store._cached_parse(path)
    assert third[0] is not first[0]
    assert len(third[0]) == 3


def test_delegations_stat_race_tolerated(tmp_path, monkeypatch):
    """P3-1: a file vanishing between discover and parse is skipped, 200."""
    db_path = _system_database(tmp_path)
    data_root = tmp_path / "data"
    (data_root / "evolution").mkdir(parents=True)
    victim = data_root / "evolution" / "delegations.jsonl"
    victim.write_text(
        json.dumps({"task_id": "x", "status": "completed_valid"}) + "\n",
        encoding="utf-8",
    )
    with _running(db_path) as server:
        store = server.dashboard_store
        store.delegation_data_root = data_root
        original = store._cached_parse

        def vanishing(path):
            victim.unlink(missing_ok=True)
            return original(path)

        monkeypatch.setattr(store, "_cached_parse", vanishing)
        status, _, body = _request(server, "GET", "/api/delegations")
    data = json.loads(body)
    assert status == 200
    assert data["total_delegations"] == 0


def test_cron_manifest_warns_on_unquoted_name(tmp_path, caplog):
    """P3-5: an unparseable/unquoted job name logs a warning."""
    import logging

    from trader.cron_manifest import parse_cron_manifest

    manifest = tmp_path / "cron-manifest.yaml"
    manifest.write_text(
        "\n".join(
            [
                "- name: unquoted job name",
                '  id: "x"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING, logger="trader.cron_manifest"):
        jobs = parse_cron_manifest(manifest)
    assert jobs == ()
    assert any("unparseable name" in message for message in caplog.messages)


def test_delegations_with_no_data_root_reports_gap(tmp_path):
    db_path = _system_database(tmp_path)
    empty_root = tmp_path / "no-files"
    empty_root.mkdir()
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = empty_root
        status, _, body = _request(server, "GET", "/api/delegations")
    data = json.loads(body)
    assert status == 200
    assert data["total_delegations"] == 0
    assert data["completed_valid_rate"] is None
    assert data["skipped_sources"]
    assert "no delegation" in data["skipped_sources"][0]


# ── i551 模拟盘表现（paper performance）路由与投影 ──────────────────


def _paper_database(tmp_path: Path) -> Path:
    """tmp sqlite fixture：canonical paper rows（SCOPE_PAPER 口径）。

    两策略 × 多结算行：
    - strat-a1 (bounded_loss v1.1.1, conservative, T24) 3 场：2 胜
      1 负；per-share 收益 0.52 / 0.30 / -0.40，名义投入
      0.48+0.70+0.40=1.58，累计决策收益 0.42 → 决策收益率
      0.42/1.58 = 0.2658...
    - strat-b2 (edge_sized v2.0.0, conservative, T24) 1 场：负
      -0.25，名义投入 0.25。
    strategy_results.realized_pnl 模拟盘行带已结算 USD 值。
    market_snapshots 提供热门基准（favorite=home）覆盖。
    """
    path = tmp_path / "trader-paper.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES
                ('market-p1', 'event-p1', 'epl', 'Alpha vs Beta',
                 '2026-07-20T12:00:00Z', '90-minute result', 1, 0, '{}'),
                ('market-p2', 'event-p2', 'epl', 'Gamma vs Delta',
                 '2026-07-21T12:00:00Z', '90-minute result', 1, 0, '{}'),
                ('market-p3', 'event-p3', 'ucl', 'Epsilon vs Zeta',
                 '2026-07-22T12:00:00Z', '90-minute result', 1, 0, '{}'),
                ('market-p4', 'event-p4', 'ucl', 'Eta vs Theta',
                 '2026-07-23T12:00:00Z', '90-minute result', 1, 0, '{}');

            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES
                ('research-p1', 'market-p1', 'T24',
                 '2026-07-19T07:00:00Z', '{}'),
                ('research-p2', 'market-p2', 'T24',
                 '2026-07-19T08:00:00Z', '{}'),
                ('research-p3', 'market-p3', 'T24',
                 '2026-07-19T09:00:00Z', '{}'),
                ('research-p4', 'market-p4', 'T24',
                 '2026-07-19T10:00:00Z', '{}');

            INSERT INTO strategy_definitions(
                id, strategy_key, version, lifecycle,
                payload_schema_version, parameters_json, code_revision,
                created_at
            ) VALUES
                (11, 'football_1x2_bounded_loss', '1.1.1', 'live',
                 2, '{}', 'test-rev-a', '2026-07-01T00:00:00Z'),
                (12, 'football_1x2_edge_sized', '2.0.0', 'live',
                 2, '{}', 'test-rev-b', '2026-07-01T00:00:00Z');

            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, strategy_definition_id,
                decision_phase, definition_lifecycle, created_at
            ) VALUES
                ('strat-a1', 'research-p1', 'market-p1', 'conservative',
                 0, 'executed', '2026-07-20T10:00:00Z',
                 '{"covered_outcomes":["home"]}', 11, 'T24', 'live',
                 '2026-07-19T07:05:00Z'),
                ('strat-a2', 'research-p2', 'market-p2', 'conservative',
                 0, 'executed', '2026-07-21T10:00:00Z',
                 '{"covered_outcomes":["home"]}', 11, 'T24', 'live',
                 '2026-07-19T08:05:00Z'),
                ('strat-a3', 'research-p3', 'market-p3', 'conservative',
                 0, 'executed', '2026-07-22T10:00:00Z',
                 '{"covered_outcomes":["away"]}', 11, 'T24', 'live',
                 '2026-07-19T09:05:00Z'),
                ('strat-b1', 'research-p4', 'market-p4', 'conservative',
                 0, 'executed', '2026-07-23T10:00:00Z',
                 '{"covered_outcomes":["home"]}', 12, 'T24', 'live',
                 '2026-07-19T10:05:00Z');

            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, payload_json
            ) VALUES
                ('strat-a1', 'market-p1', '2026-07-20T14:00:00Z', 'home',
                 1, '0.52', 'paper_settled', '3.60', '{}'),
                ('strat-a2', 'market-p2', '2026-07-21T14:00:00Z', 'home',
                 1, '0.30', 'paper_settled', '1.90', '{}'),
                ('strat-a3', 'market-p3', '2026-07-22T14:00:00Z', 'home',
                 0, '-0.40', 'paper_settled', '-2.40', '{}'),
                ('strat-b1', 'market-p4', '2026-07-23T14:00:00Z', 'away',
                 0, '-0.25', 'paper_settled', '-1.50', '{}');

            INSERT INTO market_resolutions(
                market_id, resolved_at, winning_outcome, source, payload_json
            ) VALUES
                ('market-p1', '2026-07-20T14:00:00Z', 'home', 'official', '{}'),
                ('market-p2', '2026-07-21T14:00:00Z', 'home', 'official', '{}'),
                ('market-p3', '2026-07-22T14:00:00Z', 'home', 'official', '{}'),
                ('market-p4', '2026-07-23T14:00:00Z', 'away', 'official', '{}');

            INSERT INTO market_snapshots(
                market_id, captured_at, payload_json
            ) VALUES
                ('market-p1', '2026-07-20T13:00:00Z',
                 '{"quotes":[{"outcome":"home","best_bid":"0.48","best_ask":"0.50"},{"outcome":"draw","best_bid":"0.20","best_ask":"0.22"},{"outcome":"away","best_bid":"0.30","best_ask":"0.32"}]}'),
                ('market-p2', '2026-07-21T13:00:00Z',
                 '{"quotes":[{"outcome":"home","best_bid":"0.70","best_ask":"0.72"},{"outcome":"draw","best_bid":"0.15","best_ask":"0.17"},{"outcome":"away","best_bid":"0.13","best_ask":"0.15"}]}'),
                ('market-p3', '2026-07-22T13:00:00Z',
                 '{"quotes":[{"outcome":"home","best_bid":"0.42","best_ask":"0.44"},{"outcome":"draw","best_bid":"0.26","best_ask":"0.28"},{"outcome":"away","best_bid":"0.28","best_ask":"0.30"}]}'),
                ('market-p4', '2026-07-23T13:00:00Z',
                 '{"quotes":[{"outcome":"home","best_bid":"0.25","best_ask":"0.27"},{"outcome":"draw","best_bid":"0.30","best_ask":"0.32"},{"outcome":"away","best_bid":"0.43","best_ask":"0.45"}]}');

            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES
                ('2026-07-19T00:00:00Z', '1000.00', '0', '1000.00', '0');
            """
        )
    storage.close()
    return path


PAPER_NOW = datetime(2026, 7, 24, 8, 0, tzinfo=UTC)


@pytest.fixture
def running_paper_dashboard(tmp_path):
    with _running(_paper_database(tmp_path)) as server:
        # 结算时间晚于通用 NOW（07-19）：模拟盘视角使用更晚的时钟
        server.dashboard_clock = lambda: PAPER_NOW
        yield server


def test_paper_performance_route_groups_strategies(running_paper_dashboard):
    status, _, body = _request(
        running_paper_dashboard, "GET", "/api/performance/paper"
    )
    data = json.loads(body)

    assert status == 200
    assert data["generated_at"] == "2026-07-24T08:00:00Z"
    strategies = data["strategies"]
    assert len(strategies) == 2
    by_key = {
        (s["strategy_key"], s["strategy_version"]): s for s in strategies
    }
    bounded = by_key[("football_1x2_bounded_loss", "1.1.1")]
    assert bounded["sample_count"] == 3
    assert bounded["hit_count"] == 2
    # 名义投入口径：0.52 → 1-0.52=0.48；0.30 → 0.70；-0.40 → 0.40
    # 累计决策收益 0.42 / 名义投入 1.58
    assert Decimal(bounded["decision_return"]) == Decimal("0.42")
    assert abs(Decimal(bounded["decision_roi"]) - Decimal("0.42") / Decimal("1.58")) < Decimal("1e-30")  # noqa: E501
    # 已结算 PnL：3.60 + 1.90 - 2.40 = 3.10；期初资金 1000
    assert Decimal(bounded["settled_pnl"]) == Decimal("3.10")
    assert abs(Decimal(bounded["capital_roi"]) - Decimal("3.10") / Decimal("1000")) < Decimal("1e-30")  # noqa: E501
    assert len(bounded["points"]) == 3
    assert bounded["points"][0]["market_id"] == "market-p1"
    # 时间序列点按 resolved_at 升序
    times = [p["resolved_at"] for p in bounded["points"]]
    assert times == sorted(times)

    edge = by_key[("football_1x2_edge_sized", "2.0.0")]
    assert edge["sample_count"] == 1
    assert Decimal(edge["decision_return"]) == Decimal("-0.25")
    assert Decimal(edge["settled_pnl"]) == Decimal("-1.50")


def test_paper_performance_gates_report_honest_unavailability(
    running_paper_dashboard,
):
    status, _, body = _request(
        running_paper_dashboard, "GET", "/api/performance/paper"
    )
    data = json.loads(body)

    assert status == 200
    gates = {g["gate_id"]: g for g in data["gates"]}
    # Brier：fixture 没有 match_predictions 表数据 → 数据不足
    assert gates["brier"]["available"] is False
    assert gates["brier"]["value"] is None
    # 命中率 vs 热门基准：有 market_snapshots 覆盖 → 可计算
    assert gates["hit_vs_favorite"]["available"] is True
    # 我方 2/4 = 0.5（a1/a2 命中，a3 选 away 未中、b1 选 home 未中）；
    # 热门 favorite：p1/p2/p3 favorite=home 且 home 胜，p4
    # favorite=away 且 away 胜 → 4/4 = 1.0
    assert abs(Decimal(gates["hit_vs_favorite"]["value"]) - Decimal("0.5")) < Decimal("1e-30")  # noqa: E501
    # 校准：概率分桶数据不存在 → 数据不足
    assert gates["calibration"]["available"] is False


def test_paper_performance_baseline_curve_present(running_paper_dashboard):
    status, _, body = _request(
        running_paper_dashboard, "GET", "/api/performance/paper"
    )
    data = json.loads(body)

    assert status == 200
    baseline = data["baseline_points"]
    assert len(baseline) == 4
    # favorite 命中累计：4 场热门全部命中
    assert baseline[-1]["decision_return"] == "4"
    assert abs(Decimal(baseline[-1]["decision_roi"]) - Decimal("1")) < Decimal("1e-30")
    assert data["baseline_note"] is None


def test_paper_performance_empty_database(running_dashboard):
    status, _, body = _request(
        running_dashboard, "GET", "/api/performance/paper"
    )
    data = json.loads(body)

    assert status == 200
    assert data["strategies"] == []
    gates = {g["gate_id"]: g for g in data["gates"]}
    assert gates["brier"]["available"] is False
    assert gates["hit_vs_favorite"]["available"] is False
    assert gates["calibration"]["available"] is False
    assert data["baseline_points"] == []
