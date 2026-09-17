"""PR #249 R4 review regressions (GitHub review 5233009845).

Four deterministic regressions named by the review:

1. P0 — the FIRST ``identity-fallback.json`` create (not just the
   FileExistsError conflict branch) runs inside the sidecar
   exclusive lock: a first-time fallback writer started while the
   resolver is parked inside its locked section BLOCKS until
   publication completes; the truthful GLM fallback identity is
   never lost — a subsequent resolution publishes it.
2. P1-1 — version-aware backup schema: a REAL pre-labels
   ``backup-set/v2`` fixture (built as v3, back-ported to the
   historical v2 manifest shape) still verifies + restores under
   new code; ``backup-set/v3`` mandates ``data/.labels`` and a v3
   manifest missing the labels tree is rejected.
3. P1-2 — settled-id lineage filters match an EXACT enumeration of
   the outcome domain (base, base:home, base:draw, base:away):
   deep descendants (``base:child:home``) and wildcard-bearing
   siblings are strictly isolated.
4. P1-3 — the journal READER holds LOCK_SH on the journal lock file
   across existence-check + full read: a reader started while the
   writer is parked mid-short-write BLOCKS and then returns the
   complete record — no false corruption, no empty result.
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
from trader.replay.pipeline_hooks import (
    CaptureJournalError,
    persist_dispatch_capture,
    read_capture_failures,
    record_capture_failure,
)

REPO_SHA = "a" * 40


# -- shared helpers (mirroring the R3 regression module) ---------------------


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
    import re

    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", f"{market_id}-{lineage_key}")
    return f"T24-{slug.strip('-')}-a1"[:120]


def _published_provenance(data_root: Path, market_id: str, lineage: str) -> dict:
    bid = _bundle_dir_name(market_id, lineage)
    manifest = json.loads(
        (data_root / "replay-bundles" / bid / "manifest.json").read_text()
    )
    return manifest["model_provenance"]


# ---------------------------------------------------------------------------
# 1. P0 — first identity-fallback create is inside the sidecar lock
# ---------------------------------------------------------------------------


class TestFirstFallbackCreateUnderLock:
    def _attempt_dir(self, runs: Path, run_id: str, dispatch_id: str) -> Path:
        return (
            runs / "capture" / run_id / f"{run_id}-t24-candA"
            / dispatch_id / "attempt-1"
        )

    def test_resolver_locked_first_fallback_writer_blocks(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """#249 R4 P0 / R5 P2: Resolver parks INSIDE its locked
        section right after the first marker check; a FIRST-time
        fallback writer (no prior identity-fallback.json) starts and
        MUST block on the sidecar flock; after the resolver
        publishes, the writer completes and the truthful GLM
        identity is durably present — a follow-up resolution
        publishes it (never lost).

        Scope note (#249 R5 P2): this test deliberately publishes
        the FIRST bundle (K3) BEFORE the fallback writer runs — it
        proves MUTUAL EXCLUSION against a half-written fallback
        file, NOT retroactive correction of an already-published
        bundle. In production the fallback hook completes
        synchronously BEFORE dispatch return/join (k3_dispatch.py),
        so the decision resolver always sees the truthful identity;
        truthful ORDERING is guaranteed by that call chain, not by
        the lock itself."""
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST")
        sidecar = self._attempt_dir(runs, "run-x", "d-1")
        assert not (sidecar / "identity-fallback.json").exists()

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
                    runs, data, "950", run_id="run-x",
                    lineage_key="run-x:950", dispatch_id="d-1",
                )
            )

        resolver_t = threading.Thread(target=_resolve)
        resolver_t.start()
        assert entered.wait(10)
        # resolver parked inside its LOCKED section: the FIRST-time
        # fallback writer must block on the sidecar flock
        writer_done = threading.Event()
        writer_result: list[Path | None] = []

        def _fallback_writer() -> None:
            writer_result.append(
                ph.record_dispatch_capture_fallback(
                    runs_dir=runs,
                    run_id="run-x",
                    task_id="run-x-t24-candA",
                    effective_model="glm/glm-4.7",
                    fallback_used=True,
                    fallback_reason="provider_quota",
                    attempt=1,
                    dispatch_id="d-1",
                )
            )
            writer_done.set()

        writer_t = threading.Thread(target=_fallback_writer)
        writer_t.start()
        writer_t.join(1.0)
        assert writer_t.is_alive(), (
            "first-time fallback writer finished while the resolver "
            "held the lock — first create is NOT inside the critical "
            "section (#249 R4 P0)"
        )
        assert not (sidecar / "identity-fallback.json").exists()
        # release the resolver: publication completes first
        release.set()
        resolver_t.join(10)
        assert resolver_results == [True]
        writer_t.join(10)
        assert writer_done.is_set()
        assert writer_result == [
            sidecar / "identity-fallback.json"
        ]
        fb = json.loads((sidecar / "identity-fallback.json").read_bytes())
        assert fb["effective_model"] == "glm/glm-4.7"
        assert fb["fallback_used"] is True
        # the truthful identity is NOT lost: a follow-up resolution
        # of the same sidecar publishes the GLM provenance. NOTE
        # (#249 R5 P2): the first bundle correctly kept K3 — the
        # lock prevents half-write binding, it does NOT rewrite
        # history; production truthful ordering comes from the
        # fallback hook running before dispatch return/join.
        assert _publish_bundle(
            runs, data, "951", run_id="run-x",
            lineage_key="run-x:951", dispatch_id="d-1",
        )
        prov = _published_provenance(data, "951", "run-x:951")
        assert prov["effective_model"] == "glm/glm-4.7"
        assert prov["fallback_used"] is True

    def test_idempotent_rerecord_still_noop_under_lock(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        _seed_sidecar(runs, "run-y", "run-y-t24-candA", "d-2", b"ENV")
        p1 = ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-y", task_id="run-y-t24-candA",
            effective_model="glm/glm-4.7", fallback_used=True,
            attempt=1, dispatch_id="d-2",
        )
        p2 = ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-y", task_id="run-y-t24-candA",
            effective_model="glm/glm-4.7", fallback_used=True,
            attempt=1, dispatch_id="d-2",
        )
        sidecar = self._attempt_dir(runs, "run-y", "d-2")
        assert p1 == p2 == sidecar / "identity-fallback.json"
        assert not (sidecar / ph.CONFLICT_MARKER_NAME).exists()

    def test_conflicting_rerecord_poisons_under_lock(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        _seed_sidecar(runs, "run-z", "run-z-t24-candA", "d-3", b"ENV")
        ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-z", task_id="run-z-t24-candA",
            effective_model="glm/glm-4.7", fallback_used=True,
            attempt=1, dispatch_id="d-3",
        )
        out = ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-z", task_id="run-z-t24-candA",
            effective_model="glm/glm-OTHER", fallback_used=True,
            attempt=1, dispatch_id="d-3",
        )
        sidecar = self._attempt_dir(runs, "run-z", "d-3")
        assert out is None
        assert (sidecar / ph.CONFLICT_MARKER_NAME).exists()


# ---------------------------------------------------------------------------
# 2. P1-1 — version-aware backup schema (v2 legacy / v3 labels)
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


def _fake_repo(tmp_path: Path, *, with_labels: bool = True) -> Path:
    repo = tmp_path / "repo"
    data = repo / "data"
    _make_db(data / "trader.db")
    _make_db(data / "strategy-v2" / "ledgers.db")
    _make_db(data / "football" / "football.db")
    (data / "football" / "raw").mkdir(parents=True)
    (data / "replay-bundles").mkdir()
    if with_labels:
        (data / ".labels").mkdir()
    for rel in (
        "runs", "data/eval-traces", "data/eval-reports",
        "data/research-bench", "data/evolution", "data/hindsight-gaps",
    ):
        (repo / rel).mkdir(parents=True)
    return repo


def _rewrite_manifest(set_dir: Path, mutate) -> None:
    path = set_dir / prb.BACKUP_SET_MANIFEST_NAME
    manifest = json.loads(path.read_text())
    mutate(manifest)
    manifest["manifest_digest"] = prb.compute_manifest_digest(manifest)
    path.write_text(json.dumps(manifest))


class TestBackupSchemaVersionAware:
    def test_current_writer_emits_v3(self, tmp_path: Path) -> None:
        result = prb.build_backup_set(
            _fake_repo(tmp_path), tmp_path / "backup-root"
        )
        assert result.manifest["schema_version"] == "backup-set/v3"
        assert prb.verify_backup_set(result.backup_set_dir)["status"] == "ok"

    def test_pre_labels_v2_fixture_verifies_and_restores(
        self, tmp_path: Path
    ) -> None:
        """A REAL pre-labels v2 backup (v3 build back-ported to the
        historical v2 manifest shape: schema downgraded, labels tree
        removed, digest recomputed) still verifies AND restores
        under the new code."""
        repo = _fake_repo(tmp_path)
        result = prb.build_backup_set(repo, tmp_path / "backup-root")

        def _to_v2(manifest: dict) -> None:
            manifest["schema_version"] = "backup-set/v2"
            manifest["file_trees"] = [
                t for t in manifest["file_trees"]
                if t["name"] != "data/.labels"
            ]

        _rewrite_manifest(result.backup_set_dir, _to_v2)
        report = prb.verify_backup_set(result.backup_set_dir)
        assert report["status"] == "ok"
        restore = prb.restore_rehearsal(
            result.backup_set_dir, tmp_path / "restore-target"
        )
        assert restore["status"] == "ok"
        assert prb.load_manifest(result.backup_set_dir)[
            "schema_version"
        ] == "backup-set/v2"

    def test_v3_missing_labels_tree_rejected(self, tmp_path: Path) -> None:
        """v3 manifests MUST carry the labels tree — removing it
        (digest honestly recomputed) is a required-tree-set mismatch."""
        result = prb.build_backup_set(
            _fake_repo(tmp_path), tmp_path / "backup-root"
        )

        def _drop_labels(manifest: dict) -> None:
            manifest["file_trees"] = [
                t for t in manifest["file_trees"]
                if t["name"] != "data/.labels"
            ]

        _rewrite_manifest(result.backup_set_dir, _drop_labels)
        with pytest.raises(
            prb.VerificationError,
            match=r"required tree set mismatch.*backup-set/v3",
        ):
            prb.verify_backup_set(result.backup_set_dir)

    def test_v2_with_labels_tree_rejected(self, tmp_path: Path) -> None:
        """v2's required set is FROZEN — a v2 manifest that carries
        the labels tree is also a mismatch (exact-set semantics)."""
        result = prb.build_backup_set(
            _fake_repo(tmp_path), tmp_path / "backup-root"
        )

        def _to_v2_keep_trees(manifest: dict) -> None:
            manifest["schema_version"] = "backup-set/v2"

        _rewrite_manifest(result.backup_set_dir, _to_v2_keep_trees)
        with pytest.raises(prb.VerificationError, match=r"tree set mismatch"):
            prb.verify_backup_set(result.backup_set_dir)

    def test_unknown_schema_rejected(self, tmp_path: Path) -> None:
        result = prb.build_backup_set(
            _fake_repo(tmp_path), tmp_path / "backup-root"
        )
        _rewrite_manifest(
            result.backup_set_dir,
            lambda m: m.__setitem__("schema_version", "backup-set/v9"),
        )
        with pytest.raises(prb.VerificationError, match="unsupported"):
            prb.load_manifest(result.backup_set_dir)

    def test_bootstrap_labels_dir_exists_in_repo(self) -> None:
        """Deployment bootstrap: the repo carries an empty (gitkeep'd)
        ``data/.labels`` so the FIRST v3 backup does not fail-closed
        on a missing tree."""
        repo_root = Path(ph.__file__).resolve().parent.parent.parent
        labels = repo_root / "data" / ".labels"
        assert labels.is_dir()
        assert any(labels.iterdir()), "data/.labels must keep a .gitkeep"


# ---------------------------------------------------------------------------
# 3. P1-2 — exact outcome-suffix enumeration in settled-id queries
# ---------------------------------------------------------------------------


def _record_executed(
    ledgers: LedgerStore, market: str, lineage: str,
) -> int:
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    return ledgers.record_executed(
        market_id=market,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=lineage,
        outcome="home",
        planned_entry_cost=Decimal("0.55"),
        net_edge=Decimal("0.02"),
        size=Decimal("10"),
        fill_price=Decimal("0.56"),
        fee=Decimal("0.01"),
    )


def _record_counterfactual(
    ledgers: LedgerStore, market: str, lineage: str,
) -> int:
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
    return ledgers.record_counterfactual(
        market_id=market,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=lineage,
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


class TestExactOutcomeSuffixSettledIds:
    def test_deep_descendants_and_wildcard_siblings_isolated(
        self, tmp_path: Path
    ) -> None:
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        base = "run:m1"
        # OWN rows: the base lineage + its legal outcome extensions
        id_base = _record_executed(ledgers, "m1", base)
        id_home = _record_executed(ledgers, "m1", f"{base}:home")
        id_draw = _record_executed(ledgers, "m1", f"{base}:draw")
        id_away = _record_executed(ledgers, "m1", f"{base}:away")
        # MUST-NOT-MATCH rows (same market): deep descendant and
        # wildcard-bearing sibling lineages
        id_child = _record_executed(ledgers, "m1", f"{base}:child")
        id_deep = _record_executed(ledgers, "m1", f"{base}:child:home")
        id_pct = _record_executed(ledgers, "m1", "run:m%:home")
        id_us = _record_executed(ledgers, "m1", "run:m_:away")
        id_other = _record_executed(ledgers, "m1", "run:m1x:home")
        for eid in range(1, 10):
            ledgers.settle_executed(
                executed_id=eid, winning_outcome="home",
                realized_pnl=Decimal("1"),
            )
        got = ledgers.settled_executed_ids("m1", lineage_key=base)
        assert got == [id_base, id_home, id_draw, id_away]
        for foreign in (id_child, id_deep, id_pct, id_us, id_other):
            assert foreign not in got

    def test_counterfactual_exact_outcome_set_too(
        self, tmp_path: Path
    ) -> None:
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        base = "run:m2"
        id_base = _record_counterfactual(ledgers, "m2", base)
        id_draw = _record_counterfactual(ledgers, "m2", f"{base}:draw")
        _record_counterfactual(ledgers, "m2", f"{base}:child:home")
        _record_counterfactual(ledgers, "m2", "run:m2%:away")
        for cid in (id_base, id_draw, 3, 4):
            ledgers.settle_counterfactual(
                counterfactual_id=cid, winning_outcome="home"
            )
        assert ledgers.settled_counterfactual_ids(
            "m2", lineage_key=base
        ) == [id_base, id_draw]

    def test_forecast_filter_stays_exact(self, tmp_path: Path) -> None:
        """forecast lineages are the decision lineage itself — even
        the legal outcome extensions must NOT match."""
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
        probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
        ledgers.record_forecast(
            market_id="m3", decision_ts=ts, snapshot_ts=ts, snapshot_id=42,
            lineage_key="run:m3", p_raw=probs, p_calibrated=probs,
            calibration_version="identity-v0",
            provenance={"code_revision": "f" * 40}, q_mid=probs,
            best_bid={k: "0.4" for k in probs},
            best_ask={k: "0.6" for k in probs},
            spread={k: "0.2" for k in probs}, selected_outcome="home",
        )
        ledgers.record_forecast(
            market_id="m3", decision_ts=ts, snapshot_ts=ts, snapshot_id=42,
            lineage_key="run:m3:home", p_raw=probs, p_calibrated=probs,
            calibration_version="identity-v0",
            provenance={"code_revision": "f" * 40}, q_mid=probs,
            best_bid={k: "0.4" for k in probs},
            best_ask={k: "0.6" for k in probs},
            spread={k: "0.2" for k in probs}, selected_outcome="home",
        )
        ledgers.settle_forecast(
            forecast_id=1, winning_outcome="home"
        )
        ledgers.settle_forecast(
            forecast_id=2, winning_outcome="home"
        )
        assert ledgers.settled_forecast_ids(
            "m3", lineage_key="run:m3"
        ) == [1]


# ---------------------------------------------------------------------------
# 4. P1-3 — journal reader holds LOCK_SH (waits out a short write)
# ---------------------------------------------------------------------------


def _journal_kwargs(runs: Path, **over):
    kw = dict(
        runs_dir=runs,
        run_id="run-j",
        bundle_id="bid-x",
        lineage_key="lin-x",
        market_id="m-x",
        reason_code="dispatch_capture_dir_not_found",
        detail="pending-write-detail",
    )
    kw.update(over)
    return kw


class TestJournalReaderSharedLock:
    def test_reader_waits_out_writer_short_write(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Writer is parked after its FIRST (partial) write segment
        while still holding the journal EX lock; a reader started
        then must BLOCK on LOCK_SH and finally return the COMPLETE
        record — no CaptureJournalError, no empty result."""
        runs = tmp_path / "runs"
        mid_write = threading.Event()
        release = threading.Event()

        def _pausing_write_all(fd: int, data: bytes) -> None:
            view = memoryview(data)
            # first syscall: partial segment
            os.write(fd, view[: len(data) // 3])
            mid_write.set()
            assert release.wait(10), "test never released writer"
            rest = view[len(data) // 3:]
            while rest:
                written = os.write(fd, rest)
                rest = rest[written:]

        monkeypatch.setattr(ph, "_write_all", _pausing_write_all)

        writer_error: list[Exception] = []

        def _writer() -> None:
            try:
                record_capture_failure(**_journal_kwargs(runs))
            except Exception as exc:  # pragma: no cover
                writer_error.append(exc)

        writer_t = threading.Thread(target=_writer)
        writer_t.start()
        assert mid_write.wait(10)
        # writer is parked MID-LINE, EX lock held: reader must block
        reader_results: list[list[dict]] = []
        reader_error: list[Exception] = []

        def _reader() -> None:
            try:
                reader_results.append(read_capture_failures(runs, "run-j"))
            except Exception as exc:
                reader_error.append(exc)

        reader_t = threading.Thread(target=_reader)
        reader_t.start()
        reader_t.join(1.0)
        assert reader_t.is_alive(), (
            "reader returned while the writer was parked mid-line — "
            "LOCK_SH not held for the read section (#249 R4 P1-3)"
        )
        release.set()
        writer_t.join(10)
        reader_t.join(10)
        assert not writer_error
        assert not reader_error
        assert len(reader_results) == 1
        records = reader_results[0]
        assert len(records) == 1
        assert records[0]["detail"] == "pending-write-detail"
        # journal content on disk is the intact full line
        path = runs / "capture" / "run-j" / "failures.jsonl"
        assert json.loads(path.read_text().strip())["detail"] == (
            "pending-write-detail"
        )

    def test_create_race_reader_returns_after_wait(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """The journal file does not exist yet; a reader started
        while a writer is about to create it waits on the same lock
        file and then sees the record (no empty-race miss)."""
        runs = tmp_path / "runs"
        before_create = threading.Event()
        release = threading.Event()
        real_lock = ph._journal_append_lock

        import contextlib

        @contextlib.contextmanager
        def _pausing_lock(path: Path):
            with real_lock(path):
                if not before_create.is_set():
                    before_create.set()
                    assert release.wait(10)
                yield

        monkeypatch.setattr(ph, "_journal_append_lock", _pausing_lock)

        writer_t = threading.Thread(
            target=lambda: record_capture_failure(**_journal_kwargs(runs))
        )
        writer_t.start()
        assert before_create.wait(10)
        # writer holds the EX lock BEFORE the file exists: the reader
        # must wait, not race to "file absent → empty"
        reader_out: list[list[dict]] = []

        def _reader() -> None:
            reader_out.append(read_capture_failures(runs, "run-j"))

        reader_t = threading.Thread(target=_reader)
        reader_t.start()
        reader_t.join(1.0)
        assert reader_t.is_alive()
        release.set()
        writer_t.join(10)
        reader_t.join(10)
        assert len(reader_out[0]) == 1

    def test_reader_still_fail_closed_on_real_corruption(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("not-json\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")
