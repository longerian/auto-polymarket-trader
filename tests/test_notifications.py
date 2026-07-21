import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.notifications import (
    NotificationMessage,
    TelegramSink,
    WebhookSink,
    build_digest,
    build_notifier_from_env,
)
from trader.storage import Storage

NOW = datetime(2026, 7, 22, 12, tzinfo=UTC)
EARLIER = NOW - timedelta(hours=6)


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


def _seed_market_chain(storage: Storage) -> None:
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title, starts_at, "
            "rules, rules_verified, neg_risk, payload_json) VALUES "
            "('m1', 'e1', 'epl', 'Home v Away', '2026-07-17T12:00:00Z', "
            "'90-minute', 1, 0, '{}')"
        )
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at, "
            "assessment_json) VALUES ('r1', 'm1', 'T24', '2026-07-16T10:00:00Z', '{}')"
        )
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode, status, "
            "valid_until, payload_json) VALUES ('s1', 'r1', 'm1', 'conservative', "
            "'candidate', '2026-07-17T10:00:00Z', '{}')"
        )
        conn.execute(
            "INSERT INTO orders(id, idempotency_key, strategy_id, remote_order_id, "
            "status, created_at, updated_at, payload_json) VALUES "
            "(1, 'k1', 's1', 'rem1', 'matched', '2026-07-16T11:00:00Z', "
            "'2026-07-16T11:00:00Z', '{}')"
        )


def test_digest_returns_none_when_nothing_new(storage: Storage) -> None:
    message = build_digest(storage, since=EARLIER, now=NOW)
    assert message is None


def test_digest_reports_new_fill_and_settlement(storage: Storage) -> None:
    _seed_market_chain(storage)
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO order_fills(remote_trade_id, order_id, status, "
            "matched_at, token_id, side, price, size, liquidity_role, fee_rate, "
            "fee_amount, updated_at, payload_json) VALUES "
            "('t1', 1, 'confirmed', '2026-07-22T10:00:00Z', 'tok', 'BUY', '0.74', "
            "'5', 'taker', '0', '0.05', '2026-07-22T10:00:00Z', '{}')"
        )
        conn.execute(
            "INSERT INTO strategy_results(strategy_id, market_id, resolved_at, "
            "winning_outcome, decision_hit, decision_return_per_share, "
            "execution_status, realized_pnl, payload_json) VALUES "
            "('s1', 'm1', '2026-07-22T10:30:00Z', 'draw', 1, '0.26', 'executed', "
            "'1.25', '{}')"
        )
    message = build_digest(storage, since=EARLIER, now=NOW)
    assert isinstance(message, NotificationMessage)
    assert message.level == "info"
    body = message.body
    assert "1 fill" in body
    assert "1 settlement" in body
    assert "+1.25" in body


def test_digest_elevates_to_warn_on_open_diagnostics(storage: Storage) -> None:
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO diagnostics(code, severity, scope_type, scope_id, status, "
            "approval_required, evidence_json, recommendation, first_seen_at, "
            "last_seen_at, occurrence_count) VALUES "
            "('remote_order_detail_unavailable', "
            "'critical', 'order', '1', 'open', 0, '{}', 'sync', "
            "'2026-07-22T09:00:00Z', '2026-07-22T09:00:00Z', 1)"
        )
    message = build_digest(storage, since=EARLIER, now=NOW)
    assert message is not None
    assert message.level == "warn"
    assert "1 open diagnostic" in message.body


def test_digest_respects_since_cursor(storage: Storage) -> None:
    _seed_market_chain(storage)
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO order_fills(remote_trade_id, order_id, status, "
            "matched_at, token_id, side, price, size, liquidity_role, fee_rate, "
            "fee_amount, updated_at, payload_json) VALUES "
            "('old', 1, 'confirmed', '2026-07-21T10:00:00Z', 'tok', 'BUY', '0.74', "
            "'5', 'taker', '0', '0.05', '2026-07-21T10:00:00Z', '{}')"
        )
    # cursor is AFTER the fill, so nothing new
    message = build_digest(storage, since=NOW - timedelta(hours=1), now=NOW)
    assert message is None


class _RecordingResponse:
    status_code = 200
    text = "ok"

    def raise_for_status(self) -> None:
        return None


class _RecordingClient:
    def __init__(self) -> None:
        self.posts: list[dict] = []

    def post(self, url, *, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "json": json, "headers": headers})
        return _RecordingResponse()

    def raise_for_status(self):
        return None


def test_telegram_sink_posts_formatted_message() -> None:
    client = _RecordingClient()
    sink = TelegramSink(
        token="BOT-TOKEN", chat_id="12345", http=client
    )
    sink.send(NotificationMessage(level="warn", title="t", body="hello"))
    assert len(client.posts) == 1
    post = client.posts[0]
    assert "BOT-TOKEN" in post["url"]
    assert post["json"]["chat_id"] == "12345"
    assert "hello" in post["json"]["text"]
    assert "BOT-TOKEN" not in post["json"]["text"]


def test_webhook_sink_posts_json_envelope_with_auth_header() -> None:
    client = _RecordingClient()
    sink = WebhookSink(
        url="https://example.com/hook", token="SECRET", http=client
    )
    sink.send(NotificationMessage(level="info", title="t", body="hi"))
    assert len(client.posts) == 1
    post = client.posts[0]
    assert post["url"] == "https://example.com/hook"
    assert post["headers"]["Authorization"] == "Bearer SECRET"
    assert post["json"]["title"] == "t"
    assert post["json"]["level"] == "info"
    assert "SECRET" not in json.dumps(post["json"])


def test_build_notifier_from_env_returns_null_when_unset(
    monkeypatch,
) -> None:
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "NOTIFICATION_WEBHOOK_URL"):
        monkeypatch.delenv(name, raising=False)
    notifier = build_notifier_from_env()
    assert notifier.sink.__class__.__name__ == "NullSink"


def test_build_notifier_from_env_prefers_telegram(monkeypatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "C")
    notifier = build_notifier_from_env()
    assert isinstance(notifier.sink, TelegramSink)


def test_notifier_send_is_noop_with_null_sink() -> None:
    from trader.notifications import NullSink

    sink = NullSink()
    # must not raise
    sink.send(NotificationMessage(level="info", title="t", body="b"))


def test_app_notify_on_empty_db_reports_no_new_events(
    tmp_path: Path, monkeypatch
) -> None:
    from trader.cli import CodexTraderApp

    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "NOTIFICATION_WEBHOOK_URL"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "config.toml"
    path.write_text(
        '[risk]\nper_match_fraction = "0.01"\nper_match_cap_usd = "5"\n'
        'daily_fraction = "0.05"\ndaily_cap_usd = "25"\n'
        'unresolved_fraction = "0.10"\nunresolved_cap_usd = "50"\n'
        '[trading]\nmode = "manual"\n'
        '[competitions]\ncodes = ["epl"]\n',
        encoding="utf-8",
    )
    app = CodexTraderApp(config_path=path, db_path=tmp_path / "trader.db")
    message = app.notify()
    assert "no new events" in message
    assert "NullSink" in message
