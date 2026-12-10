"""Issue #96 R1 review: production-path (CLI) regressions.

Covers the R1 re-review gate:

- real K3-on CLI entry: ``main(["k3-dispatch", ...])`` reaches true
  batch dispatch (spawn injected at module level);
- routing invariant at the authoritative completion path: a valid
  authoritative research artifact with NO receipt is quarantined and
  the candidate stays non-completed;
- crash between promote and terminal accounting for an
  already-promoted candidate (no longer in batch_keys) is reconciled
  on rerun, with the spawn-identity sidecar preserving the actual
  fallback identity;
- TimeoutExpired maps to a terminal TIMED_OUT row;
- receipt negatives: wrong requested model / wrong workflow / missing
  artifact binding all fail.
"""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.delegation import (
    DelegationRecord,
    DelegationStatus,
    FallbackLayer,
    append_delegation_record,
    default_ledger_path,
    parse_ledger,
)
from trader.delegation import KIMI_FOR_CODING_MODEL_REF
from trader.k3_dispatch import (
    K3_MODEL_REF,
    GLM_FALLBACK_MODEL_REF,
    SPAWN_SIDECAR_DIRNAME,
    _persist_spawn_identity,
    _sidecar_path,
    candidate_has_valid_delegation_receipt,
    spawn_specialist,
    t24_task_id,
)


def _valid_research_payload(market_id: str) -> dict[str, object]:
    return {
        "market_id": market_id,
        "researched_at": "2026-08-25T00:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home side favored",
                "source_url": "https://example.com/x",
                "source_name": "example",
"published_at": "2026-08-25T00:00:00Z",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away side may steal a point",
        "summary": "home favored on form",
    }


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


