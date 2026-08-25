"""Issue #92 regression suite: paper/live reconciliation boundary.

Covers the implementation contract (comment 5403118145) sections D1-D6:

- D1 paper orders never reach live.order() during sync;
- D2 genuine live lookup failure still fails closed (unknown_remote +
  remote_order_detail_unavailable blocker);
- D3 historical PAPER + not_executed results are repaired by the canonical
  paper settlement path, idempotently;
- D4 non-paper not_executed results are never selected;
- D5 end-to-end paper chain (execute-shape order -> sync -> settle ->
  performance query) with no fake remote diagnostic;
- D6 detector is read-only, exact-cohort-only, fail-closed on identity
  mismatch, idempotent guarded apply, #140 evidence-gated.
"""

import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.execution import ExecutionService  # noqa: E402
from trader.performance_query import performance_summary   # noqa: E402
from trader.storage import Storage  # noqa: E402

import scripts.paper_settle as paper_settle_module  # noqa: E402
from scripts.paper_settle import main as paper_settle_main  # noqa: E402
import scripts.detect_issue92_paper_cohort as detector_module  # noqa: E402

SCHEMA = (PROJECT_ROOT / "trader" / "schema.sql").read_text(encoding="utf-8")
NOW = datetime(2026, 8, 25, 1, 0, 0, tzinfo=UTC)
NOW_ISO = NOW.isoformat()


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

def _make_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "trader.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.close()
    return db_path


def _seed_market(conn: sqlite3.Connection, market_id: str = "m1") -> None:
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, 'e1', 'epl', 'Home vs Away', '2026-08-24T18:00:00Z',
                  '90 minutes', 1, 0, '{}')
        """,
        (market_id,),
    )


def _seed_strategy(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str = "m1",
    covered: str = "home",
) -> None:
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)"
        " VALUES (?, ?, 'T24', ?, '{}')",
        (f"r-{strategy_id}", market_id, NOW_ISO),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json
        ) VALUES (?, ?, ?, 'conservative', 0, 'executed',
                  '2026-08-26T00:00:00Z', ?)
        """,
        (
            strategy_id,
            f"r-{strategy_id}",
            market_id,
            json.dumps({"covered_outcomes": [covered], "side": "BUY"}),
        ),
    )


def _insert_order(
    conn: sqlite3.Connection,
    order_id: int,
    remote_order_id: str,
    status: str,
    *,
    strategy_id: str | None = None,
    paper_payload: bool | None = True,
) -> None:
    if paper_payload is None:
        paper_key = {}  # no consistency signal at all
    elif paper_payload:
        paper_key = {"paper_trading": True}
    else:
        paper_key = {"paper_trading": False}
    payload = dict(paper_key, **{
        "side": "BUY", "limit_price": "0.60", "size": "8"
    })
    conn.execute(
        """
        INSERT INTO orders(
            id, idempotency_key, strategy_id, remote_order_id, status,
            created_at, updated_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            order_id,
            f"key-{order_id}",
            strategy_id,
            remote_order_id,
            status,
            NOW_ISO,
            NOW_ISO,
            json.dumps(payload),
        ),
    )


def _seed_resolution(
    conn: sqlite3.Connection,
    market_id: str = "m1",
    winning_outcome: str = "home",
) -> None:
    conn.execute(
        """
        INSERT INTO market_resolutions(
            market_id, resolved_at, winning_outcome, source, payload_json
        ) VALUES (?, ?, ?, 'gamma', '{}')
        """,
        (market_id, "2026-08-25T02:00:00Z", winning_outcome),
    )


def _insert_result(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str = "m1",
    execution_status: str = "not_executed",
) -> None:
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            payload_json
        ) VALUES (?, ?, ?, 'home', 0, '0', ?, '{}')
        """,
        (strategy_id, market_id, NOW_ISO, execution_status),
    )


class FakeLive:
    """Minimal live gateway for sync(): records live.order() calls."""

    def __init__(self, fail_ids: set[str] | None = None):
        self.order_calls: list[str] = []
        self.fail_ids = fail_ids or set()

    def open_orders(self):
        return []

    def trades(self):
        return []

    def positions(self):
        return []

    def order(self, remote_order_id: str):
        self.order_calls.append(remote_order_id)
        if remote_order_id in self.fail_ids:
            raise RuntimeError(f"remote lookup failed for {remote_order_id}")
        return {"id": remote_order_id, "status": "LIVE"}


