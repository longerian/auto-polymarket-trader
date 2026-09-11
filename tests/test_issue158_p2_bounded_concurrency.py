"""Issue #158 PR2: bounded-concurrency (2) T-24 dispatch regressions.

Scope (per issue #158 P2 ruling, 2026-09):
- T-24 delegation dispatch runs at most T24_DISPATCH_MAX_CONCURRENCY = 2
  in-flight delegations (spawned -> completed); the cap is a hard
  constant, never unbounded config.
- The #116/#117 budget guard gains a concurrency-aware reservation
  model: a NEW delegation is admitted only while
  wall_remaining - Σ(in-flight remaining estimates) >= 360s.
  Fail-closed semantics (missing anchor -> zero spawn) are NOT relaxed.
- Ledger writes from concurrent delegations never interleave; the
  validate→promote section stays single-writer authoritative; #112/#114
  quarantine semantics are unchanged.
- Deadline tier ordering semantics unchanged: admission stays the
  deterministic ranked (tier-0 first) prefix — only the prefix's
  interior may run in parallel.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime

import pytest

UTC = UTC


def _anchor_from(now: datetime, *, elapsed: float) -> float:
    return now.timestamp() - elapsed


class TestInflightRegistryUnit:
    """Concurrency-aware budget reservation primitives."""

    def test_reservation_decays_with_wall_clock(self):
        from trader.k3_dispatch import T24InflightRegistry

        reg = T24InflightRegistry(per_delegation_estimate_seconds=150.0)
        reg.register("m01", started_epoch=1000.0)
        assert reg.reserved_remaining_seconds(now_epoch=1000.0) == 150.0
        assert reg.reserved_remaining_seconds(now_epoch=1075.0) == 75.0
        # fully consumed -> zero reservation (never negative)
        assert reg.reserved_remaining_seconds(now_epoch=1200.0) == 0.0

    def test_parallel_reservations_sum_not_multiply(self):
        """Two in-flight delegations reserve their own windows (sum),
        NOT 2x each other's serial accumulation."""
        from trader.k3_dispatch import T24InflightRegistry

        reg = T24InflightRegistry(per_delegation_estimate_seconds=150.0)
        reg.register("m01", started_epoch=1000.0)
        reg.register("m02", started_epoch=1000.0)
        assert reg.reserved_remaining_seconds(now_epoch=1000.0) == 300.0
        assert reg.reserved_remaining_seconds(now_epoch=1100.0) == 100.0

    def test_release_frees_reservation(self):
        from trader.k3_dispatch import T24InflightRegistry

        reg = T24InflightRegistry(per_delegation_estimate_seconds=150.0)
        reg.register("m01", started_epoch=1000.0)
        reg.register("m02", started_epoch=1000.0)
        reg.release("m01")
        assert reg.reserved_remaining_seconds(now_epoch=1000.0) == 150.0
        assert reg.inflight_count() == 1

    def test_exclude_key_for_probe_semantics(self):
        from trader.k3_dispatch import T24InflightRegistry

        reg = T24InflightRegistry(per_delegation_estimate_seconds=150.0)
        reg.register("m01", started_epoch=1000.0)
        reg.register("m02", started_epoch=1000.0)
        assert (
            reg.reserved_remaining_seconds(
                now_epoch=1000.0, exclude_key="m02"
            )
            == 150.0
        )

    def test_concurrency_adjusted_remaining_none_propagates(self):
        """Missing #116 anchor -> None (fail closed), zero relaxation."""
        from trader.k3_dispatch import concurrency_adjusted_remaining

        assert concurrency_adjusted_remaining(None, 300.0) is None

    def test_concurrency_adjusted_remaining_subtracts(self):
        from trader.k3_dispatch import concurrency_adjusted_remaining

        assert concurrency_adjusted_remaining(800.0, 150.0) == 650.0

    def test_max_concurrency_is_two_and_hard_capped(self):
        from trader.k3_dispatch import T24_DISPATCH_MAX_CONCURRENCY

        assert T24_DISPATCH_MAX_CONCURRENCY == 2


