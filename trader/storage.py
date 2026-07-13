import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Self

from trader.models import FootballMarket, ResearchAssessment, StrategyCandidate

ACTIVE_ORDER_STATUSES = ("live", "matched", "pending_submit")


class DuplicateSubmission(RuntimeError):
    """An order already exists for the requested idempotency key."""


class Storage:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row

    @classmethod
    def open(cls, path: Path) -> "Storage":
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA foreign_keys = ON")
        return cls(conn)

    def initialize(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        self.conn.executescript(schema)
        self.conn.execute("PRAGMA foreign_keys = ON")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if self.conn.in_transaction:
            raise RuntimeError("nested transactions are not supported")
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            yield self.conn
            self.conn.commit()
        except BaseException:
            try:
                self.conn.rollback()
            except BaseException:
                pass
            raise

    def reserve_submission(
        self, key: str, strategy_id: str, created_at: str
    ) -> int:
        normalized_created_at = _normalize_timestamp(created_at)
        try:
            with self.transaction() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO orders(
                        idempotency_key, strategy_id, status, created_at,
                        updated_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        key,
                        strategy_id,
                        "pending_submit",
                        normalized_created_at,
                        normalized_created_at,
                        "{}",
                    ),
                )
        except sqlite3.IntegrityError as exc:
            existing = self.conn.execute(
                "SELECT 1 FROM orders WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if existing is not None:
                raise DuplicateSubmission(key) from exc
            raise
        return int(cursor.lastrowid)

    def save_market_snapshot(
        self, market: FootballMarket, captured_at: datetime
    ) -> int:
        normalized_kickoff = _normalize_timestamp(market.kickoff_at)
        normalized_captured_at = _normalize_timestamp(captured_at)
        payload_json = market.model_copy(
            update={"kickoff_at": _utc_datetime(market.kickoff_at)}
        ).model_dump_json()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO markets(
                    market_id, event_id, league, title, starts_at, rules,
                    rules_verified, neg_risk, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(market_id) DO UPDATE SET
                    event_id = excluded.event_id,
                    league = excluded.league,
                    title = excluded.title,
                    starts_at = excluded.starts_at,
                    rules = excluded.rules,
                    rules_verified = excluded.rules_verified,
                    neg_risk = excluded.neg_risk,
                    payload_json = excluded.payload_json
                """,
                (
                    market.market_id,
                    market.event_id,
                    market.competition,
                    market.question,
                    normalized_kickoff,
                    market.rules,
                    # FootballMarket has no verified rule/negative-risk facts.
                    0,
                    0,
                    payload_json,
                ),
            )
            cursor = conn.execute(
                """
                INSERT INTO market_snapshots(market_id, captured_at, payload_json)
                VALUES (?, ?, ?)
                """,
                (market.market_id, normalized_captured_at, payload_json),
            )
        return int(cursor.lastrowid)

    def save_research(
        self,
        research_id: str,
        phase: str,
        assessment: ResearchAssessment,
        created_at: datetime,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO research_runs(
                    id, market_id, phase, created_at, assessment_json
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    research_id,
                    assessment.market_id,
                    phase,
                    _normalize_timestamp(created_at),
                    _assessment_json(assessment),
                ),
            )

    def save_strategy(
        self,
        strategy_id: str,
        research_id: str,
        candidate: StrategyCandidate,
        valid_until: datetime,
        is_baseline: bool = False,
    ) -> None:
        with self.transaction() as conn:
            research = conn.execute(
                "SELECT market_id FROM research_runs WHERE id = ?", (research_id,)
            ).fetchone()
            if research is None:
                raise LookupError(f"research {research_id!r} does not exist")
            if research["market_id"] != candidate.market_id:
                raise ValueError("strategy market does not match research market")
            conn.execute(
                """
                INSERT INTO strategies(
                    id, research_id, market_id, mode, is_baseline, status,
                    valid_until, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    strategy_id,
                    research_id,
                    candidate.market_id,
                    candidate.mode.value,
                    int(is_baseline),
                    "candidate",
                    _normalize_timestamp(valid_until),
                    candidate.model_dump_json(),
                ),
            )

    def update_order(
        self,
        local_id: int,
        *,
        status: str,
        remote_order_id: str | None,
        payload_json: str,
        updated_at: datetime,
    ) -> None:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE orders
                SET status = ?, remote_order_id = ?, payload_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    remote_order_id,
                    payload_json,
                    _normalize_timestamp(updated_at),
                    local_id,
                ),
            )
            if cursor.rowcount != 1:
                raise LookupError(f"order {local_id} does not exist")

    def latest_account_snapshot(self) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT * FROM account_snapshots
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """
        ).fetchone()

    def risk_totals(self, day: date) -> tuple[Decimal, Decimal]:
        rows = self.conn.execute(
            """
            SELECT
                orders.id,
                orders.strategy_id,
                orders.created_at,
                orders.updated_at,
                orders.payload_json AS order_payload_json,
                strategies.payload_json AS strategy_payload_json
            FROM orders
            JOIN strategies ON strategies.id = orders.strategy_id
            WHERE orders.status IN (?, ?, ?)
            ORDER BY orders.strategy_id, orders.updated_at DESC, orders.id DESC
            """,
            ACTIVE_ORDER_STATUSES,
        ).fetchall()
        daily_risk = Decimal(0)
        unresolved_risk = Decimal(0)
        counted_strategies: set[str] = set()
        for row in rows:
            strategy_id = row["strategy_id"]
            if strategy_id in counted_strategies:
                continue
            counted_strategies.add(strategy_id)
            max_loss = _max_loss(row)
            unresolved_risk += max_loss
            if row["created_at"][:10] == day.isoformat():
                daily_risk += max_loss
        return daily_risk, unresolved_risk

    def scalar(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return None if row is None else row[0]


def _normalize_timestamp(value: datetime | str) -> str:
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        parsed = value
    return _utc_datetime(parsed).isoformat().replace("+00:00", "Z")


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)


def _assessment_json(assessment: ResearchAssessment) -> str:
    evidence = tuple(
        item.model_copy(
            update={"published_at": _utc_datetime(item.published_at)}
        )
        if item.published_at is not None
        else item
        for item in assessment.evidence
    )
    return assessment.model_copy(
        update={
            "researched_at": _utc_datetime(assessment.researched_at),
            "evidence": evidence,
        }
    ).model_dump_json()


def _max_loss(row: sqlite3.Row) -> Decimal:
    order_payload = json.loads(row["order_payload_json"])
    value = order_payload.get("max_loss")
    if value is None:
        strategy_payload = json.loads(row["strategy_payload_json"])
        value = strategy_payload["estimated_max_loss"]
    return Decimal(str(value))
