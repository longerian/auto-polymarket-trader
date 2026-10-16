"""#281 PR-C: skip-path capture-failure journal (G2) + first-run
Gate-0 readiness verification script (G5).

G2 — the daily V2 decision loop, when truthful provenance is
unavailable, skips the candidate fail-closed (unchanged) but now ALSO
appends a durable ``provenance_missing_skipped`` capture-failure
journal record (fail-open: a journaling failure never blocks the
decision loop).

G5 — ``scripts/verify_gate0_first_run.py`` (read-only): readiness
distribution + conflict counting for the first post-wiring settled
production run, fail-closed exit codes, honest WAITING when no such
run exists yet.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("paper_v2_challenger")

PROJECT_ROOT = Path(__file__).resolve().parents[1]

POST_WIRING = datetime(2026, 9, 19, 3, 0, tzinfo=UTC)  # 11:00 +08
PRE_WIRING = datetime(2026, 9, 17, 3, 0, tzinfo=UTC)

RUN = "20260919T030000Z"


# ── G2: provenance-missing skip journals a capture failure ───────────


def _finalize_without_receipt(tmp_path, monkeypatch):
    from test_issue110_r4_closeout import (
        NOW,
        _config,
        _initialized_storage,
        _preflight_ok,
        _prepare_run,
    )

    from trader.daily import finalize_daily_run

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    (tmp_path / "runs" / prepared.run_id / "delegations.jsonl").unlink()
    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )
    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=_preflight_ok,
    )
    return result, prepared.run_id


def test_provenance_missing_skip_journals_capture_failure(
    tmp_path, monkeypatch
) -> None:
    result, run_id = _finalize_without_receipt(tmp_path, monkeypatch)
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    # skip stays fail-closed (no sample without truthful lineage)
    assert v2[0]["status"] == "skipped"
    assert "no-valid-delegation-receipt" in v2[0]["reason"]

    from trader.replay.pipeline_hooks import read_capture_failures

    records = read_capture_failures(tmp_path / "runs", run_id)
    matches = [
        r
        for r in records
        if r["reason_code"] == "provenance_missing_skipped"
    ]
    assert len(matches) == 1, records
    rec = matches[0]
    assert rec["market_id"] == "m1"
    # lineage key matches the pipeline_v2 decision lineage convention
    assert rec["lineage_key"] == f"{run_id}:m1"
    assert "no truthful provenance" in rec["detail"]


def test_provenance_missing_skip_journal_failure_is_fail_open(
    tmp_path, monkeypatch, caplog
) -> None:
    import logging

    def boom(*args, **kwargs):
        raise OSError("disk full (#281 test)")

    monkeypatch.setattr(
        "trader.replay.pipeline_hooks.record_capture_failure", boom
    )
    with caplog.at_level(logging.ERROR):
        result, run_id = _finalize_without_receipt(tmp_path, monkeypatch)
    # the decision loop completed; skip remains fail-closed
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "skipped"
    assert any(
        "fail-open" in r.message and "journal" in r.message
        for r in caplog.records
    )
    # no journal file was created (the write itself failed)
    assert not (tmp_path / "runs" / "capture" / run_id / "failures.jsonl"
                ).exists()


def test_reason_code_registered_in_ssot() -> None:
    from trader.replay.readiness import (
        JOURNAL_REASON_CODES,
        PROVENANCE_MISSING_SKIPPED,
    )

    assert PROVENANCE_MISSING_SKIPPED == "provenance_missing_skipped"
    assert PROVENANCE_MISSING_SKIPPED in JOURNAL_REASON_CODES


# ── G5: verify_gate0_first_run (read-only acceptance script) ─────────


def _probs() -> dict[str, str]:
    return {"home": "0.5", "draw": "0.3", "away": "0.2"}


def _record_settled_forecast(
    ledgers_db: Path,
    *,
    market_id: str,
    lineage_key: str,
    decision_ts: datetime,
    settle: bool = True,
) -> None:
    from trader.ledgers import LedgerStore

    store = LedgerStore(ledgers_db)
    fid = store.record_forecast(
        market_id=market_id,
        decision_ts=decision_ts,
        snapshot_ts=decision_ts - timedelta(minutes=1),
        snapshot_id=1,
        lineage_key=lineage_key,
        p_raw=_probs(),
        p_calibrated=_probs(),
        calibration_version="identity-v0",
        provenance={"model": "k3", "research_regime": "regime_b"},
        q_mid=_probs(),
        best_bid=_probs(),
        best_ask=_probs(),
        spread=_probs(),
        selected_outcome="home",
    )
    if settle:
        store.settle_forecast(forecast_id=fid, winning_outcome="home")
    # LedgerStore has no close(); the connection is per-call scoped


def _bundle(
    data_dir: Path,
    market_id: str,
    *,
    capture_level: str = "exact",
    build_status: str = "ok",
    bundle_id: str | None = None,
) -> None:
    d = data_dir / "replay-bundles" / (bundle_id or f"b-{market_id}")
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_text(
        json.dumps(
            {
                "bundle_id": d.name,
                "market_id": market_id,
                "capture_level": capture_level,
                "research_regime": "regime_b",
                "feature_snapshot": {"build_status": build_status},
            }
        ),
        encoding="utf-8"
    )


def _journal_failure(runs_dir: Path, run_id: str, market_id: str) -> None:
    from trader.replay.pipeline_hooks import record_capture_failure
    from trader.replay.readiness import DISPATCH_CAPTURE_DIR_NOT_FOUND

    record_capture_failure(
        runs_dir=runs_dir,
        run_id=run_id,
        bundle_id="unknown",
        lineage_key=f"{run_id}:{market_id}",
        market_id=market_id,
        reason_code=DISPATCH_CAPTURE_DIR_NOT_FOUND,
        detail="synthetic (#281 PR-C test)",
    )


def _run_script(tmp_path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_gate0_first_run.py"),
            "--ledgers-db",
            str(tmp_path / "ledgers.db"),
            "--runs-dir",
            str(tmp_path / "runs"),
            "--data-dir",
            str(tmp_path / "data"),
        ],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )


def test_waiting_when_no_post_wiring_settled_run(tmp_path) -> None:
    # a settled PRE-wiring run exists; post-wiring row is unsettled
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m-old",
        lineage_key="20260917T000000Z:m-old",
        decision_ts=PRE_WIRING,
    )
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m-new",
        lineage_key=f"{RUN}:m-new",
        decision_ts=POST_WIRING,
        settle=False,
    )
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "WAITING"
    assert report["status"] == "waiting"


def test_waiting_when_only_canary_post_wiring(tmp_path) -> None:
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m-can",
        lineage_key="canary-pr281:mk1:m-can",
        decision_ts=POST_WIRING,
    )
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "WAITING"
    assert report["settled_post_wiring_canary_excluded"] == 1


def test_pass_all_full(tmp_path) -> None:
    for m in ("m1", "m2"):
        _record_settled_forecast(
            tmp_path / "ledgers.db",
            market_id=m,
            lineage_key=f"{RUN}:{m}",
            decision_ts=POST_WIRING,
        )
        _bundle(tmp_path / "data", m)
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "PASS"
    assert report["readiness_distribution"] == {"assembled_full": 2}
    assert report["selected_run"]["run_id"] == RUN
    assert report["conflict_market_count"] == 0


def test_pass_partial_only_meets_threshold(tmp_path) -> None:
    # boundary: every bundle only assembled_partial — G5 threshold is
    # "readiness ≥ assembled_partial", so partial-only still PASSES
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1", capture_level="assembled_partial")
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "PASS"
    assert report["readiness_distribution"] == {"assembled_partial": 1}


def test_fail_journal_gap_only(tmp_path) -> None:
    # boundary: journal-only market (no bundle at all) → true gap
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _journal_failure(tmp_path / "runs", RUN, "m1")
    proc = _run_script(tmp_path)
    assert proc.returncode == 1, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "FAIL"
    assert report["readiness_distribution"] == {"journal_gap": 1}
    assert report["gap_markets"] == ["m1"]


def test_fail_missing_bundle(tmp_path) -> None:
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    proc = _run_script(tmp_path)
    assert proc.returncode == 1, proc.stderr
    report = json.loads(proc.stdout)
    assert report["readiness_distribution"] == {"no_bundle_evidence": 1}


def test_fail_journal_conflict_with_bundle(tmp_path) -> None:
    # boundary: bundle present AND journal failure for the same
    # market — conflict poisons the acceptance even at full readiness
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1")
    _journal_failure(tmp_path / "runs", RUN, "m1")
    proc = _run_script(tmp_path)
    assert proc.returncode == 1, proc.stderr
    report = json.loads(proc.stdout)
    assert report["conflict_market_count"] == 1
    assert report["verdict"] == "FAIL"


def test_fail_mixed_gap_in_later_market(tmp_path) -> None:
    # first run has one full market and one gap → whole run FAILs
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m2",
        lineage_key=f"{RUN}:m2",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1")
    proc = _run_script(tmp_path)
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["readiness_distribution"] == {
        "assembled_full": 1,
        "no_bundle_evidence": 1,
    }


def test_first_run_selection_earliest_decision(tmp_path) -> None:
    later = "20260919T090000Z"
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m2",
        lineage_key=f"{later}:m2",
        decision_ts=POST_WIRING + timedelta(hours=6),
    )
    _bundle(tmp_path / "data", "m1")
    _bundle(tmp_path / "data", "m2")
    proc = _run_script(tmp_path)
    assert proc.returncode == 0
    report = json.loads(proc.stdout)
    assert report["selected_run"]["run_id"] == RUN
    assert report["selected_run"]["settled_markets"] == 1


def test_corrupt_journal_is_exit_3(tmp_path) -> None:
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1")
    cap = tmp_path / "runs" / "capture" / RUN
    cap.mkdir(parents=True)
    # writer lock exists (anomalous hand-built journal) but the body
    # is corrupt → strict read refuses → corrupt journal (exit 3,
    # DISTINCT from operational error / true gap — #281 review P2-2)
    (cap / "failures.jsonl.lock").write_text("", encoding="utf-8")
    (cap / "failures.jsonl").write_text("not-json\n", encoding="utf-8")
    proc = _run_script(tmp_path)
    assert proc.returncode == 3
    assert "corrupt" in proc.stderr.lower()
    # no verdict was emitted — data damage is not a readiness result
    assert proc.stdout.strip() == ""


def test_operational_error_is_exit_2(tmp_path) -> None:
    # unreadable ledgers DB → operational error (exit 2), not 3
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_gate0_first_run.py"),
            "--ledgers-db",
            str(tmp_path / "missing-ledgers.db"),
            "--runs-dir",
            str(tmp_path / "runs"),
            "--data-dir",
            str(tmp_path / "data"),
        ],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )
    assert proc.returncode == 2
    assert "ledgers DB not found" in proc.stderr


# ── P2-1: cross-run journal pollution (#281 PR-C review) ────────────


def test_other_run_journal_failure_does_not_pollute(tmp_path) -> None:
    # first production run: settled + full bundle → must PASS even
    # though a LATER production run journaled a capture failure for
    # the SAME market (cross-run aggregation would fake a conflict)
    later = "20260919T090000Z"
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1")
    _journal_failure(tmp_path / "runs", later, "m1")
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "PASS"
    assert report["readiness_distribution"] == {"assembled_full": 1}
    assert report["conflict_market_count"] == 0


def test_canary_journal_failure_does_not_pollute(tmp_path) -> None:
    # a canary run's journal failure for the same market must not
    # fake a journal_gap (or conflict) for the selected production run
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1")
    _journal_failure(tmp_path / "runs", "canary-pr281", "m1")
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["verdict"] == "PASS"
    assert report["readiness_distribution"] == {"assembled_full": 1}
    assert report["conflict_market_count"] == 0


def test_selected_run_journal_failure_still_fails(tmp_path) -> None:
    # the filter must not over-exclude: a failure journaled by the
    # SELECTED run itself still yields a true conflict (FAIL)
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{RUN}:m1",
        decision_ts=POST_WIRING,
    )
    _bundle(tmp_path / "data", "m1")
    _journal_failure(tmp_path / "runs", RUN, "m1")
    proc = _run_script(tmp_path)
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["conflict_market_count"] == 1
    assert report["verdict"] == "FAIL"


# ── P3-2: tz-aware first-run selection (#281 PR-C review) ───────────


def test_first_run_selection_tz_aware(tmp_path) -> None:
    # mixed timezone suffixes: run "a" decided 11:00+08 (=03:00Z,
    # EARLIER instant) vs run "b" decided 03:30Z — naive string
    # comparison picks "b" ("03:30..." < "11:00..."); tz-aware
    # parsing must pick "a"
    run_a = "20260919-a"
    run_b = "20260919-b"
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m1",
        lineage_key=f"{run_a}:m1",
        decision_ts=datetime.fromisoformat("2026-09-19T11:00:00+08:00"),
    )
    _record_settled_forecast(
        tmp_path / "ledgers.db",
        market_id="m2",
        lineage_key=f"{run_b}:m2",
        decision_ts=datetime.fromisoformat("2026-09-19T03:30:00+00:00"),
    )
    _bundle(tmp_path / "data", "m1")
    _bundle(tmp_path / "data", "m2")
    proc = _run_script(tmp_path)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["selected_run"]["run_id"] == run_a
    assert report["selected_run"]["settled_markets"] == 1


# ── P3-1: crash-rerun journal dedupe (#281 PR-C review) ─────────────


def test_provenance_missing_skip_dedupe_on_rerun(tmp_path, monkeypatch) -> None:
    # simulate a crash-rerun: the same run's journal ALREADY carries
    # the provenance_missing_skipped record for this lineage — the
    # skip path must NOT append a duplicate (read-before-write,
    # fail-open). Distinct lineages still append.
    from test_issue110_r4_closeout import (
        NOW,
        _config,
        _initialized_storage,
        _preflight_ok,
        _prepare_run,
    )

    from trader.daily import finalize_daily_run
    from trader.replay.pipeline_hooks import (
        read_capture_failures,
        record_capture_failure,
    )
    from trader.replay.readiness import PROVENANCE_MISSING_SKIPPED

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    (tmp_path / "runs" / prepared.run_id / "delegations.jsonl").unlink()
    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )
    # pre-seed: a previous attempt of THIS run already journaled the
    # skip for market m1 (same lineage + reason + market)
    record_capture_failure(
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        bundle_id="unknown",
        lineage_key=f"{prepared.run_id}:m1",
        market_id="m1",
        reason_code=PROVENANCE_MISSING_SKIPPED,
        detail="previous attempt of the same run (#281 P3-1 test)",
    )
    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=_preflight_ok,
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "skipped"
    records = read_capture_failures(tmp_path / "runs", prepared.run_id)
    matches = [
        r
        for r in records
        if r["reason_code"] == PROVENANCE_MISSING_SKIPPED
        and r["market_id"] == "m1"
    ]
    assert len(matches) == 1, records
    # the seeded record is preserved (no duplicate append happened)
    assert matches[0]["detail"] == "previous attempt of the same run (#281 P3-1 test)"
