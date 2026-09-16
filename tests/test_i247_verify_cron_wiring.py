"""Issue #247: wire the #233 fail-closed verifier into the daily cycle.

Pins two pieces:

(a) ``scripts/football_ingest.py`` persists the per-source outcomes
    diagnostic JSON to a fixed path (``--outcomes-json``), in the exact
    report-JSON shape ``verify_ingest_outcomes.py`` accepts;
(b) ``scripts/verify_ingest_daily.py`` — the 09:50 cron entry point —
    fail-closes on missing/stale outcomes, initializes the baseline on
    the first GREEN run only, and passes ``--baseline`` afterwards.

All data is hermetic (tmp files, no network).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

import football_ingest as fi  # noqa: E402
from types import SimpleNamespace  # noqa: E402


GOOD_OUTCOMES = {
    "fetched_at": "2026-09-16T01:35:00+00:00",
    "outcomes": [
        {
            "provider": "football-data",
            "source": "E0/2026-27",
            "status": "fresh",
            "fixtures_written": 380,
            "teams_written": 20,
            "observations_recorded": 760,
            "error": None,
        },
        {
            "provider": "computed-elo",
            "source": "ratings/current",
            "status": "fresh",
            "fixtures_written": 0,
            "teams_written": 98,
            "observations_recorded": 98,
            "error": None,
        },
    ],
}


def _run_daily(outcomes: Path, baseline: Path, **kw):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "verify_ingest_daily.py"),
            "--outcomes", str(outcomes),
            "--baseline", str(baseline),
        ]
        + [str(x) for pair in kw.items() for x in (
            f"--{pair[0].replace('_', '-')}", str(pair[1])
        )],
        capture_output=True,
        text=True,
        cwd=REPO,
    )


# ---------------------------------------------------------------- (a)
def test_write_outcomes_json_shape_is_verifier_parseable(tmp_path):
    outcome = SimpleNamespace(
        provider="football-data",
        source="E0/2026-27",
        status="fresh",
        fixtures_written=380,
        teams_written=20,
        observations_recorded=760,
        error=None,
    )
    report = SimpleNamespace(outcomes=[outcome])
    target = tmp_path / "runs" / "ingest-outcomes.json"
    written = fi.write_outcomes_json(target, "2026-09-16T01:35:00+00:00",
                                     [report])
    assert written == target
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["fetched_at"] == "2026-09-16T01:35:00+00:00"
    assert data["outcomes"][0]["source"] == "E0/2026-27"

    # round-trip through the #233 verifier parser
    import verify_ingest_outcomes as vio
    fetched_at, outcomes, err = vio.parse_input(
        target.read_text(encoding="utf-8")
    )
    assert err is None, err
    assert fetched_at == "2026-09-16T01:35:00+00:00"
    assert len(outcomes) == 1
    assert outcomes[0].volume == 380 + 20 + 760


def test_write_outcomes_json_is_atomic_no_tmp_left(tmp_path):
    report = SimpleNamespace(outcomes=[])
    target = tmp_path / "ingest-outcomes.json"
    fi.write_outcomes_json(target, "t", [report])
    assert target.is_file()
    assert not (tmp_path / "ingest-outcomes.json.tmp").exists()


# ---------------------------------------------------------------- (b)
def test_daily_missing_outcomes_fail_closed(tmp_path):
    r = _run_daily(tmp_path / "nope.json", tmp_path / "base.json")
    assert r.returncode == 1
    assert "VERDICT: NOT GREEN" in r.stdout
    assert "not found" in r.stdout


def test_daily_stale_outcomes_fail_closed(tmp_path):
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(GOOD_OUTCOMES), encoding="utf-8")
    old = time.time() - 48 * 3600
    os.utime(outcomes, (old, old))
    r = _run_daily(outcomes, tmp_path / "base.json")
    assert r.returncode == 1
    assert "stale" in r.stdout


def test_daily_first_green_run_initializes_baseline(tmp_path):
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(GOOD_OUTCOMES), encoding="utf-8")
    baseline = tmp_path / "sub" / "ingest-outcome-baseline.json"
    r = _run_daily(outcomes, baseline)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "VERDICT: GREEN" in r.stdout
    assert "baseline initialized" in r.stdout
    snap = json.loads(baseline.read_text(encoding="utf-8"))
    assert "football-data/E0/2026-27" in snap["sources"]


def test_daily_second_run_uses_baseline_and_detects_shrink(tmp_path):
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(GOOD_OUTCOMES), encoding="utf-8")
    baseline = tmp_path / "base.json"

    r1 = _run_daily(outcomes, baseline)
    assert r1.returncode == 0
    assert baseline.is_file()

    # same file, still fresh -> second run carries shrink protection
    r2 = _run_daily(outcomes, baseline)
    assert r2.returncode == 0, r2.stdout
    assert "baseline initialized" not in r2.stdout

    # shrink E0 volume to zero -> NOT GREEN via baseline check
    shrunk = json.loads(json.dumps(GOOD_OUTCOMES))
    for o in shrunk["outcomes"]:
        if o["source"].startswith("E0"):
            o["fixtures_written"] = 0
            o["observations_recorded"] = 0
    outcomes.write_text(json.dumps(shrunk), encoding="utf-8")
    r3 = _run_daily(outcomes, baseline)
    assert r3.returncode == 1
    assert "shrink beyond threshold" in r3.stdout


def test_daily_fetch_failed_run_never_saves_baseline(tmp_path):
    bad = json.loads(json.dumps(GOOD_OUTCOMES))
    bad["outcomes"][0]["status"] = "fetch_failed"
    bad["outcomes"][0]["error"] = "ProviderFetchError: HTTP 502"
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(bad), encoding="utf-8")
    baseline = tmp_path / "base.json"
    r = _run_daily(outcomes, baseline)
    assert r.returncode == 1
    assert "VERDICT: NOT GREEN" in r.stdout
    assert "refusing to save a baseline" in r.stdout
    assert not baseline.exists()


# --- review round-2 fixes (P2 rolling baseline, P3s) ---

def _green_payload(fixtures=380):
    d = json.loads(json.dumps(GOOD_OUTCOMES))
    for o in d["outcomes"]:
        if o["source"].startswith("E0"):
            o["fixtures_written"] = fixtures
            o["observations_recorded"] = fixtures * 2
    return d


def test_rolling_baseline_roll_and_conservative_max(tmp_path):
    import verify_ingest_outcomes as vio

    o_hi = vio.OutcomeRecord(
        key="football-data/E0/2026-27", status="fresh",
        fixtures_written=380, teams_written=20, observations_recorded=760,
    )
    o_lo = vio.OutcomeRecord(
        key="football-data/E0/2026-27", status="fresh",
        fixtures_written=200, teams_written=20, observations_recorded=400,
    )
    rolled = vio.roll_baseline(None, [o_hi], "2026-09-10T01:35:00+00:00")
    assert len(rolled["history"]) == 1
    # legacy-compatible top-level reference
    assert rolled["sources"]["football-data/E0/2026-27"]["fixtures_written"] == 380
    # a later GREEN run with LOWER volumes folds in but the window
    # reference stays at the max (conservative: no loosening)
    rolled = vio.roll_baseline(rolled, [o_lo], "2026-09-11T01:35:00+00:00")
    assert len(rolled["history"]) == 2
    assert rolled["sources"]["football-data/E0/2026-27"]["fixtures_written"] == 380
    # same-day re-run max-merges instead of duplicating entries
    rolled = vio.roll_baseline(rolled, [o_lo], "2026-09-11T09:00:00+00:00")
    assert len(rolled["history"]) == 2
    # window trims to the configured size
    for day in range(12, 20):
        rolled = vio.roll_baseline(
            rolled, [o_hi], f"2026-09-{day:02d}T01:35:00+00:00"
        )
    assert len(rolled["history"]) == vio.DEFAULT_BASELINE_WINDOW_DAYS

    # legacy single-snapshot baselines are read as a one-day window
    legacy = vio.baseline_snapshot(
        [o_hi], saved_at="2026-09-01T00:00:00+00:00"
    )
    ref = vio.baseline_reference(legacy)
    assert ref["football-data/E0/2026-27"]["fixtures_written"] == 380
    rolled = vio.roll_baseline(legacy, [o_lo], "2026-09-11T01:35:00+00:00")
    assert rolled["sources"]["football-data/E0/2026-27"]["fixtures_written"] == 380

    # check_baseline consumes a rolling baseline (dict w/ history)
    r = vio.check_baseline([o_lo], rolled, 0.20)
    assert not r.passed  # 200 < 380*(1-0.20): still protected


def test_cli_save_baseline_refuses_not_green_run(tmp_path):
    import verify_ingest_outcomes as vio

    bad = json.loads(json.dumps(GOOD_OUTCOMES))
    bad["outcomes"][0]["status"] = "fetch_failed"
    bad["outcomes"][0]["error"] = "HTTP 502"
    src = tmp_path / "bad.json"
    src.write_text(json.dumps(bad), encoding="utf-8")
    snap = tmp_path / "base.json"
    rc = vio.main([str(src), "--save-baseline", str(snap)])
    assert rc == 1
    assert not snap.exists()


def test_cli_save_baseline_rolls_existing(tmp_path):
    import verify_ingest_outcomes as vio

    def write(fixtures):
        d = _green_payload(fixtures)
        p = tmp_path / f"run-{fixtures}.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        return p

    snap = tmp_path / "base.json"
    assert vio.main([str(write(380)), "--save-baseline", str(snap)]) == 0
    assert vio.main([str(write(200)), "--save-baseline", str(snap)]) == 0
    data = json.loads(snap.read_text(encoding="utf-8"))
    assert len(data["history"]) == 1  # same UTC day -> max-merged
    assert data["sources"]["football-data/E0/2026-27"][
        "fixtures_written"
    ] == 380
    # verification against the rolled baseline still protects vs shrink
    shrunk = _green_payload(100)
    p = tmp_path / "shrunk.json"
    p.write_text(json.dumps(shrunk), encoding="utf-8")
    assert vio.main([str(p), "--baseline", str(snap)]) == 1


def test_daily_rolls_baseline_on_every_green_run(tmp_path):
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(GOOD_OUTCOMES), encoding="utf-8")
    baseline = tmp_path / "base.json"
    r1 = _run_daily(outcomes, baseline)
    assert r1.returncode == 0
    first = json.loads(baseline.read_text(encoding="utf-8"))
    # second GREEN run (same content) must roll, not just sit idle
    r2 = _run_daily(outcomes, baseline)
    assert r2.returncode == 0
    assert "rolling baseline updated" in r2.stdout
    second = json.loads(baseline.read_text(encoding="utf-8"))
    assert second["saved_at"] >= first["saved_at"]
    assert "history" in second and len(second["history"]) >= 1


def test_daily_rolls_never_touch_baseline_on_not_green(tmp_path):
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(GOOD_OUTCOMES), encoding="utf-8")
    baseline = tmp_path / "base.json"
    assert _run_daily(outcomes, baseline).returncode == 0
    before = baseline.read_text(encoding="utf-8")
    bad = json.loads(json.dumps(GOOD_OUTCOMES))
    bad["outcomes"][0]["status"] = "fetch_failed"
    outcomes.write_text(json.dumps(bad), encoding="utf-8")
    r = _run_daily(outcomes, baseline)
    assert r.returncode == 1
    assert baseline.read_text(encoding="utf-8") == before


def test_generated_at_field_present_and_preferred_over_mtime(tmp_path):
    outcome = SimpleNamespace(
        provider="football-data", source="E0/2026-27", status="fresh",
        fixtures_written=380, teams_written=20,
        observations_recorded=760, error=None,
    )
    target = tmp_path / "ingest-outcomes.json"
    gen = datetime.now(timezone.utc).isoformat()
    fi.write_outcomes_json(
        target, "2026-09-16T01:35:00+00:00", [SimpleNamespace(outcomes=[outcome])],
        generated_at=gen,
    )
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["generated_at"] == gen

    # fresh content timestamp + old mtime -> GREEN (content wins)
    old = time.time() - 48 * 3600
    os.utime(target, (old, old))
    r = _run_daily(target, tmp_path / "base2.json")
    assert r.returncode == 0, r.stdout

    # stale content timestamp + fresh mtime -> NOT GREEN (content wins)
    stale = json.loads(json.dumps(GOOD_OUTCOMES))
    stale["generated_at"] = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).isoformat()
    target.write_text(json.dumps(stale), encoding="utf-8")
    r = _run_daily(target, tmp_path / "base3.json")
    assert r.returncode == 1
    assert "generated_at" in r.stdout


def test_daily_missing_vs_stale_messages_are_actionable(tmp_path):
    r = _run_daily(tmp_path / "nope.json", tmp_path / "b.json")
    assert r.returncode == 1
    assert "DELIVERY problem" in r.stdout
    outcomes = tmp_path / "ingest-outcomes.json"
    outcomes.write_text(json.dumps(GOOD_OUTCOMES), encoding="utf-8")
    old = time.time() - 48 * 3600
    os.utime(outcomes, (old, old))
    r = _run_daily(outcomes, tmp_path / "b.json")
    assert r.returncode == 1
    assert "DELIVERY problem" in r.stdout
    assert "09:35 ingest cron" in r.stdout


def test_write_outcomes_json_cleans_tmp_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "ingest-outcomes.json"
    report = SimpleNamespace(outcomes=[])

    def boom(src, dst):
        raise OSError("disk full simulated")

    monkeypatch.setattr(fi.os, "replace", boom)
    try:
        fi.write_outcomes_json(target, "t", [report])
    except OSError:
        pass
    assert not (tmp_path / "ingest-outcomes.json.tmp").exists()
