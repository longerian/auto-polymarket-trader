"""Tests for Issue #158 P1: T-24 dense-cohort capacity (two-phase plan,
phase 1 — deterministic, zero concurrency changes).

Scope guards (per issue triage):
- T-24 delegation stays SERIAL (bounded concurrency is PR2)
- #117 whole-run budget guard semantics unchanged (remaining < floor
  stops new delegations; missing anchor -> fail-closed zero spawn)
- #112/#114 fail-closed invariants and the #121/#123 sanctioned
  producer contract unchanged

Acceptance coverage:
1. deadline-pressure batch expansion: a dense tier-0 cohort (more
   deadline-critical candidates than the base batch limit) raises the
   dispatch batch limit so the current occurrence services them,
   WITHOUT changing the deterministic ranked ordering
2. capacity prediction before dispatch (ledger p95 / conservative
   default) with a deterministic overload diagnostic
3. the 2026-09-04 incident shape (21-candidate dense cohort) covered
   end-to-end at the real CLI dispatch path
"""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest


def _anchor_from(now: datetime, *, elapsed: float) -> float:
    return now.timestamp() - elapsed


class TestLatencyEstimate:
    """Unit: deterministic per-delegation latency estimate."""

    def _write_ledger(self, tmp_path: Path, durations: list[float]) -> Path:
        from trader.delegation import (
            DelegationRecord,
            DelegationStatus,
            append_delegation_record,
        )

        runs_dir = tmp_path / "runs"
        ledger = runs_dir / "run1" / "delegations.jsonl"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        base = datetime(2026, 9, 4, 8, 0, tzinfo=UTC)
        for i, duration in enumerate(durations):
            dispatch_id = f"d{i}"
            append_delegation_record(
                DelegationRecord(
                    task_id=f"run1-t24-c{i}",
                    phase="t24_research",
                    subject_id=f"c{i}",
                    run_id="run1",
                    status=DelegationStatus.SPAWNED,
                    dispatch_id=dispatch_id,
                    attempt=1,
                    requested_model="kimi/k3",
                    effective_model="kimi/k3",
                    started_at=base.isoformat(),
                ),
                ledger,
            )
            append_delegation_record(
                DelegationRecord(
                    task_id=f"run1-t24-c{i}",
                    phase="t24_research",
                    subject_id=f"c{i}",
                    run_id="run1",
                    status=DelegationStatus.COMPLETED_VALID,
                    validation_result="valid",
                    dispatch_id=dispatch_id,
                    attempt=1,
                    requested_model="kimi/k3",
                    effective_model="kimi/k3",
                    started_at=base.isoformat(),
                    finished_at=(base + timedelta(seconds=duration)).isoformat(),
                ),
                ledger,
            )
        return ledger

    def test_samples_and_p95(self, tmp_path):
        from trader.k3_dispatch import (
            t24_capacity_estimate,
            t24_delegation_latency_samples,
        )

        self._write_ledger(tmp_path, [100.0, 150.0, 173.0, 200.0, 425.0])
        samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
        assert samples == sorted([100.0, 150.0, 173.0, 200.0, 425.0])
        per_delegation, source = t24_capacity_estimate(
            tmp_path / "runs", "run1"
        )
        # nearest-rank p95 of 5 samples -> rank 5 -> max
        assert per_delegation == 425.0
        assert source == "ledger_p95"

    def test_default_fallback_without_history(self, tmp_path):
        from trader.k3_dispatch import (
            DEFAULT_T24_DELEGATION_SECONDS,
            t24_capacity_estimate,
        )

        per_delegation, source = t24_capacity_estimate(
            tmp_path / "runs", "no-such-run"
        )
        assert per_delegation == DEFAULT_T24_DELEGATION_SECONDS
        assert source == "default"

    def test_zero_duration_samples_excluded(self, tmp_path):
        from trader.k3_dispatch import t24_delegation_latency_samples

        self._write_ledger(tmp_path, [0.0, 120.0])
        samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
        assert samples == [120.0]


