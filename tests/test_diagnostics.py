import json
import sqlite3
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trader.diagnostics import DiagnosticService
from trader.operations_models import DiagnosticSeverity, DiagnosticStatus
from trader.operations_storage import OperationsStorage
from trader.storage import Storage

NOW = datetime(2026, 7, 16, 12, tzinfo=UTC)


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_order(db)
    try:
        yield db
    finally:
        db.close()


def test_open_and_resolve_exact_scoped_diagnostic(storage: Storage) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    opened = service.open(
        code="fill_attribution_error",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id="1",
        approval_required=True,
        evidence={"remote_trade_id": "trade-1"},
        recommendation="Synchronize authoritative trade detail.",
        now=NOW,
    )

    resolved = service.resolve(
        code="fill_attribution_error",
        scope_type="order",
        scope_id="1",
        evidence={"remote_trade_id": "trade-1", "attributed": True},
        now=NOW,
    )

    assert opened.status is DiagnosticStatus.OPEN
    assert resolved is not None
    assert resolved.id == opened.id
    assert resolved.status is DiagnosticStatus.RESOLVED


def test_mark_remote_unknown_atomically_freezes_order_and_market(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))

    service.mark_remote_unknown(
        local_order_id=1,
        remote_order_id="remote-1",
        error="detail timeout",
        now=NOW,
    )

    order = storage.conn.execute("SELECT * FROM orders WHERE id = 1").fetchone()
    diagnostic = storage.conn.execute(
        "SELECT * FROM diagnostics WHERE code = ? AND scope_id = ?",
        ("remote_order_detail_unavailable", "1"),
    ).fetchone()
    assert order["status"] == "unknown_remote"
    assert json.loads(order["payload_json"]) == {"known": True}
    assert storage.has_open_order_for_market("market-1") is True
    assert diagnostic["status"] == "open"
    assert diagnostic["severity"] == "blocker"
    assert diagnostic["approval_required"] == 1


def test_repair_derived_state_upserts_authoritative_fill_and_audits_repair(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    diagnostic = service.open(
        code="fill_attribution_error",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id="1",
        approval_required=True,
        evidence={"remote_trade_id": "trade-1", "error": "missing price"},
        recommendation="Synchronize authoritative trade detail.",
        now=NOW,
    )
    authoritative_fill = {
        "remote_trade_id": "trade-1",
        "status": "confirmed",
        "matched_at": "2026-07-16T11:59:00Z",
        "token_id": "token-home",
        "side": "BUY",
        "price": Decimal("0.40"),
        "size": Decimal("5"),
        "liquidity_role": "taker",
        "fee_rate": Decimal("30"),
        "fee_amount": Decimal("0.02"),
        "raw": {
            "id": "trade-1",
            "taker_order_id": "remote-1",
            "asset_id": "token-home",
            "side": "BUY",
            "price": "0.40",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-16T11:59:00Z",
            "fee_rate_bps": "30",
            "fee_amount": "0.02",
        },
    }

    summary = service.repair_derived_state(
        local_order_id=1,
        authoritative_fills=(authoritative_fill,),
        now=NOW,
    )

    fill = storage.conn.execute("SELECT * FROM order_fills").fetchone()
    repaired_event = storage.conn.execute(
        "SELECT * FROM diagnostic_events WHERE diagnostic_id = ? "
        "AND event_type = 'repaired'",
        (diagnostic.id,),
    ).fetchone()
    current = storage.conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic.id,)
    ).fetchone()
    assert fill["price"] == "0.40"
    assert fill["size"] == "5"
    assert fill["fee_amount"] == "0.02"
    assert summary.local_order_id == 1
    assert summary.fills_upserted == 1
    assert summary.confirmed_size == "5"
    assert summary.confirmed_cost == "2.02"
    assert summary.diagnostics_resolved == (diagnostic.id,)
    assert repaired_event is not None
    assert current["status"] == "resolved"
    with pytest.raises(FrozenInstanceError):
        summary.fills_upserted = 2


