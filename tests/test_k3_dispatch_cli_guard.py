"""Issue #96 CLI contract tests: completed-marker routing guard.

A k3-on scan candidate must never become ``completed`` through parent
direct research — the scan-note completed marker is refused unless the
delegation ledger holds a COMPLETED_VALID t24 receipt for that
candidate. k3-off workflows keep the legacy marker path unchanged.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from test_cli import _Issue54ScanActions


def _k3_trader_config(tmp_path, *, enabled: bool) -> Path:
    path = tmp_path / "k3-config.toml"
    path.write_text(
        f"""
        [risk]
        per_match_fraction = "0.02"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "manual"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]

        [k3_specialists]
        enabled = {str(enabled).lower()}
        t24_research = true
        """,
        encoding="utf-8",
    )
    return path


def _app(tmp_path, *, enabled: bool, count: int = 3):
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_storage import OperationsStorage

    now = datetime(2026, 8, 25, 12, tzinfo=UTC)
    app = CodexTraderApp(
        config_path=_k3_trader_config(tmp_path, enabled=enabled),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        wall_clock=lambda: now,
    )
    actions = _Issue54ScanActions(
        tmp_path / "runs",
        tuple(
            (f"m{index:03d}", f"market-{index}", now + timedelta(hours=6 + index))
            for index in range(1, count + 1)
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service
    return app, actions, service, now


def test_k3_on_completed_marker_refused_without_receipt(tmp_path, capsys):
    """k3-on + no COMPLETED_VALID receipt => completed marker fails
    closed; started marker still allowed (issue #96 invariant)."""
    from trader.cli import main

    app, actions, service, now = _app(tmp_path, enabled=True)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]

    assert (
        main(
            [
                "scan-note",
                "--workflow",
                workflow_id,
                "--candidate",
                "m001",
                "--stage",
                "started",
            ],
            app=app,
        )
        == 0
    )
    capsys.readouterr()

    # Parent wrote a research file by hand (legacy direct research) —
    # still no receipt: completed must be refused.
    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    (research_dir / "m001.json").write_text(
        json.dumps({"candidate_key": "m001"}), encoding="utf-8"
    )
    from trader.cli import CodexTraderApp as _App  # noqa: F401

    rc = main(
        [
            "scan-note",
            "--workflow",
            workflow_id,
            "--candidate",
            "m001",
            "--stage",
            "completed",
        ],
        app=app,
    )
    assert rc != 0, "k3-on completed marker must fail without receipt"


def test_k3_on_completed_marker_allowed_with_valid_receipt(tmp_path, capsys):
    """With a COMPLETED_VALID ledger receipt the completed marker is
    accepted — the specialist path stays the only success path."""
    from trader.cli import main
    from trader.delegation import (
        DelegationRecord,
        DelegationStatus,
        append_delegation_record,
        default_ledger_path,
    )
    from trader.k3_dispatch import K3_MODEL_REF, t24_task_id

    app, actions, service, now = _app(tmp_path, enabled=True)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]
    view = service.scan_batch_view(workflow_id, now=now)
    run_id = view.manifest_run_id

    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    (research_dir / "m001.json").write_text(
        json.dumps({"candidate_key": "m001"}), encoding="utf-8"
    )
    ledger = default_ledger_path(tmp_path / "runs", run_id)
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id(run_id, "m001"),
            phase="t24_research",
            subject_id="m001",
            run_id=run_id,
            workflow_id=workflow_id,
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.COMPLETED_VALID,
            validation_result="valid",
            output_artifact=str(research_dir / "m001.json"),
        ),
        ledger,
    )
    assert (
        main(
            [
                "scan-note",
                "--workflow",
                workflow_id,
                "--candidate",
                "m001",
                "--stage",
                "completed",
            ],
            app=app,
        )
        == 0
    )
    echo = json.loads(capsys.readouterr().out)
    assert echo["stage"] == "completed"


def test_k3_off_marker_path_unchanged(tmp_path, capsys):
    """k3-off: no receipt required; the legacy prompt-driven research
    path keeps recording completed markers exactly as before."""
    from trader.cli import main

    app, actions, service, now = _app(tmp_path, enabled=False)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    workflow_id = payload["workflow_id"]

    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    (research_dir / "m001.json").write_text(
        json.dumps({"candidate_key": "m001"}), encoding="utf-8"
    )
    assert (
        main(
            [
                "scan-note",
                "--workflow",
                workflow_id,
                "--candidate",
                "m001",
                "--stage",
                "completed",
            ],
            app=app,
        )
        == 0
    )
    echo = json.loads(capsys.readouterr().out)
    assert echo["command"] == "scan-note"


def test_k3_dispatch_refused_when_k3_off(tmp_path, capsys):
    from trader.cli import main

    app, *_ = _app(tmp_path, enabled=False)
    assert main(["k3-dispatch", "--json"], app=app) != 0