class TestPredictCapacity:
    """Unit: deterministic dense-cohort capacity prediction."""

    def test_overload_21_candidate_incident_shape(self):
        from trader.k3_dispatch import predict_t24_capacity

        # 2026-09-04 shape: 21 candidates x ~150s vs a 1800s budget
        prediction = predict_t24_capacity(
            pending_count=21,
            per_delegation_seconds=150.0,
            remaining_seconds=1800.0,
        )
        assert prediction["overload"] is True
        assert prediction["predicted_total_seconds"] == pytest.approx(
            21 * 150.0 + 240.0
        )
        # (1800 - 240) // 150 == 10 serviceable, 11 deferred
        assert prediction["serviceable_estimate"] == 10
        assert prediction["expected_deferred_count"] == 11

    def test_within_capacity(self):
        from trader.k3_dispatch import predict_t24_capacity

        prediction = predict_t24_capacity(
            pending_count=8,
            per_delegation_seconds=150.0,
            remaining_seconds=1800.0,
        )
        assert prediction["overload"] is False
        assert prediction["expected_deferred_count"] == 0

    def test_missing_budget_is_deterministic_overload(self):
        from trader.k3_dispatch import predict_t24_capacity

        prediction = predict_t24_capacity(
            pending_count=3,
            per_delegation_seconds=150.0,
            remaining_seconds=None,
        )
        assert prediction["overload"] is True
        assert prediction["serviceable_estimate"] == 0
        assert prediction["remaining_seconds"] is None
        assert prediction["expected_deferred_count"] == 3

    def test_serviceable_estimate_parity_with_budget_guard(self):
        """Review item: serviceable_estimate mirrors the #116/#117
        budget-guard per-candidate check — a delegation counts as
        serviceable only while remaining >= the shared 360s floor at
        ITS dispatch moment, then consumes one per-delegation
        estimate."""
        from trader.k3_dispatch import (
            MIN_NEW_DELEGATION_REMAINING_SECONDS,
            predict_t24_capacity,
        )

        # remaining=540s with 100s delegations: guard checks pass at
        # 540 and 440, fail at 340 < 360 -> 2 serviceable. The old
        # (remaining - finalize) // latency floor reported 3 here —
        # ~1 candidate optimistic vs the live guard.
        assert (
            predict_t24_capacity(
                pending_count=21,
                per_delegation_seconds=100.0,
                remaining_seconds=540.0,
            )["serviceable_estimate"]
            == 2
        )
        # exact-floor boundary mirrors budget_allows_new_delegation
        assert (
            predict_t24_capacity(
                pending_count=3,
                per_delegation_seconds=100.0,
                remaining_seconds=MIN_NEW_DELEGATION_REMAINING_SECONDS,
            )["serviceable_estimate"]
            == 1
        )
        assert (
            predict_t24_capacity(
                pending_count=3,
                per_delegation_seconds=100.0,
                remaining_seconds=MIN_NEW_DELEGATION_REMAINING_SECONDS - 1,
            )["serviceable_estimate"]
            == 0
        )


class TestDeadlinePressureLimit:
    """Unit: deadline-pressure adaptive batch limit."""

    def _candidate(self, key: str, kickoff: datetime):
        from trader.daily import DailyCandidate

        return DailyCandidate(
            candidate_key=key,
            market_id=f"market-{key}",
            event_id=f"event-{key}",
            question=f"{key} winner?",
            competition="epl",
            home_team=f"Home {key}",
            away_team=f"Away {key}",
            kickoff_utc=kickoff,
            kickoff_beijing=kickoff + timedelta(hours=8),
            rules="90 minutes",
            rules_verified=True,
            quotes=(),
        )

    def test_dense_tier0_cohort_expands(self):
        from trader.k3_dispatch import t24_deadline_pressure_limit

        now = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)
        # all 21 cutoffs fall before the next base occurrence
        kickoff = now + timedelta(hours=6)
        by_key = {
            f"m{i:02d}": self._candidate(f"m{i:02d}", kickoff)
            for i in range(21)
        }
        result = t24_deadline_pressure_limit(
            remaining_keys=list(by_key),
            candidates_by_key=by_key,
            now=now,
            base_limit=8,
        )
        assert result["expanded"] is True
        assert result["batch_limit"] == 21
        assert result["deadline_pressure_count"] == 21

    def test_no_pressure_keeps_base_limit(self):
        from trader.k3_dispatch import t24_deadline_pressure_limit

        now = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)
        kickoff = now + timedelta(hours=30)  # tier 1
        by_key = {f"m{i:02d}": self._candidate(f"m{i:02d}", kickoff) for i in range(21)}
        result = t24_deadline_pressure_limit(
            remaining_keys=list(by_key),
            candidates_by_key=by_key,
            now=now,
            base_limit=8,
        )
        assert result["expanded"] is False
        assert result["batch_limit"] == 8
        assert result["deadline_pressure_count"] == 0

    def test_tier0_prefix_only_counts_prefix(self):
        from trader.k3_dispatch import t24_deadline_pressure_limit

        now = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)
        near = now + timedelta(hours=6)
        far = now + timedelta(hours=30)
        # ranked order: tier-0 candidates are always the prefix; a
        # tier-1 candidate appearing mid-list (defensive shape) must
        # not be counted as deadline pressure.
        keys = ["a", "b", "c1", "c2"]
        by_key = {
            "a": self._candidate("a", near),
            "b": self._candidate("b", near),
            "c1": self._candidate("c1", far),
            "c2": self._candidate("c2", far),
        }
        result = t24_deadline_pressure_limit(
            remaining_keys=keys,
            candidates_by_key=by_key,
            now=now,
            base_limit=8,
        )
        assert result["deadline_pressure_count"] == 2
        assert result["batch_limit"] == 8