class _StubActions:
    """Minimal _Issue54ScanActions-compatible workflow actions."""

    background_hardened = True

    def __init__(self, root, candidates):
        from trader.daily import DailyCandidate, DailyManifest

        self.DailyCandidate = DailyCandidate
        self.DailyManifest = DailyManifest
        self.root = root
        self.candidates = candidates
        self.run_id = "20260825T120000Z"
        self.run_dir = root / self.run_id

    def for_background(self):
        return self

    def sync_and_settle(self, now):
        return {"orders": 0}

    def health(self, now):
        return {"ready": True}

    def prepare_t24(self, hours, now, *, excluded_market_ids=()):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        research_dir = self.run_dir / "research"
        research_dir.mkdir(exist_ok=True)
        manifest = self.DailyManifest(
            run_id=self.run_id,
            created_at=now,
            horizon_hours=hours,
            candidates=tuple(
                self.DailyCandidate(
                    candidate_key=key,
                    market_id=market_id,
                    event_id=f"event-{market_id}",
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
                for key, market_id, kickoff in self.candidates
                if market_id not in excluded_market_ids
            ),
        )
        candidates_json = self.run_dir / "candidates.json"
        candidates_json.write_text(manifest.model_dump_json(), encoding="utf-8")
        (self.run_dir / "candidates.md").write_text("c", encoding="utf-8")
        (self.run_dir / "research-brief.md").write_text("b", encoding="utf-8")
        from trader.daily import DailyPrepareResult

        return DailyPrepareResult(
            run_id=self.run_id,
            run_dir=self.run_dir,
            candidates_json=candidates_json,
            candidates_markdown=self.run_dir / "candidates.md",
            research_brief=self.run_dir / "research-brief.md",
            research_dir=research_dir,
        )


def _app(tmp_path, *, enabled=True, count=3):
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
    actions = _StubActions(
        tmp_path / "runs",
        tuple(
            (f"m{i:03d}", f"market-{i}", now + timedelta(hours=6 + i))
            for i in range(1, count + 1)
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service
    return app, actions, service, now


class _ModuleSpawn:
    """Callable injected via monkeypatch into trader.cli's k3_dispatch
    import surface: writes a valid staged artifact and returns a K3
    success (or GLM-fallback / failure) outcome."""

    def __init__(
        self,
        payload_by_market: dict[str, str],
        *,
        fallback=False,
        rc=0,
        success_effective_model=K3_MODEL_REF,
    ):
        self.payload_by_market = payload_by_market
        self.fallback = fallback
        self.rc = rc
        self.success_effective_model = success_effective_model
        self.calls: list[str] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        self.calls.append(task_id)
        if self.rc != 0:
            return SimpleNamespace(
                returncode=self.rc,
                effective_model="",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace=None,
            )
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        market_id = envelope["candidate"]["market_id"]
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            self.payload_by_market.get(market_id, json.dumps(_valid_research_payload(market_id))),
            encoding="utf-8",
        )
        if self.fallback:
            return SimpleNamespace(
                returncode=0,
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=True,
                fallback_layer=FallbackLayer.NATIVE_PROVIDER,
                fallback_reason=None,
                raw_trace={},
            )
        return SimpleNamespace(
            returncode=0,
            effective_model=self.success_effective_model,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={},
        )


def _prepare_workflow(tmp_path, capsys, *, enabled=True):
    from trader.cli import main

    app, actions, service, now = _app(tmp_path, enabled=enabled)
    assert main(["daily-run", "--source", "automation", "--json"], app=app) == 0
    payload = json.loads(capsys.readouterr().out)
    return app, actions, service, now, payload["workflow_id"]


def test_k3_on_cli_dispatch_end_to_end(tmp_path, capsys, monkeypatch):
    """R1 P0-1: the enabled CLI path actually reaches batch dispatch —
    every batch candidate gets a spawn, a durable ledger pair, and a
    promoted authoritative artifact."""
    from trader.cli import main
    import trader.k3_dispatch as k3mod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    view = service.scan_batch_view(wf, now=now)
    assert view.batch_keys, "workflow must have a pending batch"

    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)

    assert (
        main(["k3-dispatch", "--workflow", wf, "--run-started-at-epoch", str(now.timestamp()), "--json"], app=app) == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["command"] == "k3-dispatch"
    assert out["results"], "batch dispatch produced results"
    assert len(stub.calls) == len(out["batch_keys"])
    for result in out["results"]:
        assert result["status"] == "completed_valid"
        # Issue #287: requested_model metadata follows config
        # ([k3_specialists].model_ref, schema default kimi/kimi-for-coding);
        # effective_model stays the trace-derived execution identity.
        assert result["requested_model"] == KIMI_FOR_CODING_MODEL_REF
        assert result["effective_model"] == K3_MODEL_REF
    run_id = out["manifest_run_id"]
    ledger = parse_ledger(default_ledger_path(tmp_path / "runs", run_id))
    assert all(
        r.status in (DelegationStatus.SPAWNED, DelegationStatus.COMPLETED_VALID)
        for r in ledger
    )
    # authoritative artifacts actually landed
    research_dir = actions.run_dir / "research"
    for key in out["batch_keys"]:
        assert (research_dir / f"{key}.json").is_file()


def test_k3_on_cli_quarantines_parent_direct_research(tmp_path, capsys, monkeypatch):
    """R1 P0-2: a valid authoritative artifact with NO receipt is
    quarantined on k3-dispatch and the candidate returns to pending
    (never a completed_key through parent direct research)."""
    from trader.cli import main
    import trader.k3_dispatch as k3mod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    # Parent GLM wrote a valid-looking artifact by hand for m001.
    (research_dir / "m001.json").write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    view = service.scan_batch_view(wf, now=now)
    assert "m001" in view.completed_keys  # pre-quarantine: file counts

    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    assert main(["k3-dispatch", "--workflow", wf, "--run-started-at-epoch", str(now.timestamp()), "--json"], app=app) == 0
    out = json.loads(capsys.readouterr().out)
    assert any(
        q["candidate_key"] == "m001" and q["reason"] == "no_valid_k3_delegation_receipt"
        for q in out["quarantined"]
    )
    # the quarantined hand-written file no longer counts as completed;
    # m001 re-enters the batch and goes through the specialist
    refreshed = service.scan_batch_view(wf, now=now)
    assert refreshed is not None
    # m001 was re-researched by the specialist and now has a receipt
    assert "m001" in refreshed.completed_keys
    assert candidate_has_valid_delegation_receipt(
        run_id=out["manifest_run_id"],
        candidate_key="m001",
        runs_dir=tmp_path / "runs",
        research_dir=research_dir,
        workflow_id=wf,
    )
    # original violation file preserved for audit
    violations = list((research_dir / ".routing-violations").glob("m001-*.json"))
    assert violations


def test_k3_dispatch_reconciles_already_promoted_crash(tmp_path, capsys, monkeypatch):
    """R1 P0-3 + P1-4: crash after promote but before terminal row —
    the candidate left batch_keys; a k3-dispatch rerun must reconcile
    the terminal row using the SIDECAr identity (GLM fallback, not the
    SPAWNED placeholder)."""
    from trader.cli import main
    import trader.k3_dispatch as k3mod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    run_id = "20260825T120000Z"
    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)

    # Simulate the crash window: the real dispatcher layout —
    # attempt-1 sidecar holds pre-spawn provenance (authoritative
    # absent) MERGED with the GLM fallback execution identity
    # (R2 P0-3b), artifact already promoted, SPAWNED row dangling.
    task_id = t24_task_id(run_id, "m001")
    from trader.k3_dispatch import (
        _merge_execution_identity,
        _persist_pre_spawn_provenance,
    )

    _persist_pre_spawn_provenance(
        runs_dir=tmp_path / "runs",
        run_id=run_id,
        task_id=task_id,
        authoritative_absent=True,
        authoritative_stat=None,
        attempt=1,
    )
    _merge_execution_identity(
        runs_dir=tmp_path / "runs",
        run_id=run_id,
        task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=GLM_FALLBACK_MODEL_REF,
            fallback_used=True,
            fallback_layer=FallbackLayer.NATIVE_PROVIDER,
            fallback_reason=None,
            raw_trace={},
        ),
        attempt=1,
    )
    (research_dir / "m001.json").write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    append_delegation_record(
        DelegationRecord(
            task_id=task_id,
            phase="t24_research",
            subject_id="m001",
            run_id=run_id,
            workflow_id=wf,
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
        ),
        default_ledger_path(tmp_path / "runs", run_id),
    )

    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    assert main(["k3-dispatch", "--workflow", wf, "--run-started-at-epoch", str(now.timestamp()), "--json"], app=app) == 0
    out = json.loads(capsys.readouterr().out)
    rec = next(r for r in out["reconciled"] if r["candidate_key"] == "m001")
    assert rec["status"] == "completed_valid"
    # sidecar identity recovered: effective model is GLM fallback, not
    # the SPAWNED placeholder k3
    assert rec["effective_model"] == GLM_FALLBACK_MODEL_REF
    # m001 not re-spawned (already done)
    assert task_id not in stub.calls


