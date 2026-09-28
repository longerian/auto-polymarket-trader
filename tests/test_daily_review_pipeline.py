"""Hermetic regression tests for scripts/daily_review_pipeline.py (#322).

Every test builds a throwaway trader DB (per-test AUTO_POLYMARKET_DB_PATH /
tmp_path), seeds markets / research_runs / strategies / strategy_results
rows directly, and drives the pipeline entrypoint as a subprocess exactly
the way the daily-review cron will invoke it.

Covered scenarios:
- a normal settlement day (rows in window → report + stats),
- an empty window day (0 resolves is a valid OK/NO_DATA outcome),
- idempotency (existing report untouched without --force, overwritten with),
- --dry-run writes nothing (report, --out, dirs),
- fail-closed: missing DB → DB_ERROR, no report written; bad --date →
  INPUT_ERROR.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "daily_review_pipeline.py"

REVIEW_DATE = "2026-09-26"
# Beijing [00:00,24:00) of 2026-09-26 == UTC [09-25T16:00Z, 09-26T16:00Z).
IN_WINDOW_AT = "2026-09-26T08:30:00Z"
OUT_OF_WINDOW_AT = "2026-09-27T01:00:00Z"


def _seed_db(db_path: Path) -> None:
    """Create schema + two settled rows (one in, one out of window).

    Re-seeding an existing file (idempotency tests call ``_run`` more than
    once) starts from a fresh DB: re-running ``initialize()`` on a DB whose
    strategies lack version snapshots trips the migration snapshot
    validation, and the migration path is not under test here.
    """
    if db_path.exists():
        db_path.unlink()
    from trader.storage import Storage

    storage = Storage.open(db_path)
    storage.initialize()

    conn = sqlite3.connect(db_path)
    conn.executemany(
        "INSERT INTO markets(market_id, event_id, league, title, starts_at,"
        " rules, rules_verified, neg_risk, payload_json)"
        " VALUES (?, 'e1', 'EPL', ?, '2026-09-25T18:00:00Z', '', 1, 0, '{}')",
        [
            ("m-in", "Arsenal vs Chelsea"),
            ("m-out", "Roma vs Lazio"),
        ],
    )
    conn.executemany(
        "INSERT INTO research_runs(id, market_id, phase, created_at,"
        " assessment_json) VALUES (?, ?, 'T2', '2026-09-25T10:00:00Z', '{}')",
        [("rr-1", "m-in"), ("rr-2", "m-out")],
    )
    conn.executemany(
        "INSERT INTO strategies(id, research_id, market_id, mode,"
        " is_baseline, status, valid_until, payload_json, decision_phase,"
        " created_at) VALUES"
        " (?, ?, ?, 'conservative', 0, 'settled',"
        " '2026-09-26T23:59:59Z', '{}', 'T2', '2026-09-25T10:05:00Z')",
        [("s-1", "rr-1", "m-in"), ("s-2", "rr-2", "m-out")],
    )
    conn.executemany(
        "INSERT INTO strategy_results(strategy_id, market_id, resolved_at,"
        " winning_outcome, decision_hit, decision_return_per_share,"
        " execution_status, realized_pnl, payload_json)"
        " VALUES (?, ?, ?, 'home', ?, '0.85', 'paper_settled', ?, '{}')",
        [
            ("s-1", "m-in", IN_WINDOW_AT, 1, "5.10"),
            ("s-2", "m-out", OUT_OF_WINDOW_AT, 0, "-1.00"),
        ],
    )
    conn.commit()
    conn.close()


def _seed_hindsight(hindsight_dir: Path) -> None:
    hindsight_dir.mkdir(parents=True, exist_ok=True)
    (hindsight_dir / "state.json").write_text(
        json.dumps(
            {
                "updated_at": "2026-09-25T00:00:00Z",
                "pending": [
                    {"market_id": "4019529", "match": "Celta vs Málaga"},
                ],
            }
        ),
        encoding="utf-8",
    )


def _run(tmp_path: Path, *extra: str) -> tuple[int, dict, Path | None]:
    db = tmp_path / "trader.db"
    _seed_db(db)
    reviews = tmp_path / "reviews"
    hindsight = tmp_path / "hindsight-gaps"
    _seed_hindsight(hindsight)
    out = tmp_path / "result.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--db",
            str(db),
            "--reviews-dir",
            str(reviews),
            "--hindsight-dir",
            str(hindsight),
            "--out",
            str(out),
            *extra,
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=None,
    )
    payload = json.loads(proc.stdout)
    return proc.returncode, payload, reviews / f"{REVIEW_DATE}_daily.md"


def test_normal_settlement_day_writes_report_and_stats(tmp_path) -> None:
    code, payload, report = _run(tmp_path)

    assert code == 0
    assert payload["status"] == "OK"
    assert payload["resolved_count"] == 1
    assert payload["hit_count"] == 1
    row = payload["day_settlements"][0]
    assert row["market_id"] == "m-in"
    assert row["execution_status"] == "paper_settled"
    assert row["realized_pnl"] == "5.10"

    text = report.read_text(encoding="utf-8")
    assert "1 条 strategy_results 新 resolved 行" in text
    assert "Arsenal vs Chelsea" in text
    # canonical cumulative spans the whole DB (both seeded rows)
    final = payload["canonical"]["canonical"]["final_production_decision"]
    assert final["distinct_markets"] == 2
    assert final["hit_count"] == 1
    # hindsight pending surfaced read-only
    assert payload["hindsight"]["pending_count"] == 1
    # placeholders for the LLM layer are present
    for marker in ("LLM:FILL:ATTRIBUTION", "LLM:FILL:TUNING"):
        assert marker in text


def test_empty_window_day_is_valid_no_data(tmp_path) -> None:
    code, payload, report = _run(
        tmp_path, "--date", "2026-09-28"  # no resolves inside that window
    )

    assert code == 0
    assert payload["status"] == "NO_DATA"
    assert payload["resolved_count"] == 0
    assert (tmp_path / "reviews" / "2026-09-28_daily.md").exists()
    assert "空窗日为合法结果" in (
        (tmp_path / "reviews" / "2026-09-28_daily.md").read_text(encoding="utf-8")
    )


def test_idempotent_existing_report_not_overwritten(tmp_path) -> None:
    code1, payload1, report = _run(tmp_path)
    assert code1 == 0 and payload1["status"] == "OK"
    original = report.read_text(encoding="utf-8")
    # LLM (or anyone) later fills in the placeholders by hand
    filled = original.replace(
        "<!-- LLM:FILL:TUNING 当日调优评估、参数变更、熔断状态 -->",
        "手工填写的调优结论",
    )
    report.write_text(filled, encoding="utf-8")

    code2, payload2, report = _run(tmp_path)

    assert code2 == 0
    assert payload2["status"] == "SKIPPED_EXISTING"
    # the hand-filled content survived the re-run
    assert "手工填写的调优结论" in report.read_text(encoding="utf-8")

    code3, payload3, report = _run(tmp_path, "--force")
    assert code3 == 0 and payload3["status"] == "OK"
    # --force regenerates the deterministic skeleton
    assert "手工填写的调优结论" not in report.read_text(encoding="utf-8")


def test_dry_run_writes_nothing(tmp_path) -> None:
    db = tmp_path / "trader.db"
    _seed_db(db)
    reviews = tmp_path / "reviews"
    out = tmp_path / "result.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--db",
            str(db),
            "--reviews-dir",
            str(reviews),
            "--hindsight-dir",
            str(tmp_path / "hindsight-gaps"),
            "--out",
            str(out),
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    payload = json.loads(proc.stdout)

    assert proc.returncode == 0
    assert payload["status"] == "OK"
    assert payload["resolved_count"] == 1
    # full skeleton preview is embedded, but nothing hit the disk
    assert "skeleton_preview" in payload
    assert not reviews.exists()
    assert not out.exists()


def test_fail_closed_missing_db_writes_no_report(tmp_path) -> None:
    reviews = tmp_path / "reviews"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--db",
            str(tmp_path / "nope.db"),
            "--reviews-dir",
            str(reviews),
            "--hindsight-dir",
            str(tmp_path / "hindsight-gaps"),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    payload = json.loads(proc.stdout)

    assert proc.returncode == 3
    assert payload["status"] == "DB_ERROR"
    # fail-closed: a broken DB must not masquerade as an empty day
    assert not reviews.exists()


def test_input_error_bad_date(tmp_path) -> None:
    db = tmp_path / "trader.db"
    _seed_db(db)
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            "2026/09/26",
            "--db",
            str(db),
            "--reviews-dir",
            str(tmp_path / "reviews"),
            "--hindsight-dir",
            str(tmp_path / "hindsight-gaps"),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    payload = json.loads(proc.stdout)

    assert proc.returncode == 2
    assert payload["status"] == "INPUT_ERROR"
    assert "bad --date" in payload["error"]


def test_hindsight_zone_missing_is_reported_not_fatal(tmp_path) -> None:
    code, payload, _ = _run(
        tmp_path,
        "--hindsight-dir",
        str(tmp_path / "absent-gaps"),
    )

    assert code == 0
    assert payload["status"] == "OK"
    assert "error" in payload["hindsight"]
    assert payload["hindsight"]["pending_count"] == 0


def test_beijing_window_utc_bounds() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "daily_review_pipeline", SCRIPT
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    start, end = mod.beijing_window_utc("2026-09-26")
    assert (start, end) == (
        "2026-09-25T16:00:00Z",
        "2026-09-26T16:00:00Z",
    )