def _service(db_path: Path, live: FakeLive) -> ExecutionService:
    storage = Storage.open(db_path)
    config = SimpleNamespace(
        trading=SimpleNamespace(paper_trading=True),
        risk=SimpleNamespace(),
    )
    return ExecutionService(config, storage, SimpleNamespace(), live)


def _run_paper_settle(db_path: Path, monkeypatch, *extra: str) -> str:
    import contextlib
    import io

    argv = ["paper_settle.py", "--db", str(db_path), *extra]
    monkeypatch.setattr(sys, "argv", argv)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        paper_settle_main()
    return out.getvalue()


def _open_diag_for_order(conn: sqlite3.Connection, order_id: int) -> list:
    return conn.execute(
        "SELECT id, status FROM diagnostics WHERE code = ? "
        "AND scope_type = 'order' AND scope_id = ?",
        ("remote_order_detail_unavailable", str(order_id)),
    ).fetchall()


def _open_paper_remote_diag(conn: sqlite3.Connection) -> list:
    return conn.execute(
        """
        SELECT d.id FROM diagnostics d
        JOIN orders o ON o.id = d.scope_id AND d.scope_type = 'order'
        WHERE d.code = 'remote_order_detail_unavailable' AND d.status = 'open'
          AND o.remote_order_id LIKE 'paper-%'
        """
    ).fetchall()


# ---------------------------------------------------------------------------
# D1 / D2 — sync boundary
# ---------------------------------------------------------------------------

def test_d1_paper_order_never_enters_remote_reconciliation(tmp_path) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _insert_order(conn, 1, "paper-s1-123", "PAPER", strategy_id="s1")
    conn.commit()
    conn.close()

    live = FakeLive()
    service = _service(db_path, live)
    summary = service.sync(NOW)

    assert live.order_calls == []  # live.order("paper-...") never called
    conn = sqlite3.connect(db_path)
    status = conn.execute("SELECT status FROM orders WHERE id = 1").fetchone()[0]
    conn.close()
    assert status == "PAPER"  # order remains PAPER
    assert summary.incomplete_orders == 0

    conn = sqlite3.connect(db_path)
    assert _open_diag_for_order(conn, 1) == []
    assert _open_paper_remote_diag(conn) == []
    conn.close()


def test_d1_paper_identity_mismatch_is_audited_not_reconciled(tmp_path) -> None:
    """Review 5014159829 P2: the consumer boundary must actually see a
    paper-prefixed row whose payload contradicts paper identity and
    audit it (paper_order_identity_mismatch) instead of silently
    dropping or reconciling it."""
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s-mismatch")
    _insert_order(
        conn, 9, "paper-s-mismatch-1", "PAPER",
        strategy_id="s-mismatch", paper_payload=False,  # prefix vs payload disagree
    )
    conn.commit()
    conn.close()

    live = FakeLive()
    service = _service(db_path, live)
    service.sync(NOW)

    assert live.order_calls == []  # never reconciled as live
    conn = sqlite3.connect(db_path)
    status = conn.execute("SELECT status FROM orders WHERE id = 9").fetchone()[0]
    audits = conn.execute(
        "SELECT payload_json FROM audit_events"
        " WHERE kind = 'paper_order_identity_mismatch'"
    ).fetchall()
    conn.close()
    assert status == "PAPER"  # lifecycle untouched
    assert len(audits) == 1  # advertised audit is reachable


def test_d2_live_lookup_failure_still_fails_closed(tmp_path) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s-live")
    _insert_order(
        conn, 2, "0xlive-order-1", "pending_submit",
        strategy_id="s-live", paper_payload=False,
    )
    conn.commit()
    conn.close()

    live = FakeLive(fail_ids={"0xlive-order-1"})
    service = _service(db_path, live)
    summary = service.sync(NOW)

    assert live.order_calls == ["0xlive-order-1"]
    assert summary.incomplete_orders == 1
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    status = conn.execute("SELECT status FROM orders WHERE id = 2").fetchone()[0]
    diags = _open_diag_for_order(conn, 2)
    conn.close()
    assert status == "unknown_remote"
    assert len(diags) == 1 and diags[0]["status"] == "open"


