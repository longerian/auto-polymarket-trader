from datetime import UTC, datetime
from decimal import Decimal

from trader.cash_reconciliation import (
    AMBIGUOUS_CODE,
    MISMATCH_CODE,
    CashReconciliationService,
)
from trader.storage import Storage

NOW = datetime(2026, 7, 26, 6, tzinfo=UTC)
RESOLVED = "2026-07-20T00:00:00Z"
CONDITION = "0xcondition"
TOKEN = "token-project"


def _database(tmp_path) -> Storage:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    storage.conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES ('m1','e1','fifa','match','2026-07-20T00:00:00Z',
                  '90 minutes',1,0,'{}')
        """
    )
    storage.conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES ('r1','m1','T24','2026-07-19T00:00:00Z','{}')
        """
    )
    storage.conn.execute(
        """
        INSERT INTO strategies(
            id,research_id,market_id,mode,is_baseline,status,valid_until,payload_json
        ) VALUES ('s1','r1','m1','conservative',0,'executed',
                  '2026-07-20T00:00:00Z','{}')
        """
    )
    storage.conn.execute(
        """
        INSERT INTO orders(
            id,idempotency_key,strategy_id,remote_order_id,status,
            created_at,updated_at,payload_json
        ) VALUES (1,'k1','s1','o1','matched',
                  '2026-07-19T00:00:00Z','2026-07-19T00:00:00Z','{}')
        """
    )
    storage.conn.execute(
        """
        INSERT INTO order_fills(
            remote_trade_id,order_id,status,matched_at,token_id,side,price,size,
            liquidity_role,fee_rate,fee_amount,updated_at,payload_json
        ) VALUES ('t1',1,'confirmed','2026-07-19T01:00:00Z',?,'BUY','0.74','5',
                  'taker','0.01','0.05','2026-07-19T01:00:00Z',?)
        """,
        (TOKEN, f'{{"market":"{CONDITION}"}}'),
    )
    storage.conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id,market_id,resolved_at,winning_outcome,decision_hit,
            decision_return_per_share,execution_status,executed_shares,
            executed_cost,fee_amount,payout,realized_pnl,payload_json
        ) VALUES ('s1','m1',?,'draw',1,'0.26','executed','5','3.70',
                  '0.05','5','1.25','{}')
        """,
        (RESOLVED,),
    )
    storage.conn.commit()
    return storage


def _sync(storage: Storage, *, redemption: str, positions=()) -> None:
    activities = [
        {
            "type": "REDEEM",
            "timestamp": 1784505538,
            "conditionId": CONDITION,
            "asset": "",
            "size": redemption,
            "usdcSize": redemption,
            "transactionHash": "0xredeem",
        }
    ]
    storage.sync_remote_state(
        [],
        [],
        list(positions),
        NOW,
        account={
            "cash": "10",
            "position_value": "0",
            "equity": "10",
            "open_risk": "0",
            "positions": list(positions),
            "activities": activities,
        },
    )


def test_exact_condition_redemption_matches_project_cash_payout(tmp_path):
    storage = _database(tmp_path)
    _sync(storage, redemption="5")

    summary = CashReconciliationService(storage).reconcile(NOW)

    assert summary.matched == 1
    row = storage.latest_token_reconciliations()[0]
    assert row["status"] == "matched"
    assert row["expected_payout"] == "5"
    assert row["observed_redemption"] == "5"
    assert storage.scalar("SELECT COUNT(*) FROM diagnostics WHERE status='open'") == 0


def test_same_condition_platform_trade_makes_attribution_ambiguous(tmp_path):
    storage = _database(tmp_path)
    storage.upsert_external_fill(
        {
            "remote_trade_id": "external-1",
            "status": "matched",
            "matched_at": "2026-07-19T02:00:00Z",
            "token_id": "other-token",
            "side": "BUY",
            "price": Decimal("0.5"),
            "size": Decimal("3"),
            "liquidity_role": "taker",
            "fee_rate": None,
            "fee_amount": None,
            "raw": {"market": CONDITION},
        },
        NOW,
    )
    _sync(storage, redemption="8")

    summary = CashReconciliationService(storage).reconcile(NOW)

    assert summary.ambiguous == 1
    assert storage.latest_token_reconciliations()[0]["status"] == "ambiguous"
    row = storage.conn.execute(
        "SELECT code,severity,approval_required FROM diagnostics WHERE status='open'"
    ).fetchone()
    assert tuple(row) == (AMBIGUOUS_CODE, "warning", 0)


def test_missing_redemption_after_grace_opens_blocking_diagnostic(tmp_path):
    storage = _database(tmp_path)
    _sync(storage, redemption="4")

    summary = CashReconciliationService(storage).reconcile(NOW)

    assert summary.mismatched == 1
    assert storage.latest_token_reconciliations()[0]["status"] == "mismatch"
    row = storage.conn.execute(
        "SELECT code,severity,approval_required FROM diagnostics WHERE status='open'"
    ).fetchone()
    assert tuple(row) == (MISMATCH_CODE, "blocker", 1)


def test_unredeemed_remote_position_remains_pending_during_reconciliation(tmp_path):
    storage = _database(tmp_path)
    _sync(storage, redemption="0", positions=({"asset": TOKEN, "size": "5"},))

    summary = CashReconciliationService(storage).reconcile(NOW)

    assert summary.pending == 1
    assert storage.latest_token_reconciliations()[0]["status"] == "pending"
    assert storage.scalar("SELECT COUNT(*) FROM diagnostics WHERE status='open'") == 0


def test_paper_orders_are_excluded_from_live_cash_reconciliation(tmp_path):
    """Issue #163: paper fills must never feed the live cash reconciliation.

    Paper orders have status='PAPER' and their fill payloads carry no
    conditionId; reconciling them against the live remote account is
    structurally impossible and only generates unavailable warnings.
    """
    storage = _database(tmp_path)
    # A second strategy whose order is PAPER (paper fill, no conditionId).
    storage.conn.execute(
        """
        INSERT INTO strategies(
            id,research_id,market_id,mode,is_baseline,status,valid_until,payload_json
        ) VALUES ('s2','r1','m1','conservative',0,'executed',
                  '2026-07-20T00:00:00Z','{}')
        """
    )
    storage.conn.execute(
        """
        INSERT INTO orders(
            id,idempotency_key,strategy_id,remote_order_id,status,
            created_at,updated_at,payload_json
        ) VALUES (2,'k2','s2','paper-o2','PAPER',
                  '2026-07-19T00:00:00Z','2026-07-19T00:00:00Z','{}')
        """
    )
    storage.conn.execute(
        """
        INSERT INTO order_fills(
            remote_trade_id,order_id,status,matched_at,token_id,side,price,size,
            liquidity_role,fee_rate,fee_amount,updated_at,payload_json
        ) VALUES ('paper-t2',2,'confirmed','2026-07-19T01:00:00Z',
                  'paper-token','BUY','0.46','8.27',
                  'taker',NULL,NULL,'2026-07-19T01:00:00Z',
                  '{"paper_trading": true, "outcome": "home"}')
        """
    )
    storage.conn.commit()
    _sync(storage, redemption="5")

    summary = CashReconciliationService(storage).reconcile(NOW)

    # Only the live s1 fill is reconciled; the paper fill is invisible.
    assert summary.checked == 1
    assert summary.unavailable == 0
    tokens = {
        row["token_id"] for row in storage.latest_token_reconciliations()
    }
    assert tokens == {TOKEN}
