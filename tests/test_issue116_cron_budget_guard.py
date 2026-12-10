"""Tests for Issue #116: production scan cron timeout + whole-run budget guard.

Scope guards (per issue):
- No concurrency/parallel delegation
- No scheduler, trading, or risk changes
- No dynamic cron re-introduction

Acceptance coverage:
1. timeoutSeconds 1800 in the repo cron manifest (daily scan job).
2. Budget guard, at the real CLI dispatch path:
   - remaining >= 240s  -> new delegations start
   - remaining <  240s  -> stop starting new delegations, normal
     checkpoint/finalize semantics (candidates stay pending), resume
     on the next occurrence works
   - budget estimation unavailable -> fail closed (no new delegations)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

UTC = timezone.utc
from pathlib import Path

import pytest


def _anchor_from(now: datetime, *, elapsed: float) -> float:
    """Anchor such that `elapsed` seconds have burned at `now`."""
    return now.timestamp() - elapsed


class TestCronTimeoutGuard:
    """Issue #116: production scan cron timeout raised 900 -> 1800."""

    def test_cron_manifest_timeout_1800(self):
        manifest_path = (
            Path(__file__).parent.parent
            / "openclaw"
            / "cron"
            / "cron-manifest.yaml"
        )
        manifest_text = manifest_path.read_text(encoding="utf-8")

        daily_scan_lines = []
        in_daily_scan = False
        for line in manifest_text.split("\n"):
            if "Polymarket 每日扫描" in line:
                in_daily_scan = True
            if in_daily_scan:
                daily_scan_lines.append(line)
                if line.strip().startswith("timeoutSeconds:"):
                    break
                if len(daily_scan_lines) > 20:
                    break

        daily_scan_text = "\n".join(daily_scan_lines)
        assert (
            "timeoutSeconds: 3600" in daily_scan_text
        ), f"Expected timeoutSeconds: 3600, got:\n{daily_scan_text}"
        assert "timeoutSeconds: 900" not in daily_scan_text


class TestWholeRunBudgetGuardUnit:
    """Unit coverage for the deterministic guard helpers."""

    def test_remaining_known(self):
        from trader.k3_dispatch import whole_run_budget_remaining

        now = datetime(2026, 8, 29, 8, 10, tzinfo=UTC)
        anchor = _anchor_from(now, elapsed=600)
        remaining = whole_run_budget_remaining(
            run_started_at_epoch=anchor,
            now_epoch=now.timestamp(),
            whole_run_budget_seconds=1800,
        )
        assert remaining == 1200.0

    def test_remaining_none_when_anchor_missing(self):
        from trader.k3_dispatch import whole_run_budget_remaining

        assert (
            whole_run_budget_remaining(
                run_started_at_epoch=None,
                now_epoch=1756459800.0,
            )
            is None
        )

    def test_default_budget_matches_manifest(self):
        from trader.k3_dispatch import (
            DEFAULT_WHOLE_RUN_BUDGET_SECONDS,
            whole_run_budget_remaining,
        )

        assert DEFAULT_WHOLE_RUN_BUDGET_SECONDS == 3600  # #506: deterministic drain serial window
        now = datetime(2026, 8, 29, 8, 0, tzinfo=UTC)
        remaining = whole_run_budget_remaining(
            run_started_at_epoch=now.timestamp(),
            now_epoch=now.timestamp(),
        )
        assert remaining == 3600.0  # #506

    @pytest.mark.parametrize(
        "remaining,expected",
        [
            (1800.0, True),
            (1200.0, True),
            (360.0, True),   # unified boundary: grace+finalize+floor
            (359.999, False),
            (240.0, False),  # R2: 240 alone no longer fits a spawn
            (120.0, False),
            (0.0, False),
            (-5.0, False),
            (None, False),   # fail closed: estimation unavailable
        ],
    )
    def test_budget_allows_new_delegation(self, remaining, expected):
        from trader.k3_dispatch import budget_allows_new_delegation

        assert budget_allows_new_delegation(remaining) is expected