# ---------------------------------------------------------------------------
# D3 / D4 — historical paper settlement repair
# ---------------------------------------------------------------------------

def test_d3_historical_not_executed_paper_order_is_settled(tmp_path, monkeypatch) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s3")
    _insert_order(conn, 3, "paper-s3-999", "PAPER", strategy_id="s3")
    _insert_result(conn, "s3", execution_status="not_executed")
    _seed_resolution(conn, winning_outcome="home")
    conn.commit()
    conn.close()

    _run_paper_settle(db_path, monkeypatch)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT execution_status, executed_shares, executed_cost, fee_amount,"
        " payout, realized_pnl, resolved_at FROM strategy_results"
        " WHERE strategy_id = 's3'"
    ).fetchone()
    conn.close()
    assert row["execution_status"] == "paper_settled"
    assert Decimal(row["executed_shares"]) == Decimal("8")
    assert Decimal(row["executed_cost"]) == Decimal("4.8")  # 8 * 0.60
    assert Decimal(row["fee_amount"]) == 0
    assert Decimal(row["payout"]) == Decimal("8")  # hit
    assert Decimal(row["realized_pnl"]) == Decimal("3.2")
    first_resolved_at = row["resolved_at"]

    # idempotent: rerun does not duplicate or refresh
    _run_paper_settle(db_path, monkeypatch)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT resolved_at, execution_status FROM strategy_results"
        " WHERE strategy_id = 's3'"
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0]["resolved_at"] == first_resolved_at
    assert rows[0]["execution_status"] == "paper_settled"


def test_d4_non_paper_not_executed_is_never_selected(tmp_path, monkeypatch) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn, "m-live")
    _seed_strategy(conn, "s-live", market_id="m-live")
    # live-shaped order (no paper- prefix), strategy_result not_executed
    _insert_order(
        conn, 4, "0xlive-order-2", "unknown_remote",
        strategy_id="s-live", paper_payload=False,
    )
    _insert_result(conn, "s-live", market_id="m-live", execution_status="not_executed")
    _seed_resolution(conn, market_id="m-live", winning_outcome="home")
    conn.commit()
    conn.close()

    out = _run_paper_settle(db_path, monkeypatch)
    assert "s-live" not in out

    conn = sqlite3.connect(db_path)
    status = conn.execute(
        "SELECT execution_status FROM strategy_results WHERE strategy_id = 's-live'"
    ).fetchone()[0]
    conn.close()
    assert status == "not_executed"  # untouched


# ---------------------------------------------------------------------------
# D5 — end-to-end paper chain
# ---------------------------------------------------------------------------

def test_d5_end_to_end_paper_chain(tmp_path, monkeypatch) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn, "m5")
    _seed_strategy(conn, "s5", market_id="m5")
    _insert_order(conn, 5, "paper-s5-1", "PAPER", strategy_id="s5")
    conn.commit()
    conn.close()

    # 1. sync must not fabricate remote diagnostics for the paper order
    live = FakeLive()
    service = _service(db_path, live)
    service.sync(NOW)
    assert live.order_calls == []
    conn = sqlite3.connect(db_path)
    assert _open_paper_remote_diag(conn) == []
    conn.close()

    # 2. market resolution arrives
    conn = sqlite3.connect(db_path)
    _seed_resolution(conn, market_id="m5", winning_outcome="home")
    conn.commit()
    conn.close()

    # 3. paper settle
    _run_paper_settle(db_path, monkeypatch)

    # 4. canonical performance summary (issue #82 contract: the sole
    # quantitative entry point — review 5014159829 P0)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    summary = performance_summary(conn)
    conn.close()

    paper = summary["canonical"]["paper_cash"]
    assert paper["settled_count"] == 1
    assert Decimal(paper["executed_cost"]) == Decimal("4.8")
    assert Decimal(paper["realized_pnl"]) == Decimal("3.2")

    # paper P&L is NEVER folded into actual_cash (live/real money only)
    actual = summary["canonical"]["actual_cash"]
    assert actual["executed_count"] == 0
    assert Decimal(actual["realized_pnl"]) == Decimal("0")

    # no duplicate settlement effect
    conn = sqlite3.connect(db_path)
    total = conn.execute(
        "SELECT COUNT(*) FROM strategy_results WHERE strategy_id = 's5'"
    ).fetchone()[0]
    conn.close()
    assert total == 1


