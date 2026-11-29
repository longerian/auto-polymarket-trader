"""T-24 dispatch concurrency & dense-cohort capacity regressions.

Consolidated home (issue #307 batch 2) for the #158 test family:
T-24 delegation capacity prediction, deadline-pressure batch expansion,
bounded-concurrency (2) dispatch, ledger/appending lock semantics, and
promote-time researched_at stamping. Original files:
test_issue158_t24_capacity.py, test_issue158_p2_bounded_concurrency.py,
test_issue158_researched_at_stamp.py — merged without behavioral change.

Scope guards preserved from the originals:
- #117 whole-run budget guard semantics unchanged (remaining < floor
  stops new delegations; missing anchor -> fail-closed zero spawn)
- bounded dispatch runs at most T24_DISPATCH_MAX_CONCURRENCY = 2
  in-flight delegations; ledger writes never interleave; promote stays
  single-writer; ranked (tier-0 first) ordering unchanged
"""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from trader.delegation import (
    promote_valid_research,
    promote_valid_research_v2,
)
from trader.research import ResearchError


def _anchor_from(now: datetime, *, elapsed: float) -> float:
    return now.timestamp() - elapsed


# ---------------------------------------------------------------------------
# Part A — Dense-cohort capacity & deadline-pressure expansion (#158 P1)
# ---------------------------------------------------------------------------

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

# ---------------------------------------------------------------------------
# Part B — Bounded-concurrency dispatch, locks & admission parity (#158 P2)
# ---------------------------------------------------------------------------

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
        """21 candidates, 150s p95, 1800s budget, bounded-2. The
        serviceable count uses the SAME per-candidate budget model as
        the live admission gate: within a wave the second member must
        clear the floor AFTER its sibling's per-delegation reservation
        (1800-150=1650 >= 360 OK), and each counted wave consumes one
        150s window. Wave 10's second member sees 1800-10*150=300 <
        360 -> 19 serviceable, 2 deferred. (The pre-review wave model
        admitted the whole wave on a single floor check and reported
        20 — one candidate optimistic vs the live guard.)"""
        from trader.k3_dispatch import predict_t24_capacity

        p = predict_t24_capacity(
            pending_count=21,
            per_delegation_seconds=150.0,
            remaining_seconds=1800.0,
            max_concurrent_delegations=2,
        )
        assert p["max_concurrent_delegations"] == 2
        assert p["serviceable_estimate"] == 19
        assert p["expected_deferred_count"] == 2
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


class TestLedgerAppendTakesSharedLock:
    """#158 P2 review P1-1: append_delegation_record must serialize on
    the SAME process-local lock as the quarantine event appends (the
    dispatch-thread comment promises both JSONL writers are
    serialized)."""

    def test_append_blocks_while_shared_lock_held(self, tmp_path):
        from trader import delegation as delegation_mod
        from trader.delegation import (
            DelegationRecord,
            DelegationStatus,
            append_delegation_record,
        )

        ledger = tmp_path / "delegations.jsonl"
        assert delegation_mod._JSONL_APPEND_LOCK.acquire(timeout=1)
        try:
            worker = threading.Thread(
                target=lambda: append_delegation_record(
                    DelegationRecord(
                        task_id="task-blocked",
                        phase="t24_research",
                        subject_id="c-1",
                        run_id="run-1",
                        workflow_id="wf-1",
                        requested_model="kimi/k3",
                        effective_model="kimi/k3",
                        status=DelegationStatus.SPAWNED,
                    ),
                    ledger,
                ),
                daemon=True,
            )
            worker.start()
            worker.join(0.5)
            # blocked on the shared lock — proves append acquires it
            assert worker.is_alive()
        finally:
            delegation_mod._JSONL_APPEND_LOCK.release()
        worker.join(10)
        assert not worker.is_alive()
        assert (
            len(delegation_mod.parse_ledger(ledger)) == 1
        )