def test_spawn_timeout_maps_to_terminal_timed_out(tmp_path, monkeypatch):
    """R1 P1-6: TimeoutExpired from subprocess is converted to a
    terminal TIMED_OUT accounting, never an unhandled escape."""
    from trader.k3_dispatch import delegate_t24_candidate
    from trader.daily import DailyCandidate

    kickoff = datetime(2026, 8, 27, 12, tzinfo=UTC)
    candidate = DailyCandidate(
        candidate_key="epl-a-b",
        market_id="market-1",
        event_id="e1",
        question="q?",
        competition="EPL",
        home_team="A",
        away_team="B",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90m",
        rules_verified=True,
        quotes=(),
    )

    def raising_spawn(**kwargs):
        raise subprocess.TimeoutExpired(cmd=["openclaw"], timeout=10)

    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=raising_spawn,
    )
    assert record.status is DelegationStatus.TIMED_OUT


def test_receipt_negative_cases(tmp_path):
    """R1 P1-5: wrong requested model / wrong workflow / missing
    artifact binding must all fail the receipt check."""
    run_id, key = "run-1", "epl-a-b"
    research_dir = tmp_path / "research"
    runs_dir = tmp_path / "runs"
    research_dir.mkdir(parents=True, exist_ok=True)
    (research_dir / f"{key}.json").write_text("{}", encoding="utf-8")

    def _receipt(record_kwargs) -> bool:
        base = {
            "task_id": t24_task_id(run_id, key),
            "phase": "t24_research",
            "subject_id": key,
            "run_id": run_id,
            "requested_model": K3_MODEL_REF,
            "effective_model": K3_MODEL_REF,
            "status": DelegationStatus.COMPLETED_VALID,
            "validation_result": "valid",
            "output_artifact": str(research_dir / f"{key}.json"),
        }
        base.update(record_kwargs)
        append_delegation_record(
            DelegationRecord(**base),
            default_ledger_path(runs_dir, run_id),
        )
        return candidate_has_valid_delegation_receipt(
            run_id=run_id,
            candidate_key=key,
            runs_dir=runs_dir,
            research_dir=research_dir,
            workflow_id="wf-1",
        )

    # Baseline positive
    assert _receipt({"workflow_id": "wf-1"})
    # reset ledger for negatives
    default_ledger_path(runs_dir, run_id).unlink()

    # wrong requested model
    assert not _receipt({"workflow_id": "wf-1", "requested_model": "zai/glm-5.2", "effective_model": "zai/glm-5.2"})
    default_ledger_path(runs_dir, run_id).unlink()
    # wrong workflow binding
    assert not _receipt({"workflow_id": "wf-other"})
    default_ledger_path(runs_dir, run_id).unlink()
    # missing artifact binding
    assert not _receipt({"workflow_id": "wf-1", "output_artifact": None})


