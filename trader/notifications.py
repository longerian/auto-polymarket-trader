"""Operator notification digest and push sinks.

Notifications are digest-based: ``build_digest`` reads new fills, settlements,
and diagnostics since a cursor timestamp and formats a single message. The
``notify`` CLI command sends that digest through a configurable sink
(Telegram bot or a generic webhook), both env-gated and off by default so the
trading flow is unaffected when no credentials are configured. Sinks never
include secrets in message bodies; the Telegram token lives only in the
request URL and the webhook token only in the Authorization header.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

import httpx

_TELEGRAM_API = "https://api.telegram.org"


@dataclass(frozen=True)
class NotificationMessage:
    level: str  # "info" | "warn"
    title: str
    body: str


@runtime_checkable
class NotificationSink(Protocol):
    def send(self, message: NotificationMessage) -> None: ...


class NullSink:
    def send(self, message: NotificationMessage) -> None:
        return None


class TelegramSink:
    def __init__(
        self,
        *,
        token: str,
        chat_id: str,
        http: Any | None = None,
    ) -> None:
        self._token = token
        self._chat_id = chat_id
        self._http = http or httpx.Client(timeout=10)

    def send(self, message: NotificationMessage) -> None:
        text = f"[{message.level.upper()}] {message.title}\n{message.body}"
        response = self._http.post(
            f"{_TELEGRAM_API}/bot{self._token}/sendMessage",
            json={"chat_id": self._chat_id, "text": text},
            timeout=10,
        )
        response.raise_for_status()


class WebhookSink:
    def __init__(
        self,
        *,
        url: str,
        token: str | None = None,
        http: Any | None = None,
    ) -> None:
        self._url = url
        self._token = token
        self._http = http or httpx.Client(timeout=10)

    def send(self, message: NotificationMessage) -> None:
        headers = {}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        response = self._http.post(
            self._url,
            json={
                "level": message.level,
                "title": message.title,
                "body": message.body,
            },
            headers=headers,
            timeout=10,
        )
        response.raise_for_status()


@dataclass(frozen=True)
class Notifier:
    sink: NotificationSink

    def send(self, message: NotificationMessage) -> None:
        self.sink.send(message)


def build_notifier_from_env() -> Notifier:
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
    telegram_chat = os.getenv("TELEGRAM_CHAT_ID")
    if telegram_token and telegram_chat:
        return Notifier(TelegramSink(token=telegram_token, chat_id=telegram_chat))
    webhook_url = os.getenv("NOTIFICATION_WEBHOOK_URL")
    if webhook_url:
        return Notifier(
            WebhookSink(url=webhook_url, token=os.getenv("NOTIFICATION_WEBHOOK_TOKEN"))
        )
    return Notifier(NullSink())


def _scalar(conn, sql: str, params: tuple = ()) -> int:
    return int(conn.execute(sql, params).fetchone()[0] or 0)


def build_digest(
    storage: Any, *, since: datetime, now: datetime
) -> NotificationMessage | None:
    """Summarize trading activity since ``since``; None when there is nothing."""
    conn = storage.conn
    since_iso = since.isoformat()
    fills = _scalar(
        conn, "SELECT COUNT(*) FROM order_fills WHERE matched_at > ?", (since_iso,)
    )
    executed = conn.execute(
        "SELECT realized_pnl FROM strategy_results "
        "WHERE resolved_at > ? AND execution_status = 'executed'",
        (since_iso,),
    ).fetchall()
    incomplete = _scalar(
        conn,
        "SELECT COUNT(*) FROM strategy_results "
        "WHERE resolved_at > ? AND execution_status = 'fee_incomplete'",
        (since_iso,),
    )
    open_diagnostics = _scalar(
        conn,
        "SELECT COUNT(*) FROM diagnostics WHERE status = 'open' "
        "AND first_seen_at > ?",
        (since_iso,),
    )

    if fills == 0 and not executed and incomplete == 0 and open_diagnostics == 0:
        return None

    realized = sum(
        (Decimal(row["realized_pnl"]) for row in executed if row["realized_pnl"]),
        Decimal("0"),
    )
    realized_str = f"{realized:+}" if realized != 0 else "0"

    lines: list[str] = []
    if fills:
        lines.append(f"- {fills} fill(s)")
    if executed:
        lines.append(
            f"- {len(executed)} settlement(s), realized {realized_str}"
        )
    if incomplete:
        lines.append(f"- {incomplete} fee-incomplete settlement(s)")
    if open_diagnostics:
        lines.append(f"- {open_diagnostics} open diagnostic(s)")

    level = "warn" if (open_diagnostics or incomplete) else "info"
    body = "\n".join(lines)
    title = "polymarket-trader digest"
    return NotificationMessage(level=level, title=title, body=body)


__all__ = [
    "NullSink",
    "NotificationMessage",
    "NotificationSink",
    "Notifier",
    "TelegramSink",
    "WebhookSink",
    "build_digest",
    "build_notifier_from_env",
]