def test_repair_keeps_attribution_diagnostic_open_until_exact_trade_is_repaired(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    diagnostic = service.open(
        code="fill_attribution_error",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id="1",
        approval_required=True,
        evidence={"remote_trade_id": "trade-failed", "error": "ambiguous fill"},
        recommendation="Synchronize authoritative trade detail.",
        now=NOW,
    )

    unrelated_summary = service.repair_derived_state(
        local_order_id=1,
        authoritative_fills=(_authoritative_fill("trade-other", fee="0.01"),),
        now=NOW,
    )

    still_open = storage.conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic.id,)
    ).fetchone()
    assert still_open["status"] == "open"
    assert diagnostic.id not in unrelated_summary.diagnostics_resolved

    exact_summary = service.repair_derived_state(
        local_order_id=1,
        authoritative_fills=(_authoritative_fill("trade-failed", fee="0.02"),),
        now=NOW,
    )

    resolved = storage.conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic.id,)
    ).fetchone()
    assert resolved["status"] == "resolved"
    assert diagnostic.id in exact_summary.diagnostics_resolved


def test_repair_keeps_fee_diagnostic_open_until_all_persisted_fees_are_known(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    for trade_id in ("trade-1", "trade-2"):
        storage.upsert_order_fill(
            1,
            _attributed_storage_fill(trade_id, fee=None),
            NOW,
        )
    diagnostic = service.open(
        code="fill_fee_reconstruction_incomplete",
        severity=DiagnosticSeverity.WARNING,
        scope_type="order",
        scope_id="1",
        approval_required=False,
        evidence={"remote_trade_ids": ["trade-1", "trade-2"]},
        recommendation="Synchronize authoritative fee detail.",
        now=NOW,
    )

    partial_summary = service.repair_derived_state(
        local_order_id=1,
        authoritative_fills=(_authoritative_fill("trade-1", fee="0.01"),),
        now=NOW,
    )

    still_open = storage.conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic.id,)
    ).fetchone()
    assert still_open["status"] == "open"
    assert diagnostic.id not in partial_summary.diagnostics_resolved

    complete_summary = service.repair_derived_state(
        local_order_id=1,
        authoritative_fills=(_authoritative_fill("trade-2", fee="0.02"),),
        now=NOW,
    )

    resolved = storage.conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic.id,)
    ).fetchone()
    assert resolved["status"] == "resolved"
    assert diagnostic.id in complete_summary.diagnostics_resolved


def test_repair_rolls_back_fill_and_audit_when_resolution_fails(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    diagnostic = service.open(
        code="fill_attribution_error",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="order",
        scope_id="1",
        approval_required=True,
        evidence={"remote_trade_id": "trade-1"},
        recommendation="Synchronize authoritative trade detail.",
        now=NOW,
    )
    with storage.transaction() as conn:
        conn.execute(
            """
            CREATE TRIGGER reject_diagnostic_resolution
            BEFORE UPDATE OF status ON diagnostics
            WHEN OLD.status = 'open' AND NEW.status = 'resolved'
            BEGIN
                SELECT RAISE(ABORT, 'diagnostic resolution unavailable');
            END
            """
        )

    with pytest.raises(
        sqlite3.IntegrityError, match="diagnostic resolution unavailable"
    ):
        service.repair_derived_state(
            local_order_id=1,
            authoritative_fills=(_authoritative_fill("trade-1", fee="0.02"),),
            now=NOW,
        )

    current = storage.conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic.id,)
    ).fetchone()
    assert storage.scalar("SELECT COUNT(*) FROM order_fills") == 0
    assert current["status"] == "open"
    assert (
        storage.scalar(
            "SELECT COUNT(*) FROM diagnostic_events "
            "WHERE diagnostic_id = ? AND event_type = 'repaired'",
            (diagnostic.id,),
        )
        == 0
    )