class TestCapacityPredictionConcurrency:
    """predict_t24_capacity on the parallel timeline."""

    def test_serial_default_unchanged(self):
        from trader.k3_dispatch import predict_t24_capacity

        p = predict_t24_capacity(
            pending_count=21,
            per_delegation_seconds=150.0,
            remaining_seconds=1800.0,
        )
        assert p["max_concurrent_delegations"] == 1
        assert p["serviceable_estimate"] == 10  # P1 semantics kept

    def test_concurrency_two_21_candidate_incident_shape(self):
        """21 candidates, 150s p95, 1800s budget, bounded-2: waves of
        two — 10 waves * 2 = 20 serviceable, 1 deferred (the 11th
        wave's admission floor fails: 1800-10*150 = 300 < 360)."""
        from trader.k3_dispatch import predict_t24_capacity

        p = predict_t24_capacity(
            pending_count=21,
            per_delegation_seconds=150.0,
            remaining_seconds=1800.0,
            max_concurrent_delegations=2,
        )
        assert p["max_concurrent_delegations"] == 2
        assert p["serviceable_estimate"] == 20
        assert p["expected_deferred_count"] == 1
        assert p["overload"] is True

    def test_concurrency_two_dense_cohort_fits_when_latent(self):
        """p50-ish latency (~100s): 21 candidates in waves of 2 fit a
        fresh 1800s slot (~1100s + finalize reserve)."""
        from trader.k3_dispatch import predict_t24_capacity

        p = predict_t24_capacity(
            pending_count=21,
            per_delegation_seconds=100.0,
            remaining_seconds=1800.0,
            max_concurrent_delegations=2,
        )
        assert p["serviceable_estimate"] == 21
        assert p["overload"] is False

    def test_missing_budget_still_deterministic_zero(self):
        from trader.k3_dispatch import predict_t24_capacity

        p = predict_t24_capacity(
            pending_count=5,
            per_delegation_seconds=150.0,
            remaining_seconds=None,
            max_concurrent_delegations=2,
        )
        assert p["serviceable_estimate"] == 0
        assert p["overload"] is True


