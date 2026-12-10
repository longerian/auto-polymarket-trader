"""Issue #292: budget-guard anchor re-anchoring for T-24 catch-up.

Root cause: ``whole_run_budget_remaining`` was anchored to the workflow
run-start epoch (#116 scan-cron-session semantics, 1800s budget), but
durable T-2 candidates delegate their T-24 catch-up HOURS after
workflow creation — ``remaining = 1800 - elapsed`` was mathematically
negative for every catch-up past the 30-minute mark (production:
-37,553s at 19h elapsed).

Fix: single-candidate (``--candidate-key``) dispatches anchor their
budget window at the DISPATCH INVOCATION itself (independent 1800s
window per catch-up). Batch mode keeps the #116 run-start anchor with
unchanged fail-closed semantics.
"""

from __future__ import annotations

import contextlib
import json
from datetime import timedelta

from test_issue121_t24_catchup import _Cap, _i121_env
from test_k3_dispatch_cli_e2e import _ModuleSpawn

import trader.k3_dispatch as k3mod
from trader.cli import main


def _catchup(app, *, wf, candidate_key, at, epoch=None, extra=None):
    """Single-candidate k3-dispatch with a (possibly stale) anchor."""
    app._wall_clock = lambda: at
    cap = _Cap()
    argv = [
        "k3-dispatch",
        "--workflow",
        wf,
        "--candidate-key",
        candidate_key,
    ]
    if epoch is not None:
        argv += ["--run-started-at-epoch", str(epoch.timestamp())]
    if extra:
        argv += extra
    argv.append("--json")
    with contextlib.redirect_stdout(cap._buf):
        rc = main(argv, app=app)
    assert rc == 0
    return json.loads(cap.readouterr().out)


class TestAnchorHelperUnit:
    def test_batch_mode_keeps_run_start_anchor(self):
        from trader.k3_dispatch import (
            CATCHUP_BUDGET_ANCHOR_RUN_START,
            budget_anchor_epoch_for_dispatch,
        )

        anchor, kind = budget_anchor_epoch_for_dispatch(
            candidate_key=None,
            run_started_at_epoch=1000.0,
            dispatch_started_epoch=2000.0,
        )
        assert anchor == 1000.0
        assert kind == CATCHUP_BUDGET_ANCHOR_RUN_START

    def test_catchup_mode_anchors_at_dispatch_invocation(self):
        from trader.k3_dispatch import (
            CATCHUP_BUDGET_ANCHOR_DISPATCH_SESSION,
            budget_anchor_epoch_for_dispatch,
        )

        anchor, kind = budget_anchor_epoch_for_dispatch(
            candidate_key="m001",
            run_started_at_epoch=1000.0,
            dispatch_started_epoch=2000.0,
        )
        assert anchor == 2000.0
        assert kind == CATCHUP_BUDGET_ANCHOR_DISPATCH_SESSION

    def test_missing_anchor_fails_closed_both_modes(self):
        """Issue #292 acceptance: anchor missing/unavailable → None →
        budget_allows_new_delegation refuses (fail closed, no
        relaxation introduced by the re-anchoring)."""
        from trader.k3_dispatch import (
            budget_allows_new_delegation,
            budget_anchor_epoch_for_dispatch,
            whole_run_budget_remaining,
        )

        anchor, _ = budget_anchor_epoch_for_dispatch(
            candidate_key="m001",
            run_started_at_epoch=1.0,
            dispatch_started_epoch=None,
        )
        assert anchor is None
        remaining = whole_run_budget_remaining(
            run_started_at_epoch=anchor, now_epoch=2000.0
        )
        assert remaining is None
        assert budget_allows_new_delegation(remaining) is False

        anchor, _ = budget_anchor_epoch_for_dispatch(
            candidate_key=None,
            run_started_at_epoch=None,
            dispatch_started_epoch=2000.0,
        )
        assert anchor is None