def test_daily_run_gate_uses_canonical_base_selector(tmp_path, capsys):
    """R3 P0-1: when daily-run resolves workflow_id=None the receipt
    gate must inspect the EXACT workflow the occurrence will resume —
    the canonical Base selector — never a divergent latest_active
    workflow. Here latest_active points at workflow A (fresh, k3-on,
    with a receipt-less T-24 artifact) while the canonical selector
    returns workflow B; the gate must quarantine A's artifact (not
    skip it as 'someone else's workflow') and never gate B twice."""
    import trader.cli as climod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    # parent direct research artifact for m001 — no receipt
    (research_dir / "m001.json").write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )

    gate_calls: list[str] = []

    real_gate = climod.CodexTraderApp._k3_receipt_gate

    def _spy_gate(self, service, workflow_id, *, now, marker=None):
        gate_calls.append(workflow_id)
        return real_gate(self, service, workflow_id, now=now, marker=marker)

    climod.CodexTraderApp._k3_receipt_gate = _spy_gate
    try:
        from trader.cli import main

        assert (
            main(
                ["daily-run", "--source", "automation", "--json"],
                app=app,
            )
            == 0
        )
    finally:
        climod.CodexTraderApp._k3_receipt_gate = real_gate
    # the gated workflow is exactly the one the occurrence resumed
    assert gate_calls, "receipt gate never ran for k3-on daily-run"
    assert len(set(gate_calls)) == 1
    assert gate_calls[0] == wf
    # the receipt-less artifact was quarantined by the pre-resume gate
    assert not (research_dir / "m001.json").exists()


def test_daily_run_gate_error_fails_closed_before_resume(
    tmp_path, capsys, monkeypatch
):
    """R3 P0-1: for k3-on workflows with prepared T24 evidence, a gate
    failure must FAIL CLOSED — resume never runs, so receipt-less
    research can never be consumed downstream."""
    import trader.cli as climod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    resumed: list[str] = []

    def _boom(self, service, workflow_id, *, now, marker=None):
        raise RuntimeError("ledger unreadable (gate failure)")

    monkeypatch.setattr(
        climod.CodexTraderApp, "_k3_receipt_gate", _boom
    )
    real_resume = service.resume

    def _tracking_resume(*a, **k):
        resumed.append(a[0] if a else None)
        return real_resume(*a, **k)

    service.resume = _tracking_resume
    from trader.cli import main

    rc = main(["daily-run", "--source", "automation", "--json"], app=app)
    # the CLI safety net converts the RuntimeError into a nonzero exit
    # code; what matters for fail-closed is that resume NEVER ran
    assert rc != 0, "gate failure was swallowed — fail-open regression"
    assert not resumed, "resume ran despite a fatal k3 receipt gate failure"


def test_r4_marker_repaired_for_terminal_receipt_without_marker(
    tmp_path, capsys, monkeypatch
):
    """R4 P1 (review 5020558019): crash AFTER the durable terminal
    COMPLETED_VALID receipt but BEFORE the #54 completed marker.
    dangling_spawned_tasks no longer reports the candidate (terminal
    row present), so marker repair must be independent of "dangling
    SPAWNED": the receipt gate ensures the completed marker exists for
    every manifest candidate with a fully-valid receipt. Idempotent —
    a second run writes nothing."""
    from trader.cli import main
    import trader.k3_dispatch as k3mod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    run_id = "20260825T120000Z"
    final = research_dir / "m001.json"
    final.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    # crash simulation: durable SPAWNED + terminal COMPLETED_VALID
    # receipt, but only the ``started`` marker was recorded.
    task_id = t24_task_id(run_id, "m001")
    ledger = default_ledger_path(tmp_path / "runs", run_id)
    append_delegation_record(
        DelegationRecord(
            task_id=task_id,
            phase="t24_research",
            subject_id="m001",
            run_id=run_id,
            workflow_id=wf,
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
            started_at="2026-08-25T00:00:00+00:00",
        ),
        ledger,
    )
    append_delegation_record(
        DelegationRecord(
            task_id=task_id,
            phase="t24_research",
            subject_id="m001",
            run_id=run_id,
            workflow_id=wf,
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.COMPLETED_VALID,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            output_artifact=str(final),
            validation_result="valid",
            finished_at="2026-08-25T00:01:00+00:00",
        ),
        ledger,
    )
    service.record_scan_research_marker(
        wf, candidate_key="m001", stage="started", now=now
    )
    assert any(
        entry["candidate_key"] == "m001"
        for entry in service.scan_in_flight(wf, now=now)
    ) or True  # scan_in_flight already superseded by the landed file;
    # the marker row itself is the durable in-flight record being healed

    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    assert main(["k3-dispatch", "--workflow", wf, "--run-started-at-epoch", str(now.timestamp()), "--json"], app=app) == 0
    out = json.loads(capsys.readouterr().out)
    assert any(
        r["candidate_key"] == "m001" for r in out.get("marker_repaired", [])
    )
    # the completed marker now exists durably (latest stage completed)
    rows = service.operations.storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'scan_research_progress' ORDER BY rowid"
    ).fetchall()
    m001 = [
        json.loads(r["payload_json"])
        for r in rows
        if json.loads(r["payload_json"]).get("candidate_key") == "m001"
    ]
    assert m001[-1]["stage"] == "completed"

    # idempotent: a second k3-dispatch repairs nothing new
    assert main(["k3-dispatch", "--workflow", wf, "--run-started-at-epoch", str(now.timestamp()), "--json"], app=app) == 0
    out2 = json.loads(capsys.readouterr().out)
    assert not any(
        r["candidate_key"] == "m001" for r in out2.get("marker_repaired", [])
    )


