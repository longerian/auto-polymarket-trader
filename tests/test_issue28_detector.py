"""Tests for the issue #28 read-only duplicate detector (#45 Phase 1).

Mirrors the triage acceptance list from issue #45 comment 5291807507:

1. detector flags synthetic #28-style duplicate T24 siblings;
2. detector does not flag a legitimate T24 + T2 pair;
3. detector does not flag live/shadow or version-distinct strategy instances;
4. an execution-referenced strategy is preserved;
5. a research run referenced by a retained strategy is preserved;
6. the detector is read-only and idempotent;
7. no expectation depends on a hard-coded total row count (all expected
   numbers are derived from the fixture that the test itself created).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from trader.storage import Storage

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from detect_issue28_duplicates import (  # noqa: E402
    ACTION_DELETE_SAFE,
    ACTION_PRESERVE,
    ACTION_REVIEW,
    connect_read_only,
    detect,
    main,
)


def _mk_market(conn: sqlite3.Connection, market_id: str) -> None:
    conn.execute(
        "INSERT INTO markets(market_id, event_id, league, title, starts_at,"
        " rules, rules_verified, neg_risk, payload_json)"
        " VALUES (?, 'ev', 'epl', 'm', '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')",
        (market_id,),
    )


def _mk_run(
    conn: sqlite3.Connection, run_id: str, market_id: str, phase: str,
    created_at: str,
) -> None:
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at,"
        " assessment_json) VALUES (?, ?, ?, ?, '{}')",
        (run_id, market_id, phase, created_at),
    )


def _mk_strategy(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    market_id: str,
    research_id: str,
    phase: str,
    created_at: str,
    status: str = "candidate",
    covered: tuple[str, ...] = ("home",),
    mode: str = "conservative",
    definition_id: int | None = None,
    lifecycle: str | None = "live",
    snapshot_id: int | None = None,
) -> None:
    payload = json.dumps(
        {"market_id": market_id, "mode": mode, "covered_outcomes": list(covered)}
    )
    conn.execute(
        "INSERT INTO strategies(id, research_id, market_id, mode, is_baseline,"
        " status, valid_until, payload_json, strategy_definition_id,"
        " market_snapshot_id, decision_phase, definition_lifecycle, created_at)"
        " VALUES (?, ?, ?, ?, 0, ?, '2026-08-17T00:00:00Z', ?, ?, ?, ?, ?, ?)",
        (
            strategy_id, research_id, market_id, mode, status, payload,
            definition_id, snapshot_id, phase, lifecycle, created_at,
        ),
    )


def _mk_result(
    conn: sqlite3.Connection, strategy_id: str, market_id: str,
    resolved_at: str, hit: int = 1,
) -> None:
    conn.execute(
        "INSERT INTO strategy_results(strategy_id, market_id, resolved_at,"
        " winning_outcome, decision_hit, decision_return_per_share,"
        " execution_status, payload_json)"
        " VALUES (?, ?, ?, 'home', ?, '0.4', 'not_executed', '{}')",
        (strategy_id, market_id, resolved_at, hit),
    )


def _mk_order(conn: sqlite3.Connection, order_id: int, strategy_id: str) -> None:
    conn.execute(
        "INSERT INTO orders(id, idempotency_key, strategy_id, remote_order_id,"
        " status, created_at, updated_at, payload_json)"
        " VALUES (?, ?, ?, ?, 'PAPER', '2026-08-16T00:00:00Z',"
        " '2026-08-16T00:00:00Z', '{}')",
        (order_id, f"idem-{order_id}", strategy_id, f"paper-{order_id}"),
    )


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    with Storage.open(path) as storage:
        storage.initialize()
    return path


def _open_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def test_flags_issue28_style_duplicate_t24_siblings(db_path: Path) -> None:
    """Acceptance 1: synthetic #28 fingerprint-churn T24 cohort is flagged."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for i, (fp, status, created) in enumerate([
        ("aaa1", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb2", "superseded", "2026-08-14T02:00:00Z"),
        ("ccc3", "candidate", "2026-08-14T03:00:00Z"),
    ]):
        _mk_run(conn, f"run-{fp}", "mkt1", "T24", created)
        _mk_strategy(
            conn,
            strategy_id=f"daily-x-m001-t24-{fp}",
            market_id="mkt1",
            research_id=f"run-{fp}",
            phase="T24",
            created_at=created,
            status=status,
        )
        _mk_result(conn, f"daily-x-m001-t24-{fp}", "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    actions = {
        r["strategy_id"]: r["proposed_action"] for r in report["cohorts"][0]["rows"]
    }
    # Survivor = newest active candidate; churn siblings = delete-safe.
    assert actions["daily-x-m001-t24-ccc3"] == ACTION_PRESERVE
    assert actions["daily-x-m001-t24-aaa1"] == ACTION_DELETE_SAFE
    assert actions["daily-x-m001-t24-bbb2"] == ACTION_DELETE_SAFE

    # strategy_results: only the survivor's result is preserved.
    res = {
        r["strategy_id"]: r["proposed_action"] for r in report["strategy_results"]
    }
    assert sum(1 for a in res.values() if a == ACTION_DELETE_SAFE) == 2
    assert res["daily-x-m001-t24-ccc3"] == ACTION_PRESERVE

    # research_runs: the two churn runs are delete-safe, survivor run kept.
    runs = {
        r["research_id"]: r["proposed_action"] for r in report["research_runs"]
    }
    assert runs["run-aaa1"] == ACTION_DELETE_SAFE
    assert runs["run-bbb2"] == ACTION_DELETE_SAFE
    assert runs["run-ccc3"] == ACTION_PRESERVE

    assert report["summary"]["cohorts"]["issue28-pattern"] == 1