class _ParallelTrackingSpawn:
    """Spawn stub that (a) forces the FIRST TWO spawns to overlap via a
    barrier — proving real parallelism — and (b) tracks the maximum
    observed in-flight spawn concurrency. Optionally fails candidates
    whose key is in ``fail_keys``."""

    def __init__(self, *, fail_keys=()):
        from test_k3_dispatch_cli_e2e import _valid_research_payload

        self._valid = _valid_research_payload
        self.fail_keys = set(fail_keys)
        self.calls: list[str] = []
        self.lock = threading.Lock()
        self.current = 0
        self.max_concurrent = 0
        self._barrier = threading.Barrier(2, timeout=10)

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        from pathlib import Path as _P

        with self.lock:
            self.current += 1
            self.max_concurrent = max(self.max_concurrent, self.current)
            entered = len(self.calls) + 1
        try:
            if entered <= 2:
                # first wave: block until BOTH in-flight delegations are
                # inside their spawn — deterministic overlap proof
                self._barrier.wait()
            self.calls.append(task_id)
            envelope = json.loads(
                _P(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            market_id = envelope["candidate"]["market_id"]
            key = task_id.rsplit("-t24-", 1)[1]
            if key in self.fail_keys:
                from types import SimpleNamespace
                from trader.delegation import FallbackLayer

                return SimpleNamespace(
                    returncode=3,
                    effective_model="",
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=None,
                    raw_trace=None,
                )
            out = _P(envelope["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(
                json.dumps(self._valid(market_id)), encoding="utf-8"
            )
            from types import SimpleNamespace
            from trader.delegation import FallbackLayer

            return SimpleNamespace(
                returncode=0,
                effective_model="kimi/k3",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace={},
            )
        finally:
            with self.lock:
                self.current -= 1


class TestBoundedConcurrencyDenseCohort:
    """21-candidate dense cohort under bounded concurrency 2."""

    def test_dense_cohort_single_slot_full_digest_parallel(
        self, tmp_path, capsys, monkeypatch
    ):
        """2026-09-04 incident shape: 21 tier-0 candidates in ONE slot.
        Bounded-2 dispatch overlaps the first wave (barrier-proven),
        never exceeds 2 in flight, and completes all 21."""
        import trader.k3_dispatch as k3mod
        from trader.cli import main
        from test_issue158_t24_capacity import _prepare_dense

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        stub = _ParallelTrackingSpawn()
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=0)  # fresh 1800s slot
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert len(out["batch_keys"]) == 21
        assert out["budget_guard"]["stopped_reason"] is None
        assert out["budget_guard"]["max_inflight_delegations"] == 2
        # hard cap respected, real parallelism exercised
        assert stub.max_concurrent <= 2
        assert stub.max_concurrent == 2, "first wave must overlap"
        # single slot digests the whole dense cohort
        assert len(stub.calls) == 21
        assert len(out["results"]) == 21
        assert all(r["status"] == "completed_valid" for r in out["results"])
        # results stay in deterministic ranked batch order
        assert [r["candidate_key"] for r in out["results"]] == list(
            out["batch_keys"]
        )
        # no cross-pollution: every authoritative artifact carries its
        # own candidate's market_id (single-writer promote preserved)
        research_dir = actions.run_dir / "research"
        market_by_key = {k: m for k, m, _ in actions.candidates}
        for key in out["batch_keys"]:
            artifact = json.loads(
                (research_dir / f"{key}.json").read_text(encoding="utf-8")
            )
            assert artifact["market_id"] == market_by_key[key]

        # idempotent rerun: all completed -> zero new spawns
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out2 = json.loads(capsys.readouterr().out)
        assert out2["results"] == []
        assert len(stub.calls) == 21

    def test_missing_anchor_zero_spawn_even_with_capacity(
        self, tmp_path, capsys, monkeypatch
    ):
        """Concurrent dispatch never relaxes the #116 fail-closed
        anchor gate: missing budget -> zero spawns, dense or not."""
        import trader.k3_dispatch as k3mod
        from trader.cli import main
        from test_issue158_t24_capacity import _prepare_dense

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        stub = _ParallelTrackingSpawn()
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        assert main(["k3-dispatch", "--workflow", wf, "--json"], app=app) == 0
        out = json.loads(capsys.readouterr().out)
        assert (
            out["budget_guard"]["stopped_reason"]
            == "budget_unavailable_fail_closed"
        )
        assert stub.calls == []
        assert out["results"] == []


class TestConcurrentFailureIsolation:
    """One in-flight delegation failing never harms its sibling."""

    def test_sibling_failure_isolated(
        self, tmp_path, capsys, monkeypatch
    ):
        """Forced-overlap wave: m001 succeeds, m002 fails (rc!=0).
        The surviving sibling completes valid; the failing one gets a
        terminal FAILED_PROVIDER row and stays pending; the ledger has
        no interleaved/corrupt rows; the guard did NOT stop (ample
        budget, reservation released on completion)."""
        import trader.k3_dispatch as k3mod
        from trader.cli import main
        from trader.delegation import (
            DelegationStatus,
            default_ledger_path,
            parse_ledger,
        )
        from test_k3_dispatch_cli_e2e import _prepare_workflow

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ParallelTrackingSpawn(fail_keys={"m002"})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=0)
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["budget_guard"]["stopped_reason"] is None
        statuses = {r["candidate_key"]: r["status"] for r in out["results"]}
        assert statuses["m001"] == "completed_valid"
        assert statuses["m002"] == "failed_provider"
        # m001's authoritative artifact landed despite the sibling fail
        assert (actions.run_dir / "research" / "m001.json").is_file()
        assert not (actions.run_dir / "research" / "m002.json").is_file()
        # m002 stays pending; m001 completed
        view = service.scan_batch_view(wf, now=now)
        assert "m001" in view.completed_keys
        assert "m002" in view.remaining_keys
        # ledger: every line parses (no interleave), task rows are
        # disjoint — no cross-pollution between the two delegations
        ledger = parse_ledger(
            default_ledger_path(tmp_path / "runs", out["manifest_run_id"])
        )
        by_task: dict[str, set] = {}
        for rec in ledger:
            by_task.setdefault(rec.task_id, set()).add(rec.status)
        assert by_task[f"{out['manifest_run_id']}-t24-m001"] == {
            DelegationStatus.SPAWNED,
            DelegationStatus.COMPLETED_VALID,
        }
        assert by_task[f"{out['manifest_run_id']}-t24-m002"] == {
            DelegationStatus.SPAWNED,
            DelegationStatus.FAILED_PROVIDER,
        }


class TestLedgerConcurrentAppend:
    """Ledger JSONL appends from concurrent threads never interleave."""

    def test_many_threads_many_records_all_parse(self, tmp_path):
        from trader.delegation import (
            DelegationRecord,
            DelegationStatus,
            append_delegation_record,
            parse_ledger,
        )

        ledger = tmp_path / "runs" / "run-1" / "delegations.jsonl"
        n_threads, per_thread = 8, 50

        def worker(tid: int) -> None:
            for i in range(per_thread):
                append_delegation_record(
                    DelegationRecord(
                        task_id=f"task-{tid}-{i}",
                        phase="t24_research",
                        subject_id=f"c-{tid}-{i}",
                        run_id="run-1",
                        workflow_id="wf-1",
                        requested_model="kimi/k3",
                        effective_model="kimi/k3",
                        status=DelegationStatus.SPAWNED,
                    ),
                    ledger,
                )

        threads = [
            threading.Thread(target=worker, args=(t,))
            for t in range(n_threads)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        records = parse_ledger(ledger)
        assert len(records) == n_threads * per_thread
        assert len({r.task_id for r in records}) == n_threads * per_thread


class TestPromoteLockSerialization:
    """delegate_t24_candidate promote_lock keeps promote authority
    single-writer while spawns stay parallel."""

    def test_promote_lock_serializes_critical_section(
        self, tmp_path, capsys, monkeypatch
    ):
        """Concurrent delegations with an instrumented promote: the
        promote critical sections never overlap (max overlap 1)."""
        import trader.k3_dispatch as k3mod

        outer = threading.Lock()
        state = {"inside": 0, "max_inside": 0}
        real_promote = k3mod.promote_valid_research

        def _watching_promote(staging, final, market_id):
            with outer:
                state["inside"] += 1
                state["max_inside"] = max(
                    state["max_inside"], state["inside"]
                )
            try:
                return real_promote(staging, final, market_id)
            finally:
                with outer:
                    state["inside"] -= 1

        monkeypatch.setattr(
            k3mod, "promote_valid_research", _watching_promote
        )
        from test_k3_dispatch_cli_e2e import _prepare_workflow
        from trader.cli import main

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ParallelTrackingSpawn()
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=0)
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        # parallelism happened (barrier-proven wave) yet the promote
        # critical section never overlapped
        assert stub.max_concurrent == 2
        assert state["max_inside"] <= 1
        assert all(r["status"] == "completed_valid" for r in out["results"])


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