class TestPredictionMatchesLiveAdmission:
    """#158 P2 review P1-3: predict_t24_capacity's serviceable count
    must equal a discrete simulation of the LIVE admission gate (the
    real T24InflightRegistry reservation + concurrency_adjusted_remaining
    + budget_allows_new_delegation helpers) on the deterministic budget
    timeline where every delegation completes exactly at its
    per-delegation estimate."""

    @pytest.mark.parametrize(
        "pending", [1, 2, 3, 5, 21]
    )
    @pytest.mark.parametrize("concurrency", [1, 2])
    @pytest.mark.parametrize(
        "budget",
        [None, 0.0, 200.0, 359.999, 360.0, 360.001, 500.0, 720.0,
         1800.0, 3000.0],
    )
    def test_serviceable_matches_simulated_admission(
        self, pending, concurrency, budget
    ):
        from trader.k3_dispatch import (
            T24InflightRegistry,
            budget_allows_new_delegation,
            concurrency_adjusted_remaining,
            predict_t24_capacity,
        )

        per = 150.0
        prediction = predict_t24_capacity(
            pending_count=pending,
            per_delegation_seconds=per,
            remaining_seconds=budget,
            max_concurrent_delegations=concurrency,
        )
        if budget is None:
            # missing #116 anchor -> fail closed, zero serviceable
            assert prediction["serviceable_estimate"] == 0
            return

        # discrete simulation of the dispatcher admission loop:
        # admission passes are prompt; each delegation completes
        # exactly `per` seconds after its admission (the estimate both
        # models share).
        registry = T24InflightRegistry(per)
        base_epoch = 1_000_000.0
        wall_total = float(budget)
        t = 0.0
        remaining_pending = int(pending)
        admitted = 0
        inflight_starts: list[tuple[str, float]] = []
        while True:
            while (
                remaining_pending
                and registry.inflight_count() < concurrency
            ):
                reserved = registry.reserved_remaining_seconds(
                    now_epoch=base_epoch + t
                )
                effective = concurrency_adjusted_remaining(
                    wall_total - t, reserved
                )
                if not budget_allows_new_delegation(effective):
                    break
                key = f"k{admitted}"
                registry.register(key, started_epoch=base_epoch + t)
                inflight_starts.append((key, t))
                remaining_pending -= 1
                admitted += 1
            if not inflight_starts:
                break
            t = min(s for _, s in inflight_starts) + per
            done = {k for k, s in inflight_starts if s + per <= t + 1e-9}
            for k in done:
                registry.release(k)
            inflight_starts = [
                (k, s) for k, s in inflight_starts if k not in done
            ]

        assert admitted == prediction["serviceable_estimate"], (
            f"prediction diverged from the live admission model "
            f"(pending={pending}, concurrency={concurrency}, "
            f"budget={budget})"
        )


class TestDispatcherExceptionNoDeadlock:
    """#158 P2 review P1-2: a dispatcher-thread exception must never
    deadlock workers blocked on marker drain inside the pool's
    shutdown(wait=True)."""

    def test_marker_failure_on_dispatcher_thread_does_not_hang(
        self, tmp_path, capsys, monkeypatch
    ):
        from test_k3_dispatch_cli_e2e import _ModuleSpawn

        import trader.k3_dispatch as k3mod
        from trader.cli import main

        app, actions, service, now, wf = _prepare_dense(tmp_path, capsys)
        anchor = now.timestamp()  # fresh 1800s budget
        # fast-failing spawn: worker exits right after its (already
        # released) started marker, no further marker calls
        stub = _ModuleSpawn({}, rc=3)
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        def _boom(*args, **kwargs):
            raise RuntimeError("marker backend down")

        # the FIRST marker executed via the drain queue raises on the
        # dispatcher thread (pre-dispatch gate markers never fire on a
        # fresh run)
        monkeypatch.setattr(service, "record_scan_research_marker", _boom)

        outcome: dict[str, object] = {}

        def _run() -> None:
            try:
                outcome["rc"] = main(
                    [
                        "k3-dispatch", "--workflow", wf,
                        "--run-started-at-epoch", str(anchor),
                        "--json",
                    ],
                    app=app,
                )
            except BaseException as exc:  # noqa: BLE001
                outcome["exc"] = exc

        runner = threading.Thread(target=_run, daemon=True)
        runner.start()
        runner.join(60)
        assert not runner.is_alive(), (
            "k3-dispatch deadlocked: dispatcher-thread marker failure "
            "must release queued marker waiters and let the pool shut "
            "down"
        )
        # the dispatcher failure surfaces as a nonzero exit (main's
        # final safety net), not a silent success
        assert outcome.get("rc") == 1
        # no dispatch workers linger after the failure exit
        assert not [
            th
            for th in threading.enumerate()
            if th.name.startswith("t24-dispatch")
        ]

