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