def _dense_app(tmp_path, *, count=21, kickoff_hours=6):
    """21-candidate dense cohort app fixture (2026-09-04 incident shape).

    All kickoffs fall before the next 12h base occurrence, so every
    candidate is deadline tier 0 — the current occurrence is each
    candidate's last serviceable slot.
    """
    from test_k3_dispatch_cli_e2e import (
        _k3_trader_config,
        _StubActions,
    )

    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage

    now = datetime(2026, 9, 4, 12, tzinfo=UTC)
    kickoff = now + timedelta(hours=kickoff_hours)
    app = CodexTraderApp(
        config_path=_k3_trader_config(tmp_path, enabled=True),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        wall_clock=lambda: now,
    )
    actions = _StubActions(
        tmp_path / "runs",
        tuple(
            (f"m{i:02d}", f"market-{i}", kickoff)
            for i in range(1, count + 1)
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service
    return app, actions, service, now


def _prepare_dense(tmp_path, capsys, *, count=21, kickoff_hours=6):
    from trader.cli import main

    app, actions, service, now = _dense_app(
        tmp_path, count=count, kickoff_hours=kickoff_hours
    )
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    return app, actions, service, now, payload["workflow_id"]


class _RankOrderedSpawn:
    """Deterministic-ordering spawn stub (#158 P2 review P0-1).

    Admission on the dispatcher thread is strictly ranked, but the
    OBSERVED order of spawn invocations from the two bounded-concurrency
    workers is subject to OS scheduling — asserting on raw observation
    order is inherently flaky. This stub makes the observation
    deterministic WITHOUT changing dispatch semantics: the invocation
    for batch rank ``i`` does not begin until the invocation for every
    lower rank has fully recorded (a per-rank condition-variable gate,
    10s timeout so a real ordering regression fails the assertion
    instead of hanging the suite). The spawn calls then record in
    exactly ranked admission order."""

    def __init__(self, batch_keys: list[str]):
        from test_k3_dispatch_cli_e2e import _ModuleSpawn

        self._inner = _ModuleSpawn({})
        self.calls = self._inner.calls
        self._batch_keys = list(batch_keys)
        self._cond = threading.Condition()
        self._prefix = 0  # ranks 0..prefix-1 fully recorded

    def __call__(self, *, task_id, **kwargs):
        key = task_id.rsplit("-t24-", 1)[1]
        rank = self._batch_keys.index(key)
        deadline = time.monotonic() + 10.0
        with self._cond:
            while self._prefix != rank:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self._cond.wait(remaining):
                    break  # gate timeout -> ordering assert fails below
        result = self._inner.__call__(task_id=task_id, **kwargs)
        with self._cond:
            self._prefix = rank + 1
            self._cond.notify_all()
        return result


class TestDenseCohortCLI:
    """Real CLI dispatch path: 21-candidate dense cohort (#158)."""

    def test_dense_cohort_expands_batch_and_orders_by_rank(
        self, tmp_path, capsys, monkeypatch
    ):
        import trader.k3_dispatch as k3mod
        from trader.cli import main

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        pre_view = service.scan_batch_view(wf, now=now)
        stub = _RankOrderedSpawn(list(pre_view.remaining_keys[:21]))
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=0)  # fresh 1800s budget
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
        # dense tier-0 cohort: batch expands past the base limit 8
        assert len(out["batch_keys"]) == 21
        expansion = out["capacity_prediction"]["batch_expansion"]
        assert expansion["expanded"] is True
        assert expansion["batch_limit"] == 21
        assert expansion["deadline_pressure_count"] == 21
        # ordering semantics unchanged: expanded batch is exactly the
        # deterministic ranked remaining prefix from scan_batch_view
        assert out["batch_keys"] == list(pre_view.remaining_keys[:21])
        # budget guard never fired a hard stop before spawns began;
        # Issue #158 P2 review P0-1: admission is single-threaded and
        # strictly ranked (tier-0 prefix first) — the stub gates each
        # spawn invocation on all lower-ranked invocations having
        # recorded, so the observed spawn order IS the admission order
        # deterministically (raw interleaving of two adjacent in-flight
        # workers is OS-scheduler noise, not an admission invariant).
        spawned_keys = [
            t.rsplit("-t24-", 1)[1] for t in stub.calls
        ]
        ranks = [out["batch_keys"].index(k) for k in spawned_keys]
        assert ranks == list(range(21)), (
            "spawn order must equal the ranked admission order "
            "(tier-0 prefix first)"
        )
        # prediction flagged the overload BEFORE dispatch (audit)
        prediction = out["capacity_prediction"]
        assert prediction["overload"] is True
        assert prediction["pending_count"] == 21
        assert prediction["latency_source"] == "default"
        assert prediction["expected_deferred_keys"] == list(
            out["batch_keys"][prediction["serviceable_estimate"]:]
        )

    def test_dense_cohort_budget_guard_stops_fail_safe(
        self, tmp_path, capsys, monkeypatch
    ):
        """Overloaded dense cohort: the per-candidate #117 guard still
        stops new delegations fail-safely; deferred candidates stay
        pending (durable resume) — semantics unchanged by expansion."""
        from test_k3_dispatch_cli_e2e import _ModuleSpawn

        import trader.k3_dispatch as k3mod
        from trader.cli import main

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        # remaining 300s < the 360s unified floor -> the #117 guard
        # stops starting new delegations fail-safely BEFORE any spawn;
        # all 21 dense-cohort candidates stay pending (durable resume).
        anchor = _anchor_from(now, elapsed=1500)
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
        prediction = out["capacity_prediction"]
        assert prediction["overload"] is True
        assert prediction["expected_deferred_count"] == 21
        assert (
            out["budget_guard"]["stopped_reason"]
            == "remaining_below_threshold"
        )
        assert out["budget_guard"]["stopped_at_candidate"] == out["batch_keys"][0]
        # zero spawns: expansion never weakens the fail-safe
        assert stub.calls == []
        assert out["results"] == []
        view = service.scan_batch_view(wf, now=now)
        assert view is not None
        assert len(view.remaining_keys) == 21

    def test_dense_cohort_missing_anchor_fails_closed(
        self, tmp_path, capsys, monkeypatch
    ):
        """Missing #116 anchor on a dense cohort: fail-closed, zero
        spawns — the expansion never weakens the fail-safe."""
        from test_k3_dispatch_cli_e2e import _ModuleSpawn

        import trader.k3_dispatch as k3mod
        from trader.cli import main

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        assert main(["k3-dispatch", "--workflow", wf, "--json"], app=app) == 0
        out = json.loads(capsys.readouterr().out)
        assert (
            out["budget_guard"]["stopped_reason"]
            == "budget_unavailable_fail_closed"
        )
        assert stub.calls == []
        assert out["results"] == []
        # prediction still deterministic under unavailable budget
        assert out["capacity_prediction"]["overload"] is True
        assert out["capacity_prediction"]["serviceable_estimate"] == 0

    def test_no_pressure_cohort_unchanged(
        self, tmp_path, capsys, monkeypatch
    ):
        """Tier-1 (no deadline pressure) cohort: batch limit and batch
        keys identical to the pre-#158 semantics."""
        from test_k3_dispatch_cli_e2e import _ModuleSpawn

        import trader.k3_dispatch as k3mod
        from trader.cli import main

        app, actions, service, now, wf = _prepare_dense(
            tmp_path, capsys, count=21, kickoff_hours=30
        )
        stub = _ModuleSpawn({})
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
        assert len(out["batch_keys"]) == 8  # SCAN_RESEARCH_BATCH_LIMIT
        assert out["capacity_prediction"]["batch_expansion"]["expanded"] is False

    def test_single_candidate_diagnostic_schema_matches_batch(
        self, tmp_path, capsys, monkeypatch
    ):
        """Review item: the --candidate-key catch-up path emits the
        SAME capacity_prediction schema as the batch path (including
        batch_expansion). The expansion diagnostic is computed on the
        batch basis but never widens the pinned single-candidate
        batch."""
        from test_k3_dispatch_cli_e2e import _ModuleSpawn

        import trader.k3_dispatch as k3mod
        from trader.cli import main

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=0)
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--candidate-key", "m01",
                    "--run-started-at-epoch", str(anchor),
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        prediction = out["capacity_prediction"]
        # identical field set to the (non-overload) batch path
        assert set(prediction) == {
            "pending_count",
            "per_delegation_seconds",
            "remaining_seconds",
            "predicted_total_seconds",
            "serviceable_estimate",
            "expected_deferred_count",
            "overload",
            "max_concurrent_delegations",
            "latency_source",
            "batch_expansion",
        }
        assert prediction["pending_count"] == 1
        assert prediction["batch_expansion"]["expanded"] is True
        # the pinned single-candidate batch is NEVER widened
        assert out["batch_keys"] == ["m01"]
        assert [r["candidate_key"] for r in out["results"]] == ["m01"]
        assert len(stub.calls) == 1


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