# ---------------------------------------------------------------------------
# Part C — Promote-time researched_at stamping (#158 SLA audit follow-up)
# ---------------------------------------------------------------------------


def _write_staging_v1(path: Path, market_id: str = "m123", researched_at="2026-09-12T20:15:00Z") -> None:
    payload = {
        "market_id": market_id,
        "researched_at": researched_at,
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home side in strong form",
                "source_url": "https://example.com/item",
                "source_name": "Example Sports",
                "published_at": "2026-09-10T00:00:00Z",
                "supports": "home",
                "reliability_note": "primary local source",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away counterattack risk",
        "summary": "home favorite",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_promote_v1_stamps_researched_at_with_utc(tmp_path):
    staging = tmp_path / ".staging" / "m001.json"
    _write_staging_v1(staging, researched_at="2026-09-12T20:15:00Z")  # mislabeled local time
    final = tmp_path / "research" / "m001.json"

    before = datetime.now(UTC)
    promote_valid_research(staging, final, "m123")
    after = datetime.now(UTC)

    data = json.loads(final.read_text(encoding="utf-8"))
    stamped = datetime.fromisoformat(data["researched_at"].replace("Z", "+00:00"))
    assert stamped.tzinfo is not None
    assert before - timedelta(seconds=5) <= stamped <= after + timedelta(seconds=5)
    # research payload preserved
    assert data["market_id"] == "m123"
    assert data["ranking"] == ["home", "draw", "away"]


def test_promote_v1_replaces_offset_local_timestamp(tmp_path):
    staging = tmp_path / ".staging" / "m002.json"
    _write_staging_v1(staging, researched_at="2026-09-12T20:15:00+08:00")
    final = tmp_path / "research" / "m002.json"

    promote_valid_research(staging, final, "m123")

    data = json.loads(final.read_text(encoding="utf-8"))
    # promote stamp always ends in Z (explicit UTC)
    assert data["researched_at"].endswith("Z")


def test_promote_v1_invalid_artifact_not_stamped_nor_promoted(tmp_path):
    staging = tmp_path / ".staging" / "m003.json"
    payload = {"market_id": "wrong", "researched_at": "2026-09-12T20:15:00Z"}
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    final = tmp_path / "research" / "m003.json"

    with pytest.raises(ResearchError):
        promote_valid_research(staging, final, "m123")

    assert not final.exists()
    assert staging.is_file()


def test_promote_v2_stamps_researched_at_with_utc(tmp_path):
    from trader.research_v2 import ResearchV2Error  # noqa: F401

    evidence = [
        {
            "claim": "home side in strong form",
            "source_url": "https://example.com/news",
            "source_name": "Example",
            "published_at": "2026-09-10T00:00:00Z",
        }
    ]
    payload = {
        "market_id": "m1",
        "researched_at": "2026-09-12T20:15:00Z",  # mislabeled local time
        "forecast_probabilities": {"home": "0.60", "draw": "0.25", "away": "0.15"},
        "confidence": "medium",
        "evidence": evidence,
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away counterattack risk",
        "summary": "home favorite",
    }
    staging = tmp_path / ".staging" / "m001.json"
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    final = tmp_path / "research" / "m001.json"

    before = datetime.now(UTC)
    promote_valid_research_v2(staging, final, "m1")
    after = datetime.now(UTC)

    data = json.loads(final.read_text(encoding="utf-8"))
    stamped = datetime.fromisoformat(data["researched_at"].replace("Z", "+00:00"))
    assert stamped.tzinfo is not None
    assert before - timedelta(seconds=5) <= stamped <= after + timedelta(seconds=5)
    # v2 research payload preserved
    assert data["forecast_probabilities"]["home"] == "0.60"


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])