# ---------------------------------------------------------------------------
# D6 — detector / guarded cleanup tooling
# ---------------------------------------------------------------------------

def _seed_false_positive_cohort(conn: sqlite3.Connection) -> None:
    """The incident shape: paper order stranded as unknown_remote with an
    open remote_order_detail_unavailable blocker + not_executed result."""
    _seed_market(conn, "m6")
    _seed_strategy(conn, "s6", market_id="m6")
    _insert_order(
        conn, 6, "paper-s6-42", "unknown_remote", strategy_id="s6"
    )
    _insert_result(conn, "s6", market_id="m6", execution_status="not_executed")
    conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status, approval_required,
            evidence_json, recommendation, first_seen_at, last_seen_at,
            occurrence_count
        ) VALUES ('remote_order_detail_unavailable', 'blocker', 'order', '6',
                  'open', 1, '{}', 'investigate', ?, ?, 1)
        """,
        (NOW_ISO, NOW_ISO),
    )


def _detect(db_path: Path) -> dict:
    conn = detector_module.connect_read_only(str(db_path))
    try:
        return detector_module.detect(conn, str(db_path))
    finally:
        conn.close()


def test_d6_detector_is_read_only_and_exact(tmp_path) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_false_positive_cohort(conn)
    # an unrelated live unknown_remote diagnostic must stay untouched
    _seed_market(conn, "m-live2")
    _seed_strategy(conn, "s-live2", market_id="m-live2")
    _insert_order(
        conn, 7, "0xlive-3", "unknown_remote",
        strategy_id="s-live2", paper_payload=False,
    )
    conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status, approval_required,
            evidence_json, recommendation, first_seen_at, last_seen_at,
            occurrence_count
        ) VALUES ('remote_order_detail_unavailable', 'blocker', 'order', '7',
                  'open', 1, '{}', 'investigate', ?, ?, 1)
        """,
        (NOW_ISO, NOW_ISO),
    )
    conn.commit()
    conn.close()

    before = db_path.read_bytes()
    report = _detect(db_path)
    after = db_path.read_bytes()

    assert before == after  # read-only

    by_id = {c["order_id"]: c for c in report["candidates"]}
    # candidates only ever include paper- prefixed orders; the live
    # unknown_remote order (7) is out of detector scope and its diagnostic
    # must never be proposed for repair
    assert 7 not in by_id
    assert by_id[6]["proposed_action"] == "repair-safe"
    assert by_id[6]["payload_paper_trading"] is True
    assert by_id[6]["execution_status"] == "not_executed"
    assert by_id[6]["open_remote_detail_diagnostic_ids"]

    conn = sqlite3.connect(db_path)
    live_diag = conn.execute(
        "SELECT status FROM diagnostics WHERE scope_id = '7' "
        "AND code = 'remote_order_detail_unavailable'"
    ).fetchone()[0]
    conn.close()
    assert live_diag == "open"  # unrelated live diagnostic untouched


