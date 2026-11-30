import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

from trader.config import StrategyDefinitionConfig

logger = logging.getLogger(__name__)
from trader.evolution import EvolutionEvent
from trader.migrations import apply_migrations
from trader.models import (
    FootballMarket,
    MarketResolution,
    OrderDraft,
    Outcome,
    ResearchAssessment,
    StrategyCandidate,
)
from trader.strategy_versions import (
    DEFAULT_STRATEGY_DEFINITION,
    DEFAULT_STRATEGY_DEFINITIONS,
    LEGACY_STRATEGY_DEFINITION,
    canonical_parameters,
    decode_strategy_candidate,
    strategy_code_revision,
)

ACTIVE_ORDER_STATUSES = ("live", "delayed", "pending_submit", "unknown_remote")
UNRESOLVED_SUBMISSION_STATUSES = (*ACTIVE_ORDER_STATUSES, "matched")


# Issue #80 R1: strategy columns whose values carry the row's immutable
# semantics; a same-id retry must reproduce all of them exactly.
_STRATEGY_SEMANTIC_COLUMNS = (
    "research_id",
    "market_id",
    "mode",
    "is_baseline",
    "valid_until",
    "payload_json",
    "strategy_definition_id",
    "decision_phase",
    "payload_schema_version",
    "definition_lifecycle",
    "parameters_json",
    "code_revision",
)


@dataclass(frozen=True)
class MarketIdentity:
    event_id: str
    league: str


class DuplicateSubmission(RuntimeError):
    """An order already exists for the requested idempotency key."""


class StorageConflictError(RuntimeError):
    """Issue #80 R1: a deterministic id was re-inserted with different
    content. The message is constructed only from table/column names and
    the colliding id, so it is safe to persist and surface."""

    def __init__(self, message: str):
        self.public_message = message
        super().__init__(message)