def test_issue532_reconciled_rows_excluded_from_latency_samples(tmp_path):
    """Issue #532: reconciliation settlements must not poison the p95."""
    from trader.k3_dispatch import t24_delegation_latency_samples, percentile_of

    def row(task, status, started=None, finished=None, error_class=None, attempt=1):
        rec = {
            "task_id": task,
            "phase": "t24_research",
            "dispatch_id": "d1",
            "attempt": attempt,
            "status": status,
            "subject_id": f"sub-{task}",
            "requested_model": "kimi/kimi-for-coding",
            "effective_model": "kimi/kimi-for-coding",
        }
        if started:
            rec["started_at"] = started
        if finished:
            rec["finished_at"] = finished
        if error_class:
            rec["error_class"] = error_class
        return rec

    import json

    ledger = tmp_path / "runs" / "run1"
    ledger.mkdir(parents=True)
    rows = [
        # normal 600s delegation
        row("t-normal", "spawned", started="2026-11-08T04:00:00+00:00"),
        row("t-normal", "timed_out", finished="2026-11-08T04:10:00+00:00"),
        # reconciled 401min settlement (drain backlog) — must be excluded
        row("t-stale", "spawned", started="2026-11-08T04:27:06+00:00"),
        row("t-stale", "failed_provider",
            finished="2026-11-08T11:08:07+00:00",
            error_class="reconciled_identity_untrusted"),
    ]
    (ledger / "delegations.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n"
    )
    samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
    assert samples == [600.0], samples
    assert percentile_of(samples, 0.95) == 600.0


def test_issue577_spawn_timeout_rows_excluded_from_latency_samples(tmp_path):
    """Issue #577: rate-limit spawn_timeout rows must not poison the p95.

    2026-11-28: three 5h 429 windows; timed_out rows carry finished_at
    stamped at reconciliation (hours after started_at) — that wall-clock
    quota wait is not research latency. Including it made budget guard
    judge overload after 2 candidates (batch stopped 3/22)."""
    from trader.k3_dispatch import t24_delegation_latency_samples, percentile_of

    def row(task, status, started=None, finished=None, error_class=None, attempt=1):
        rec = {
            "task_id": task,
            "phase": "t24_research",
            "dispatch_id": "d1",
            "attempt": attempt,
            "status": status,
            "subject_id": f"sub-{task}",
            "requested_model": "kimi/kimi-for-coding",
            "effective_model": "kimi/kimi-for-coding",
        }
        if started:
            rec["started_at"] = started
        if finished:
            rec["finished_at"] = finished
        if error_class:
            rec["error_class"] = error_class
        return rec

    import json

    ledger = tmp_path / "runs" / "run1"
    ledger.mkdir(parents=True)
    rows = [
        # normal 600s delegation
        row("t-normal", "spawned", started="2026-11-28T12:00:00+00:00"),
        row("t-normal", "timed_out", finished="2026-11-28T12:10:00+00:00"),
        # 429 rate-limit timeout: killed at 00:23 after hours of quota
        # retries — must be excluded (quota wait, not research latency)
        row("t-poison", "spawned", started="2026-11-27T12:12:00+00:00"),
        row("t-poison", "timed_out",
            finished="2026-11-28T00:23:35+00:00",
            error_class="spawn_timeout"),
    ]
    (ledger / "delegations.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n"
    )
    samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
    assert samples == [600.0], samples
    assert percentile_of(samples, 0.95) == 600.0