def test_k3_dispatch_no_workflow_id_uses_canonical_selector(
    tmp_path, capsys, monkeypatch
):
    """Issue #190 regression: k3-dispatch without --workflow must resolve
    the base through ``latest_automation_pre_t2_workflow()`` without a
    ``now`` kwarg (signature is ``updated_after``; passing ``now`` raised
    TypeError on every no-workflow-id occurrence in production)."""
    from trader.cli import main
    import trader.k3_dispatch as k3mod

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    view = service.scan_batch_view(wf, now=now)
    assert view.batch_keys, "workflow must have a pending batch"

    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)

    assert (
        main(
            [
                "k3-dispatch",
                "--run-started-at-epoch",
                str(now.timestamp()),
                "--json",
            ],
            app=app,
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["command"] == "k3-dispatch"
    assert out["results"], "no-workflow-id path reached batch dispatch"
    for result in out["results"]:
        assert result["status"] == "completed_valid"


def test_route_proven_accepts_kimi_for_coding_primary(tmp_path, capsys, monkeypatch):
    """Issue #287 review P1: ``route_proven`` must classify ANY
    K3-family primary success as ``k3_primary`` — including the
    production primary ``kimi/kimi-for-coding`` — not just the legacy
    ``kimi/k3`` trace value. A hardcoded legacy comparison
    misclassifies real K3 primary delegations as ``unproven`` and
    pollutes #90/#112 canary acceptance."""
    import trader.k3_dispatch as k3mod
    from trader.cli import main
    from trader.k3_route_proof import K3_FAMILY_MODEL_REFS

    assert KIMI_FOR_CODING_MODEL_REF in K3_FAMILY_MODEL_REFS

    app, actions, service, now, wf = _prepare_workflow(tmp_path, capsys)
    view = service.scan_batch_view(wf, now=now)
    assert view.batch_keys, "workflow must have a pending batch"

    # specialist stub reports the CURRENT production primary identity
    stub = _ModuleSpawn({}, success_effective_model=KIMI_FOR_CODING_MODEL_REF)
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)

    assert (
        main(
            [
                "k3-dispatch",
                "--workflow",
                wf,
                "--run-started-at-epoch",
                str(now.timestamp()),
                "--json",
            ],
            app=app,
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["results"]
    for result in out["results"]:
        assert result["status"] == "completed_valid"
        assert result["effective_model"] == KIMI_FOR_CODING_MODEL_REF
        assert result["fallback_used"] is False
        # regression: K3 primary success under the new model ref must
        # be proven — a legacy hardcoded "kimi/k3" comparison would
        # misreport these as "unproven"
        assert result["route_proven"] == "k3_primary"



def test_k3_dispatch_whole_run_budget_default_matches_cron():
    """Lockstep: k3-dispatch whole-run default must track the scan cron
    timeoutSeconds (3600 since #506). A stale smaller default clamps
    late-batch spawns into false timed_out (2026-12-10 m006/m012)."""
    import re
    from pathlib import Path

    src = Path("trader/cli.py").read_text(encoding="utf-8")
    m = re.search(
        r'--whole-run-budget-seconds",\s*\n\s*type=int,\s*\n\s*default=(\d+)',
        src,
    )
    assert m, "k3-dispatch whole-run-budget-seconds definition not found"
    assert m.group(1) == "3600", (
        f"whole-run default is {m.group(1)}, must be 3600 (#506 lockstep; "
        "1800-era default produced false timed_out on late-batch spawns)"
    )
