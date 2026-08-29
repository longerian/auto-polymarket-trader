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
            "timeoutSeconds: 1800" in daily_scan_text
        ), f"Expected timeoutSeconds: 1800, got:\n{daily_scan_text}"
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

    def test_default_budget_1800_matches_manifest(self):
        from trader.k3_dispatch import (
            DEFAULT_WHOLE_RUN_BUDGET_SECONDS,
            whole_run_budget_remaining,
        )

        assert DEFAULT_WHOLE_RUN_BUDGET_SECONDS == 1800
        now = datetime(2026, 8, 29, 8, 0, tzinfo=UTC)
        remaining = whole_run_budget_remaining(
            run_started_at_epoch=now.timestamp(),
            now_epoch=now.timestamp(),
        )
        assert remaining == 1800.0

    @pytest.mark.parametrize(
        "remaining,expected",
        [
            (1800.0, True),
            (1200.0, True),
            (240.0, True),   # boundary: exactly 240 still starts
            (239.999, False),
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
        """remaining == 240s exactly -> delegation still starts."""
        from trader.cli import main
        import trader.k3_dispatch as k3mod
        from test_k3_dispatch_cli_e2e import (
            _ModuleSpawn,
            _prepare_workflow,
        )

        app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
        stub = _ModuleSpawn({})
        monkeypatch.setattr(k3mod, "spawn_specialist", stub)

        anchor = _anchor_from(now, elapsed=1560)  # remaining = 240s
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
        assert len(stub.calls) == len(out["batch_keys"])
        assert all(r["status"] == "completed_valid" for r in out["results"])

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