class TestWholeRunBudgetGuardCLI:
    """Real CLI dispatch-path regressions (frozen wall clock)."""

    def test_budget_unavailable_fails_closed(self, tmp_path, capsys, monkeypatch):
        """No anchor passed -> NO new delegation starts (fail closed)."""
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import (
            _ModuleSpawn,
            _prepare_workflow,
        )

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        assert main(["k3-dispatch", "--workflow", wf, "--json"], app=app) == 0
        out = json.loads(capsys.readouterr().out)
        guard = out["budget_guard"]
        assert guard["stopped_reason"] == "budget_unavailable_fail_closed"
        assert guard["stopped_at_candidate"] == out["batch_keys"][0]
        assert stub.calls == [], "fail-closed must not spawn any specialist"
        assert out["results"] == []

    def test_remaining_below_threshold_stops_clean(self, tmp_path, capsys, monkeypatch):
        """remaining < 240s -> no new delegation; candidates stay pending."""
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import (
            _ModuleSpawn,
            _prepare_workflow,
        )

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=1561)  # remaining = 239s
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        guard = out["budget_guard"]
        assert guard["stopped_reason"] == "remaining_below_threshold"
        assert guard["stopped_at_candidate"] == out["batch_keys"][0]
        assert guard["remaining_seconds_at_stop"] == pytest.approx(239.0)
        assert stub.calls == []
        assert out["results"] == []

        # Checkpoint semantics: batch view still reports the candidates
        # as pending (nothing falsely completed).
        view = service.scan_batch_view(wf, now=now)
        assert view is not None and len(view.remaining_keys) > 0

    def test_remaining_at_boundary_starts(self, tmp_path, capsys, monkeypatch):
        """remaining == 360s (unified floor) -> the FIRST delegation
        still starts, spawn timeout clamped to the floor 60s.

        Issue #158 P2 (bounded-concurrency dispatch): at exactly the
        floor there is no room for a SECOND parallel delegation — the
        in-flight reservation (one ~150s estimated window) drops the
        effective remaining below the 360s floor, so the guard stops
        after the first spawn with the same fail-closed semantics.
        """
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import (
            _ModuleSpawn,
            _prepare_workflow,
        )

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=1440)  # remaining = 360s
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["budget_guard"]["stopped_reason"] == (
            "remaining_below_threshold"
        )
        assert (
            out["budget_guard"]["stopped_at_candidate"]
            == out["batch_keys"][1]
        )
        assert out["budget_guard"]["remaining_seconds_at_stop"] == (
            pytest.approx(360.0 - 150.0)
        )
        # exactly one spawn (first ranked candidate), timeout clamped
        # to the 60s floor window
        assert len(stub.calls) == 1
        assert [r["status"] for r in out["results"]] == ["completed_valid"]

    def test_budget_stop_resumes_on_next_occurrence(
        self, tmp_path, capsys, monkeypatch
    ):
        """Budget stop -> next occurrence (fresh anchor) resumes and
        completes the remaining candidates via existing checkpoint
        infrastructure."""
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import (
            _ModuleSpawn,
            _prepare_workflow,
        )

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        # Occurrence 1: budget exhausted -> clean stop, zero delegations.
        anchor1 = _anchor_from(now, elapsed=1700)  # remaining = 100s
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor1),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out1 = json.loads(capsys.readouterr().out)
        assert out1["budget_guard"]["stopped_reason"] == "remaining_below_threshold"
        assert stub.calls == []
        first_key = out1["batch_keys"][0]

        # Occurrence 2: fresh anchor -> full batch dispatches and the
        # previously-budget-stopped candidate completes (resume works).
        anchor2 = _anchor_from(now, elapsed=0)  # remaining = 1800s
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor2),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out2 = json.loads(capsys.readouterr().out)
        assert out2["budget_guard"]["stopped_reason"] is None
        assert len(stub.calls) == len(out2["batch_keys"])
        assert first_key in out2["batch_keys"]
        assert all(r["status"] == "completed_valid" for r in out2["results"])

    def test_sufficient_budget_dispatches_all(
        self, tmp_path, capsys, monkeypatch
    ):
        """remaining = 1800s (fresh anchor) -> every batch candidate
        delegates (production happy path)."""
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import (
            _ModuleSpawn,
            _prepare_workflow,
        )

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=600)  # remaining = 1200s
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["budget_guard"]["stopped_reason"] is None
        assert len(stub.calls) == len(out["batch_keys"])
        assert all(r["status"] == "completed_valid" for r in out["results"])


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])