def test_d6_identity_mismatch_fails_closed_review_only(tmp_path) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s8")
    _insert_order(
        conn, 8, "paper-s8-1", "unknown_remote",
        strategy_id="s8", paper_payload=False,  # prefix says paper, payload live
    )
    conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status, approval_required,
            evidence_json, recommendation, first_seen_at, last_seen_at,
            occurrence_count
        ) VALUES ('remote_order_detail_unavailable', 'blocker', 'order', '8',
                  'open', 1, '{}', 'investigate', ?, ?, 1)
        """,
        (NOW_ISO, NOW_ISO),
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cand = report["candidates"][0]
    assert cand["proposed_action"] == "requires-human-review"
    assert cand["identity_consistent"] is False


def test_d6_guarded_apply_requires_plan_and_is_idempotent(tmp_path) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_false_positive_cohort(conn)
    conn.commit()
    conn.close()

    # write a plan artifact (read-only)
    report = _detect(db_path)
    plan = detector_module.build_plan_artifact(report, str(db_path))
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    # no expected plan -> refused
    with __import__("pytest").raises(detector_module.Refused):
        detector_module.run_apply(
            str(db_path), "", None, "", allow_production=False
        )

    # backup with sidecar
    backup_path = tmp_path / "backup.db"
    backup_path.write_bytes(db_path.read_bytes())
    (tmp_path / "backup.db.sha256").write_text(
        detector_module._file_sha256(str(backup_path)) + "  backup.db"
    )

    apply_report = detector_module.run_apply(
        str(db_path), str(plan_path), str(backup_path), str(plan_path),
        allow_production=False,
    )
    assert apply_report["orders_repaired"] == 1
    assert apply_report["diagnostics_resolved"] == 1
    assert apply_report["halted_diagnostics_touched"] == 0

    conn = sqlite3.connect(db_path)
    status = conn.execute("SELECT status FROM orders WHERE id = 6").fetchone()[0]
    diag = conn.execute(
        "SELECT status FROM diagnostics WHERE scope_id = '6' "
        "AND code = 'remote_order_detail_unavailable'"
    ).fetchone()[0]
    # strategy result left for the canonical paper_settle path
    result = conn.execute(
        "SELECT execution_status FROM strategy_results WHERE strategy_id = 's6'"
    ).fetchone()[0]
    conn.close()
    assert status == "PAPER"
    assert diag == "resolved"
    assert result == "not_executed"

    # Repeat apply of the SAME reviewed plan is refused, not converged:
    # the target db_sha256 changed after the first apply, so the plan's
    # provenance binding no longer matches (true #45-style idempotency:
    # a stale plan can never re-mutate).
    with __import__("pytest").raises(detector_module.Refused):
        detector_module.run_apply(
            str(db_path), str(plan_path), str(backup_path), str(plan_path),
            allow_production=False,
        )
    # re-detect: the repaired cohort is fully converged (0 actionable)
    report2 = _detect(db_path)
    assert report2["summary"]["repair-safe"] == 0


def test_d6_missing_paper_payload_evidence_fails_closed_review(tmp_path) -> None:
    """Review 5014159829: a stranded paper order without positive
    paper_trading payload evidence must NOT widen the automatic repair
    cohort — classify requires-human-review."""
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s-none")
    _insert_order(
        conn, 10, "paper-s-none-1", "unknown_remote",
        strategy_id="s-none", paper_payload=None,  # no consistency signal
    )
    conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status, approval_required,
            evidence_json, recommendation, first_seen_at, last_seen_at,
            occurrence_count
        ) VALUES ('remote_order_detail_unavailable', 'blocker', 'order', '10',
                  'open', 1, '{}', 'investigate', ?, ?, 1)
        """,
        (NOW_ISO, NOW_ISO),
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cand = report["candidates"][0]
    assert cand["payload_paper_trading"] is None
    assert cand["proposed_action"] == "requires-human-review"

    # and the repair plan contains no repair orders for it
    plan = detector_module.build_plan_artifact(report, str(db_path))
    assert plan["repair_orders"] == []


def test_d6_halted_140_not_blindly_resolved(tmp_path) -> None:
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_false_positive_cohort(conn)
    # system-scoped auto_execution_halted diagnostic
    conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status, approval_required,
            evidence_json, recommendation, first_seen_at, last_seen_at,
            occurrence_count
        ) VALUES ('auto_execution_halted', 'critical', 'system', 'trader',
                  'open', 1, '{}', 'requires human review', ?, ?, 1)
        """,
        (NOW_ISO, NOW_ISO),
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    halted = report["auto_execution_halted"][0]
    # open paper diagnostics still exist -> cannot prove safety -> review
    assert halted["proposed_action"] == "requires-human-review"

    # and run_apply never touches halted diagnostics
    plan = detector_module.build_plan_artifact(report, str(db_path))
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    backup_path = tmp_path / "backup.db"
    backup_path.write_bytes(db_path.read_bytes())
    (tmp_path / "backup.db.sha256").write_text(
        detector_module._file_sha256(str(backup_path)) + "  backup.db"
    )
    apply_report = detector_module.run_apply(
        str(db_path), str(plan_path), str(backup_path), str(plan_path),
        allow_production=False,
    )
    assert apply_report["halted_diagnostics_touched"] == 0
    conn = sqlite3.connect(db_path)
    halted_status = conn.execute(
        "SELECT status FROM diagnostics WHERE code = 'auto_execution_halted'"
    ).fetchone()[0]
    conn.close()
    assert halted_status == "open"