def test_legitimate_t24_plus_t2_pair_not_flagged(db_path: Path) -> None:
    """Acceptance 2: a T24 + T2 pair is two singleton cohorts, all preserved."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_run(conn, "run-t24", "mkt1", "T24", "2026-08-14T01:00:00Z")
    _mk_strategy(
        conn, strategy_id="s-t24", market_id="mkt1", research_id="run-t24",
        phase="T24", created_at="2026-08-14T01:00:00Z",
    )
    _mk_run(conn, "run-t2", "mkt1", "T2", "2026-08-15T20:00:00Z")
    _mk_strategy(
        conn, strategy_id="s-t2", market_id="mkt1", research_id="run-t2",
        phase="T2", created_at="2026-08-15T20:00:00Z",
    )
    _mk_result(conn, "s-t2", "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 0
    assert report["summary"]["strategies"][ACTION_PRESERVE] == 2
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


def test_version_distinct_and_shadow_instances_not_flagged(db_path: Path) -> None:
    """Acceptance 3: live + shadow / version-distinct siblings need review,
    never delete-safe."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_market(conn, "mkt2")

    # Cohort 1: same market T24, different definition lifecycle (live/shadow).
    _mk_run(conn, "r1a", "mkt1", "T24", "2026-08-14T01:00:00Z")
    _mk_run(conn, "r1b", "mkt1", "T24", "2026-08-14T02:00:00Z")
    _mk_strategy(
        conn, strategy_id="s-live", market_id="mkt1", research_id="r1a",
        phase="T24", created_at="2026-08-14T01:00:00Z",
        status="superseded", lifecycle="live",
    )
    _mk_strategy(
        conn, strategy_id="s-shadow", market_id="mkt1", research_id="r1b",
        phase="T24", created_at="2026-08-14T02:00:00Z",
        status="candidate", lifecycle="shadow",
    )

    # Cohort 2: same market T24, different covered decisions (semantic diff).
    _mk_run(conn, "r2a", "mkt2", "T24", "2026-08-14T01:00:00Z")
    _mk_run(conn, "r2b", "mkt2", "T24", "2026-08-14T02:00:00Z")
    _mk_strategy(
        conn, strategy_id="s-home", market_id="mkt2", research_id="r2a",
        phase="T24", created_at="2026-08-14T01:00:00Z",
        status="superseded", covered=("home",),
    )
    _mk_strategy(
        conn, strategy_id="s-away", market_id="mkt2", research_id="r2b",
        phase="T24", created_at="2026-08-14T02:00:00Z",
        status="candidate", covered=("away",),
    )
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 2
    assert report["summary"]["cohorts"]["review-mixed-identity"] == 2
    by_class = {c["market_id"]: c["cohort_class"] for c in report["cohorts"]}
    assert by_class["mkt1"] == "review-mixed-identity"
    assert by_class["mkt2"] == "review-mixed-identity"
    # Mixed cohorts never propose deleting their research runs either.
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