# --- R1 review (5056407798) blockers -------------------------------------


class TestClampSpawnTimeout:
    """R1 blocker 2 unit: the ACTUAL spawn timeout is clamped to the
    whole-run remaining budget (timeout + 60s grace <= remaining)."""

    def test_clamp_to_remaining(self):
        from trader.k3_dispatch import clamp_spawn_timeout

        # remaining 600 -> allowed window 600-60(grace)-240(finalize)=300
        assert (
            clamp_spawn_timeout(
                requested_timeout_seconds=600, remaining=600.0
            )
            == 300
        )

    def test_requested_below_remaining_kept(self):
        from trader.k3_dispatch import clamp_spawn_timeout

        assert (
            clamp_spawn_timeout(
                requested_timeout_seconds=300, remaining=1800.0
            )
            == 300
        )

    def test_refuse_when_window_below_floor(self):
        from trader.k3_dispatch import clamp_spawn_timeout

        # remaining 350 -> allowed 350-300=50 < MIN floor 60 -> refuse
        assert (
            clamp_spawn_timeout(
                requested_timeout_seconds=600, remaining=350.0
            )
            is None
        )

    def test_refuse_when_budget_unavailable(self):
        from trader.k3_dispatch import clamp_spawn_timeout

        assert (
            clamp_spawn_timeout(
                requested_timeout_seconds=600, remaining=None
            )
            is None
        )

    def test_boundary_window_exactly_floor(self):
        from trader.k3_dispatch import clamp_spawn_timeout

        # remaining 360 -> allowed exactly 60 == floor -> allowed
        assert (
            clamp_spawn_timeout(
                requested_timeout_seconds=600, remaining=360.0
            )
            == 60
        )

    def test_finalize_reserve_is_240(self):
        from trader.k3_dispatch import (
            FINALIZE_RESERVE_SECONDS,
            SPAWN_GRACE_SECONDS,
        )

        # R2 blocker 1: 60s subprocess grace + 240s finalize/report
        # reserve are BOTH subtracted from the spawn window.
        assert SPAWN_GRACE_SECONDS == 60
        assert FINALIZE_RESERVE_SECONDS == 240


