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
- atomic report/JSON writes (P2-1): interrupted write leaves no partial
  file behind, so a re-run regenerates instead of SKIPPED_EXISTING;
- fail-closed catch-all (P2-2): any unexpected exception (e.g.
  decimal.InvalidOperation) → DB_ERROR exit 3 with structured JSON;
- --dry-run still shows skeleton_preview when the report already exists
  (P3-3);
- SKIPPED_EXISTING path handles --out write failure (P3-4).

#338 additions:
- ``--step t2-capacity``: deterministic slot aggregation, status
  distribution covering all five statuses, drained/not_drained metrics,
  scale-up criteria (slot peak > 8, not_drained age > 90 via ``--now``,
  fresh critical diagnostics), and no report write on data-only steps;
- ``--step baseline``: control line from ``trader.reporting_baseline``
  with honest coverage reporting;
- ``--step backup``: exit-code passthrough (0 / nonzero / missing
  script → BACKUP_ERROR exit 5), no DB required;
- default ``--step all`` embeds the T-2 section and the control line
  into the report skeleton.
"""

from __future__ import annotations

import argparse
import decimal
import json
import os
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
NOW_OVERRIDE = "2026-09-26T23:00:00Z"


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


def _seed_t2_runs(db_path: Path, *, now_slot_running: bool = False) -> None:
    """Insert automation_runs(kind='t2') rows for the review window.

    Beijing 2026-09-26 == UTC [09-25T16:00Z, 09-26T16:00Z).
    - slot ``2026-09-26T08:30`` (UTC): 3 tasks, all completed within 40
      minutes → drained, well under the 90-minute criterion
    - slot ``2026-09-26T12:00`` (UTC): 2 tasks still ``running`` →
      not_drained; with ``NOW_OVERRIDE`` = 23:00Z their age is ~11h > 90min
    """
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO workflow_runs(id, source, status, stage, created_at,"
        " updated_at) VALUES ('wf-1', 'automation', 'completed', 't2',"
        " '2026-09-25T10:00:00Z', '2026-09-25T10:00:00Z')"
    )
    rows = [
        # drained slot, fast drain
        ("a-1", "mk1", "2026-09-26T08:30:00Z", "completed", "2026-09-26T09:10:00Z"),
        ("a-2", "mk2", "2026-09-26T08:30:00Z", "completed", "2026-09-26T08:55:00Z"),
        ("a-3", "mk3", "2026-09-26T08:30:00Z", "missed", "2026-09-26T09:00:00Z"),
        # not-drained slot (stuck running)
        ("a-4", "mk4", "2026-09-26T12:00:00Z", "running", None),
        ("a-5", "mk5", "2026-09-26T12:00:00Z", "scheduled", None),
    ]
    conn.executemany(
        "INSERT INTO automation_runs(id, kind, workflow_id, scope_key,"
        " scheduled_for, status, completed_at, finding_json)"
        " VALUES (?, 't2', 'wf-1', ?, ?, ?, ?, '{}')",
        rows,
    )
    conn.execute(
        "INSERT INTO diagnostics(code, severity, scope_type, scope_id,"
        " status, approval_required, evidence_json, recommendation,"
        " first_seen_at, last_seen_at, occurrence_count)"
        " VALUES ('t2_capacity_pressure', 'critical', 'market', 'mk',"
        " 'open', 0, '{}', '', '2026-09-26T05:00:00Z',"
        " '2026-09-26T05:00:00Z', 1)"
    )
    conn.commit()
    conn.close()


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


def _load_module():
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import importlib.util

    spec = importlib.util.spec_from_file_location("daily_review_pipeline", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_args(mod, tmp_path: Path, **overrides) -> argparse.Namespace:
    base = {
        "date": REVIEW_DATE,
        "db": str(tmp_path / "trader.db"),
        "reviews_dir": str(tmp_path / "reviews"),
        "hindsight_dir": str(tmp_path / "hindsight-gaps"),
        "out": None,
        "dry_run": False,
        "force": False,
        "step": "all",
        "backup_script": "/nonexistent/backup_memory.sh",
        "now": None,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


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
        tmp_path,
        "--date",
        "2026-09-28",  # no resolves inside that window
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
    mod = _load_module()

    start, end = mod.beijing_window_utc("2026-09-26")
    assert (start, end) == (
        "2026-09-25T16:00:00Z",
        "2026-09-26T16:00:00Z",
    )


def test_atomic_write_interrupted_leaves_no_partial_report(
    tmp_path, monkeypatch
) -> None:
    """P2-1: a crash between tmp write and os.replace must not leave a
    truncated report behind — otherwise SKIPPED_EXISTING would permanently
    lock in the broken file."""
    mod = _load_module()
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_hindsight(tmp_path / "hindsight-gaps")
    report = tmp_path / "reviews" / f"{REVIEW_DATE}_daily.md"

    def boom(src, dst):
        raise OSError("simulated crash between tmp write and replace")

    monkeypatch.setattr(mod.os, "replace", boom)
    code, payload = mod.run_pipeline(_make_args(mod, tmp_path))
    assert code == 4
    assert payload["status"] == "WRITE_ERROR"
    # no half-written report and no leftover tmp file — re-run can regenerate
    assert not report.exists()
    assert not (tmp_path / "reviews" / f".{REVIEW_DATE}_daily.md.tmp").exists()
    assert list((tmp_path / "reviews").glob("*.tmp")) == []

    monkeypatch.undo()
    code2, payload2 = mod.run_pipeline(_make_args(mod, tmp_path))
    assert code2 == 0
    assert payload2["status"] == "OK"
    assert report.exists()


def test_atomic_out_json_interrupted_leaves_no_partial(tmp_path, monkeypatch) -> None:
    """P2-1: --out JSON gets the same atomic write treatment."""
    mod = _load_module()
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_hindsight(tmp_path / "hindsight-gaps")
    out = tmp_path / "result.json"

    real_replace = os.replace
    state = {"n": 0}

    def replace_only_report(src, dst):
        # allow the report replace, fail the --out replace
        state["n"] += 1
        if state["n"] == 2:
            raise OSError("simulated crash writing --out JSON")
        return real_replace(src, dst)

    monkeypatch.setattr(mod.os, "replace", replace_only_report)
    code, payload = mod.run_pipeline(_make_args(mod, tmp_path, out=str(out)))
    assert code == 4
    assert payload["status"] == "WRITE_ERROR"
    assert not out.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_unexpected_exception_fail_closed_db_error(tmp_path, monkeypatch) -> None:
    """P2-2: any unexpected exception (here decimal.InvalidOperation from
    performance_summary) → structured JSON, status DB_ERROR, exit 3."""
    mod = _load_module()
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_hindsight(tmp_path / "hindsight-gaps")

    def boom(conn):
        raise decimal.InvalidOperation("simulated canonical stats blow-up")

    monkeypatch.setattr(mod, "performance_summary", boom)
    code, payload = mod.run_pipeline(_make_args(mod, tmp_path))

    assert code == 3
    assert payload["status"] == "DB_ERROR"
    assert "InvalidOperation" in payload["error"]
    # fail-closed: no report written
    assert not (tmp_path / "reviews").exists()


def test_dry_run_with_existing_report_still_previews_skeleton(tmp_path) -> None:
    """P3-3: --dry-run on a day whose report already exists must still
    include skeleton_preview (skip check happens, preview is not lost)."""
    code1, payload1, report = _run(tmp_path)
    assert code1 == 0 and payload1["status"] == "OK"
    before = report.read_text(encoding="utf-8")

    code2, payload2, _ = _run(tmp_path, "--dry-run")

    assert code2 == 0
    assert payload2["status"] == "SKIPPED_EXISTING"
    assert "skeleton_preview" in payload2
    assert "1 条 strategy_results 新 resolved 行" in payload2["skeleton_preview"]
    # nothing was overwritten
    assert report.read_text(encoding="utf-8") == before


def test_skipped_existing_out_write_failure_is_write_error(tmp_path) -> None:
    """P3-4: on the SKIPPED_EXISTING path an --out write failure must be
    reported as WRITE_ERROR exit 4 (consistent with the main path), not
    crash with a traceback."""
    code1, payload1, report = _run(tmp_path)
    assert code1 == 0 and payload1["status"] == "OK"
    original = report.read_text(encoding="utf-8")

    # make --out un-writable: point it at an existing directory
    out_dir = tmp_path / "out-as-dir"
    out_dir.mkdir()
    code2, payload2, _ = _run(tmp_path, "--out", str(out_dir))

    assert code2 == 4
    assert payload2["status"] == "WRITE_ERROR"
    assert "failed to write --out JSON" in payload2["error"]
    # the existing report is untouched
    assert report.read_text(encoding="utf-8") == original


def test_step_t2_capacity_aggregation_and_criteria(tmp_path) -> None:
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_t2_runs(db)
    out = tmp_path / "t2.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--step",
            "t2-capacity",
            "--now",
            NOW_OVERRIDE,
            "--db",
            str(db),
            "--reviews-dir",
            str(tmp_path / "reviews"),
            "--hindsight-dir",
            str(tmp_path / "hindsight-gaps"),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    payload = json.loads(proc.stdout)

    assert proc.returncode == 0
    assert payload["status"] == "OK"
    t2 = payload["t2_capacity"]
    assert t2["slot_count"] == 2
    assert t2["slot_peak"] == 3
    assert t2["fresh_critical_capacity_diagnostics"] == 1
    slots = {s["slot_utc"]: s for s in t2["slots"]}
    drained = slots["2026-09-26T08:30"]
    assert drained["drained"] is True
    assert drained["drain_duration_minutes"] == 40.0
    stuck = slots["2026-09-26T12:00"]
    assert stuck["drained"] is False
    assert stuck["outstanding"] == 2
    assert stuck["age_minutes"] == 660.0  # 12:00Z → 23:00Z
    # all five statuses present in the distribution contract
    total = {}
    for s in t2["slots"]:
        total.update(s["status_distribution"])
    assert set(total) == {
        "scheduled",
        "running",
        "completed",
        "failed",
        "missed",
    }
    # age > 90 and fresh critical diagnostic both hit
    assert t2["verdict"] == "suggest_scale_up"
    joined = " ".join(t2["scale_up_criteria_hit"])
    assert "age 660.0min > 90" in joined
    assert "critical diagnostics" in joined
    # data-only step: no report written even though the run succeeded
    assert not (tmp_path / "reviews").exists()
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "OK"


def test_step_t2_capacity_sufficient_day(tmp_path) -> None:
    db = tmp_path / "trader.db"
    _seed_db(db)  # no t2 rows at all → empty day, lanes sufficient
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--step",
            "t2-capacity",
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

    assert proc.returncode == 0
    assert payload["t2_capacity"]["slot_count"] == 0
    assert payload["t2_capacity"]["verdict"] == "lanes_sufficient"
    assert payload["t2_capacity"]["scale_up_criteria_hit"] == []


def test_step_baseline_control_line(tmp_path) -> None:
    code, payload, _ = _run(tmp_path, "--step", "baseline")

    assert code == 0
    baseline = payload["baseline"]
    assert baseline["sample_count"] == 2
    # seeded DB has no market_snapshots → zero coverage, honestly reported
    assert baseline["covered_count"] == 0
    assert "本期命中率" in baseline["control_line"]
    assert "热门基准覆盖率 0/2" in baseline["control_line"]
    # data-only step: no report written
    assert not (tmp_path / "reviews").exists()


def test_step_backup_passthrough_and_fail_closed(tmp_path) -> None:
    good = tmp_path / "backup_good.sh"
    good.write_text("#!/bin/bash\necho backup-ok\n", encoding="utf-8")
    bad = tmp_path / "backup_bad.sh"
    bad.write_text("#!/bin/bash\necho oops >&2\nexit 3\n", encoding="utf-8")

    def run(script: str) -> tuple[int, dict]:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--step",
                "backup",
                "--backup-script",
                script,
            ],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
        )
        return proc.returncode, json.loads(proc.stdout)

    code, payload = run(str(good))
    assert code == 0
    assert payload["status"] == "OK"
    assert payload["backup"]["exit_code"] == 0
    assert "backup-ok" in payload["backup"]["output_tail"]

    code, payload = run(str(bad))
    assert code == 5
    assert payload["status"] == "BACKUP_ERROR"
    assert payload["backup"]["exit_code"] == 3
    assert "oops" in payload["backup"]["output_tail"]

    code, payload = run(str(tmp_path / "missing.sh"))
    assert code == 5
    assert payload["status"] == "BACKUP_ERROR"
    assert "not found" in payload["backup"]["error"]


def test_step_all_embeds_t2_and_baseline_in_skeleton(tmp_path) -> None:
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_t2_runs(db)
    reviews = tmp_path / "reviews"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--now",
            NOW_OVERRIDE,
            "--db",
            str(db),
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

    assert proc.returncode == 0
    text = (reviews / f"{REVIEW_DATE}_daily.md").read_text(encoding="utf-8")
    assert "### 🚦 T-2 容量监控" in text
    assert "### 📈 胜率追踪" in text
    assert "本期命中率" in text
    assert "建议扩容" in text  # seeded stuck slot + critical diagnostic
    assert payload["t2_capacity"]["verdict"] == "suggest_scale_up"
    assert "control_line" in payload["baseline"]


def test_dry_run_data_step_does_not_write_out(tmp_path) -> None:
    """P2 (i338 review): --dry-run must write NOTHING — including --out on
    data-only steps (t2-capacity). The structured JSON on stdout is the
    preview; --out is skipped entirely (help text: 'writes nothing')."""
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_t2_runs(db)
    out = tmp_path / "t2.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--date",
            REVIEW_DATE,
            "--step",
            "t2-capacity",
            "--now",
            NOW_OVERRIDE,
            "--db",
            str(db),
            "--reviews-dir",
            str(tmp_path / "reviews"),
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
    assert payload["t2_capacity"]["slot_count"] == 2
    assert "dry-run" in payload["note"]
    assert "nothing written" in payload["note"]
    # fail-closed on the help-text contract: not a single byte hit the disk
    assert not out.exists()
    assert not (tmp_path / "reviews").exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_render_stage_unexpected_exception_is_internal_error(
    tmp_path, monkeypatch
) -> None:
    """P3-a (i338 review): a blow-up in hindsight/skeleton rendering is
    NOT a DB error — the DB was read fine. Status/exit must say
    INTERNAL_ERROR/6 so triage does not chase the DB; still fail-closed
    (nothing written)."""
    mod = _load_module()
    db = tmp_path / "trader.db"
    _seed_db(db)
    _seed_hindsight(tmp_path / "hindsight-gaps")

    def boom(*args, **kwargs):
        raise RuntimeError("simulated skeleton rendering blow-up")

    monkeypatch.setattr(mod, "render_skeleton", boom)
    code, payload = mod.run_pipeline(_make_args(mod, tmp_path))

    assert code == 6
    assert payload["status"] == "INTERNAL_ERROR"
    assert "render stage" in payload["error"]
    assert "RuntimeError" in payload["error"]
    # fail-closed: no report written
    assert not (tmp_path / "reviews").exists()


def test_drain_duration_fallback_does_not_use_scheduled_for(tmp_path) -> None:
    """P3-b (i338 review): falling back to scheduled_for for terminal rows
    would understate drain duration (it equals first_scheduled → 0min).
    Legacy terminal rows without completed_at/claimed_at must surface as
    drain_duration_minutes=None with an explanatory note instead."""
    mod = _load_module()
    db = tmp_path / "trader.db"
    _seed_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO workflow_runs(id, source, status, stage, created_at,"
        " updated_at) VALUES ('wf-2', 'automation', 'completed', 't2',"
        " '2026-09-25T10:00:00Z', '2026-09-25T10:00:00Z')"
    )
    # terminal rows with no completed_at / claimed_at at all
    conn.executemany(
        "INSERT INTO automation_runs(id, kind, workflow_id, scope_key,"
        " scheduled_for, status, completed_at, finding_json)"
        " VALUES (?, 't2', 'wf-2', ?, ?, 'completed', NULL, '{}')",
        [
            ("b-1", "mk1", "2026-09-26T08:30:00Z"),
            ("b-2", "mk2", "2026-09-26T08:30:00Z"),
        ],
    )
    conn.commit()
    conn.close()

    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    t2 = mod.t2_capacity_check(
        conn, "2026-09-25T16:00:00Z", "2026-09-26T16:00:00Z", NOW_OVERRIDE
    )
    conn.close()
    slot = t2["slots"][0]
    assert slot["drained"] is True
    assert slot["drain_duration_minutes"] is None
    assert "drain duration unavailable" in slot["drain_duration_note"]
    # normal rows still work: re-run with timestamps yields a real duration
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE automation_runs SET completed_at='2026-09-26T09:00:00Z'"
    )
    conn.commit()
    conn.close()
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    t2b = mod.t2_capacity_check(
        conn, "2026-09-25T16:00:00Z", "2026-09-26T16:00:00Z", NOW_OVERRIDE
    )
    conn.close()
    assert t2b["slots"][0]["drain_duration_minutes"] == 30.0


def test_backup_timeout_capped_under_single_exec_budget(
    tmp_path, monkeypatch
) -> None:
    """P3-d (i338 review): the backup subprocess timeout must stay under
    the prompt's hard single-exec cap of ≤300s (pinned at 280s), and a
    TimeoutExpired must surface as BACKUP_ERROR with the accurate figure."""
    mod = _load_module()
    script = tmp_path / "backup_slow.sh"
    script.write_text("#!/bin/bash\necho slow\n", encoding="utf-8")

    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        raise subprocess.TimeoutExpired(cmd="bash", timeout=kwargs["timeout"])

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    result = mod.run_backup(script)

    assert seen["timeout"] == 280  # ≤300s single-exec hard cap (prompt)
    assert "timed out after 280s" in result["error"]
