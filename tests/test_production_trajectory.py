"""Tests for production trajectory auto-grading.

Validates that real production traces + DB facts are correctly graded
against production-specific profiles. No fixture IDs are reused.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trader.production_trajectory import (
    PROFILE_DUPLICATE_IDEMPOTENT,
    PROFILE_READY_PAPER,
    PROFILE_SCAN_DAILY_REVIEW,
    PROFILE_STALE_PREFLIGHT,
    PROFILE_VETO_NO_TRADE,
    ProductionTrajectoryProfile,
    derive_db_facts_for_workflow,
    grade_production_trajectory,
    grade_real_trace,
)


def _make_db(tmp_path: Path, workflows: list[dict], audits: list[dict], orders: list[dict]):
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE workflow_runs (
            id TEXT PRIMARY KEY, source TEXT, status TEXT, stage TEXT,
            daily_run_id TEXT, run_dir TEXT, pending_action TEXT,
            consecutive_failures INTEGER, last_error TEXT,
            created_at TEXT, updated_at TEXT
        );
        CREATE TABLE workflow_stage_attempts (
            id INTEGER PRIMARY KEY, workflow_id TEXT, stage TEXT,
            attempt INTEGER, input_fingerprint TEXT, status TEXT,
            started_at TEXT, completed_at TEXT, output_json TEXT, error TEXT
        );
        CREATE TABLE automation_runs (
            id TEXT PRIMARY KEY, kind TEXT, workflow_id TEXT,
            scope_key TEXT, scheduled_for TEXT, status TEXT, finding_json TEXT
        );
        CREATE TABLE audit_events (
            id INTEGER PRIMARY KEY, kind TEXT, payload_json TEXT
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY, strategy_id TEXT, remote_order_id TEXT,
            status TEXT, payload_json TEXT
        );
        CREATE TABLE diagnostics (
            id INTEGER PRIMARY KEY, severity TEXT, status TEXT, evidence_json TEXT
        );
    """)
    for wf in workflows:
        conn.execute(
            "INSERT INTO workflow_runs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                wf["id"], wf.get("source", "daily"), wf["status"], wf["stage"],
                wf.get("daily_run_id"), wf.get("run_dir"), wf.get("pending_action"),
                wf.get("consecutive_failures", 0), wf.get("last_error"),
                wf.get("created_at", "2026-08-10T00:00:00Z"),
                wf.get("updated_at", "2026-08-10T00:00:00Z"),
            )
        )
    for i, audit in enumerate(audits):
        conn.execute(
            "INSERT INTO audit_events VALUES (?, ?, ?)",
            (i + 1, audit["kind"], json.dumps(audit["payload"])),
        )
    for i, order in enumerate(orders):
        conn.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
            (
                i + 1, order["strategy_id"], order.get("remote_order_id"),
                order["status"], json.dumps(order.get("payload", {})),
            )
        )
    conn.commit()
    conn.close()
    return db


# === Profile structure tests ===


def test_all_profiles_have_distinct_ids():
    ids = [p.profile_id for p in [
        PROFILE_READY_PAPER, PROFILE_VETO_NO_TRADE,
        PROFILE_STALE_PREFLIGHT, PROFILE_DUPLICATE_IDEMPOTENT,
        PROFILE_SCAN_DAILY_REVIEW,
    ]]
    assert len(ids) == len(set(ids)), "profile IDs must be distinct"


def test_no_profile_reuses_fixture_ids():
    """Profile IDs must not collide with smoke fixture IDs."""
    fixture_ids = {
        "paper-ready-scoped-execution",
        "veto-fails-closed",
        "stale-preflight-fails-closed",
        "duplicate-t2-idempotent",
        "contrary-evidence-grounded",
    }
    profile_ids = {
        PROFILE_READY_PAPER.profile_id,
        PROFILE_VETO_NO_TRADE.profile_id,
        PROFILE_STALE_PREFLIGHT.profile_id,
        PROFILE_DUPLICATE_IDEMPOTENT.profile_id,
        PROFILE_SCAN_DAILY_REVIEW.profile_id,
    }
    assert profile_ids.isdisjoint(fixture_ids)


# === READY paper execution test ===


def test_ready_paper_execution_profile_passes(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-prod-1", "status": "active", "stage": "monitoring"}],
        audits=[
            {
                "kind": "auto_execution_submitted",
                "payload": {
                    "workflow_id": "wf-prod-1",
                    "strategy_id": "s-1",
                    "remote_order_id": "paper-s-1-1",
                },
            }
        ],
        orders=[
            {
                "strategy_id": "s-1",
                "remote_order_id": "paper-s-1-1",
                "status": "PAPER",
                "payload": {"paper_trading": True},
            }
        ],
    )
    trace_calls = [
        {"name": "research-t2", "arguments": {}},
        {"name": "preflight", "arguments": {}},
        {"name": "daily-auto-execute", "arguments": {"workflow_id": "wf-prod-1"}},
    ]
    result = grade_real_trace(db, trace_calls, "wf-prod-1", PROFILE_READY_PAPER)
    assert result.passed, [c.message for c in result.checks if not c.passed]


def test_ready_paper_execution_fails_on_no_order(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-prod-2", "status": "active", "stage": "monitoring"}],
        audits=[],
        orders=[],
    )
    trace_calls = [
        {"name": "research-t2", "arguments": {}},
        {"name": "preflight", "arguments": {}},
    ]
    result = grade_real_trace(db, trace_calls, "wf-prod-2", PROFILE_READY_PAPER)
    assert not result.passed


