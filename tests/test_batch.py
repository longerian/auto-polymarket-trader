import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from trader.batch import BatchExecutionRejected, execute_t2_plan
from trader.models import ExecutionMode

NOW = datetime(2026, 7, 13, 15, 30, tzinfo=UTC)


def _write_plan(run_dir, strategy_ids=("s1", "s2"), *, phase="T2") -> None:
    run_dir.mkdir(parents=True)
    candidates = []
    manifest_candidates = []
    for index, strategy_id in enumerate(strategy_ids, start=1):
        key = f"m{index:03d}"
        candidates.append(
            {
                "candidate_key": key,
                "market_id": f"market-{index}",
                "match": f"Home {index} vs Away {index}",
                "research_status": "accepted",
                "research": None,
                "decision": "recommend",
                "blockers": [],
                "strategies": [
                    {
                        "strategy_id": strategy_id,
                        "mode": "conservative",
                        "ready": True,
                        "covered_outcomes": ["home", "draw"],
                        "excluded_outcome": "away",
                        "token_id": "token",
                        "limit_price": "0.80",
                        "current_ask": "0.80",
                        "min_order_size": "1",
                        "minimum_required_cost": "0.80",
                        "risk_budget": "1",
                        "target_size": "1.25",
                        "max_loss": "1",
                        "profit_if_hit": "0.25",
                        "blockers": [],
                    }
                ],
                "recommended_strategy_id": strategy_id,
            }
        )
        manifest_candidates.append(
            {
                "candidate_key": key,
                "market_id": f"market-{index}",
                "event_id": f"event-{index}",
                "question": "Home vs Away",
                "competition": "epl",
                "home_team": "Home",
                "away_team": "Away",
                "kickoff_utc": (NOW + timedelta(hours=1)).isoformat(),
                "kickoff_beijing": (NOW + timedelta(hours=9)).isoformat(),
                "rules": "90-minute rules",
                "rules_verified": True,
                "quotes": [],
            }
        )
    (run_dir / "t2-strategy-plan.json").write_text(
        json.dumps(
            {
                "run_id": run_dir.name,
                "created_at": (NOW - timedelta(minutes=1)).isoformat(),
                "preferred_mode": "conservative",
                "candidates": candidates,
                "phase": phase,
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "t2-candidates.json").write_text(
        json.dumps(
            {
                "run_id": run_dir.name,
                "created_at": (NOW - timedelta(minutes=2)).isoformat(),
                "horizon_hours": 2,
                "candidates": manifest_candidates,
            }
        ),
        encoding="utf-8",
    )


def test_batch_requires_manual_approval_before_any_callback(tmp_path) -> None:
    run_dir = tmp_path / "20260713T120000Z"
    _write_plan(run_dir, ("s1",))
    calls = []

    with pytest.raises(BatchExecutionRejected, match="approval"):
        execute_t2_plan(
            run_dir,
            approved=False,
            execution_mode=ExecutionMode.MANUAL,
            now=NOW,
            execute_strategy=lambda *args, **kwargs: calls.append(args),
        )

    assert calls == []
    assert not (run_dir / "t2-execution-result.json").exists()


def test_batch_rejects_t24_artifact_before_any_callback(tmp_path) -> None:
    run_dir = tmp_path / "20260713T120000Z"
    _write_plan(run_dir, ("s1",), phase="T24")

    with pytest.raises(BatchExecutionRejected, match="T2"):
        execute_t2_plan(
            run_dir,
            approved=True,
            execution_mode=ExecutionMode.MANUAL,
            now=NOW,
            execute_strategy=lambda *args, **kwargs: pytest.fail(
                "must not execute"
            ),
        )


def test_batch_executes_sequentially_and_stops_on_first_failure(tmp_path) -> None:
    run_dir = tmp_path / "20260713T120000Z"
    _write_plan(run_dir, ("s1", "s2", "s3"))
    calls = []

    def execute(strategy_id, *, approved, now):
        calls.append((strategy_id, approved, now))
        if strategy_id == "s2":
            raise RuntimeError("remote rejected")
        return SimpleNamespace(order_id=f"remote-{strategy_id}", status="live")

    summary = execute_t2_plan(
        run_dir,
        approved=True,
        execution_mode=ExecutionMode.MANUAL,
        now=NOW,
        execute_strategy=execute,
    )

    assert [call[0] for call in calls] == ["s1", "s2"]
    assert summary.submitted == ("s1",)
    assert summary.failed_strategy_id == "s2"
    payload = json.loads(
        (run_dir / "t2-execution-result.json").read_text(encoding="utf-8")
    )
    assert payload["submitted"] == ["s1"]
    assert payload["failed_strategy_id"] == "s2"
    assert payload["error_type"] == "RuntimeError"
    assert "remote rejected" not in json.dumps(payload)


def test_batch_auto_mode_still_requires_explicit_function_call_but_not_approval(
    tmp_path,
) -> None:
    run_dir = tmp_path / "20260713T120000Z"
    _write_plan(run_dir, ("s1",))
    calls = []

    summary = execute_t2_plan(
        run_dir,
        approved=False,
        execution_mode=ExecutionMode.AUTO,
        now=NOW,
        execute_strategy=lambda strategy_id, *, approved, now: (
            calls.append((strategy_id, approved))
            or SimpleNamespace(order_id="remote-s1", status="live")
        ),
    )

    assert calls == [("s1", False)]
    assert summary.submitted == ("s1",)
    assert summary.failed_strategy_id is None
