"""Hermetic regression tests for issue #548 monitoring blind-spot fixes.

Covers both new guards:

P1 — ``scripts/gateway_lane_liveness.py``:
- healthy topology (4 T-2 lanes + 1 recovery, all enabled) → OK exit 0
- one T-2 lane disabled → ALERT exit 2 with named problem
- lane job missing entirely → ALERT exit 2
- gateway state DB missing → ERROR exit 3 (fail-closed, never fake OK)
- expected topology stays in sync with trader.automation
  T2_WORKER_CONCURRENCY (guards data-vs-code drift, #498 spirit)

P2 — ``settlement_freeze_check`` inside daily_review_pipeline:
- active match days with zero resolved rows → FROZEN
- new settlements present → OK
- no started matches at all (quiet day) → OK, not FROZEN
- integration: pipeline --dry-run embeds both guards in the skeleton
  and the structured JSON
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = PROJECT_ROOT / "scripts"
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(SCRIPTS))

from trader.automation import T2_WORKER_CONCURRENCY  # noqa: E402


def _build_state_db(path: Path, lanes: list[tuple[str, int]]) -> None:
    """Create a minimal gateway state DB with the given cron_jobs rows.
    ``lanes`` is a list of (job_name, enabled) tuples."""
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE cron_jobs (
              store_key TEXT NOT NULL,
              job_id TEXT NOT NULL,
              declaration_key TEXT,
              owner_agent_id TEXT,
              name TEXT NOT NULL,
              description TEXT,
              enabled INTEGER NOT NULL,
              agent_id TEXT,
              payload_kind TEXT NOT NULL,
              job_json TEXT NOT NULL,
              state_json TEXT NOT NULL DEFAULT '{}',
              runtime_updated_at_ms INTEGER,
              schedule_identity TEXT,
              sort_order INTEGER NOT NULL DEFAULT 0,
              updated_at INTEGER NOT NULL,
              PRIMARY KEY (store_key, job_id)
            ) STRICT
            """
        )
        for i, (name, enabled) in enumerate(lanes):
            conn.execute(
                "INSERT INTO cron_jobs (store_key, job_id, name, enabled,"
                " payload_kind, job_json, updated_at) VALUES (?,?,?,?,?,?,?)",
                ("gateway", f"job-{i}", name, enabled, "prompt", "{}", 0),
            )
        conn.commit()
    finally:
        conn.close()


HEALTHY_LANES = [
    ("Polymarket T-2 Dispatcher（固定15分钟）", 1),
    ("Polymarket T-2 Dispatcher Lane B（固定15分钟）", 1),
    ("Polymarket T-2 Dispatcher Lane C（固定15分钟）", 1),
    ("Polymarket T-2 Dispatcher Lane D（固定15分钟）", 1),
    ("Polymarket Base recovery dispatcher", 1),
]


def test_liveness_healthy(tmp_path):
    import gateway_lane_liveness as gll

    db = tmp_path / "openclaw.sqlite"
    _build_state_db(db, HEALTHY_LANES)
    res = gll.check_lane_liveness(db)
    assert res["status"] == "OK"
    assert res["t2_enabled"] == 4
    assert res["recovery_enabled"] == 1


def test_liveness_disabled_lane_alerts(tmp_path):
    import gateway_lane_liveness as gll

    lanes = list(HEALTHY_LANES)
    lanes[1] = (lanes[1][0], 0)  # disable lane B
    db = tmp_path / "openclaw.sqlite"
    _build_state_db(db, lanes)
    res = gll.check_lane_liveness(db)
    assert res["status"] == "ALERT"
    assert any("disabled" in p for p in res["problems"])
    assert any("Lane B" in p for p in res["problems"])


def test_liveness_missing_lane_alerts(tmp_path):
    import gateway_lane_liveness as gll

    lanes = [l for i, l in enumerate(HEALTHY_LANES) if i != 2]  # drop lane C
    db = tmp_path / "openclaw.sqlite"
    _build_state_db(db, lanes)
    res = gll.check_lane_liveness(db)
    assert res["status"] == "ALERT"
    assert any("missing 1 T-2 lane" in p for p in res["problems"])