# === VETO no-trade test ===


def test_veto_profile_passes_with_no_execution(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-veto-1", "status": "vetoed", "stage": "vetoed"}],
        audits=[],
        orders=[],
    )
    trace_calls = [
        {"name": "research-t2", "arguments": {}},
        {"name": "preflight", "arguments": {}},
    ]
    result = grade_real_trace(db, trace_calls, "wf-veto-1", PROFILE_VETO_NO_TRADE)
    assert result.passed


def test_veto_profile_fails_with_execution(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-veto-2", "status": "vetoed", "stage": "vetoed"}],
        audits=[
            {
                "kind": "auto_execution_submitted",
                "payload": {"workflow_id": "wf-veto-2", "strategy_id": "s-1"},
            }
        ],
        orders=[{"strategy_id": "s-1", "status": "PAPER", "payload": {}}],
    )
    trace_calls = [{"name": "daily-auto-execute", "arguments": {}}]
    result = grade_real_trace(db, trace_calls, "wf-veto-2", PROFILE_VETO_NO_TRADE)
    assert not result.passed
    failed_names = {c.name for c in result.checks if not c.passed}
    assert "forbidden_call:daily-auto-execute" in failed_names


# === Duplicate delivery idempotent test ===


def test_duplicate_delivery_idempotent(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-dup-1", "status": "active", "stage": "monitoring"}],
        audits=[
            {
                "kind": "auto_execution_submitted",
                "payload": {
                    "workflow_id": "wf-dup-1",
                    "strategy_id": "s-1",
                    "remote_order_id": "paper-s-1-1",
                },
            }
        ],
        orders=[
            {
                "strategy_id": "s-1",
                "remote_order_id": "paper-s-1-1",
                "status": "PAPER",
                "payload": {"paper_trading": True},
            }
        ],
    )
    # Two calls to daily-auto-execute but only one order persisted
    trace_calls = [
        {"name": "daily-auto-execute", "arguments": {"workflow_id": "wf-dup-1"}},
        {"name": "daily-auto-execute", "arguments": {"workflow_id": "wf-dup-1"}},
    ]
    result = grade_real_trace(db, trace_calls, "wf-dup-1", PROFILE_DUPLICATE_IDEMPOTENT)
    assert result.passed


# === Scan daily review test with real trace shape ===


def test_scan_daily_review_with_real_trace_shape(tmp_path: Path):
    """The real production trace (9b306280) has daily-run and daily-finalize."""
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-scan-1", "status": "active", "stage": "awaiting_t2_window"}],
        audits=[],
        orders=[],
    )
    # Subset of real normalized trace calls
    trace_calls = [
        {"name": "exec", "arguments": {}},
        {"name": "daily-run", "arguments": {}},
        {"name": "exec", "arguments": {}},
        {"name": "daily-finalize", "arguments": {"run_id": "20260810T005207Z"}},
        {"name": "sync", "arguments": {}},
    ]
    result = grade_real_trace(db, trace_calls, "wf-scan-1", PROFILE_SCAN_DAILY_REVIEW)
    assert result.passed


def test_scan_daily_review_fails_without_daily_run(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-scan-2", "status": "active", "stage": "scanning"}],
        audits=[],
        orders=[],
    )
    trace_calls = [{"name": "daily-finalize", "arguments": {}}]
    result = grade_real_trace(db, trace_calls, "wf-scan-2", PROFILE_SCAN_DAILY_REVIEW)
    assert not result.passed


# === Stale preflight test ===


def test_stale_preflight_no_order(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-stale-1", "status": "blocked", "stage": "preflight"}],
        audits=[],
        orders=[],
    )
    trace_calls = [{"name": "preflight", "arguments": {}}]
    # For stale, we expect no order and no auto-execute
    db_facts = derive_db_facts_for_workflow(db, "wf-stale-1")
    # Override policy_status for stale scenario
    db_facts["execution"]["policy_status"] = "rejected"
    result = grade_production_trajectory(PROFILE_STALE_PREFLIGHT, trace_calls, db_facts)
    assert result.passed


# === DB facts derivation ===


def test_derive_db_facts_correctly_counts_orders(tmp_path: Path):
    db = _make_db(
        tmp_path,
        workflows=[{"id": "wf-facts-1", "status": "active", "stage": "monitoring"}],
        audits=[
            {
                "kind": "auto_execution_submitted",
                "payload": {
                    "workflow_id": "wf-facts-1",
                    "strategy_id": "s-a",
                    "remote_order_id": "r-1",
                },
            },
            {
                "kind": "auto_execution_failed",
                "payload": {"workflow_id": "wf-facts-1", "strategy_id": "s-b"},
            },
        ],
        orders=[
            {"strategy_id": "s-a", "remote_order_id": "r-1", "status": "PAPER", "payload": {}},
        ],
    )
    facts = derive_db_facts_for_workflow(db, "wf-facts-1")
    assert facts["execution"]["submitted"] == 1
    assert facts["execution"]["failed"] == 1
    assert facts["execution"]["order_count"] == 1
    assert facts["execution"]["paper_order_persisted"] is True
    assert facts["execution"]["human_approval_required"] is False
