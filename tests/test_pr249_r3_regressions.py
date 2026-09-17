"""PR #249 R3 review regressions (GitHub review 5232207415).

Four deterministic regressions named by the review:

1. P0 — the resolver's "confirm-no-conflict → read → finalize"
   section and every conflict writer's "detect → poison" section
   are mutually excluded by an exclusive flock on
   ``<attempt-dir>/.lock``: a writer starting after the resolver's
   marker check BLOCKS until publication completes; a rogue marker
   dropped on disk mid-section is still caught by the pre-finalize
   re-check under the lock (zero publication).
2. P1-1 — the settlement-label tree (``data/.labels``) is inside the
   PR-B backup contract: a REAL backup→restore round-trip preserves
   the hash-chained labels verbatim.
3. P1-2 — settlement labels are attributed by EXACT manifest
   lineage: two bundles of the same market with different lineages
   each label only their OWN settled ids.
4. P1-3 — the capture-failure journal append holds an exclusive
   flock across the whole (possibly multi-syscall) write: forced
   short writes + two concurrent appenders never interleave; the
   reader strictly validates the record schema and SSOT reason
   codes (``{}``, unknown code, wrong field type → fail-closed).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

import trader.replay.pipeline_hooks as ph
from trader.ledgers import LedgerStore
from trader.replay import backup as prb
from trader.replay.capture import (
    append_settlement_label,
    verify_settlement_labels,
)
from trader.replay.pipeline_hooks import (
    CaptureJournalError,
    persist_dispatch_capture,
    read_capture_failures,
    record_capture_failure,
)

REPO_SHA = "a" * 40


# -- shared helpers ----------------------------------------------------------


def _seed_sidecar(
    runs: Path, run_id: str, task_id: str, dispatch_id: str,
    msg: bytes, *, attempt: int = 1,
) -> None:
    msg_path = runs / f"{dispatch_id}.a{attempt}.bin"
    msg_path.parent.mkdir(parents=True, exist_ok=True)
    msg_path.write_bytes(msg)
    persist_dispatch_capture(
        runs_dir=runs,
        run_id=run_id,
        task_id=task_id,
        envelope_path=msg_path,
        message_path=msg_path,
        requested_model="kimi/k3",
        effective_model="kimi/k3",
        fallback_used=False,
        attempt=attempt,
        dispatch_id=dispatch_id,
    )


def _publish_bundle(
    runs: Path,
    data_root: Path,
    market_id: str,
    *,
    run_id: str,
    lineage_key: str,
    candidate_key: str = "candA",
    dispatch_id: str,
) -> bool:
    from test_replay_capture import (
        _counterfactual_bytes,
        _forecast_bytes,
        _snapshot_bytes,
    )
    # payload lineage must equal the manifest lineage (exact-lineage
    # binding) — rebind the stock helpers to THIS lineage
    forecast_doc = json.loads(_forecast_bytes(market_id, 42))
    forecast_doc["lineage_key"] = lineage_key
    cf_doc = json.loads(_counterfactual_bytes(market_id, 42))
    cf_doc["lineage_key"] = lineage_key
    for _row in cf_doc["rows"]:
        _row["lineage_key"] = lineage_key

    return ph.capture_v2_decision_bundle(
        store_root=data_root,
        runs_dir=runs,
        research_run_id=run_id,
        market_id=market_id,
        lineage_key=lineage_key,
        decision_at="2026-09-16T09:00:00+00:00",
        decision_cutoff="2026-09-17T18:30:00+00:00",
        research_regime="B",
        repo_sha=REPO_SHA,
        candidate_key=candidate_key,
        dispatch_id=dispatch_id,
        attempt=1,
        research_json=b'{"forecast_probabilities":{}}',
        forecast_payload=json.dumps(forecast_doc).encode(),
        counterfactual_rows=cf_doc["rows"],
        market_snapshot=json.loads(_snapshot_bytes(market_id, 42)),
        snapshot_id=42,
        config_bytes=b'{"kelly_discount":"0.25"}',
        strategy_bytes=b'{"strategy":"football_1x2"}',
        sizing_bytes=b'{"tick_size":"0.01"}',
        risk_snapshot_bytes=b'{"equity":"1000"}',
        calibration_version="cal-2026-08",
        research_schema_bytes=(
            b'{"type":"object","required":["forecast_probabilities"]}'
        ),
    )


def _bundle_dir_name(market_id: str, lineage_key: str) -> str:
    """Mirror derive_bundle_id: T24-<market>-<lineage>-a1 (sanitized)."""
    import re

    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", f"{market_id}-{lineage_key}")
    return f"T24-{slug.strip('-')}-a1"[:120]


# ---------------------------------------------------------------------------
# 1. P0 — TOCTOU closed by sidecar-level mutual exclusion
# ---------------------------------------------------------------------------


class TestPoisonMarkerMutualExclusion:
    def _attempt_dir(self, runs: Path, run_id: str, dispatch_id: str) -> Path:
        return (
            runs / "capture" / run_id / f"{run_id}-t24-candA"
            / dispatch_id / "attempt-1"
        )

    def test_writer_after_first_check_blocks_then_bundle_publishes(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Resolver pauses (holding the lock) right AFTER its first
        marker check; a lock-respecting conflict writer starting then
        CANNOT drop the marker until publication completed — the
        check-then-act window is closed by mutual exclusion, not by
        a second check."""
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(
            runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST"
        )
        sidecar = self._attempt_dir(runs, "run-x", "d-1")

        first = {"done": False}
        entered = threading.Event()
        release = threading.Event()
        real = ph._conflict_marker_present

        def _paused_check(d: Path) -> bool:
            if not first["done"]:
                first["done"] = True
                entered.set()
                assert release.wait(10), "test never released resolver"
            return real(d)

        monkeypatch.setattr(ph, "_conflict_marker_present", _paused_check)

        resolver_results: list[bool] = []

        def _resolve() -> None:
            resolver_results.append(
        _publish_bundle(
            runs, data, "941", run_id="run-x",
            lineage_key="run-x:941", dispatch_id="d-1",
                )
            )

        resolver_t = threading.Thread(target=_resolve)
        resolver_t.start()
        assert entered.wait(10)
        # resolver is parked INSIDE its locked section: a conflict
        # writer started now must block on the sidecar flock
        writer_error: list[Exception] = []

        def _conflict_writer() -> None:
            other = runs / "SECOND.bin"
            other.write_bytes(b"SECOND")
            try:
                persist_dispatch_capture(
                    runs_dir=runs,
                    run_id="run-x",
                    task_id="run-x-t24-candA",
                    envelope_path=other,
                    message_path=other,
                    requested_model="kimi/k3",
                    effective_model="kimi/k3",
                    fallback_used=False,
                    attempt=1,
                    dispatch_id="d-1",
                )
            except ph.DispatchCaptureConflictError as exc:
                writer_error.append(exc)

        writer_t = threading.Thread(target=_conflict_writer)
        writer_t.start()
        writer_t.join(1.0)
        assert writer_t.is_alive(), (
            "conflict writer finished while the resolver held the "
            "lock — mutual exclusion broken"
        )
        assert not (sidecar / ph.CONFLICT_MARKER_NAME).exists()
        # release the resolver: its section completes and PUBLISHES
        # (the sidecar was clean for its whole locked section)
        release.set()
        resolver_t.join(10)
        writer_t.join(10)
        assert resolver_results == [True]
        assert writer_error, "writer must have conflicted (DIFFERENT bytes)"
        assert (sidecar / ph.CONFLICT_MARKER_NAME).exists()
        # post-poison: a NEW resolver run publishes NOTHING
        assert not _publish_bundle(
            runs, data, "942", run_id="run-x",
            lineage_key="run-x:942", dispatch_id="d-1",
        )
        assert not (
            data / "replay-bundles" / _bundle_dir_name("942", "run-x:942")
        ).exists()

    def test_rogue_marker_dropped_after_first_check_zero_publication(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Even a lock-BYPASSING writer (writes conflict.json directly
        on disk) cannot get a bundle published: the resolver re-checks
        the marker under the lock immediately before finalize."""
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(
            runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST"
        )
        sidecar = self._attempt_dir(runs, "run-x", "d-1")

        first = {"done": False}
        entered = threading.Event()
        release = threading.Event()
        real = ph._conflict_marker_present

        def _paused_check(d: Path) -> bool:
            if not first["done"]:
                first["done"] = True
                entered.set()
                assert release.wait(10), "test never released resolver"
            return real(d)

        monkeypatch.setattr(ph, "_conflict_marker_present", _paused_check)

        results: list[bool] = []
        t = threading.Thread(target=lambda: results.append(
            _publish_bundle(
                runs, data, "943", run_id="run-x",
                lineage_key="run-x:943", dispatch_id="d-1",
            )
        ))
        t.start()
        assert entered.wait(10)
        # rogue writer: drops the poison marker WITHOUT the lock
        (sidecar / ph.CONFLICT_MARKER_NAME).write_text("{}\n")
        release.set()
        t.join(10)
        # resolver resumed AFTER the poison → ZERO publication
        assert results == [False]
        assert not (
            data / "replay-bundles" / _bundle_dir_name("943", "run-x:943")
        ).exists()
        # the refusal is journaled as a conflict problem
        recs = read_capture_failures(runs, "run-x")
        assert any(
            r["reason_code"] == "dispatch_capture_conflict" for r in recs
        )


# ---------------------------------------------------------------------------
# 2. P1-1 — labels inside the PR-B backup contract (real round-trip)
# ---------------------------------------------------------------------------


def _make_db(path: Path, rows: int = 3) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.executemany(
        "INSERT INTO t (v) VALUES (?)", [(f"v{i}",) for i in range(rows)]
    )
    conn.commit()
    conn.close()


def _fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    data = repo / "data"
    _make_db(data / "trader.db")
    _make_db(data / "strategy-v2" / "ledgers.db")
    _make_db(data / "football" / "football.db")
    (data / "football" / "raw").mkdir(parents=True)
    (data / "replay-bundles").mkdir()
    (data / ".labels").mkdir()
    for rel in (
        "runs", "data/eval-traces", "data/eval-reports",
        "data/research-bench", "data/evolution", "data/hindsight-gaps",
    ):
        (repo / rel).mkdir(parents=True)
    return repo


class TestLabelsInBackupContract:
    def test_labels_tree_is_required(self) -> None:
        assert "data/.labels" in prb.FILE_TREE_SPECS
        assert "data/.labels" in prb.REQUIRED_TREE_NAMES

    def test_backup_missing_labels_tree_fails_closed(
        self, tmp_path: Path
    ) -> None:
        repo = _fake_repo(tmp_path)
        import shutil

        shutil.rmtree(repo / "data" / ".labels")
        with pytest.raises(prb.BackupSetError, match=r"data/\.labels"):
            prb.build_backup_set(repo, tmp_path / "backup-root")

    def test_real_backup_restore_round_trip_preserves_label_chain(
        self, tmp_path: Path
    ) -> None:
        from test_replay_capture import _full_capture

        from trader.replay.contract import BundleStore

        repo = _fake_repo(tmp_path)
        data = repo / "data"

        # a REAL published bundle (stock full capture) + a REAL
        # 2-label hash chain
        store = BundleStore(data)
        cap = _full_capture(store)
        assert cap.safe_finalize().ok
        bid = cap.bundle_id
        append_settlement_label(
            data, bid,
            {"winning_outcome": "home",
             "settled_ids": {"forecast": [1], "counterfactual": [],
                             "executed": []}},
        )
        append_settlement_label(
            data, bid,
            {"winning_outcome": "home",
             "settled_ids": {"forecast": [1], "counterfactual": [2],
                             "executed": []}},
        )
        original = verify_settlement_labels(data, bid)
        assert len(original) == 2

        # REAL PR-B backup → second copy off-site → restore rehearsal
        result = prb.build_backup_set(
            repo, tmp_path / "backup-root",
            second_copy_root=tmp_path / "second-root",
        )
        by_name = {t["name"]: t for t in result.manifest["file_trees"]}
        assert by_name["data/.labels"]["file_count"] == 2
        report = prb.restore_rehearsal(
            result.backup_set_dir, tmp_path / "restore-target"
        )
        assert report["status"] == "ok"
        restored_labels_root = (
            tmp_path / "restore-target" / "files" / "data"
        )
        restored = verify_settlement_labels(restored_labels_root, bid)
        assert restored == original  # chain intact, hash-linked
        # byte-for-byte equality of every label file
        for i in (1, 2):
            src = data / ".labels" / bid / f"label-{i:04d}.json"
            dst = (
                tmp_path / "restore-target" / "files" / "data" / ".labels"
                / bid / f"label-{i:04d}.json"
            )
            assert dst.read_bytes() == src.read_bytes()


# ---------------------------------------------------------------------------
# 3. P1-2 — exact-lineage settlement-label attribution
# ---------------------------------------------------------------------------


def _seed_lineage_rows(
    ledgers: LedgerStore, market_id: str, lineage: str
) -> None:
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
    ledgers.record_forecast(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=lineage,
        p_raw=probs,
        p_calibrated=probs,
        calibration_version="identity-v0",
        provenance={"code_revision": "f" * 40},
        q_mid=probs,
        best_bid={k: "0.4" for k in probs},
        best_ask={k: "0.6" for k in probs},
        spread={k: "0.2" for k in probs},
        selected_outcome="home",
    )
    ledgers.record_counterfactual(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=f"{lineage}:draw",
        outcome="draw",
        q_mid=probs,
        best_bid={k: "0.4" for k in probs},
        best_ask={k: "0.6" for k in probs},
        entry_cost=Decimal("0.55"),
        p_raw=probs,
        p_trade=probs,
        forecast_edge=Decimal("-0.1"),
        net_edge=Decimal("-0.1"),
        counterfactual_size=Decimal("0"),
        counterfactual_stake=Decimal("0"),
    )
    ledgers.record_executed(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=f"{lineage}:home",
        outcome="home",
        planned_entry_cost=Decimal("0.55"),
        net_edge=Decimal("0.02"),
        size=Decimal("10"),
        fill_price=Decimal("0.56"),
        fee=Decimal("0.01"),
    )


class TestExactLineageLabels:
    def test_same_market_two_lineages_labels_only_own_ids(
        self, tmp_path: Path
    ) -> None:
        from trader.pipeline_v2 import settle_v2_market

        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        market = "930"
        # two DIFFERENT lineages (two runs) on the SAME market, each
        # with its own dispatch sidecar + published bundle
        _seed_sidecar(runs, "run-a", "run-a-t24-candA", "d-a", b"ENV-A")
        _seed_sidecar(runs, "run-b", "run-b-t24-candA", "d-b", b"ENV-B")
        lin_a, lin_b = "run-a:930", "run-b:930"
        assert _publish_bundle(
            runs, data, market, run_id="run-a",
            lineage_key=lin_a, dispatch_id="d-a",
        )
        assert _publish_bundle(
            runs, data, market, run_id="run-b",
            lineage_key=lin_b, dispatch_id="d-b",
        )
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        _seed_lineage_rows(ledgers, market, lin_a)
        _seed_lineage_rows(ledgers, market, lin_b)

        settle_v2_market(
            ledgers, market_id=market, winning_outcome="home",
            bundle_store_root=data,
        )
        for lineage in (lin_a, lin_b):
            bid = _bundle_dir_name(market, lineage)
            docs = verify_settlement_labels(data, bid)
            assert len(docs) == 1
            ids = docs[0]["label"]["settled_ids"]
            # ONLY this lineage's rows: forecast == lineage itself,
            # counterfactual == the :draw-suffixed row, executed == the
            # :home-suffixed row — never the OTHER lineage's ids
            assert len(ids["forecast"]) == 1
            assert len(ids["counterfactual"]) == 1
            assert len(ids["executed"]) == 1
            rows_f = ledgers.forecast_records(id=ids["forecast"][0])
            assert rows_f[0]["lineage_key"] == lineage
            rows_c = ledgers.counterfactual_records(id=ids["counterfactual"][0])
            assert rows_c[0]["lineage_key"] == f"{lineage}:draw"
            rows_e = ledgers.executed_records(id=ids["executed"][0])
            assert rows_e[0]["lineage_key"] == f"{lineage}:home"
    def test_lineage_without_settled_rows_gets_no_label(
        self, tmp_path: Path
    ) -> None:
        from trader.pipeline_v2 import settle_v2_market

        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        market = "931"
        _seed_sidecar(runs, "run-a", "run-a-t24-candA", "d-a", b"ENV-A")
        _seed_sidecar(runs, "run-z", "run-z-t24-candA", "d-z", b"ENV-Z")
        assert _publish_bundle(
            runs, data, market, run_id="run-a",
            lineage_key="run-a:931", dispatch_id="d-a",
        )
        assert _publish_bundle(
            runs, data, market, run_id="run-z",
            lineage_key="run-z:931", dispatch_id="d-z",
        )
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        # ONLY run-a has ledger rows
        _seed_lineage_rows(ledgers, market, "run-a:931")
        settle_v2_market(
            ledgers, market_id=market, winning_outcome="home",
            bundle_store_root=data,
        )
        bid_a = _bundle_dir_name(market, "run-a:931")
        assert len(verify_settlement_labels(data, bid_a)) == 1
        # run-z's bundle: NO label — nothing of its lineage was settled
        bid_z = _bundle_dir_name(market, "run-z:931")
        chain_z = data / ".labels" / bid_z
        assert not chain_z.exists() or not list(chain_z.iterdir())

    def test_executed_prefix_filter_does_not_capture_other_market(
        self, tmp_path: Path
    ) -> None:
        """The ':<outcome>' suffix pattern must not leak a DIFFERENT
        market's rows into this market's label (exact-market guard)
        — 'run-a:m1x:home' does not match 'run-a:m1:%'."""
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
        for market in ("m1", "m1x"):
            ledgers.record_executed(
                market_id=market,
                decision_ts=ts,
                snapshot_ts=ts,
                snapshot_id=42,
                lineage_key=f"run-a:{market}:home",
                outcome="home",
                planned_entry_cost=Decimal("0.55"),
                net_edge=Decimal("0.02"),
                size=Decimal("10"),
                fill_price=Decimal("0.56"),
                fee=Decimal("0.01"),
            )
        ledgers.settle_executed(
            executed_id=1, winning_outcome="home", realized_pnl=Decimal("1")
        )
        ledgers.settle_executed(
            executed_id=2, winning_outcome="home", realized_pnl=Decimal("1")
        )
        assert ledgers.settled_executed_ids(
            "m1", lineage_key="run-a:m1"
        ) == [1]
        # m1x's row ('run-a:m1x:home') does NOT match 'run-a:m1:%'
        assert ledgers.settled_executed_ids(
            "m1x", lineage_key="run-a:m1"
        ) == []
        assert ledgers.settled_executed_ids(
            "m1x", lineage_key="run-a:m1x"
        ) == [2]


# ---------------------------------------------------------------------------
# 4. P1-3 — journal append atomicity under forced short writes
# ---------------------------------------------------------------------------


def _journal_kwargs(runs: Path, **over):
    kw = dict(
        runs_dir=runs,
        run_id="run-j",
        bundle_id="bid-x",
        lineage_key="lin-x",
        market_id="m-x",
        reason_code="dispatch_capture_dir_not_found",
        detail="d",
    )
    kw.update(over)
    return kw


class TestJournalAtomicAppendAndStrictReader:
    def test_forced_short_writes_two_writers_never_interleave(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """monkeypatch os.write to write at most 16 bytes per syscall —
        every journal line becomes a multi-syscall write; two
        concurrent appenders must still produce intact lines only
        (whole-append flock)."""
        real_write = os.write

        def _short_write(fd: int, data) -> int:
            view = memoryview(data)
            n = min(len(view), 16)
            return real_write(fd, view[:n])

        monkeypatch.setattr(os, "write", _short_write)
        runs = tmp_path / "runs"
        n_threads, n_each = 2, 30
        start = threading.Barrier(n_threads)
        errors: list[Exception] = []

        def _appender(tag: int) -> None:
            start.wait()
            for i in range(n_each):
                try:
                    record_capture_failure(**_journal_kwargs(
                        runs, detail=f"t{tag}-{i:03d}"
                    ))
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

        threads = [
            threading.Thread(target=_appender, args=(t,))
            for t in range(n_threads)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert not errors
        monkeypatch.undo()
        records = read_capture_failures(runs, "run-j")
        assert len(records) == n_threads * n_each
        assert {r["detail"] for r in records} == {
            f"t{t}-{i:03d}"
            for t in range(n_threads)
            for i in range(n_each)
        }
        # no line carries a shred of another line (zero interleaving)
        path = runs / "capture" / "run-j" / "failures.jsonl"
        lines = [
            ln for ln in path.read_text().splitlines() if ln.strip()
        ]
        assert len(lines) == n_threads * n_each
        for ln in lines:
            rec = json.loads(ln)
            assert rec["detail"].count("t") == 1

    def test_empty_object_line_fail_closed(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("{}\n")  # valid JSON, NOT a journal record
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_unknown_reason_code_line_fail_closed(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "bundle_id": "b", "lineage_key": "l", "market_id": "m",
                "reason_code": "totally_unknown_code", "detail": "d",
                "timestamp": "2026-09-17T00:00:00Z",
            }) + "\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_wrong_field_type_line_fail_closed(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "bundle_id": "b", "lineage_key": "l", "market_id": "m",
                "reason_code": "capture_hook_exception",
                "detail": 42,  # WRONG TYPE: int, not str
                "timestamp": "2026-09-17T00:00:00Z",
            }) + "\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_non_object_line_fail_closed(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("[1, 2, 3]\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")