class Storage:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row

    @classmethod
    def open(cls, path: Path) -> "Storage":
        from .dbpaths import guard_live_db

        guard_live_db(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA foreign_keys = ON")
        return cls(conn)

    def initialize(
        self,
        definitions: tuple[StrategyDefinitionConfig, ...] = (
            DEFAULT_STRATEGY_DEFINITIONS
        ),
    ) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        self.conn.executescript(schema)
        apply_migrations(self.conn, definitions)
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

    def load_market_identity(self, market_id: str) -> MarketIdentity:
        row = self.conn.execute(
            "SELECT event_id, league FROM markets WHERE market_id = ?",
            (market_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"market {market_id!r} does not exist")
        return MarketIdentity(event_id=row["event_id"], league=row["league"])

    def reserve_submission(self, key: str, strategy_id: str, created_at: str) -> int:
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

    def reserve_and_prepare_submission(
        self,
        key: str,
        strategy_id: str,
        remote_order_id: str,
        draft: OrderDraft,
        created_at: str,
    ) -> int:
        """Issue #127 P0-2: atomic pre-POST local persistence.

        The reserve INSERT and the prepared-order persistence happen in
        ONE transaction. A failure of the prepared write (or a crash at
        any point between them) rolls back the pending_submit row too,
        so no durable half-reserved row can survive to block a later
        retry via ``has_active_submission`` / the idempotency-key
        uniqueness — the retry can re-reserve the same key and the
        remote POST is attempted at most once per successful commit.
        """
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
                # built INSIDE the transaction: a payload failure rolls
                # the reserve INSERT back with everything else
                payload_json = _prepared_order_payload(remote_order_id, draft)
                conn.execute(
                    """
                    UPDATE orders
                    SET status = 'pending_submit', remote_order_id = ?,
                        payload_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        remote_order_id,
                        payload_json,
                        normalized_created_at,
                        int(cursor.lastrowid),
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
                    int(market.rules_verified),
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
        assessment_json = _assessment_json(assessment)
        with self.transaction() as conn:
            # Issue #80: the id is deterministic (run + candidate + T24
            # fingerprint infix), so a re-entry after an interrupted
            # finalize — or a concurrent occurrence racing on the same
            # input fingerprint — re-inserts the identical row. A plain
            # INSERT hit UNIQUE constraint failed: research_runs.id and
            # failed the workflow closed forever; same id ⟹ same inputs,
            # so skipping is safe and idempotent.
            cursor = conn.execute(
                """
                INSERT INTO research_runs(
                    id, market_id, phase, created_at, assessment_json
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    research_id,
                    assessment.market_id,
                    phase,
                    _normalize_timestamp(created_at),
                    assessment_json,
                ),
            )
            if cursor.rowcount == 0:
                # Issue #80 R1: DO NOTHING must not blind-swallow the
                # conflict — the first finalize writes an id without a
                # fingerprint infix, so a retry after a research edit can
                # rebuild the same id with different content and silently
                # split plan vs durable lineage. Verify the persisted row
                # carries exactly this write's semantics (created_at keeps
                # its first-write value); anything else fails closed.
                existing = conn.execute(
                    """
                    SELECT market_id, phase, assessment_json
                    FROM research_runs WHERE id = ?
                    """,
                    (research_id,),
                ).fetchone()
                if (
                    existing is None
                    or existing["market_id"] != assessment.market_id
                    or existing["phase"] != phase
                    or existing["assessment_json"] != assessment_json
                ):
                    raise StorageConflictError(
                        f"research_runs.id={research_id!r} already exists "
                        "with different content "
                        "(market_id/phase/assessment_json)"
                    )

    def save_strategy(
        self,
        strategy_id: str,
        research_id: str,
        candidate: StrategyCandidate,
        valid_until: datetime,
        is_baseline: bool = False,
        *,
        definition: StrategyDefinitionConfig | None = None,
        code_revision: str | None = None,
        market_snapshot_id: int | None = None,
    ) -> None:
        if definition is None:
            definition = (
                DEFAULT_STRATEGY_DEFINITION
                if candidate.max_loss_fraction < Decimal("1")
                else LEGACY_STRATEGY_DEFINITION
            )
        with self.transaction() as conn:
            research = conn.execute(
                """
                SELECT market_id, phase, created_at
                FROM research_runs WHERE id = ?
                """,
                (research_id,),
            ).fetchone()
            if research is None:
                raise LookupError(f"research {research_id!r} does not exist")
            if research["market_id"] != candidate.market_id:
                raise ValueError("strategy market does not match research market")
            registered = conn.execute(
                """
                SELECT id, lifecycle, payload_schema_version, parameters_json
                FROM strategy_definitions
                WHERE strategy_key = ? AND version = ?
                """,
                (definition.key, definition.version),
            ).fetchone()
            if registered is None:
                raise LookupError(
                    f"strategy definition {definition.key}/{definition.version} "
                    "is not registered"
                )
            parameters_json = canonical_parameters(definition.parameters)
            if (
                int(registered["payload_schema_version"])
                != definition.payload_schema_version
                or registered["parameters_json"] != parameters_json
            ):
                raise ValueError("strategy definition does not match registry")
            # R5 (PR #118 P0-4): the caller may pass the FROZEN
            # snapshot id resolved once at finalize start. When given,
            # it is VERIFIED (same market) and used verbatim — the
            # strategy can never be silently bound to a "latest"
            # snapshot it did not actually use. Only when omitted does
            # this fall back to the historical latest-row resolution.
            if market_snapshot_id is not None:
                snapshot = conn.execute(
                    """
                    SELECT id, market_id FROM market_snapshots
                    WHERE id = ?
                    """,
                    (market_snapshot_id,),
                ).fetchone()
                if snapshot is None or snapshot["market_id"] != (
                    candidate.market_id
                ):
                    raise ValueError(
                        "frozen market snapshot "
                        f"{market_snapshot_id} does not exist for market "
                        f"{candidate.market_id}"
                    )
            else:
                snapshot = conn.execute(
                    """
                    SELECT id FROM market_snapshots
                    WHERE market_id = ?
                    ORDER BY captured_at DESC, id DESC LIMIT 1
                    """,
                    (candidate.market_id,),
                ).fetchone()
                if snapshot is None:
                    raise LookupError(
                        "strategy requires a saved market snapshot"
                    )
            # Issue #80: same idempotency rationale as save_research above.
            cursor = conn.execute(
                """
                INSERT INTO strategies(
                    id, research_id, market_id, mode, is_baseline, status,
                    valid_until, payload_json, strategy_definition_id,
                    market_snapshot_id, decision_phase, payload_schema_version,
                    definition_lifecycle, parameters_json, code_revision,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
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
                    registered["id"],
                    snapshot["id"],
                    research["phase"],
                    registered["payload_schema_version"],
                    registered["lifecycle"],
                    parameters_json,
                    code_revision
                    or strategy_code_revision(definition),
                    research["created_at"],
                ),
            )
            if cursor.rowcount == 0:
                # Issue #80 R1: same insert-or-verify contract as
                # save_research. market_snapshot_id (whichever snapshot
                # was latest at attempt time), status (mutable
                # lifecycle) and created_at (first-write value) are
                # deliberately excluded; the remaining semantic fields
                # must match this write exactly or the retry fails
                # closed instead of silently splitting lineage.
                existing = conn.execute(
                    """
                    SELECT research_id, market_id, mode, is_baseline,
                           valid_until, payload_json,
                           strategy_definition_id, decision_phase,
                           payload_schema_version, definition_lifecycle,
                           parameters_json, code_revision,
                           market_snapshot_id
                    FROM strategies WHERE id = ?
                    """,
                    (strategy_id,),
                ).fetchone()
                mismatched = [
                    column
                    for column, value in zip(
                        _STRATEGY_SEMANTIC_COLUMNS,
                        (
                            research_id,
                            candidate.market_id,
                            candidate.mode.value,
                            int(is_baseline),
                            _normalize_timestamp(valid_until),
                            candidate.model_dump_json(),
                            registered["id"],
                            research["phase"],
                            registered["payload_schema_version"],
                            registered["lifecycle"],
                            parameters_json,
                            code_revision
                            or strategy_code_revision(definition),
                        ),
                    )
                    if existing is None or existing[column] != value
                ]
                if mismatched:
                    raise StorageConflictError(
                        f"strategies.id={strategy_id!r} already exists "
                        f"with different content ({', '.join(mismatched)})"
                    )
                # R7 (PR #118, item 5 / P1-1): an EXPLICITLY passed
                # frozen snapshot id is immutable lineage — a same-id
                # retry binding a DIFFERENT frozen snapshot must fail
                # closed instead of silently reusing the old row.
                # (The legacy latest-resolution path keeps its
                # historical re-binding semantics.)
                if (
                    market_snapshot_id is not None
                    and existing is not None
                    and existing["market_snapshot_id"] != market_snapshot_id
                ):
                    raise StorageConflictError(
                        f"strategies.id={strategy_id!r} already exists "
                        f"bound to frozen snapshot "
                        f"{existing['market_snapshot_id']} (retry passed "
                        f"{market_snapshot_id}): frozen snapshot identity "
                        "is immutable lineage"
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

    def mark_order_prepared(
        self,
        local_id: int,
        remote_order_id: str,
        draft: OrderDraft,
        updated_at: str,
    ) -> None:
        self.update_order(
            local_id,
            status="pending_submit",
            remote_order_id=remote_order_id,
            payload_json=_prepared_order_payload(remote_order_id, draft),
            updated_at=_parse_timestamp(updated_at),
        )

    def load_executable_strategy(self, strategy_id: str):
        row = self.conn.execute(
            """
            SELECT
                strategies.*,
                strategy_definitions.strategy_key,
                strategy_definitions.version AS strategy_version,
                strategy_definitions.lifecycle AS current_definition_lifecycle,
                markets.rules_verified,
                markets.event_id,
                markets.league,
                markets.market_id AS market_id
            FROM strategies
            JOIN strategy_definitions
              ON strategy_definitions.id = strategies.strategy_definition_id
            JOIN markets ON markets.market_id = strategies.market_id
            WHERE strategies.id = ?
            """,
            (strategy_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"strategy {strategy_id} does not exist")
        candidate = decode_strategy_candidate(
            row["payload_json"], int(row["payload_schema_version"])
        )
        valid_until = _parse_timestamp(row["valid_until"])
        draft = OrderDraft(
            strategy_id=strategy_id,
            token_id=candidate.instrument_token_id,
            side=candidate.side,
            price=candidate.limit_price,
            size=(candidate.estimated_max_loss / candidate.limit_price).quantize(
                Decimal("0.01")
            ),
            max_loss=candidate.estimated_max_loss,
            expires_at=valid_until,
        )
        strategy = SimpleNamespace(
            id=strategy_id,
            research_id=row["research_id"],
            market_snapshot_id=row["market_snapshot_id"],
            instrument_token_id=candidate.instrument_token_id,
            market_id=row["market_id"],
            event_id=row["event_id"],
            league=row["league"],
            status="ready" if row["status"] == "candidate" else row["status"],
            valid_until=valid_until,
            rules_verified=bool(row["rules_verified"]),
            mode=candidate.mode.value,
            covered_outcomes=candidate.covered_outcomes,
            strategy_key=row["strategy_key"],
            strategy_version=row["strategy_version"],
            max_loss_fraction=candidate.max_loss_fraction,
            risk_budget_multiplier=candidate.risk_budget_multiplier,
            definition_lifecycle=row["definition_lifecycle"],
            current_definition_lifecycle=row["current_definition_lifecycle"],
        )
        return strategy, draft

    def local_order_id_for_remote_order(self, remote_order_id: str) -> int:
        row = self.conn.execute(
            "SELECT id FROM orders WHERE remote_order_id = ?",
            (remote_order_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"remote order {remote_order_id!r} does not exist")
        return int(row["id"])

    def latest_snapshot_at(self, market_id: str) -> datetime:
        row = self.conn.execute(
            """
            SELECT captured_at FROM market_snapshots
            WHERE market_id = ?
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """,
            (market_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"market {market_id} has no snapshots")
        return _parse_timestamp(row["captured_at"])

    def latest_market_snapshot(
        self, market_id: str
    ) -> tuple[int, datetime, FootballMarket]:
        """R4 (PR #118 P1-1): the EXACT latest persisted snapshot row.

        Returns ``(snapshot_id, captured_at, FootballMarket)`` — the
        quote values, the timestamp AND the durable row identity come
        from the SAME persisted market snapshot. Rebuilding a market
        from manifest quotes and relabeling it with this timestamp (a
        quote-from-A / ts-from-B splice) is structurally impossible
        through this API.
        """
        row = self.conn.execute(
            """
            SELECT id, captured_at, payload_json FROM market_snapshots
            WHERE market_id = ?
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """,
            (market_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"market {market_id} has no snapshots")
        market = FootballMarket.model_validate_json(row["payload_json"])
        return int(row["id"]), _parse_timestamp(row["captured_at"]), market

    def market_snapshot_by_id(
        self, snapshot_id: int
    ) -> tuple[int, datetime, FootballMarket]:
        """R7 (PR #118, finalize crash recovery): the EXACT persisted
        snapshot row by durable id.

        Mirrors ``latest_market_snapshot`` but resolves by identity —
        the recovery path for a crashed dual-paper finalize reloads
        the ORIGINALLY frozen snapshot (quotes + timestamp + id from
        ONE row) instead of re-resolving "latest".
        """
        row = self.conn.execute(
            """
            SELECT id, captured_at, payload_json FROM market_snapshots
            WHERE id = ?
            """,
            (snapshot_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"market snapshot {snapshot_id} not found")
        market = FootballMarket.model_validate_json(row["payload_json"])
        return int(row["id"]), _parse_timestamp(row["captured_at"]), market

    def has_active_submission(self, strategy_id: str) -> bool:
        placeholders = ",".join("?" for _ in UNRESOLVED_SUBMISSION_STATUSES)
        row = self.conn.execute(
            f"""
            SELECT 1 FROM orders
            WHERE strategy_id = ? AND status IN ({placeholders})
            LIMIT 1
            """,
            (strategy_id, *UNRESOLVED_SUBMISSION_STATUSES),
        ).fetchone()
        return row is not None

    def has_open_order_for_market(self, market_id: str) -> bool:
        placeholders = ",".join("?" for _ in ACTIVE_ORDER_STATUSES)
        row = self.conn.execute(
            f"""
            SELECT 1
            FROM orders
            JOIN strategies ON strategies.id = orders.strategy_id
            WHERE strategies.market_id = ?
              AND orders.status IN ({placeholders})
            LIMIT 1
            """,
            (market_id, *ACTIVE_ORDER_STATUSES),
        ).fetchone()
        return row is not None

    def supersede_strategies(
        self, market_id: str, keep_ids: tuple[str, ...]
    ) -> None:
        if not keep_ids:
            raise ValueError("keep_ids must not be empty")
        placeholders = ",".join("?" for _ in keep_ids)
        with self.transaction() as conn:
            conn.execute(
                f"""
                UPDATE strategies
                SET status = 'superseded'
                WHERE market_id = ? AND id NOT IN ({placeholders})
                  AND status IN ('candidate', 'ready')
                """,
                (market_id, *keep_ids),
            )

    def latest_ready_strategy_id(self, mode: str) -> str:
        row = self.conn.execute(
            """
            SELECT id FROM strategies
            WHERE mode = ? AND status IN ('candidate', 'ready')
            ORDER BY valid_until DESC, id DESC
            LIMIT 1
            """,
            (mode,),
        ).fetchone()
        if row is None:
            raise LookupError(f"no ready strategy for mode {mode!r}")
        return str(row["id"])

    def mark_order_submitted(self, local_id: int, remote, updated_at: str) -> None:
        self.update_order(
            local_id,
            status=remote.status,
            remote_order_id=remote.order_id,
            payload_json=json.dumps(remote.raw),
            updated_at=_parse_timestamp(updated_at),
        )

    def mark_order_failed(self, local_id: int, message: str, updated_at: str) -> None:
        self.update_order(
            local_id,
            status="failed",
            remote_order_id=None,
            payload_json=json.dumps({"error": message}),
            updated_at=_parse_timestamp(updated_at),
        )

    def tracked_orders(self) -> tuple[dict[str, Any], ...]:
        """Remote-reconcilable tracked orders (with payload for identity checks).

        Issue #92: paper orders (``remote_order_id LIKE 'paper-%'``) are
        filtered at the consumer boundary
        (``ExecutionService._reconcile_project_orders``), NOT here — the
        consumer must see every tracked row so it can audit a paper-
        prefixed order whose payload contradicts paper identity
        (``paper_order_identity_mismatch``) instead of silently dropping
        it from reconciliation.
        """
        rows = self.conn.execute(
            """
            SELECT orders.id, orders.strategy_id, orders.remote_order_id,
                   orders.status, orders.payload_json
            FROM orders
            LEFT JOIN strategy_results
              ON strategy_results.strategy_id = orders.strategy_id
            WHERE orders.remote_order_id IS NOT NULL
              AND strategy_results.strategy_id IS NULL
            ORDER BY orders.id
            """
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def local_order_remote_ids(self) -> set[str]:
        """All remote order ids ever submitted by this system.

        Includes settled, cancelled, and failed orders - any trade whose
        taker or maker order id appears here originated from a local order,
        so it must not be re-recorded as an external platform trade.
        """
        rows = self.conn.execute(
            "SELECT remote_order_id FROM orders WHERE remote_order_id IS NOT NULL"
        ).fetchall()
        return {str(row[0]) for row in rows if row[0]}

    def record_audit(
        self, kind: str, payload: dict[str, Any], created_at: datetime
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO audit_events(created_at, kind, payload_json)
                VALUES (?, ?, ?)
                """,
                (
                    _normalize_timestamp(created_at),
                    kind,
                    json.dumps(_json_ready(payload)),
                ),
            )

    def record_evolution_event(
        self, event: EvolutionEvent, created_at: datetime
    ) -> None:
        """Issue #104: persist one evolution proposal/decision row.

        Append-only lineage ledger. Rejected proposals are REQUIRED to
        be persisted too (negative results are first-class); the
        :class:`trader.evolution.EvolutionEvent` constructor enforces a
        ``rejection_reason`` for ``accepted=False`` so the DB can never
        hold an unexplained rejection.
        """
        with self.transaction() as conn:
            row = event.to_row()
            row["created_at"] = _normalize_timestamp(created_at)
            conn.execute(
                """
                INSERT INTO evolution_events(
                    parent_revision, child_revision, mutation_description,
                    proposer_trace_id, fitness_before, fitness_after,
                    accepted, rejection_reason, variant_content_key,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(row.values()),
            )

    def evolution_event_count(self) -> int:
        """Row count of the evolution lineage ledger (tests/diagnostics)."""
        return int(self.scalar("SELECT COUNT(*) FROM evolution_events"))

    def fetch_evolution_events(
        self, *, accepted: bool | None = None
    ) -> tuple[dict[str, Any], ...]:
        """Read the evolution lineage ledger (id order).

        Issue #107 consumer side: lineage-chain reconstruction and
        rejection-history dedup.  ``accepted`` optionally filters on
        the decision flag.
        """
        sql = "SELECT * FROM evolution_events"
        params: tuple[Any, ...] = ()
        if accepted is not None:
            sql += " WHERE accepted = ?"
            params = (int(accepted),)
        sql += " ORDER BY id"
        rows = self.conn.execute(sql, params).fetchall()
        return tuple(dict(row) for row in rows)

    def latest_rejected_evolution_event_by_content_key(
        self, variant_content_key: str
    ) -> dict[str, Any] | None:
        """Latest rejected event with this content key (SQL pushdown).

        PR #180 review P2-4: rejection-history dedup lookup keyed on
        the mutation's *content* (parent_revision + variant hash) via
        an indexed partial index, instead of fetching every rejected
        row and string-comparing descriptions in Python.
        """
        row = self.conn.execute(
            """
            SELECT * FROM evolution_events
            WHERE accepted = 0 AND variant_content_key = ?
            ORDER BY id DESC LIMIT 1
            """,
            (variant_content_key,),
        ).fetchone()
        return dict(row) if row else None


    def unresolved_markets(
        self, market_id: str | None = None
    ) -> tuple[dict[str, Any], ...]:
        clauses = ["market_resolutions.market_id IS NULL"]
        params: list[Any] = []
        if market_id is not None:
            clauses.append("markets.market_id = ?")
            params.append(market_id)
        rows = self.conn.execute(
            f"""
            SELECT DISTINCT markets.market_id, markets.event_id, markets.league
            FROM markets
            JOIN strategies ON strategies.market_id = markets.market_id
            LEFT JOIN market_resolutions
              ON market_resolutions.market_id = markets.market_id
            WHERE {' AND '.join(clauses)}
            ORDER BY markets.starts_at, markets.market_id
            """,
            tuple(params),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def unresolved_v1s_markets(
        self, market_id: str | None = None
    ) -> tuple[dict[str, Any], ...]:
        """Issue #600: unresolved markets carrying a v1s sample row.

        The v1s shadow arm is prediction-only (no strategies rows), so
        the strategies JOIN in :meth:`unresolved_markets` never selects
        its markets. This derives the v1s market set from the run-local
        v1s-samples.jsonl ledgers (the authoritative sample source) and
        returns those still missing a resolution.
        """
        runs_dir = Path(getattr(self, "runs_root", "runs"))
        v1s_ids: set[str] = set()
        for f in runs_dir.glob("*/v1s-samples.jsonl"):
            try:
                lines = f.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                if not line.strip():
                    continue
                try:
                    j = json.loads(line)
                except json.JSONDecodeError:
                    continue
                mid = str(j.get("market_id") or "")
                if mid:
                    v1s_ids.add(mid)
        if not v1s_ids:
            return tuple()
        if market_id is not None:
            v1s_ids &= {market_id}
        if not v1s_ids:
            return tuple()
        ph = ",".join("?" for _ in v1s_ids)
        rows = self.conn.execute(
            f"""
            SELECT markets.market_id, markets.event_id, markets.league
            FROM markets
            LEFT JOIN market_resolutions
              ON market_resolutions.market_id = markets.market_id
            WHERE markets.market_id IN ({ph})
              AND market_resolutions.market_id IS NULL
            ORDER BY markets.market_id
            """,
            tuple(sorted(v1s_ids)),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def save_market_resolution(
        self, resolution: MarketResolution, source: str = "gamma"
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO market_resolutions(
                    market_id, resolved_at, winning_outcome, source, payload_json
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(market_id) DO UPDATE SET
                    resolved_at = excluded.resolved_at,
                    winning_outcome = excluded.winning_outcome,
                    source = excluded.source,
                    payload_json = excluded.payload_json
                """,
                (
                    resolution.market_id,
                    _normalize_timestamp(resolution.resolved_at),
                    resolution.winning_outcome.value,
                    source,
                    json.dumps(_json_ready(resolution.source_payload)),
                ),
            )

    def strategies_for_market(
        self, market_id: str
    ) -> tuple[dict[str, Any], ...]:
        """Issue #82 canonical settlement write-set: the last lineage of
        every (phase, definition, mode) group for this market, plus any
        strategy that still needs cash attribution (confirmed fills or an
        executed/fee-incomplete result) even when superseded. Superseded
        T24 evaluations are NOT excluded — dedup is by lineage, not by
        status."""
        from trader.performance_query import settlement_strategy_rows

        return settlement_strategy_rows(self.conn, market_id)

    def confirmed_fills_for_strategy(
        self, strategy_id: str
    ) -> tuple[dict[str, Any], ...]:
        rows = self.conn.execute(
            """
            SELECT order_fills.*
            FROM order_fills
            JOIN orders ON orders.id = order_fills.order_id
            WHERE orders.strategy_id = ? AND order_fills.status = 'confirmed'
            ORDER BY order_fills.matched_at, order_fills.id
            """,
            (strategy_id,),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def strategy_has_paper_order(self, strategy_id: str) -> bool:
        """Issue #110 hardening C1: canonical paper-order detection
        (issue #92 ``paper-`` remote-id identity) for settlement
        scoping — a paper book settles into the PAPER scope, never a
        real-cash 'executed'/'fee_incomplete' status."""
        from trader.execution import PAPER_ORDER_ID_PREFIX

        row = self.conn.execute(
            "SELECT 1 FROM orders WHERE strategy_id = ?"
            " AND remote_order_id LIKE ? LIMIT 1",
            (strategy_id, PAPER_ORDER_ID_PREFIX + "%"),
        ).fetchone()
        return row is not None

    def save_strategy_result(self, result: dict[str, Any]) -> None:
        values = {
            key: None if value is None else str(value)
            for key, value in result.items()
            if key
            in {
                "executed_shares",
                "executed_cost",
                "fee_amount",
                "payout",
                "realized_pnl",
            }
        }
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO strategy_results(
                    strategy_id, market_id, resolved_at, winning_outcome,
                    decision_hit, decision_return_per_share, execution_status,
                    executed_shares, executed_cost, fee_amount, payout,
                    realized_pnl, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(strategy_id) DO UPDATE SET
                    market_id = excluded.market_id,
                    resolved_at = excluded.resolved_at,
                    winning_outcome = excluded.winning_outcome,
                    decision_hit = excluded.decision_hit,
                    decision_return_per_share = excluded.decision_return_per_share,
                    execution_status = excluded.execution_status,
                    executed_shares = excluded.executed_shares,
                    executed_cost = excluded.executed_cost,
                    fee_amount = excluded.fee_amount,
                    payout = excluded.payout,
                    realized_pnl = excluded.realized_pnl,
                    payload_json = excluded.payload_json
                """,
                (
                    result["strategy_id"],
                    result["market_id"],
                    _normalize_timestamp(result["resolved_at"]),
                    str(result["winning_outcome"]),
                    int(bool(result["decision_hit"])),
                    str(result["decision_return_per_share"]),
                    str(result["execution_status"]),
                    values.get("executed_shares"),
                    values.get("executed_cost"),
                    values.get("fee_amount"),
                    values.get("payout"),
                    values.get("realized_pnl"),
                    json.dumps(_json_ready(result["payload"])),
                ),
            )

    def sync_remote_state(
        self, open_orders, trades, positions, now: datetime, account=None
    ) -> dict:
        account_payload = _json_ready(account) if account is not None else None
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO position_snapshots(captured_at, payload_json)
                VALUES (?, ?)
                """,
                (
                    _normalize_timestamp(now),
                    json.dumps(
                        {
                            "open_orders": open_orders,
                            "trades": trades,
                            "positions": positions,
                            "account": account_payload,
                        }
                    ),
                ),
            )
            if account_payload is not None:
                for activity in account_payload.get("activities", []):
                    self._upsert_account_activity(conn, activity, now)
                conn.execute(
                    """
                    INSERT INTO account_snapshots(
                        captured_at, cash, position_value, equity, open_risk
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        _normalize_timestamp(now),
                        account_payload["cash"],
                        account_payload["position_value"],
                        account_payload["equity"],
                        account_payload.get("open_risk", "0"),
                    ),
                )
        result = {
            "open": len(open_orders),
            "trades": len(trades),
            "positions": len(positions),
        }
        if account_payload is not None:
            result.update(
                {
                    "cash": account_payload["cash"],
                    "position_value": account_payload["position_value"],
                    "equity": account_payload["equity"],
                }
            )
        return result

    def _upsert_account_activity(
        self,
        conn: sqlite3.Connection,
        activity: dict[str, Any],
        observed_at: datetime,
    ) -> None:
        if conn is not self.conn or not conn.in_transaction:
            raise RuntimeError("an active storage transaction is required")
        payload = _json_ready(activity)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        timestamp = activity.get("timestamp") or activity.get("occurred_at")
        if timestamp is None:
            raise ValueError("account activity timestamp is required")
        conn.execute(
            """
            INSERT INTO account_activities(
                fingerprint, occurred_at, activity_type, condition_id,
                asset_id, side, size, usdc_size, transaction_hash,
                observed_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(fingerprint) DO UPDATE SET
                observed_at = excluded.observed_at,
                payload_json = excluded.payload_json
            """,
            (
                fingerprint,
                _normalize_timestamp(str(timestamp)),
                str(activity.get("type") or "UNKNOWN").upper(),
                _optional_text(
                    activity.get("conditionId")
                    or activity.get("condition_id")
                ),
                _optional_text(activity.get("asset") or activity.get("asset_id")),
                _optional_text(activity.get("side")),
                str(activity.get("size") or "0"),
                str(activity.get("usdcSize") or activity.get("usdc_size") or "0"),
                _optional_text(
                    activity.get("transactionHash")
                    or activity.get("transaction_hash")
                ),
                _normalize_timestamp(observed_at),
                canonical,
            ),
        )

    def save_token_reconciliation(
        self, result: dict[str, Any], captured_at: datetime
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO token_reconciliations(
                    captured_at, condition_id, token_id, project_shares,
                    external_shares, remote_shares, expected_payout,
                    observed_redemption, status, evidence_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _normalize_timestamp(captured_at),
                    str(result["condition_id"]),
                    str(result["token_id"]),
                    str(result["project_shares"]),
                    str(result["external_shares"]),
                    str(result["remote_shares"]),
                    None
                    if result.get("expected_payout") is None
                    else str(result["expected_payout"]),
                    str(result["observed_redemption"]),
                    str(result["status"]),
                    json.dumps(_json_ready(result.get("evidence", {}))),
                ),
            )

    def latest_token_reconciliations(self) -> tuple[dict[str, Any], ...]:
        rows = self.conn.execute(
            """
            SELECT token_reconciliations.*
            FROM token_reconciliations
            JOIN (
                SELECT condition_id, token_id, MAX(id) AS max_id
                FROM token_reconciliations
                GROUP BY condition_id, token_id
            ) latest ON latest.max_id = token_reconciliations.id
            ORDER BY token_reconciliations.captured_at DESC,
                     token_reconciliations.condition_id,
                     token_reconciliations.token_id
            """
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def upsert_order_fill(
        self,
        order_id: int,
        fill: dict[str, Any],
        updated_at: datetime,
    ) -> None:
        with self.transaction() as conn:
            self.upsert_order_fill_in_transaction(
                conn, order_id, fill, updated_at
            )

    def upsert_order_fill_in_transaction(
        self,
        conn: sqlite3.Connection,
        order_id: int,
        fill: dict[str, Any],
        updated_at: datetime,
    ) -> None:
        if conn is not self.conn or not conn.in_transaction:
            raise RuntimeError("an active storage transaction is required")
        conn.execute(
            """
            INSERT INTO order_fills(
                remote_trade_id, order_id, status, matched_at, token_id,
                side, price, size, liquidity_role, fee_rate, fee_amount,
                updated_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(remote_trade_id, order_id) DO UPDATE SET
                status = excluded.status,
                matched_at = excluded.matched_at,
                token_id = excluded.token_id,
                side = excluded.side,
                price = excluded.price,
                size = excluded.size,
                liquidity_role = excluded.liquidity_role,
                fee_rate = excluded.fee_rate,
                fee_amount = excluded.fee_amount,
                updated_at = excluded.updated_at,
                payload_json = excluded.payload_json
            """,
            (
                str(fill["remote_trade_id"]),
                order_id,
                str(fill["status"]),
                _normalize_timestamp(str(fill["matched_at"])),
                str(fill["token_id"]),
                str(fill["side"]),
                str(fill["price"]),
                str(fill["size"]),
                str(fill["liquidity_role"]),
                None if fill.get("fee_rate") is None else str(fill["fee_rate"]),
                None
                if fill.get("fee_amount") is None
                else str(fill["fee_amount"]),
                _normalize_timestamp(updated_at),
                json.dumps(_json_ready(fill["raw"])),
            ),
        )

    def upsert_external_fill(
        self,
        fill: dict[str, Any],
        updated_at: datetime,
    ) -> None:
        with self.transaction() as conn:
            self.upsert_external_fill_in_transaction(conn, fill, updated_at)

    def upsert_external_fill_in_transaction(
        self,
        conn: sqlite3.Connection,
        fill: dict[str, Any],
        updated_at: datetime,
    ) -> None:
        if conn is not self.conn or not conn.in_transaction:
            raise RuntimeError("an active storage transaction is required")
        if conn is not self.conn or not conn.in_transaction:
            raise RuntimeError("an active storage transaction is required")
        conn.execute(
            """
            INSERT INTO external_fills(
                remote_trade_id, status, matched_at, token_id,
                side, price, size, liquidity_role, fee_rate, fee_amount,
                updated_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(remote_trade_id) DO UPDATE SET
                status = excluded.status,
                matched_at = excluded.matched_at,
                token_id = excluded.token_id,
                side = excluded.side,
                price = excluded.price,
                size = excluded.size,
                liquidity_role = excluded.liquidity_role,
                fee_rate = excluded.fee_rate,
                fee_amount = excluded.fee_amount,
                updated_at = excluded.updated_at,
                payload_json = excluded.payload_json
            """,
            (
                str(fill["remote_trade_id"]),
                str(fill["status"]),
                _normalize_timestamp(str(fill["matched_at"])),
                str(fill["token_id"]),
                str(fill["side"]),
                str(fill["price"]),
                str(fill["size"]),
                str(fill["liquidity_role"]),
                None if fill.get("fee_rate") is None else str(fill["fee_rate"]),
                None
                if fill.get("fee_amount") is None
                else str(fill["fee_amount"]),
                _normalize_timestamp(updated_at),
                json.dumps(_json_ready(fill["raw"])),
            ),
        )

    def external_fill_count(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM external_fills"
        ).fetchone()
        return int(row[0]) if row else 0

    def external_fills(
        self, limit: int = 100
    ) -> tuple[dict[str, Any], ...]:
        rows = self.conn.execute(
            """
            SELECT remote_trade_id, status, matched_at, token_id, side,
                   price, size, liquidity_role, fee_rate, fee_amount,
                   updated_at, payload_json
            FROM external_fills
            ORDER BY matched_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def latest_account_snapshot(self) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT * FROM account_snapshots
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """
        ).fetchone()

    def latest_remote_account_state(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT payload_json FROM position_snapshots
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload_json"])
        account = payload.get("account")
        return account if isinstance(account, dict) else None

    # ------------------------------------------------------------------
    # Issue #110 R2 (PR #118 P0-3): canonical v2 paper commitments.
    # The v2 paper pipeline MUST land its risk commitment in the SAME
    # canonical orders JOIN strategies tables the risk authority
    # (trader.risk_v2) reads — a single risk SSOT. The strategy-v2
    # ledgers.db stays as an analysis projection only. R4: rows carry
    # the REGISTERED ImplementationGeneration (EDGE_SIZED_V2) in their
    # payload; deterministic ids use the generation-scoped prefix
    # (no magic ``v2:`` prefix).
    # ------------------------------------------------------------------

    def record_v2_paper_commitment(
        self,
        *,
        market: Any,
        research_payload_json: str,
        market_id: str,
        research_run_id: str,
        lineage_key: str,
        decision_ts: datetime,
        snapshot_ts: datetime,
        outcome: str,
        size: Decimal,
        entry_cost: Decimal,
        net_edge: Decimal,
        max_loss: Decimal,
        fill_price: Decimal | None = None,
        fee: Decimal | None = None,
        snapshot_id: int | None = None,
        research_lineage_id: str | None = None,
    ) -> None:
        """Insert-or-verify the canonical v2 paper risk commitment.

        Writes markets/market_snapshots (the saved market snapshot the
        decision used), a v2 research_runs row, a strategies row and a
        paper ``matched`` order whose payload carries ``max_loss`` —
        exactly the surface ``risk_v2.daily_originated_risk`` /
        ``per_market_originated_risk`` (generation-scoped, R4) read.
        R4: identity comes from the REGISTERED ImplementationGeneration
        (EDGE_SIZED_V2) — never a ``v2:`` string prefix or a magic
        integer. Same deterministic ids must reproduce the same
        content or the retry fails closed (issue #80 R1 contract).
        """
        from trader.strategy_versions import (
            EDGE_SIZED_V2_ID_PREFIX,
            ImplementationGeneration,
        )

        generation = ImplementationGeneration.EDGE_SIZED_V2.value
        payload_json = market.model_copy(
            update={"kickoff_at": _utc_datetime(market.kickoff_at)}
        ).model_dump_json()
        # R5 (PR #118 P0-4): the caller passes the FROZEN snapshot id
        # resolved once at finalize start. It is VERIFIED (same
        # market + captured_at) and used verbatim — never inserted
        # again, never re-resolved as "latest". The fallback
        # (id not given) keeps the historical find-or-insert by exact
        # content for non-finalize callers.
        if snapshot_id is not None:
            row = self.conn.execute(
                """
                SELECT id, market_id, captured_at FROM market_snapshots
                WHERE id = ?
                """,
                (snapshot_id,),
            ).fetchone()
            if row is None or row["market_id"] != market_id or (
                row["captured_at"] != _normalize_timestamp(snapshot_ts)
            ):
                raise ValueError(
                    f"frozen market snapshot {snapshot_id} does not "
                    f"match market {market_id} at "
                    f"{_normalize_timestamp(snapshot_ts)}"
                )
        else:
            existing = self.conn.execute(
                """
                SELECT id FROM market_snapshots
                WHERE market_id = ? AND captured_at = ? AND payload_json = ?
                ORDER BY id LIMIT 1
                """,
                (market_id, _normalize_timestamp(snapshot_ts), payload_json),
            ).fetchone()
            if existing is not None:
                snapshot_id = int(existing["id"])
            else:
                snapshot_id = self.save_market_snapshot(
                    market, captured_at=snapshot_ts
                )
        research_id = f"{EDGE_SIZED_V2_ID_PREFIX}{research_run_id}:{market_id}"
        strategy_id = f"{EDGE_SIZED_V2_ID_PREFIX}{lineage_key}"
        order_key = f"{EDGE_SIZED_V2_ID_PREFIX}{lineage_key}"
        strategy_payload = json.dumps(
            {
                "generation": generation,
                "lineage_key": lineage_key,
                "market_id": market_id,
                "outcome": outcome,
                "size": str(size),
                "entry_cost": str(entry_cost),
                "net_edge": str(net_edge),
                "max_loss": str(max_loss),
                # R7 (item 5): shared research lineage + frozen
                # snapshot identity (reverse-lookup from any record).
                "research_lineage_id": research_lineage_id,
                "market_snapshot_id": snapshot_id,
            },
            sort_keys=True,
        )
        # R5 (PR #118 P0-1): the v2 paper order carries the CANONICAL
        # paper identity (issue #92): status PAPER, ``paper-`` remote
        # id, ``paper_trading`` payload flag — the same SSOT the v1
        # paper path uses — plus the registered generation and the
        # deterministic fill/fee the shared adapter computes.
        from trader.paper_execution import (
            PAPER_FILL_RULE,
            paper_fill_quote,
        )

        token_id, canonical_fill_price = paper_fill_quote(
            market, Outcome(outcome)
        )
        if fill_price is None:
            fill_price = canonical_fill_price
        remote_order_id = (
            f"paper-{strategy_id}-{int(decision_ts.timestamp())}"
        )
        order_payload = json.dumps(
            {
                "generation": generation,
                "lineage_key": lineage_key,
                "paper_trading": True,
                "execution": "paper",
                "fill_rule": PAPER_FILL_RULE,
                "fee_model": "platform_fee",
                "token_id": token_id,
                "outcome": outcome,
                "size": str(size),
                "max_loss": str(max_loss),
                "fill_price": (
                    None if fill_price is None else str(fill_price)
                ),
                "fee": None if fee is None else str(fee),
                # R7 (item 5): shared research lineage + frozen
                # snapshot identity (reverse-lookup from any record).
                "research_lineage_id": research_lineage_id,
                "market_snapshot_id": snapshot_id,
            },
            sort_keys=True,
        )
        # R5 (PR #118 P1-1): bind the REGISTERED canonical strategy
        # definition identity (registry row, lifecycle, code revision,
        # parameters, payload schema version) — the same identity
        # contract save_strategy enforces; strategies.mode keeps its
        # historical risk-mode semantics (paper is lifecycle/execution,
        # carried by the definition lifecycle + payload).
        from trader.strategy_versions import EDGE_SIZED_V2_DEFINITION

        registered = self.conn.execute(
            """
            SELECT id, lifecycle, payload_schema_version, parameters_json,
                   code_revision
            FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (
                EDGE_SIZED_V2_DEFINITION.key,
                EDGE_SIZED_V2_DEFINITION.version,
            ),
        ).fetchone()
        if registered is None:
            raise LookupError(
                "EDGE_SIZED_V2 strategy definition is not registered"
            )
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO research_runs(
                    id, market_id, phase, created_at, assessment_json
                ) VALUES (?, ?, 'T24', ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    research_id,
                    market_id,
                    _normalize_timestamp(decision_ts),
                    research_payload_json,
                ),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    "SELECT market_id, phase, assessment_json"
                    " FROM research_runs WHERE id = ?",
                    (research_id,),
                ).fetchone()
                if (
                    existing is None
                    or existing["market_id"] != market_id
                    or existing["phase"] != "T24"
                    or existing["assessment_json"] != research_payload_json
                ):
                    raise StorageConflictError(
                        f"research_runs.id={research_id!r} already exists "
                        "with different content (v2 commitment)"
                    )
            cursor = conn.execute(
                """
                INSERT INTO strategies(
                    id, research_id, market_id, mode, is_baseline, status,
                    valid_until, payload_json, strategy_definition_id,
                    market_snapshot_id, decision_phase,
                    payload_schema_version, definition_lifecycle,
                    parameters_json, code_revision, created_at
                ) VALUES (?, ?, ?, 'conservative', 0, 'candidate', ?, ?, ?,
                          ?, 'T24', ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    strategy_id,
                    research_id,
                    market_id,
                    _normalize_timestamp(market.kickoff_at),
                    strategy_payload,
                    registered["id"],
                    snapshot_id,
                    int(registered["payload_schema_version"]),
                    registered["lifecycle"],
                    registered["parameters_json"],
                    registered["code_revision"],
                    _normalize_timestamp(decision_ts),
                ),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    """
                    SELECT market_id, mode, payload_json,
                           strategy_definition_id
                    FROM strategies WHERE id = ?
                    """,
                    (strategy_id,),
                ).fetchone()
                if (
                    existing is None
                    or existing["market_id"] != market_id
                    or existing["mode"] != "conservative"
                    or existing["payload_json"] != strategy_payload
                    or existing["strategy_definition_id"]
                    != registered["id"]
                ):
                    raise StorageConflictError(
                        f"strategies.id={strategy_id!r} already exists "
                        "with different content (v2 commitment)"
                    )
            cursor = conn.execute(
                """
                INSERT INTO orders(
                    idempotency_key, strategy_id, status, remote_order_id,
                    created_at, updated_at, payload_json
                ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?)
                ON CONFLICT(idempotency_key) DO NOTHING
                """,
                (
                    order_key,
                    strategy_id,
                    remote_order_id,
                    _normalize_timestamp(decision_ts),
                    _normalize_timestamp(decision_ts),
                    order_payload,
                ),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    "SELECT strategy_id, status, payload_json,"
                    " remote_order_id"
                    " FROM orders WHERE idempotency_key = ?",
                    (order_key,),
                ).fetchone()
                if (
                    existing is None
                    or existing["strategy_id"] != strategy_id
                    or existing["status"] != "PAPER"
                    or existing["payload_json"] != order_payload
                ):
                    raise StorageConflictError(
                        f"orders.idempotency_key={order_key!r} already "
                        "exists with different content (v2 commitment)"
                    )
                # R7 (PR #118, item 4): fill-layer exactly-once. The
                # retry REUSES the persisted remote order identity —
                # a NEW decision_ts must never mint a second remote
                # order id (and with it a second remote_trade_id that
                # could double the fill and the P&L).
                remote_order_id = existing["remote_order_id"]
            # R7 (PR #118, item 4): insert-or-verify the CONFIRMED
            # canonical paper fill — exactly one deterministic fill
            # per order; drifted price/size/fee fails closed.
            order_row = conn.execute(
                "SELECT id FROM orders WHERE idempotency_key = ?",
                (order_key,),
            ).fetchone()
            fill_trade_id = f"{remote_order_id}:fill:0"
            prior_fill = conn.execute(
                """
                SELECT price, size, fee_amount FROM order_fills
                WHERE order_id = ? AND remote_trade_id = ?
                """,
                (int(order_row["id"]), fill_trade_id),
            ).fetchone()
            if prior_fill is not None and (
                Decimal(str(prior_fill["price"])) != Decimal(str(fill_price))
                or Decimal(str(prior_fill["size"])) != size
                or Decimal(str(prior_fill["fee_amount"] or "0"))
                != Decimal(str(fee if fee is not None else "0"))
            ):
                raise StorageConflictError(
                    f"order_fills for order {order_row['id']} conflict "
                    "with the deterministic paper fill (v2 commitment "
                    "exactly-once retry)"
                )
            if prior_fill is None:
                conn.execute(
                    """
                    INSERT INTO order_fills(
                        remote_trade_id, order_id, status, matched_at, token_id,
                        side, price, size, liquidity_role, fee_rate,
                        fee_amount, updated_at, payload_json
                    ) VALUES (?, ?, 'confirmed', ?, ?, 'BUY', ?, ?, 'taker',
                              NULL, ?, ?, ?)
                    ON CONFLICT(remote_trade_id, order_id) DO NOTHING
                    """,
                    (
                        fill_trade_id,
                        int(order_row["id"]),
                        _normalize_timestamp(decision_ts),
                        token_id,
                        str(fill_price),
                        str(size),
                        str(fee if fee is not None else "0"),
                        _normalize_timestamp(decision_ts),
                        order_payload,
                    ),
                )

    def resolve_v2_commitments(
        self, market_id: str, *, winning_outcome: str, resolved_at: datetime
    ) -> int:
        """Write strategy_results for the market's v2 paper commitments.

        Resolution releases the v2 paper exposure from the generation's
        UNRESOLVED book; the DAILY-ORIGINATED budget is deliberately
        never released (it is keyed on orders.created_at, which
        settlement cannot touch — issue #110 §8.2 semantics).
        R4: selection is by REGISTERED generation (payload SSOT), not a
        string id prefix; P&L nets the modeled fill price and fee
        (same-caliber paper semantics).
        Idempotent per strategy_id.
        """
        from trader.strategy_versions import ImplementationGeneration

        rows = self.conn.execute(
            """
            SELECT s.id, s.payload_json, o.payload_json AS order_payload,
                   o.id AS order_id
            FROM strategies s
            LEFT JOIN strategy_results r ON r.strategy_id = s.id
            JOIN orders o ON o.strategy_id = s.id
            WHERE s.market_id = ?
              AND json_extract(s.payload_json, '$.generation') = ?
              AND r.strategy_id IS NULL
            """,
            (market_id, ImplementationGeneration.EDGE_SIZED_V2.value),
        ).fetchall()
        written = 0
        for row in rows:
            payload = json.loads(row["payload_json"])
            order_payload = json.loads(row["order_payload"])
            outcome = payload.get("outcome")
            hit = outcome == winning_outcome
            size = Decimal(str(payload.get("size", "0")))
            # R5 (PR #118 P1-2): the canonical CONFIRMED paper fill is
            # the SSOT for price/size/fee (order_fills) — the same
            # surface the v1 paper settlement reads — with the order
            # payload as a compatibility fallback.
            fill_row = self.conn.execute(
                """
                SELECT price, size, fee_amount FROM order_fills
                WHERE order_id = ? AND status = 'confirmed'
                ORDER BY id LIMIT 1
                """,
                (row["order_id"],),
            ).fetchone()
            if fill_row is not None:
                fill_price = Decimal(str(fill_row["price"]))
                size = Decimal(str(fill_row["size"]))
                fee = Decimal(str(fill_row["fee_amount"] or "0"))
            else:
                fill_price = Decimal(
                    str(order_payload.get("fill_price")
                        or payload.get("entry_cost", "0"))
                )
                fee = Decimal(str(order_payload.get("fee") or "0"))
            cost = fill_price * size
            pnl = (size - cost - fee) if hit else -(cost + fee)
            with self.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO strategy_results(
                        strategy_id, market_id, resolved_at, winning_outcome,
                        decision_hit, decision_return_per_share,
                        execution_status, executed_shares, executed_cost,
                        fee_amount, payout, realized_pnl, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, 'paper_settled', ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(strategy_id) DO NOTHING
                    """,
                    (
                        row["id"],
                        market_id,
                        _normalize_timestamp(resolved_at),
                        winning_outcome,
                        int(hit),
                        str(
                            (Decimal("1") - fill_price - fee / size
                             if size > 0 else Decimal("0"))
                            if hit
                            else -fill_price
                        ),
                        str(size),
                        str(cost),
                        str(fee),
                        str(size if hit else Decimal("0")),
                        str(pnl),
                        json.dumps(
                            {
                                "generation": (
                                    ImplementationGeneration.EDGE_SIZED_V2.value
                                ),
                                "not_cash_pnl": True,
                            },
                            sort_keys=True,
                        ),
                    ),
                )
            written += 1
        return written

    def risk_totals(self, day: date) -> tuple[Decimal, Decimal]:
        from trader.strategy_versions import ImplementationGeneration

        strategy_rows = self.conn.execute(
            """
            SELECT strategies.id, strategies.payload_json
            FROM strategies
            LEFT JOIN strategy_results
              ON strategy_results.strategy_id = strategies.id
            WHERE strategy_results.strategy_id IS NULL
              AND EXISTS(
                SELECT 1 FROM orders WHERE orders.strategy_id = strategies.id
              )
              -- R4 (PR #118): v2-generation PAPER strategies are not
              -- live portfolio exposure — the v1 legacy authority must
              -- stay isolated from the v2 challenger book (A/B).
              -- R7 (item 2): the v1.1.1 A/B paper baseline is likewise
              -- paper, never real cash exposure — a strategy whose
              -- orders are paper (issue #92 identity / payload flag)
              -- is excluded from the live risk authority.
              AND COALESCE(
                    json_extract(strategies.payload_json, '$.generation'),
                    ''
                  ) != ?
              AND NOT EXISTS(
                    SELECT 1 FROM orders WHERE orders.strategy_id = strategies.id
                    AND (
                      orders.remote_order_id LIKE 'paper-%'
                      OR COALESCE(
                           json_extract(orders.payload_json,
                                        '$.paper_trading'), 0
                         ) = 1
                    )
                  )
            ORDER BY strategies.id
            """,
            (ImplementationGeneration.EDGE_SIZED_V2.value,),
        ).fetchall()
        daily_risk = Decimal(0)
        unresolved_risk = Decimal(0)
        day_text = day.isoformat()
        for strategy in strategy_rows:
            orders = self.conn.execute(
                """
                SELECT id, status, created_at, updated_at, payload_json
                FROM orders
                WHERE strategy_id = ?
                ORDER BY updated_at DESC, id DESC
                """,
                (strategy["id"],),
            ).fetchall()
            open_orders = [
                row for row in orders if row["status"] in ACTIVE_ORDER_STATUSES
            ]
            all_fills = self.conn.execute(
                """
                SELECT order_fills.*
                FROM order_fills
                JOIN orders ON orders.id = order_fills.order_id
                WHERE orders.strategy_id = ?
                """,
                (strategy["id"],),
            ).fetchall()
            fills = [
                row
                for row in all_fills
                if row["status"] == "confirmed" and row["side"] == "BUY"
            ]
            if open_orders:
                row = open_orders[0]
                risk = _order_or_strategy_max_loss(
                    row["payload_json"], strategy["payload_json"]
                )
            elif not fills and any(row["status"] == "matched" for row in orders):
                matched_order = next(
                    row for row in orders if row["status"] == "matched"
                )
                risk = _order_or_strategy_max_loss(
                    matched_order["payload_json"], strategy["payload_json"]
                )
            else:
                risk = sum(
                    (
                        Decimal(row["price"]) * Decimal(row["size"])
                        + (
                            Decimal(row["fee_amount"])
                            if row["fee_amount"] is not None
                            else Decimal(0)
                        )
                        for row in fills
                    ),
                    Decimal(0),
                )
            if risk <= 0:
                continue
            unresolved_risk += risk
            activity_today = any(
                row["created_at"][:10] == day_text for row in orders
            ) or any(row["matched_at"][:10] == day_text for row in all_fills)
            if activity_today:
                daily_risk += risk
        return daily_risk, unresolved_risk

    def auto_order_count(self, day: date) -> int:
        day_text = day.isoformat()
        rows = self.conn.execute(
            """
            SELECT created_at, payload_json
            FROM orders
            WHERE substr(created_at, 1, 10) = ?
            """,
            (day_text,),
        ).fetchall()
        count = 0
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            if payload.get("execution_mode") == "auto":
                count += 1
        return count

    def scalar(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return None if row is None else row[0]


def _normalize_timestamp(value: datetime | str) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            parsed = datetime.fromtimestamp(int(stripped), UTC)
        else:
            parsed = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
    else:
        parsed = value
    return _utc_datetime(parsed).isoformat().replace("+00:00", "Z")


def _prepared_order_payload(remote_order_id: str, draft: OrderDraft) -> str:
    """Canonical prepared-order payload JSON (issue #127 P0-2).

    Module-level so the atomic ``reserve_and_prepare_submission``
    transaction and the legacy ``mark_order_prepared`` share one
    serialization authority.
    """
    payload = {
        "prepared_order_id": remote_order_id,
        "token_id": draft.token_id,
        "side": draft.side,
        "price": str(draft.price),
        "size": str(draft.size),
        "max_loss": str(draft.max_loss),
        "expires_at": (
            _normalize_timestamp(draft.expires_at)
            if draft.expires_at is not None
            else None
        ),
        "execution_mode": draft.execution_mode.value,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return _utc_datetime(parsed)


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)


def _assessment_utc_datetime(value: datetime, field: str) -> datetime:
    """#199 stopgap: normalize naive research timestamps instead of raising.

    The v2 load boundary now rejects date-only/naive ``published_at`` /
    ``researched_at`` fail-closed, but historical rows in research
    artifacts (e.g. run 20260912T120522Z m009) already carry naive
    values; a ``ValueError`` here blocked the ENTIRE run's finalize
    (all 14 candidates). Normalize naive values as UTC (a date-only
    string parsed by Pydantic lands at UTC midnight) with a loud
    warning — never silently. All other ``_utc_datetime`` call sites
    (kickoff_at etc.) keep the strict fail-closed semantics.
    """
    if value.tzinfo is None or value.utcoffset() is None:
        logger.warning(
            "#199: naive %s (%r) normalized as UTC during assessment "
            "serialization; new submissions must be timezone-aware",
            field,
            value,
        )
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _assessment_json(assessment: ResearchAssessment) -> str:
    normalized_evidence = []
    for item in assessment.evidence:
        if item.published_at is None:
            # #220: null published_at passes through only for historical
            # artifacts — new submissions are rejected at the write
            # boundaries (load_research / load_research_v2[_payload]).
            # Loud warning mirrors the naive-value stopgap (#199).
            logger.warning(
                "#220: null evidence.published_at preserved as-is during "
                "assessment serialization (historical artifact); new "
                "submissions must carry published_at"
            )
            normalized_evidence.append(item)
        else:
            normalized_evidence.append(
                item.model_copy(
                    update={
                        "published_at": _assessment_utc_datetime(
                            item.published_at, "evidence.published_at"
                        )
                    }
                )
            )
    evidence = tuple(normalized_evidence)
    return assessment.model_copy(
        update={
            "researched_at": _assessment_utc_datetime(
                assessment.researched_at, "researched_at"
            ),
            "evidence": evidence,
        }
    ).model_dump_json()


def _order_or_strategy_max_loss(
    order_payload_json: str, strategy_payload_json: str
) -> Decimal:
    order_payload = json.loads(order_payload_json)
    value = order_payload.get("max_loss")
    if value is None:
        strategy_payload = json.loads(strategy_payload_json)
        value = strategy_payload["estimated_max_loss"]
    return Decimal(str(value))


def _json_ready(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value