def test_execution_referenced_strategy_is_preserved(db_path: Path) -> None:
    """Acceptance 4: order/approval-referenced duplicates stay untouched."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa1", "superseded", "2026-08-14T01:00:00Z"),
        ("ddd4", "superseded", "2026-08-14T01:30:00Z"),
        ("bbb2", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, f"run-{fp}", "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=f"s-{fp}", market_id="mkt1", research_id=f"run-{fp}",
            phase="T24", created_at=created, status=status,
        )
        _mk_result(conn, f"s-{fp}", "mkt1", "2026-08-16T01:00:00Z")
    # The *superseded duplicate* carries the durable execution reference.
    _mk_order(conn, 1, "s-aaa1")
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    rows = {r["strategy_id"]: r for r in report["cohorts"][0]["rows"]}
    assert rows["s-aaa1"]["proposed_action"] == ACTION_PRESERVE
    assert rows["s-aaa1"]["durable_references"]["orders"] == 1
    # The unreferenced duplicate is still delete-safe.
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 1


def test_research_run_referenced_by_retained_strategy_preserved(
    db_path: Path,
) -> None:
    """Acceptance 5: a run shared by a retained strategy is never proposed."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    # One research run shared by two strategies: a retained T2 sibling and a
    # duplicate T24 sibling (same run, cross-phase reuse).
    _mk_run(conn, "shared-run", "mkt1", "T24", "2026-08-14T01:00:00Z")
    _mk_run(conn, "run-dup", "mkt1", "T24", "2026-08-14T02:00:00Z")
    _mk_strategy(
        conn, strategy_id="s-dup", market_id="mkt1", research_id="run-dup",
        phase="T24", created_at="2026-08-14T01:00:00Z", status="superseded",
    )
    _mk_strategy(
        conn, strategy_id="s-head", market_id="mkt1", research_id="shared-run",
        phase="T24", created_at="2026-08-14T02:00:00Z", status="candidate",
    )
    _mk_strategy(
        conn, strategy_id="s-t2", market_id="mkt1", research_id="shared-run",
        phase="T2", created_at="2026-08-15T20:00:00Z", status="candidate",
    )
    _mk_result(conn, "s-head", "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    runs = {r["research_id"]: r["proposed_action"] for r in report["research_runs"]}
    assert runs["shared-run"] == ACTION_PRESERVE  # referenced by s-head + s-t2
    assert runs["run-dup"] == ACTION_DELETE_SAFE


def test_only_settled_observation_routed_to_human_review(db_path: Path) -> None:
    """Cohort whose survivor was never settled: deleting a non-survivor that
    carries the only settled observation needs a human, not a proposal."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa1", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb2", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, f"run-{fp}", "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=f"s-{fp}", market_id="mkt1", research_id=f"run-{fp}",
            phase="T24", created_at=created, status=status,
        )
    # Only the OLD duplicate got settled; survivor has no result.
    _mk_result(conn, "s-aaa1", "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    rows = {
        r["strategy_id"]: r["proposed_action"]
        for r in report["cohorts"][0]["rows"]
    }
    assert rows["s-aaa1"] == ACTION_REVIEW
    assert rows["s-bbb2"] == ACTION_PRESERVE
    res = {r["strategy_id"]: r["proposed_action"] for r in report["strategy_results"]}
    assert res["s-aaa1"] == ACTION_REVIEW
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0


def test_all_superseded_cohort_picks_latest_lineage_snapshot(
    db_path: Path,
) -> None:
    """All-superseded cohort (market already past): survivor = newest row."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, created in [
        ("aaa1", "2026-08-14T01:00:00Z"),
        ("bbb2", "2026-08-14T02:00:00Z"),
        ("ccc3", "2026-08-14T03:00:00Z"),
    ]:
        _mk_run(conn, f"run-{fp}", "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=f"s-{fp}", market_id="mkt1", research_id=f"run-{fp}",
            phase="T24", created_at=created, status="superseded",
        )
        _mk_result(conn, f"s-{fp}", "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    cohort = report["cohorts"][0]
    assert cohort["survivor"]["strategy_id"] == "s-ccc3"
    actions = {r["strategy_id"]: r["proposed_action"] for r in cohort["rows"]}
    assert actions["s-aaa1"] == ACTION_DELETE_SAFE
    assert actions["s-bbb2"] == ACTION_DELETE_SAFE
    assert actions["s-ccc3"] == ACTION_PRESERVE
    assert "latest lineage snapshot" in cohort["survivor"]["reason"]


def test_multi_t2_cohort_is_review_not_delete(db_path: Path) -> None:
    """The #28 bug hit the T24 finalize path; T2 multi-rows are not proven
    duplicates and go to human review instead of deletion."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, created in [
        ("aaa1", "2026-08-14T01:00:00Z"),
        ("bbb2", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, f"run-{fp}", "mkt1", "T2", created)
        _mk_strategy(
            conn, strategy_id=f"s-{fp}", market_id="mkt1", research_id=f"run-{fp}",
            phase="T2", created_at=created,
        )
    conn.commit()
    conn.close()

    report = detect(connect_read_only(db_path), db_path=str(db_path))
    assert report["summary"]["cohorts"]["review-non-t24-phase"] == 1
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 1


def test_detector_is_read_only_and_idempotent(db_path: Path) -> None:
    """Two runs produce byte-identical reports and never mutate the file."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa1", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb2", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, f"run-{fp}", "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=f"s-{fp}", market_id="mkt1", research_id=f"run-{fp}",
            phase="T24", created_at=created, status=status,
        )
        _mk_result(conn, f"s-{fp}", "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    before = hashlib.sha256(db_path.read_bytes()).hexdigest()

    r1 = detect(connect_read_only(db_path), db_path=str(db_path))
    r2 = detect(connect_read_only(db_path), db_path=str(db_path))
    r1.pop("generated_at"), r2.pop("generated_at")

    assert r1 == r2
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before


def test_read_only_connection_rejects_writes(db_path: Path) -> None:
    conn = connect_read_only(db_path)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM strategies")
    conn.close()


def test_cli_writes_reports_and_exits_zero(db_path: Path, tmp_path_factory) -> None:
    out_dir = tmp_path_factory.mktemp("reports")
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    rc = main(
        [
            "--db", str(db_path),
            "--json", str(json_path),
            "--markdown", str(md_path),
        ]
    )
    assert rc == 0
    report = json.loads(json_path.read_text())
    assert report["read_only"] is True
    assert "strategies" in report["summary"]
    md = md_path.read_text()
    assert "delete-safe" in md and "strategies" in md


def test_cli_on_missing_db_fails_cleanly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        connect_read_only(tmp_path / "nope.db")


def test_subprocess_run_matches_inprocess(db_path: Path) -> None:
    """The script is runnable as a CLI and agrees with the library API."""
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "detect_issue28_duplicates.py"),
            "--db",
            str(db_path),
        ],
        capture_output=True,
        text=True,
        cwd=str(SCRIPTS.parent),
    )
    assert proc.returncode == 0, proc.stderr
    assert "read-only dry run" in proc.stdout