class _TimeoutRecordingSpawn:
    """Spawn stub that records (task_id, timeout_seconds) and writes a
    valid staged artifact per the envelope output contract."""

    def __init__(self, payload_by_market=None):
        from test_k3_dispatch_cli_e2e import _valid_research_payload

        self._valid = _valid_research_payload
        self.payload_by_market = payload_by_market or {}
        self.calls: list[tuple[str, int]] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        from pathlib import Path as _P
        import json as _json

        self.calls.append((task_id, timeout_seconds))
        envelope = _json.loads(
            _P(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        market_id = envelope["candidate"]["market_id"]
        out = _P(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            self.payload_by_market.get(
                market_id, _json.dumps(self._valid(market_id))
            ),
            encoding="utf-8",
        )
        import trader.k3_dispatch as _k
        from types import SimpleNamespace as _NS

        return _NS(
            returncode=0,
            effective_model=_k.K3_MODEL_REF,
            fallback_used=False,
            fallback_layer=_k.FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={},
        )


class TestSpawnTimeoutClampedAtRealSpawn:
    """R1 blocker 2 CLI: the clamp is visible at the REAL spawn call."""

    def test_spawn_receives_clamped_timeout(self, tmp_path, capsys, monkeypatch):
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import _prepare_workflow

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _TimeoutRecordingSpawn()
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        # elapsed 1200 -> remaining 600 -> clamped spawn timeout
        # min(600, 600-60-240) = 300
        anchor = _anchor_from(now, elapsed=1200)
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        assert out["budget_guard"]["stopped_reason"] is None
        assert stub.calls, "dispatch must have spawned"
        for _task_id, timeout in stub.calls:
            assert timeout == 300, (
                "spawn timeout must be clamped to "
                "remaining-60(grace)-240(finalize), got "
                f"{timeout}"
            )

    def test_candidate_deferred_when_spawn_window_insufficient(self, tmp_path):
        """Delegate-level (defensive depth): when the probe reports a
        remaining budget whose spawn window (remaining-60) is below
        the floor, attempt-1 is REFUSED — no spawn, no ledger row, a
        DEFERRED_BUDGET record, candidate stays pending."""
        from trader.k3_dispatch import delegate_t24_candidate
        from trader.delegation import DelegationStatus, default_ledger_path, parse_ledger
        from test_k3_dispatch import _candidate

        spawn = _TimeoutRecordingSpawn()
        record = delegate_t24_candidate(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            time_budget_seconds=600,
            spawn=spawn,
            budget_probe=lambda: 110.0,  # window 110-60=50 < floor 60
        )
        assert record.status is DelegationStatus.DEFERRED_BUDGET
        assert record.error_class == "spawn_budget_insufficient"
        assert spawn.calls == [], "no spawn may be dispatched"
        # no durable row was left behind (nothing dangling)
        ledger_path = default_ledger_path(tmp_path / "runs", "run-1")
        ledger = parse_ledger(ledger_path) if ledger_path.is_file() else []
        assert ledger == []

    def test_candidate_deferred_when_budget_unavailable(self, tmp_path):
        """Delegate-level: probe configured but estimation unavailable
        (None) -> attempt-1 REFUSED fail-closed."""
        from trader.k3_dispatch import delegate_t24_candidate
        from trader.delegation import DelegationStatus
        from test_k3_dispatch import _candidate

        spawn = _TimeoutRecordingSpawn()
        record = delegate_t24_candidate(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            time_budget_seconds=600,
            spawn=spawn,
            budget_probe=lambda: None,
        )
        assert record.status is DelegationStatus.DEFERRED_BUDGET
        assert record.error_class == "budget_unavailable_fail_closed"
        assert spawn.calls == []


class TestRetryBudgetExhausted:
    """R1 blocker 2: semantic retry re-checks the budget; insufficient
    -> NO retry this occurrence, fail-closed pending."""

    def test_retry_refused_when_budget_exhausted(self, tmp_path):
        import trader.k3_dispatch as k3mod
        from trader.k3_dispatch import delegate_t24_candidate
        from trader.delegation import (
            DelegationStatus,
            default_ledger_path,
            parse_ledger,
        )
        from test_k3_dispatch import _candidate

        # Attempt-1 (K3) writes a schema-invalid artifact -> semantic
        # retry decision fires -> budget probe at the retry boundary
        # returns an exhausted remaining (100s) -> retry REFUSED.
        probe_values = iter([1800.0, 100.0])

        def probe():
            return next(probe_values, 100.0)

        class _InvalidThenNeverSpawn(_TimeoutRecordingSpawn):
            def __call__(self, *, task_id, message_path, **kwargs):
                from pathlib import Path as _P
                import json as _json

                self.calls.append((task_id, kwargs.get("timeout_seconds", -1)))
                envelope = _json.loads(
                    _P(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
                )
                market_id = envelope["candidate"]["market_id"]
                out = _P(envelope["output_path"])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(
                    _json.dumps({"market_id": "wrong", "junk": True}),
                    encoding="utf-8",
                )
                from types import SimpleNamespace as _NS

                return _NS(
                    returncode=0,
                    effective_model=k3mod.K3_MODEL_REF,
                    fallback_used=False,
                    fallback_layer=k3mod.FallbackLayer.NONE,
                    fallback_reason=None,
                    raw_trace={},
                )

        spawn = _InvalidThenNeverSpawn()
        record = delegate_t24_candidate(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            time_budget_seconds=600,
            spawn=spawn,
            budget_probe=probe,
        )
        # attempt-1 spawned (with clamped 600 timeout: 1800-60>=600);
        # the retry round NEVER spawned
        assert len(spawn.calls) == 1
        assert record.status is DelegationStatus.COMPLETED_INVALID
        assert record.error_class == "schema_invalid_retry_budget_exhausted"
        # no durable attempt-2 SPAWNED row was left dangling
        ledger = parse_ledger(
            default_ledger_path(tmp_path / "runs", "run-1")
        )
        assert not any(
            r.attempt == 2
            and r.status is DelegationStatus.SPAWNED
            for r in ledger
        )


class TestMidBatchBudgetStopResume:
    """R1 blocker 3 REAL mid-batch regression: A completed -> time
    falls -> B stopped by the budget guard -> candidates stay pending
    -> next occurrence resumes ONLY B (A is never redone)."""

    def test_mid_batch_stop_and_resume_only_remaining(
        self, tmp_path, capsys, monkeypatch
    ):
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import _prepare_workflow

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _TimeoutRecordingSpawn()
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        # Issue #158 P2 (bounded-concurrency dispatch): the serial
        # spawn-count-advancing wall clock is racy under parallel
        # delegations (whether B is admitted depends on whether A's
        # spawn already advanced the counter). Use a FROZEN clock and
        # a fixed remaining budget of 500s instead: A is admitted
        # (500 >= 360), B is deterministically reservation-blocked
        # (500 - 150 estimated in-flight window = 350 < 360) — the
        # same mid-batch stop/resume acceptance, race-free.
        anchor1 = _anchor_from(now, elapsed=1300)  # remaining = 500s
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor1),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out1 = json.loads(capsys.readouterr().out)
        batch = out1["batch_keys"]
        assert len(batch) >= 2, "fixture must yield at least A and B"
        a_key, b_key = batch[0], batch[1]
        assert out1["budget_guard"]["stopped_reason"] == "remaining_below_threshold"
        assert out1["budget_guard"]["stopped_at_candidate"] == b_key
        assert out1["budget_guard"]["remaining_seconds_at_stop"] == (
            pytest.approx(500.0 - 150.0)
        )
        # exactly ONE spawn (A); B was never dispatched
        assert [t for t, _ in stub.calls] and len(stub.calls) == 1
        a_statuses = {r["candidate_key"]: r["status"] for r in out1["results"]}
        assert a_statuses[a_key] == "completed_valid"
        # B stays pending (durable checkpoint, nothing falsely done)
        view = service.scan_batch_view(wf, now=now)
        assert b_key in view.remaining_keys
        assert a_key in view.completed_keys

        # R2 blocker 2: run the REAL production daily-run/finalize
        # entry point after the budget stop — it must complete cleanly
        # and B must still be pending afterwards (durable checkpoint,
        # nothing lost by the finalize path).
        monkeypatch.setattr(app, "_wall_clock", lambda: now)
        assert (
            main(["daily-run", "--source", "automation", "--json"], app=app)
            == 0
        )
        capsys.readouterr()
        view_after_finalize = service.scan_batch_view(wf, now=now)
        assert b_key in view_after_finalize.remaining_keys
        assert a_key in view_after_finalize.completed_keys

        # Occurrence 2: fresh anchor, frozen clock again -> ONLY B (and
        # any later sibling) resumes; A is never re-spawned.
        anchor2 = _anchor_from(now, elapsed=0)
        assert (
            main(
                [
                    "k3-dispatch", "--workflow", wf,
                    "--run-started-at-epoch", str(anchor2),
                    "--whole-run-budget-seconds", "1800",
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out2 = json.loads(capsys.readouterr().out)
        assert out2["budget_guard"]["stopped_reason"] is None
        assert a_key not in out2["batch_keys"], "A must not be redone"
        assert b_key in out2["batch_keys"]
        spawned_task_ids = [t for t, _ in stub.calls]
        a_spawned = sum(1 for t in spawned_task_ids if a_key in t)
        assert a_spawned == 1, "A was dispatched exactly once overall"
        assert all(
            r["status"] == "completed_valid" for r in out2["results"]
        )