def test_liveness_missing_state_db_error(tmp_path):
    import gateway_lane_liveness as gll

    res = gll.check_lane_liveness(tmp_path / "nope.sqlite")
    assert res["status"] == "ERROR"
    assert res["error"]


def test_liveness_cli_exit_codes(tmp_path):
    db = tmp_path / "openclaw.sqlite"
    _build_state_db(db, HEALTHY_LANES)
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "gateway_lane_liveness.py"),
         "--state-db", str(db), "--json"],
        capture_output=True, text=True,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["status"] == "OK"


def test_liveness_ignores_non_lane_observer_jobs(tmp_path):
    """A future "T-2 Dispatcher 监控" watch cron (no 固定15分钟 marker)
    must NOT be counted as a lane (#548 review P3-2)."""
    import gateway_lane_liveness as gll

    lanes = HEALTHY_LANES + [
        ("Polymarket T-2 Dispatcher 监控观察", 1),
    ]
    db = tmp_path / "openclaw.sqlite"
    _build_state_db(db, lanes)
    res = gll.check_lane_liveness(db)
    assert res["status"] == "OK"
    assert res["t2_found"] == 4  # observer not miscounted


def test_expected_topology_syncs_with_automation_constant():
    import gateway_lane_liveness as gll

    assert gll.EXPECTED_T2_LANES == T2_WORKER_CONCURRENCY, (
        "gateway_lane_liveness EXPECTED_T2_LANES drifted from "
        "trader.automation.T2_WORKER_CONCURRENCY — update both together "
        "(#498 lane topology guard spirit)"
    )


# ---------- P2: settlement freeze detection ----------


def _build_trader_db(path: Path, started: list[str], resolved: list[str]):
    """Minimal trader DB: markets with starts_at dates, strategy_results
    rows with resolved_at timestamps."""
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE markets (market_id TEXT PRIMARY KEY,"
            " event_id TEXT NOT NULL, league TEXT NOT NULL, title TEXT"
            " NOT NULL, starts_at TEXT NOT NULL, rules TEXT NOT NULL,"
            " rules_verified INTEGER NOT NULL, neg_risk INTEGER NOT NULL,"
            " payload_json TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE strategy_results (strategy_id TEXT,"
            " market_id TEXT, resolved_at TEXT, winning_outcome TEXT,"
            " decision_hit INTEGER, execution_status TEXT,"
            " realized_pn REAL)"
        )
        for i, d in enumerate(started):
            conn.execute(
                "INSERT INTO markets VALUES (?,?,?,?,?,?,?,?,?)",
                (f"m{i}", "e", "l", "t", f"{d}T12:00:00Z", "r", 0, 0, "{}"),
            )
        for i, ts in enumerate(resolved):
            conn.execute(
                "INSERT INTO strategy_results VALUES (?,?,?,?,?,?,?)",
                ("s", f"m{i}", ts, "HOME", 1, "paper_settled", 1.0),
            )
        conn.commit()
    finally:
        conn.close()


def _freeze_result(tmp_path, started, resolved, date="2026-11-24"):
    import daily_review_pipeline as drp

    db = tmp_path / "trader.db"
    _build_trader_db(db, started, resolved)
    conn = drp._ro_connect(db)
    try:
        return drp.settlement_freeze_check(conn, date)
    finally:
        conn.close()


def test_freeze_detected_when_matches_but_no_resolves(tmp_path):
    res = _freeze_result(
        tmp_path,
        started=["2026-11-24", "2026-11-23", "2026-11-22"],
        resolved=["2026-11-10T10:00:00Z"],
    )
    assert res["status"] == "FROZEN"
    assert res["active_days"] == 3
    assert "#548" in res["problem"]