class TestCatchupReanchored:
    def test_catchup_12h_after_run_creation_dispatches(
        self, tmp_path, monkeypatch
    ):
        """Issue #292 acceptance: a catch-up delegation 12h AFTER
        workflow creation must pass the budget gate and clamp the
        spawn timeout from the fresh dispatch-session window (the
        exact production deadlock: run created 00:04, tick at 19:00)."""
        app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
        stub = _ModuleSpawn({})
        timeouts: list[int] = []
        inner = stub.__call__

        def recording_spawn(**kwargs):
            timeouts.append(kwargs["timeout_seconds"])
            return inner(**kwargs)

        monkeypatch.setattr(k3mod, "spawn_specialist", recording_spawn)

        at = t2_due + timedelta(seconds=40)  # T-2 window open
        stale_anchor = at - timedelta(hours=12)
        out = _catchup(
            app, wf=wf, candidate_key="m001", at=at, epoch=stale_anchor
        )
        # The stale workflow-creation epoch is recorded for
        # observability but is NOT the budget anchor anymore.
        assert out["budget_guard"]["run_started_at_epoch"] == (
            stale_anchor.timestamp()
        )
        assert out["budget_guard"]["budget_anchor"] == "dispatch_session"
        assert out["budget_guard"]["stopped_reason"] is None
        # Budget gate passed: exactly one spawn, completed valid.
        assert len(stub.calls) == 1
        assert [r["status"] for r in out["results"]] == ["completed_valid"]
        # Spawn timeout clamped against the fresh 1800s window:
        # allowed = 1800 - grace(60) - finalize(240) = 1500; the
        # default requested timeout (600) fits inside it, so the
        # clamp keeps 600 — never the pre-fix refusal.
        # 239f9b7 (#534): k3-dispatch --budget-seconds default raised
        # 600 -> 1200 (deterministic-drain receipts land at scan-cycle
        # granularity; end-to-end p95 ~661s). The clamp now keeps 1200.
        assert timeouts == [1200]

    def test_catchup_budget_still_clamps_and_fails_closed_when_tiny(
        self, tmp_path, monkeypatch
    ):
        """The re-anchored window is NOT infinite budget: with
        whole-run-budget-seconds below the 360s floor the catch-up
        refuses (fail closed), and just above it the spawn timeout is
        clamped to the small window."""
        app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)
        at = t2_due + timedelta(seconds=40)

        # 200s window < 360s floor → refuse, candidate stays pending.
        out = _catchup(
            app,
            wf=wf,
            candidate_key="m001",
            at=at,
            epoch=at - timedelta(hours=12),
            extra=["--whole-run-budget-seconds", "200"],
        )
        assert out["results"] == []
        assert out["budget_guard"]["stopped_reason"] == (
            "remaining_below_threshold"
        )
        assert not stub.calls
        assert not (actions.run_dir / "research" / "m001.json").is_file()

    def test_batch_mode_within_30min_unchanged(
        self, tmp_path, capsys, monkeypatch
    ):
        """Issue #292 acceptance: the ORIGINAL scan cron session
        semantics are NOT relaxed — batch mode keeps the run-start
        anchor and an exhausted (in-session) budget still stops new
        delegations 26 minutes into the run."""
        from test_k3_dispatch_cli_e2e import _prepare_workflow

        app, actions, service, now, wf = _prepare_workflow(
            tmp_path, capsys
        )
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = now.timestamp() - (3600 - 239)  # remaining = 239s (< 360 floor); tracks DEFAULT_WHOLE_RUN_BUDGET_SECONDS=3600
        assert (
            main(
                [
                    "k3-dispatch",
                    "--workflow",
                    wf,
                    "--run-started-at-epoch",
                    str(anchor),
                    "--json",
                ],
                app=app,
            )
            == 0
        )
        out = json.loads(capsys.readouterr().out)
        guard = out["budget_guard"]
        assert guard["budget_anchor"] == "run_start"
        assert guard["stopped_reason"] == "remaining_below_threshold"
        assert guard["remaining_seconds_at_stop"] < 360
        assert not stub.calls

        # And no anchor at all in batch mode → fail closed (unchanged
        # #116 semantics).
        assert (
            main(["k3-dispatch", "--workflow", wf, "--json"], app=app) == 0
        )
        out2 = json.loads(capsys.readouterr().out)
        assert out2["budget_guard"]["stopped_reason"] == (
            "budget_unavailable_fail_closed"
        )
        assert not stub.calls