def test_repair_derived_state_rejects_fill_not_attributed_to_project_order(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    unrelated = {
        "remote_trade_id": "trade-other",
        "status": "confirmed",
        "matched_at": "2026-07-16T11:59:00Z",
        "token_id": "token-home",
        "side": "BUY",
        "price": Decimal("0.40"),
        "size": Decimal("5"),
        "liquidity_role": "taker",
        "fee_rate": None,
        "fee_amount": None,
        "raw": {
            "id": "trade-other",
            "taker_order_id": "someone-else",
            "maker_orders": [],
        },
    }

    with pytest.raises(ValueError, match="not attributed"):
        service.repair_derived_state(
            local_order_id=1,
            authoritative_fills=(unrelated,),
            now=NOW,
        )

    assert storage.scalar("SELECT COUNT(*) FROM order_fills") == 0


def test_repair_without_prior_diagnostic_still_writes_diagnostic_audit(
    storage: Storage,
) -> None:
    service = DiagnosticService(OperationsStorage(storage))
    authoritative_fill = {
        "raw": {
            "id": "trade-1",
            "taker_order_id": "remote-1",
            "asset_id": "token-home",
            "side": "BUY",
            "price": "0.40",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-16T11:59:00Z",
            "fee_amount": "0.02",
        }
    }

    summary = service.repair_derived_state(
        local_order_id=1,
        authoritative_fills=(authoritative_fill,),
        now=NOW,
    )

    diagnostic = storage.conn.execute(
        "SELECT * FROM diagnostics WHERE code = 'local_derived_state_repair'"
    ).fetchone()
    repaired = storage.conn.execute(
        "SELECT 1 FROM diagnostic_events WHERE diagnostic_id = ? "
        "AND event_type = 'repaired'",
        (diagnostic["id"],),
    ).fetchone()
    assert diagnostic["status"] == "resolved"
    assert repaired is not None
    assert summary.diagnostics_resolved == (diagnostic["id"],)


def _seed_order(storage: Storage) -> None:
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES ('market-1', 'event-1', 'epl', 'Home v Away',
                      '2026-07-17T12:00:00Z', '90-minute rules', 1, 0, '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES ('research-1', 'market-1', 'T24',
                      '2026-07-16T10:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, status, valid_until,
                payload_json
            ) VALUES ('strategy-1', 'research-1', 'market-1', 'balanced',
                      'candidate', '2026-07-17T10:00:00Z',
                      '{"estimated_max_loss":"2.00"}')
            """
        )
        conn.execute(
            """
            INSERT INTO orders(
                id, idempotency_key, strategy_id, remote_order_id, status,
                created_at, updated_at, payload_json
            ) VALUES (1, 'key-1', 'strategy-1', 'remote-1', 'live',
                      '2026-07-16T11:00:00Z', '2026-07-16T11:00:00Z',
                      '{"known":true}')
            """
        )


def _authoritative_fill(trade_id: str, *, fee: str | None) -> dict:
    return {
        "raw": {
            "id": trade_id,
            "taker_order_id": "remote-1",
            "asset_id": "token-home",
            "side": "BUY",
            "price": "0.40",
            "size": "5",
            "status": "CONFIRMED",
            "match_time": "2026-07-16T11:59:00Z",
            "fee_amount": fee,
        }
    }


def _attributed_storage_fill(trade_id: str, *, fee: str | None) -> dict:
    raw = _authoritative_fill(trade_id, fee=fee)["raw"]
    return {
        "remote_trade_id": trade_id,
        "status": "confirmed",
        "matched_at": raw["match_time"],
        "token_id": raw["asset_id"],
        "side": raw["side"],
        "price": Decimal(raw["price"]),
        "size": Decimal(raw["size"]),
        "liquidity_role": "taker",
        "fee_rate": None,
        "fee_amount": None if fee is None else Decimal(fee),
        "raw": raw,
    }
