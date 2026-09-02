import http.client
import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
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
@pytest.mark.v3_characterization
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