def test_no_freeze_when_settlements_flowing(tmp_path):
    res = _freeze_result(
        tmp_path,
        started=["2026-11-24", "2026-11-23", "2026-11-22"],
        resolved=["2026-11-23T10:00:00Z", "2026-11-22T10:00:00Z"],
    )
    assert res["status"] == "OK"


def test_quiet_days_without_matches_not_frozen(tmp_path):
    res = _freeze_result(tmp_path, started=[], resolved=[])
    assert res["status"] == "OK"
    assert res["active_days"] == 0


def test_freeze_heals_with_one_resolve_on_latest_day(tmp_path):
    # a settle on the review day itself unfreezes (T-2 lanes restored
    # 11/25 21:45 → 11/25 report must not cry FROZEN forever)
    res = _freeze_result(
        tmp_path,
        started=["2026-11-24", "2026-11-23", "2026-11-22"],
        resolved=["2026-11-24T13:00:00Z"],
        date="2026-11-24",
    )
    assert res["status"] == "OK"


def _seed_real_db(db_path: Path, started: list[str], resolved: list[str]):
    """Full-schema trader DB via trader.storage (same as
    test_daily_review_pipeline._seed_db) — the integration test needs
    performance_summary's real tables to work."""
    from trader.storage import Storage

    if db_path.exists():
        db_path.unlink()
    storage = Storage.open(db_path)
    storage.initialize()
    conn = sqlite3.connect(db_path)
    for i, d in enumerate(started):
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title,"
            " starts_at, rules, rules_verified, neg_risk, payload_json)"
            " VALUES (?, 'e1', 'EPL', ?, ?, '', 1, 0, '{}')",
            (f"m{i}", f"match {i}", f"{d}T12:00:00Z"),
        )
    for i, ts in enumerate(resolved):
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at,"
            " assessment_json) VALUES (?, ?, 'T2', ?, '{}')",
            (f"rr{i}", f"m{i}", ts),
        )
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode,"
            " is_baseline, status, valid_until, payload_json,"
            " decision_phase, created_at) VALUES"
            " (?, ?, ?, 'conservative', 0, 'settled', '2026-12-31T23:59:59Z',"
            " '{}', 'T2', ?)",
            (f"s{i}", f"rr{i}", f"m{i}", ts),
        )
        conn.execute(
            "INSERT INTO strategy_results(strategy_id, market_id,"
            " resolved_at, winning_outcome, decision_hit,"
            " decision_return_per_share, execution_status, realized_pnl,"
            " payload_json) VALUES (?, ?, ?, 'home', 1, '0.85',"
            " 'paper_settled', '1.00', '{}')",
            (f"s{i}", f"m{i}", ts),
        )
    conn.commit()
    conn.close()


def test_pipeline_embeds_guards(tmp_path):
    """--dry-run integration: both guards land in the structured JSON and
    the skeleton preview contains the #548 section."""
    import daily_review_pipeline as drp

    db = tmp_path / "trader.db"
    _seed_real_db(db, ["2026-11-24"], ["2026-11-24T10:00:00Z"])
    reviews = tmp_path / "reviews"
    hg = tmp_path / "hindsight-gaps"
    hg.mkdir()
    (hg / "state.json").write_text(
        json.dumps({"pending": [], "updated_at": None}), encoding="utf-8"
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "daily_review_pipeline.py"),
            "--step", "stats",
            "--dry-run",
            "--date", "2026-11-24",
            "--db", str(db),
            "--reviews-dir", str(reviews),
            "--hindsight-dir", str(hg),
        ],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] in ("OK", "NO_DATA")
    # lane guard runs fail-soft inside the pipeline: field exists, status
    # OK/ALERT/ERROR — presence is the contract (real gateway state may
    # not exist on CI; error must never break the report).
    assert "lane_guard" in payload
    assert payload["lane_guard"]["status"] in ("OK", "ALERT", "ERROR")
    assert "settlement_freeze" in payload
    assert payload["settlement_freeze"]["status"] == "OK"
    assert "548" in payload.get("skeleton_preview", "")
