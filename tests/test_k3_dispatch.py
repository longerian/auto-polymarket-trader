"""Issue #96: deterministic K3 T-24 specialist dispatch regression tests.

Pins the acceptance invariants from the implementation directive:

- k3-on batch emits specialist work for every batch_key candidate;
- k3-on cannot fall through to legacy parent direct research
  (completed marker without a COMPLETED_VALID receipt is refused);
- successful specialist result produces durable delegation accounting
  and a validated atomic promote;
- native K3→GLM fallback records requested/effective models correctly
  (from the CLI executionTrace);
- crash between promote and terminal accounting is idempotently
  reconciled;
- provider failure / invalid artifact remains pending (no false
  completed artifact, no valid receipt);
- k3-off legacy path unchanged (guard inert, k3-dispatch refused).
"""

import json
import subprocess
from datetime import datetime, UTC
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.delegation import (
    DelegationRecord,
    DelegationStatus,
    FallbackLayer,
    FallbackReason,
    default_ledger_path,
    parse_ledger,
)
from trader.k3_dispatch import (
    K3_MODEL_REF,
    GLM_FALLBACK_MODEL_REF,
    UNKNOWN_IDENTITY_MODEL_REF,
    build_t24_envelope,
    candidate_has_valid_delegation_receipt,
    delegate_t24_candidate,
    k3_t24_enabled,
    reconcile_terminal_accounting,
    spawn_specialist,
    t24_task_id,
)
from trader.config import AppConfig, K3SpecialistsConfig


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


def _candidate(market_id: str = "market-1", key: str = "epl-a-b"):
    from trader.daily import DailyCandidate

    # Issue #108: kickoff must stay FAR in the future — the semantic
    # retry gate checks deadline sufficiency against wall clock, so a
    # hardcoded 2026-08-27 kickoff expired (test time bomb).
    kickoff = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id=market_id,
        event_id="event-1",
        question=f"Will {key} home team win?",
        competition="EPL",
        home_team="Alpha",
        away_team="Beta",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


def _ok_spawn(staging_writer, *, trace=None, returncode=0):
    """Build an injectable spawn stub mirroring spawn_specialist's sig."""

    def spawn(*, task_id, message_path, timeout_seconds, **kwargs):
        if returncode != 0 or trace is None:
            return SimpleNamespace(
                returncode=returncode,
                effective_model="",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace=None,
            )
        return SimpleNamespace(
            returncode=0,
            effective_model=trace["effective_model"],
            fallback_used=trace["fallback_used"],
            fallback_layer=trace["fallback_layer"],
            fallback_reason=trace.get("fallback_reason"),
            raw_trace={"winnerProvider": trace["effective_model"].split("/")[0]},
        )

    return spawn


def _k3_trace():
    return {
        "effective_model": K3_MODEL_REF,
        "fallback_used": False,
        "fallback_layer": FallbackLayer.NONE,
        "fallback_reason": None,
    }


def _glm_fallback_trace():
    return {
        "effective_model": GLM_FALLBACK_MODEL_REF,
        "fallback_used": True,
        "fallback_layer": FallbackLayer.NATIVE_PROVIDER,
        "fallback_reason": None,
    }


class _WritingSpawn:
    """Spawn stub that also writes the staged artifact (simulating the
    specialist's only allowed write), before returning a trace."""

    def __init__(self, payload: str | None, trace: dict | None, *, rc: int = 0):
        self.payload = payload
        self.trace = trace
        self.rc = rc
        self.calls: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        self.calls.append(
            {
                "task_id": task_id,
                "message_path": str(message_path),
                "model_override": kwargs.get("model_override"),
            }
        )
        if self.rc == 0 and self.payload is not None:
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            out = Path(envelope["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(self.payload, encoding="utf-8")
        if self.rc != 0:
            return SimpleNamespace(
                returncode=self.rc,
                effective_model="",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace=None,
            )
        t = self.trace or _k3_trace()
        # R3 P0-2: a real runner enforces --model at the boundary —
        # when a model_override is requested the actual execution
        # identity reflects it. A runner that IGNORES the override is a
        # routing violation covered by a dedicated negative regression
        # (test_delegate_semantic_retry_model_violation_fails_closed).
        if kwargs.get("model_override"):
            t = {
                "effective_model": kwargs["model_override"],
                "fallback_used": True,
                "fallback_layer": FallbackLayer.SEMANTIC_RETRY,
                "fallback_reason": None,
            }
        return SimpleNamespace(
            returncode=0,
            effective_model=t["effective_model"],
            fallback_used=t["fallback_used"],
            fallback_layer=t["fallback_layer"],
            fallback_reason=t.get("fallback_reason"),
            raw_trace={},
        )


# --- feature-flag routing ------------------------------------------------


def _cfg(enabled: bool | None = None, t24: bool | None = None):
    if enabled is None:
        return SimpleNamespace(k3_specialists=None)
    k3 = SimpleNamespace(enabled=enabled, t24_research=t24 if t24 is not None else True)
    return SimpleNamespace(k3_specialists=k3)


def test_k3_t24_enabled_flag_matrix() -> None:
    assert k3_t24_enabled(_cfg(enabled=True))
    assert not k3_t24_enabled(_cfg())
    assert not k3_t24_enabled(_cfg(enabled=False))
    assert not k3_t24_enabled(_cfg(enabled=True, t24=False))


def test_task_id_shape() -> None:
    assert t24_task_id("run-1", "epl-a-b") == "run-1-t24-epl-a-b"


# --- envelope -------------------------------------------------------------


def test_build_t24_envelope_writes_deterministic_message(tmp_path: Path) -> None:
    research_dir = tmp_path / "research"
    task_id, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        time_budget_seconds=300,
    )
    assert task_id == "run-1-t24-epl-a-b"
    assert msg_path.is_file()
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["task_id"] == task_id
    assert envelope["phase"] == "t24_research"
    assert envelope["model_ref"] == K3_MODEL_REF
    assert envelope["subject_id"] == "epl-a-b"
    assert envelope["output_path"].endswith(
        f"{research_dir}/.staging/epl-a-b.json".replace(f"{research_dir}", "")
        or "/.staging/epl-a-b.json"
    )
    assert ".staging" in envelope["output_path"]
    # Idempotent rewrite: same inputs → same file, no drift.
    _, msg_path2 = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        time_budget_seconds=300,
    )
    assert msg_path2 == msg_path


# --- full lifecycle -------------------------------------------------------


def test_delegate_success_writes_intent_then_valid_terminal_and_promotes(
    tmp_path: Path,
) -> None:
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(json.dumps(_valid_research_payload("market-1")), _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.requested_model == K3_MODEL_REF
    assert record.effective_model == K3_MODEL_REF
    assert record.fallback_used is False
    assert record.output_artifact == str(research_dir / "epl-a-b.json")
    assert (research_dir / "epl-a-b.json").is_file()

    ledger = parse_ledger(default_ledger_path(runs_dir, "run-1"))
    assert [r.status for r in ledger] == [
        DelegationStatus.SPAWNED,
        DelegationStatus.COMPLETED_VALID,
    ]
    # ledger intent row was persisted BEFORE dispatch (first row SPAWNED)
    assert spawn.calls, "spawn was invoked"


def test_delegate_native_fallback_records_requested_and_effective(
    tmp_path: Path,
) -> None:
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), _glm_fallback_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.requested_model == K3_MODEL_REF
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER


def test_delegate_provider_failure_stays_fail_closed(tmp_path: Path) -> None:
    spawn = _WritingSpawn(None, None, rc=1)
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert not (tmp_path / "research" / "epl-a-b.json").exists()
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=tmp_path / "runs",
        research_dir=tmp_path / "research",
    )


def test_delegate_invalid_artifact_discarded_and_pending(tmp_path: Path) -> None:
    spawn = _WritingSpawn(
        json.dumps({"market_id": "wrong", "junk": True}), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.validation_result == "invalid"
    # fail closed: no authoritative artifact, no valid receipt
    assert not (tmp_path / "research" / "epl-a-b.json").exists()
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=tmp_path / "runs",
        research_dir=tmp_path / "research",
    )


def test_delegate_missing_staging_artifact_is_invalid(tmp_path: Path) -> None:
    spawn = _WritingSpawn(None, _k3_trace())  # ok spawn, wrote nothing
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "staging_artifact_missing"


# --- receipts & reconciliation -------------------------------------------


def test_valid_receipt_requires_completed_valid_terminal_row(tmp_path: Path) -> None:
    run_id, key, runs_dir = "run-1", "epl-a-b", tmp_path / "runs"
    spawn = _WritingSpawn(json.dumps(_valid_research_payload("market-1")), _k3_trace())
    delegate_t24_candidate(
        run_id=run_id,
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert candidate_has_valid_delegation_receipt(
        run_id=run_id,
        candidate_key=key,
        runs_dir=runs_dir,
        research_dir=tmp_path / "research",
        workflow_id="wf-1",
    )
    # wrong candidate / wrong run never match
    assert not candidate_has_valid_delegation_receipt(
        run_id=run_id,
        candidate_key="other",
        runs_dir=runs_dir,
        research_dir=tmp_path / "research",
    )
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-2",
        candidate_key=key,
        runs_dir=runs_dir,
        research_dir=tmp_path / "research",
    )


def test_reconcile_repairs_crash_between_promote_and_terminal_row(
    tmp_path: Path,
) -> None:
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    # Simulate a crash: SPAWNED row persisted, spawn promoted the
    # artifact, but the terminal row was never appended.
    from trader.delegation import append_delegation_record, DelegationRecord

    ledger = default_ledger_path(runs_dir, "run-1")
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id("run-1", "epl-a-b"),
            phase="t24_research",
            subject_id="epl-a-b",
            run_id="run-1",
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
            started_at="2026-08-25T00:00:00+00:00",
        ),
        ledger,
    )
    final = research_dir / "epl-a-b.json"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_text(json.dumps(_valid_research_payload("market-1")), encoding="utf-8")
    # R2 P1-4: durable sidecar identity present → recovery succeeds.
    # R2 P0-3b: simulate the TRUE dispatcher-promoted layout — the
    # dispatcher wrote pre-spawn provenance (authoritative absent)
    # then merged identity into the same attempt-1 sidecar.
    from trader.k3_dispatch import (
        _merge_execution_identity,
        _persist_pre_spawn_provenance,
    )
    from types import SimpleNamespace

    _persist_pre_spawn_provenance(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-a-b"),
        authoritative_absent=True,
        authoritative_stat=None,
        attempt=1,
    )
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-a-b"),
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=K3_MODEL_REF,
            fallback_used=False,
            fallback_layer="none",
            fallback_reason=None,
            raw_trace={},
        ),
        attempt=1,
    )

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    # idempotent: second reconciliation is a no-op (no duplicate row)
    again = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert again.status is DelegationStatus.COMPLETED_VALID
    rows = [
        r
        for r in parse_ledger(ledger)
        if r.status is DelegationStatus.COMPLETED_VALID
    ]
    assert len(rows) == 1


def test_reconcile_staged_artifact_validates_then_promotes(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    from trader.delegation import (
        append_delegation_record,
        DelegationRecord,
        research_staging_path,
    )

    ledger = default_ledger_path(runs_dir, "run-1")
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id("run-1", "epl-a-b"),
            phase="t24_research",
            subject_id="epl-a-b",
            run_id="run-1",
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
        ),
        ledger,
    )
    staging = research_staging_path(research_dir, "epl-a-b")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(_valid_research_payload("market-1")), encoding="utf-8")
    # R2 P1-4: durable sidecar identity present → staged artifact
    # validates and promotes on recovery
    from trader.k3_dispatch import _persist_spawn_identity
    from types import SimpleNamespace

    _persist_spawn_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-a-b"),
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=K3_MODEL_REF,
            fallback_used=False,
            fallback_layer="none",
            fallback_reason=None,
            raw_trace={},
        ),
    )

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert (research_dir / "epl-a-b.json").is_file()


def test_reconcile_no_artifact_fails_closed_pending(tmp_path: Path) -> None:
    from trader.delegation import append_delegation_record, DelegationRecord

    ledger = default_ledger_path(tmp_path / "runs", "run-1")
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id("run-1", "epl-a-b"),
            phase="t24_research",
            subject_id="epl-a-b",
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
        ),
        ledger,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=tmp_path / "runs",
        research_dir=tmp_path / "research",
    )


# --- CLI spawn adapter ----------------------------------------------------


def test_spawn_specialist_extracts_models_from_execution_trace(
    tmp_path: Path, monkeypatch
) -> None:
    msg = tmp_path / "envelope.json"
    msg.write_text("{}", encoding="utf-8")
    trace_payload = {
        "result": {
            "executionTrace": {
                "winnerProvider": "kimi",
                "winnerModel": "k3",
                "fallbackUsed": False,
            }
        }
    }

    def fake_run(cmd, **kwargs):
        assert cmd[:2] == ["openclaw", "agent"]
        assert "--agent" in cmd and "polymarket-specialist" in cmd
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(trace_payload), stderr=""
        )

    outcome = spawn_specialist(
        task_id="run-1-t24-epl-a-b",
        message_path=msg,
        timeout_seconds=60,
        runner=fake_run,
    )
    assert outcome.returncode == 0
    assert outcome.effective_model == "kimi/k3"
    assert outcome.fallback_used is False


def test_spawn_specialist_fallback_trace_marks_native_layer(
    tmp_path: Path,
) -> None:
    msg = tmp_path / "envelope.json"
    msg.write_text("{}", encoding="utf-8")
    trace_payload = {
        "executionTrace": {
            "winnerProvider": "zai",
            "winnerModel": "glm-5.2",
            "fallbackUsed": True,
        }
    }

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(trace_payload), stderr=""
        )

    outcome = spawn_specialist(
        task_id="t",
        message_path=msg,
        timeout_seconds=60,
        runner=fake_run,
    )
    assert outcome.fallback_used is True
    assert outcome.fallback_layer is FallbackLayer.NATIVE_PROVIDER


def test_spawn_specialist_nonzero_rc_maps_provider_failure(tmp_path: Path) -> None:
    msg = tmp_path / "envelope.json"
    msg.write_text("{}", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="boom")

    outcome = spawn_specialist(
        task_id="t", message_path=msg, timeout_seconds=60, runner=fake_run
    )
    assert outcome.returncode != 0
    assert outcome.fallback_reason is not None


# --- completed-marker routing guard (contract test) -----------------------

# The guard lives in trader.cli.scan_note; a focused CLI-level contract
# test asserts that a k3-on completed marker without a receipt is
# refused. Covered in test_k3_dispatch_cli_guard.py (service fixtures
# for the workflow/manifest scaffolding live there).


def test_reconcile_output_without_sidecar_never_fabricates_k3(tmp_path: Path) -> None:
    """R2 P1-4: a hard kill between the specialist writing output and
    the parent persisting the sidecar leaves the true effective model
    unknowable (it may have been a GLM fallback). Reconciliation must
    NOT fabricate K3 identity: quarantine/discard the output and fail
    closed with an explicit non-countable state."""
    from trader.delegation import append_delegation_record, DelegationRecord

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    ledger = default_ledger_path(runs_dir, "run-1")
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id("run-1", "epl-a-b"),
            phase="t24_research",
            subject_id="epl-a-b",
            run_id="run-1",
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
            started_at="2026-08-25T00:00:00+00:00",
        ),
        ledger,
    )
    final = research_dir / "epl-a-b.json"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_text(json.dumps(_valid_research_payload("market-1")), encoding="utf-8")

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "reconciled_identity_unknown"
    assert record.effective_model == UNKNOWN_IDENTITY_MODEL_REF
    # authoritative artifact quarantined (auditable), not counted
    assert not final.is_file()
    assert (research_dir / ".routing-violations").is_dir()
    # candidate back to pending: no valid receipt
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
        workflow_id="wf-1",
    )


def test_delegate_semantic_retry_enforces_glm_model_override(tmp_path: Path) -> None:
    """R3 P0-2: the semantic retry round is dispatched with a REAL
    --model GLM execution override (runner boundary), and the stub's
    enforced identity is recorded truthfully."""
    class _RetryValidSpawn(_WritingSpawn):
        def __init__(self):
            super().__init__(
                json.dumps({"market_id": "wrong", "junk": True}), None
            )

        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            # first (K3) round writes an invalid artifact; the enforced
            # GLM retry round writes a valid one
            if kwargs.get("model_override"):
                self.payload = json.dumps(_valid_research_payload("market-1"))
            return super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kwargs,
            )

    spawn = _RetryValidSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    # both rounds ran; the retry round carried a model override
    assert len(spawn.calls) == 2
    assert spawn.calls[1]["model_override"] == GLM_FALLBACK_MODEL_REF
    assert spawn.calls[0]["model_override"] is None
    # stub-enforced retry produced a valid artifact → GLM success row
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_layer is FallbackLayer.SEMANTIC_RETRY
    assert record.effective_model == GLM_FALLBACK_MODEL_REF


def test_delegate_semantic_retry_model_violation_fails_closed(tmp_path: Path) -> None:
    """R3 P0-2 negative: if the retry round's ACTUAL trace reports a
    non-GLM model (runner ignored the override), the terminal row must
    fail closed, record the truthful (non-GLM) identity, quarantine the
    artifact and never promote/count it as a GLM sample."""

    class _ViolatingSpawn(_WritingSpawn):
        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            result = super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kwargs,
            )
            if kwargs.get("model_override"):
                # simulate a runner that ignored --model: trace still K3
                result.effective_model = K3_MODEL_REF
                result.fallback_layer = FallbackLayer.NONE
                result.fallback_used = False
            return result

    spawn = _ViolatingSpawn(
        json.dumps({"market_id": "wrong", "junk": True}), None
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "semantic_retry_model_violation"
    assert record.effective_model == K3_MODEL_REF  # truthful, not GLM
    # no artifact promoted, no valid receipt
    assert not (tmp_path / "research" / "epl-a-b.json").exists()
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=tmp_path / "runs",
        research_dir=tmp_path / "research",
    )
    # R3-review P0-2: the wrong-model retry artifact is high-value
    # negative evidence — quarantined (attempt=2, truthful effective
    # model), NEVER deleted, and durably pointed at from the record
    from trader.k3_dispatch import t24_task_id as _t24_task_id

    task_id = _t24_task_id("run-1", "epl-a-b")
    q2 = (
        tmp_path / "research" / ".staging" / ".invalid" / task_id
        / "attempt-2.json"
    )
    assert q2.is_file()
    q2_meta = json.loads(
        q2.with_suffix(".meta.json").read_text(encoding="utf-8")
    )
    assert q2_meta["error_class"] == "semantic_retry_model_violation"
    assert q2_meta["effective_model"] == K3_MODEL_REF
    assert q2_meta["attempt"] == 2
    assert record.quarantine_artifact == str(q2)
    assert str(q2) in record.quarantine_artifacts



def test_semantic_retry_in_flight_spawned_row_is_dangling(tmp_path: Path) -> None:
    """R3 P1-3: the semantic retry is durable IN-FLIGHT work — a crash
    after the retry dispatch leaves a trailing SPAWNED retry row that
    dangling_spawned_tasks() still reports (so the receipt gate
    reconciles it), instead of a terminal row closing the task."""
    from trader.delegation import append_delegation_record

    ledger = default_ledger_path(tmp_path / "runs", "run-1")
    task_id = t24_task_id("run-1", "epl-a-b")
    # initial SPAWNED, then a retry SPAWNED row (in-flight)
    append_delegation_record(
        DelegationRecord(
            task_id=task_id,
            phase="t24_research",
            subject_id="epl-a-b",
            run_id="run-1",
            workflow_id="wf-1",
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
            subject_id="epl-a-b",
            run_id="run-1",
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=GLM_FALLBACK_MODEL_REF,
            status=DelegationStatus.SPAWNED,
            fallback_used=True,
            fallback_layer=FallbackLayer.SEMANTIC_RETRY,
            fallback_reason=FallbackReason.INVALID_ARTIFACT,
            validation_result="invalid",
            error_class="schema_invalid_semantic_retry",
            started_at="2026-08-25T00:01:00+00:00",
        ),
        ledger,
    )
    from trader.k3_dispatch import dangling_spawned_tasks

    dangling = dangling_spawned_tasks(
        run_id="run-1", runs_dir=tmp_path / "runs"
    )
    assert "epl-a-b" in dangling  # retry crash stays reconcilable


def test_semantic_retry_at_most_once_from_durable_history(tmp_path: Path) -> None:
    """R3 P1-3: a prior occurrence's semantic retry row (any status)
    closes the retry door — a later invalid result fails closed with
    schema_invalid_retry_already_used instead of retrying again."""
    from trader.delegation import append_delegation_record

    # pre-existing terminal retry row from a prior occurrence
    ledger = default_ledger_path(tmp_path / "runs", "run-1")
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id("run-1", "epl-a-b"),
            phase="t24_research",
            subject_id="epl-a-b",
            run_id="run-1",
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=GLM_FALLBACK_MODEL_REF,
            status=DelegationStatus.COMPLETED_INVALID,
            fallback_used=True,
            fallback_layer=FallbackLayer.SEMANTIC_RETRY,
            fallback_reason=FallbackReason.INVALID_ARTIFACT,
            validation_result="invalid",
            error_class="schema_invalid_after_retry",
            finished_at="2026-08-25T00:00:00+00:00",
        ),
        ledger,
    )

    class _OnceSpawn(_WritingSpawn):
        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            # overwrite staging with an invalid payload again (the
            # authoritative file from the prior round is absent)
            self.payload = json.dumps({"market_id": "wrong"})
            return super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kwargs,
            )

    spawn = _OnceSpawn(None, _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "schema_invalid_retry_already_used"
    # exactly ONE spawn round — no second retry
    assert len(spawn.calls) == 1


# --- R4 (review 5020558019): attempt-aware identity + marker healing ---


def _append_rows(rows, ledger) -> None:
    from trader.delegation import append_delegation_record

    for row in rows:
        append_delegation_record(row, ledger)


def _spawned_row(task_id: str, started_at: str, **overrides):
    base = dict(
        task_id=task_id,
        phase="t24_research",
        subject_id="epl-a-b",
        run_id="run-1",
        workflow_id="wf-1",
        requested_model=K3_MODEL_REF,
        effective_model=K3_MODEL_REF,
        status=DelegationStatus.SPAWNED,
        started_at=started_at,
    )
    base.update(overrides)
    return DelegationRecord(**base)


def test_r4_stale_k3_sidecar_retry_crash_never_recovers_as_k3(
    tmp_path: Path,
) -> None:
    """R4 P0 crash regression 1: initial K3 sidecar durable (attempt-1),
    retry SPAWNED row durable, GLM retry produced a valid staging
    artifact, parent killed BEFORE the retry identity sidecar is
    written. Reconciliation must NEVER recover this as a K3 success —
    the only durable identity (attempt-1 sidecar) belongs to the
    INVALID K3 round, not the retry artifact."""
    from trader.k3_dispatch import (
        _persist_spawn_identity,
        research_staging_path,
    )

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    ledger = default_ledger_path(runs_dir, "run-1")
    _append_rows(
        [
            _spawned_row(task_id, "2026-08-25T00:00:00+00:00"),
            _spawned_row(
                task_id,
                "2026-08-25T00:01:00+00:00",
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=True,
                fallback_layer=FallbackLayer.SEMANTIC_RETRY,
                fallback_reason=FallbackReason.INVALID_ARTIFACT,
                validation_result="invalid",
                error_class="schema_invalid_semantic_retry",
            ),
        ],
        ledger,
    )
    # stale attempt-1 K3 sidecar only; attempt-2 sidecar missing (crash)
    _persist_spawn_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=K3_MODEL_REF,
            fallback_used=False,
            fallback_layer="none",
            fallback_reason=None,
            raw_trace={},
        ),
        attempt=1,
    )
    # the GLM retry round DID write a valid staging artifact
    staging = research_staging_path(research_dir, "epl-a-b")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class in (
        "reconciled_identity_untrusted",
        "reconciled_identity_unknown",
    )
    assert record.effective_model == UNKNOWN_IDENTITY_MODEL_REF
    # the ambiguous artifact was discarded — never promoted
    assert not staging.is_file()
    final = research_dir / "epl-a-b.json"
    assert not final.is_file()
    # and it did NOT count as a K3/valid receipt
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
        workflow_id="wf-1",
    )


def test_r4_retry_with_glm_sidecar_recovers_as_semantic_retry(
    tmp_path: Path,
) -> None:
    """R4 P0 crash regression 2: retry SPAWNED row + durable GLM
    identity sidecar (attempt-2) + valid promoted artifact → recovery
    is COMPLETED_VALID with effective_model=zai/glm-5.2,
    fallback_used=true, fallback_layer=semantic_retry — including when
    the raw trace's fallback_layer is 'none' (an explicit --model GLM
    run is a semantic retry, not a native provider fallback)."""
    from trader.k3_dispatch import _persist_spawn_identity

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    ledger = default_ledger_path(runs_dir, "run-1")
    _append_rows(
        [
            _spawned_row(task_id, "2026-08-25T00:00:00+00:00"),
            _spawned_row(
                task_id,
                "2026-08-25T00:01:00+00:00",
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=True,
                fallback_layer=FallbackLayer.SEMANTIC_RETRY,
                fallback_reason=FallbackReason.INVALID_ARTIFACT,
                validation_result="invalid",
                error_class="schema_invalid_semantic_retry",
            ),
        ],
        ledger,
    )
    # durable attempt-2 GLM identity; raw trace fallback_layer 'none'.
    # R2 P0-3b: full attempt-2 sidecar — pre-spawn provenance first,
    # then merged execution identity (provenance fields survive).
    from trader.k3_dispatch import (
        _merge_execution_identity,
        _persist_pre_spawn_provenance,
    )

    _persist_pre_spawn_provenance(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        authoritative_absent=True,
        authoritative_stat=None,
        attempt=2,
    )
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=GLM_FALLBACK_MODEL_REF,
            fallback_used=False,
            fallback_layer="none",
            fallback_reason=None,
            raw_trace={},
        ),
        attempt=2,
    )
    final = research_dir / "epl-a-b.json"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.SEMANTIC_RETRY
    assert record.fallback_reason is FallbackReason.INVALID_ARTIFACT
    assert candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
        workflow_id="wf-1",
    )


def test_r4_delegate_retry_round_writes_attempt2_sidecar(
    tmp_path: Path,
) -> None:
    """R4 P0 structural: the delegate lifecycle persists TWO distinct
    sidecars — the initial K3 round at <task_id>.json and the GLM
    semantic retry at <task_id>.attempt2.json (no aliasing)."""
    from trader.k3_dispatch import _sidecar_path

    runs_dir = tmp_path / "runs"
    task_id = t24_task_id("run-1", "epl-a-b")

    class _FlakyThenRetry(_WritingSpawn):
        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            if kwargs.get("model_override"):
                self.payload = json.dumps(
                    _valid_research_payload("market-1")
                )
            else:
                # initial K3 round writes an INVALID artifact
                self.payload = json.dumps({"market_id": "wrong"})
            return super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kwargs,
            )

    spawn = _FlakyThenRetry(None, _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_layer is FallbackLayer.SEMANTIC_RETRY
    # #112 R2 P0-2: sidecars are dispatch-scoped — resolve via the
    # terminal record's durable occurrence identity
    dispatch = record.dispatch_id
    attempt1 = _sidecar_path(
        runs_dir, "run-1", task_id, attempt=1, dispatch_id=dispatch
    )
    attempt2 = _sidecar_path(
        runs_dir, "run-1", task_id, attempt=2, dispatch_id=dispatch
    )
    assert attempt1.is_file() and attempt2.is_file()
    assert attempt1 != attempt2
    first = json.loads(attempt1.read_text(encoding="utf-8"))
    second = json.loads(attempt2.read_text(encoding="utf-8"))
    assert first["effective_model"] == K3_MODEL_REF
    assert second["effective_model"] == GLM_FALLBACK_MODEL_REF


# --- #99 P0-3/P0-4: authoritative-miswrite defensive recovery ------------


class _AuthoritativeMiswriteSpawn:
    """Specialist stub that writes the AUTHORITATIVE path instead of
    the envelope staging path (#99 production failure mode)."""

    def __init__(self, payload, trace, *, rc: int = 0):
        self.payload = payload
        self.trace = trace
        self.rc = rc
        self.calls: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        self.calls.append({"message_path": str(message_path)})
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        # miswrite: authoritative sibling of the staging output_path
        authoritative = Path(envelope["output_path"]).parent.parent / (
            Path(envelope["output_path"]).name
        )
        authoritative.parent.mkdir(parents=True, exist_ok=True)
        authoritative.write_text(self.payload, encoding="utf-8")
        if self.rc != 0:
            return SimpleNamespace(
                returncode=self.rc,
                effective_model="",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace=None,
            )
        t = self.trace
        if kwargs.get("model_override"):
            t = {
                "effective_model": kwargs["model_override"],
                "fallback_used": True,
                "fallback_layer": FallbackLayer.SEMANTIC_RETRY,
                "fallback_reason": None,
            }
        return SimpleNamespace(
            returncode=0,
            effective_model=t["effective_model"],
            fallback_used=t["fallback_used"],
            fallback_layer=t["fallback_layer"],
            fallback_reason=t.get("fallback_reason"),
            raw_trace={},
        )


def test_issue99_authoritative_miswrite_recovered_to_staging_then_promotes(
    tmp_path: Path,
) -> None:
    """Fresh authoritative file (absent before spawn) + staging missing
    -> deterministic recovery -> validate/promote -> valid receipt."""
    research_dir = tmp_path / "research"
    spawn = _AuthoritativeMiswriteSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.error_class is None
    assert (research_dir / "epl-a-b.json").is_file()
    assert not (research_dir / ".staging" / "epl-a-b.json").is_file()


def test_issue99_preexisting_authoritative_no_recovery(
    tmp_path: Path,
) -> None:
    """Pre-existing authoritative + staging missing stays a routing
    violation: no recovery, fail closed pending."""
    research_dir = tmp_path / "research"
    research_dir.mkdir(parents=True)
    (research_dir / "epl-a-b.json").write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    spawn = _WritingSpawn(None, _k3_trace())  # writes nothing
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "staging_missing_preexisting"
    # the pre-existing artifact must be untouched
    assert (research_dir / "epl-a-b.json").is_file()


class _BothPathsSpawn:
    """Specialist stub that writes BOTH staging and a fresh
    authoritative file — provenance-ambiguous miswrite."""

    def __init__(self, payload, trace):
        self.payload = payload
        self.trace = trace

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        staging = Path(envelope["output_path"])
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_text(self.payload, encoding="utf-8")
        authoritative = staging.parent.parent / staging.name
        authoritative.write_text(self.payload, encoding="utf-8")
        t = self.trace
        if kwargs.get("model_override"):
            t = {
                "effective_model": kwargs["model_override"],
                "fallback_used": True,
                "fallback_layer": FallbackLayer.SEMANTIC_RETRY,
                "fallback_reason": None,
            }
        return SimpleNamespace(
            returncode=0,
            effective_model=t["effective_model"],
            fallback_used=t["fallback_used"],
            fallback_layer=t["fallback_layer"],
            fallback_reason=t.get("fallback_reason"),
            raw_trace={},
        )


def test_issue99_staging_and_authoritative_both_appear_fail_closed(
    tmp_path: Path,
) -> None:
    research_dir = tmp_path / "research"
    spawn = _BothPathsSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "staging_authoritative_ambiguous"
    # R2 P1-2: exact artifact handling — staging is discarded, the
    # unauthorized authoritative write is PRESERVED in place for the
    # routing-violation quarantine machinery (never promoted, never
    # deleted, and no receipt can reference it).
    assert not (research_dir / ".staging" / "epl-a-b.json").is_file()
    assert (research_dir / "epl-a-b.json").is_file()
    assert record.output_artifact is None
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=tmp_path / "runs",
        research_dir=research_dir,
    )


def test_issue99_semantic_retry_miswrite_recovery_keeps_provenance(
    tmp_path: Path,
) -> None:
    """GLM semantic retry writes authoritative -> recovery keeps
    attempt-2 GLM/semantic_retry provenance."""
    research_dir = tmp_path / "research"

    invalid = json.dumps({"market_id": "market-1", "garbage": True})
    valid = json.dumps(_valid_research_payload("market-1"))

    class _RetryMiswrite:
        def __init__(self):
            self.round = 0

        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            self.round += 1
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            staging = Path(envelope["output_path"])
            if self.round == 1:
                staging.parent.mkdir(parents=True, exist_ok=True)
                staging.write_text(invalid, encoding="utf-8")
                return SimpleNamespace(
                    returncode=0,
                    effective_model=K3_MODEL_REF,
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=None,
                    raw_trace={},
                )
            # round 2 (GLM semantic retry): miswrite authoritative
            authoritative = staging.parent.parent / staging.name
            authoritative.parent.mkdir(parents=True, exist_ok=True)
            authoritative.write_text(valid, encoding="utf-8")
            return SimpleNamespace(
                returncode=0,
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=True,
                fallback_layer=FallbackLayer.SEMANTIC_RETRY,
                fallback_reason=None,
                raw_trace={},
            )

    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=_RetryMiswrite(),
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_layer is FallbackLayer.SEMANTIC_RETRY
    assert record.fallback_used is True
    assert (research_dir / "epl-a-b.json").is_file()


def test_issue99_invalid_authoritative_recovered_fails_validation(
    tmp_path: Path,
) -> None:
    """Recovered authoritative miswrite still goes through the normal
    validator: invalid content -> normal fail-closed/retry semantics,
    never counted as success."""
    research_dir = tmp_path / "research"
    spawn = _AuthoritativeMiswriteSpawn(
        json.dumps({"market_id": "market-1", "garbage": True}), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    # invalid payload triggers the one GLM semantic retry which (as the
    # same stub) again miswrites invalid content -> fails closed with
    # the EXACT deterministic terminal error class (R2 P1-3: no
    # alternative failure mode may satisfy this regression)
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "schema_invalid_after_retry"
    assert record.status is not DelegationStatus.COMPLETED_VALID


def test_issue99_envelope_output_path_is_absolute(tmp_path: Path) -> None:
    task_id, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert Path(envelope["output_path"]).is_absolute()
    assert Path(envelope["output_path"]).is_reserved() is False


# --- #99 R2: review 5031023926 + 5031088514 blocking fixes ----------------


def test_issue99_r2_relative_runs_dir_receipt_contract(tmp_path, monkeypatch):
    """P0-1 required regression: production-style RELATIVE research_dir.
    A valid delegation must leave a receipt whose output_artifact
    matches candidate_has_valid_delegation_receipt()'s expectation —
    the durable path stays relative, only the envelope gets the
    absolute path."""
    monkeypatch.chdir(tmp_path)
    research_dir = Path("runs/run-1/research")
    runs_dir = Path("runs")
    spawn = _WritingSpawn(json.dumps(_valid_research_payload("market-1")), _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert not Path(record.output_artifact).is_absolute()
    assert record.output_artifact == str(research_dir / "epl-a-b.json")
    assert candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
    )
    # envelope (model-facing) got the ABSOLUTE path
    # #112 R2 P0-2: the envelope file is dispatch-scoped
    envelope_files = list((research_dir / ".staging").glob(
        "epl-a-b.envelope.*.attempt-1.json"
    ))
    assert len(envelope_files) == 1
    envelope = json.loads(
        envelope_files[0].read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert Path(envelope["output_path"]).is_absolute()


class _PreexistingPlusStagingSpawn:
    """P0-2 regression stub: unauthorized authoritative artifact already
    exists before dispatch, and the specialist correctly writes staging."""

    def __init__(self, payload):
        self.payload = payload

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        staging = Path(envelope["output_path"])
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_text(self.payload, encoding="utf-8")
        t = _k3_trace()
        if kwargs.get("model_override"):
            t = {
                "effective_model": kwargs["model_override"],
                "fallback_used": True,
                "fallback_layer": FallbackLayer.SEMANTIC_RETRY,
                "fallback_reason": None,
            }
        return SimpleNamespace(
            returncode=0,
            effective_model=t["effective_model"],
            fallback_used=t["fallback_used"],
            fallback_layer=t["fallback_layer"],
            fallback_reason=t.get("fallback_reason"),
            raw_trace={},
        )


def test_issue99_r2_preexisting_authoritative_valid_staging_no_overwrite(
    tmp_path,
):
    """P0-2: pre-existing authoritative + correct specialist staging →
    never promote over it; fail closed, staging discarded, unauthorized
    artifact preserved auditable."""
    research_dir = tmp_path / "research"
    research_dir.mkdir(parents=True)
    pre = research_dir / "epl-a-b.json"
    pre_payload = json.dumps({"market_id": "market-1", "stale": True})
    pre.write_text(pre_payload, encoding="utf-8")
    spawn = _PreexistingPlusStagingSpawn(
        json.dumps(_valid_research_payload("market-1"))
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "staging_auth_preexisting_conflict"
    # the pre-existing artifact is byte-identical (never overwritten)
    assert pre.read_text(encoding="utf-8") == pre_payload
    # staging was discarded, no receipt exists
    assert not (research_dir / ".staging" / "epl-a-b.json").is_file()
    assert record.output_artifact is None


def test_issue99_r2_untrusted_identity_miswrite_never_recovered(tmp_path):
    """P1-1: untrusted spawn identity + authoritative miswrite → the
    identity fail-closed path runs BEFORE any recovery; the miswritten
    authoritative artifact must be quarantined, never laundered."""
    research_dir = tmp_path / "research"
    payload = json.dumps(_valid_research_payload("market-1"))

    class _UntrustedMiswrite:
        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            authoritative = Path(envelope["output_path"]).parent.parent / (
                Path(envelope["output_path"]).name
            )
            authoritative.parent.mkdir(parents=True, exist_ok=True)
            authoritative.write_text(payload, encoding="utf-8")
            # rc=0 but NO executionTrace → identity untrusted
            return SimpleNamespace(
                returncode=0,
                effective_model="",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace=None,
            )

    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=_UntrustedMiswrite(),
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_identity_untrusted"
    # never recovered to staging, never promoted
    assert not (research_dir / ".staging" / "epl-a-b.json").is_file()
    assert not (research_dir / "epl-a-b.json").is_file()


def test_issue99_r2_envelope_forbidden_path(tmp_path):
    """P1: forbidden_path is absolute, points at the sibling
    authoritative path, and differs from output_path."""
    _, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    out = Path(envelope["output_path"])
    forbidden = Path(envelope["forbidden_path"])
    assert out.is_absolute() and ".staging" in str(out)
    assert forbidden.is_absolute()
    assert forbidden.name == "epl-a-b.json"
    assert forbidden.parent == out.parent.parent
    assert out != forbidden


def test_issue99_r2_recovery_flags_attempt_sidecar(tmp_path):
    """P1 observability: defensive recovery marks the attempt sidecar
    machine-readably (artifact_recovery_used / authoritative_recovered)."""
    research_dir = tmp_path / "research"
    spawn = _AuthoritativeMiswriteSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    from trader.k3_dispatch import attempt_recovery_used

    assert attempt_recovery_used(
        runs_dir=tmp_path / "runs",
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-a-b"),
        attempt=1,
    )
    # normal staging success must NOT set the flag
    spawn2 = _WritingSpawn(
        json.dumps(_valid_research_payload("market-2")), _k3_trace()
    )
    record2 = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(market_id="market-2", key="epl-c-d"),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn2,
    )
    assert record2.status is DelegationStatus.COMPLETED_VALID
    assert not attempt_recovery_used(
        runs_dir=tmp_path / "runs",
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-c-d"),
        attempt=1,
    )


# --- P0-3b: crash-window durable provenance regressions -------------------


def _crash_fixture(tmp_path, *, attempt, effective_model, fallback_layer,
                   provenance_absent, include_provenance=True,
                   with_staging=False):
    """Shared fixture: SPAWNED row(s) + attempt sidecar, authoritative
    miswrite present, NO synchronous recovery (simulated crash)."""
    from trader.k3_dispatch import (
        _merge_execution_identity,
        _persist_pre_spawn_provenance,
    )
    from trader.delegation import append_delegation_record

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    ledger = default_ledger_path(runs_dir, "run-1")
    rows = [_spawned_row(task_id, "2026-08-25T00:00:00+00:00")]
    if attempt == 2:
        rows.append(
            _spawned_row(
                task_id,
                "2026-08-25T00:01:00+00:00",
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=True,
                fallback_layer=FallbackLayer.SEMANTIC_RETRY,
                fallback_reason=FallbackReason.INVALID_ARTIFACT,
                validation_result="invalid",
                error_class="schema_invalid_semantic_retry",
            )
        )
    for row in rows:
        append_delegation_record(row, ledger)
    if include_provenance:
        _persist_pre_spawn_provenance(
            runs_dir=runs_dir,
            run_id="run-1",
            task_id=task_id,
            authoritative_absent=provenance_absent,
            authoritative_stat=None,
            attempt=attempt,
        )
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=effective_model,
            fallback_used=attempt == 2,
            fallback_layer="none",
            fallback_reason=None,
            raw_trace={},
        ),
        attempt=attempt,
    )
    final = research_dir / "epl-a-b.json"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    if with_staging:
        st = research_dir / ".staging" / "epl-a-b.json"
        st.parent.mkdir(parents=True, exist_ok=True)
        st.write_text(
            json.dumps(_valid_research_payload("market-1")),
            encoding="utf-8",
        )
    return runs_dir, research_dir


def test_issue99_r2_crash1_attempt1_miswrite_reconcile_recovers(tmp_path):
    """Crash regression 1: attempt-1 miswrite + crash before synchronous
    recovery → reconcile must recover/revalidate/promote via staging,
    not accept the authoritative artifact directly."""
    runs_dir, research_dir = _crash_fixture(
        tmp_path, attempt=1, effective_model=K3_MODEL_REF,
        fallback_layer=FallbackLayer.NONE, provenance_absent=True,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.error_class == "reconciled_recovered_promoted"
    assert (research_dir / "epl-a-b.json").is_file()
    assert not (research_dir / ".staging" / "epl-a-b.json").is_file()
    assert candidate_has_valid_delegation_receipt(
        run_id="run-1", candidate_key="epl-a-b",
        runs_dir=runs_dir, research_dir=research_dir,
    )


def test_issue99_r2_crash2_attempt2_glm_retry_miswrite_recovers(tmp_path):
    """Crash regression 2: same crash window on the GLM semantic retry —
    truthful zai/glm-5.2 / semantic_retry provenance preserved."""
    runs_dir, research_dir = _crash_fixture(
        tmp_path, attempt=2, effective_model=GLM_FALLBACK_MODEL_REF,
        fallback_layer=FallbackLayer.SEMANTIC_RETRY, provenance_absent=True,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.error_class == "reconciled_recovered_promoted"
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.SEMANTIC_RETRY


def test_issue99_r2_crash3_missing_provenance_fails_closed(tmp_path):
    """Crash regression 3: trusted identity but pre-spawn provenance
    MISSING → authoritative-only artifact fails closed (quarantined),
    never COMPLETED_VALID."""
    runs_dir, research_dir = _crash_fixture(
        tmp_path, attempt=1, effective_model=K3_MODEL_REF,
        fallback_layer=FallbackLayer.NONE, provenance_absent=True,
        include_provenance=False,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "reconciled_provenance_unknown"
    # quarantined: candidate returns to pending
    assert not (research_dir / "epl-a-b.json").is_file()


def test_issue99_r2_crash4_preexisting_authoritative_no_launder(tmp_path):
    """Crash regression 4: pre-spawn provenance records the
    authoritative file as PRE-EXISTING → reconcile must not
    recover/launder it; fail closed + quarantine."""
    runs_dir, research_dir = _crash_fixture(
        tmp_path, attempt=1, effective_model=K3_MODEL_REF,
        fallback_layer=FallbackLayer.NONE, provenance_absent=False,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "reconciled_provenance_forbidden"


def test_issue99_r2_crash5_staging_and_final_conflict_never_promotes(tmp_path):
    """R2 P0-2 semantics under reconcile: staging + authoritative both
    present with trusted identity → ambiguous double write; never
    promote over the authoritative file; discard staging + quarantine."""
    runs_dir, research_dir = _crash_fixture(
        tmp_path, attempt=1, effective_model=K3_MODEL_REF,
        fallback_layer=FallbackLayer.NONE, provenance_absent=True,
        with_staging=True,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "reconciled_auth_conflict"
    assert not (research_dir / ".staging" / "epl-a-b.json").is_file()


# --- R2-P1-BLOCKER (review 5031664513): recovery observability ----------


def test_issue99_r3_attempt1_recovery_then_retry_valid_reports_true(tmp_path):
    """Regression 1: attempt-1 authoritative recovery -> invalid ->
    attempt-2 normal staging valid => task-level artifact_recovery_used
    must be TRUE (any-attempt semantics), not hidden by the terminal
    attempt-2 lookup."""
    research_dir = tmp_path / "research"

    invalid = json.dumps({"market_id": "market-1", "garbage": True})
    valid = json.dumps(_valid_research_payload("market-1"))

    class _RecoveryThenRetry:
        def __init__(self):
            self.round = 0

        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            self.round += 1
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            if self.round == 1:
                # miswrite authoritative (invalid payload)
                authoritative = Path(envelope["output_path"]).parent.parent / (
                    Path(envelope["output_path"]).name
                )
                authoritative.parent.mkdir(parents=True, exist_ok=True)
                authoritative.write_text(invalid, encoding="utf-8")
                return SimpleNamespace(
                    returncode=0,
                    effective_model=K3_MODEL_REF,
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=None,
                    raw_trace={},
                )
            # round 2: GLM retry writes staging CORRECTLY (no recovery)
            staging = Path(envelope["output_path"])
            staging.parent.mkdir(parents=True, exist_ok=True)
            staging.write_text(valid, encoding="utf-8")
            return SimpleNamespace(
                returncode=0,
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=True,
                fallback_layer=FallbackLayer.SEMANTIC_RETRY,
                fallback_reason=None,
                raw_trace={},
            )

    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=_RecoveryThenRetry(),
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_layer is FallbackLayer.SEMANTIC_RETRY
    # attempt-level: 1=True, 2=False; task-level must OR to True
    from trader.k3_dispatch import attempt_recovery_used, task_recovery_used

    task_id = t24_task_id("run-1", "epl-a-b")
    assert attempt_recovery_used(
        runs_dir=tmp_path / "runs", run_id="run-1", task_id=task_id, attempt=1
    )
    assert not attempt_recovery_used(
        runs_dir=tmp_path / "runs", run_id="run-1", task_id=task_id, attempt=2
    )
    assert task_recovery_used(
        runs_dir=tmp_path / "runs", run_id="run-1", task_id=task_id
    )


def test_issue99_r3_crash_reconcile_marks_sidecar_and_flag(tmp_path):
    """Regression 2: crash authoritative-only reconciliation => the
    selected attempt sidecar carries artifact_recovery_used=true AND
    task_recovery_used() is true (gate reconciled[] consumers)."""
    runs_dir, research_dir = _crash_fixture(
        tmp_path, attempt=1, effective_model=K3_MODEL_REF,
        fallback_layer=FallbackLayer.NONE, provenance_absent=True,
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.error_class == "reconciled_recovered_promoted"
    from trader.k3_dispatch import (
        attempt_recovery_used,
        task_recovery_used,
    )

    task_id = t24_task_id("run-1", "epl-a-b")
    assert attempt_recovery_used(
        runs_dir=runs_dir, run_id="run-1", task_id=task_id, attempt=1
    )
    assert task_recovery_used(
        runs_dir=runs_dir, run_id="run-1", task_id=task_id
    )


def test_issue99_r3_clean_staging_only_reports_false(tmp_path):
    """Regression 3: clean staging-only success (both attempts absent
    recovery) => task-level artifact_recovery_used is False."""
    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    from trader.k3_dispatch import task_recovery_used

    assert not task_recovery_used(
        runs_dir=tmp_path / "runs",
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-a-b"),
    )


# --- Issue #496: fully-qualified winnerModel must not double-prefix ---------------


def test_spawn_specialist_fully_qualified_winner_model_no_double_prefix(
    tmp_path: Path,
) -> None:
    """Issue #496: gateway trace winnerModel arrives already fully-qualified
    (e.g. kimi/kimi-for-coding). The effective_model must stay two-segment
    and pass the sanctioned-identity checks, not become kimi/kimi/kimi-...
    which crashes DelegationRecord validation."""
    msg = tmp_path / "envelope.json"
    msg.write_text("{}", encoding="utf-8")
    trace_payload = {
        "executionTrace": {
            "winnerProvider": "kimi",
            "winnerModel": "kimi/kimi-for-coding",
            "fallbackUsed": False,
        }
    }

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(trace_payload), stderr=""
        )

    outcome = spawn_specialist(
        task_id="t496-kimi",
        message_path=msg,
        timeout_seconds=60,
        runner=fake_run,
    )
    assert outcome.returncode == 0
    assert outcome.effective_model == "kimi/kimi-for-coding"
    assert outcome.effective_model.count("/") == 1
    assert outcome.fallback_used is False


def test_spawn_specialist_fully_qualified_glm_fallback_trace(tmp_path: Path) -> None:
    """Issue #496 variant: GLM fallback path with fully-qualified winnerModel
    (zai/glm-5.2). Effective model must be the two-segment GLM ref and the
    native-provider fallback layer must be marked."""
    msg = tmp_path / "envelope.json"
    msg.write_text("{}", encoding="utf-8")
    trace_payload = {
        "executionTrace": {
            "winnerProvider": "zai",
            "winnerModel": "zai/glm-5.2",
            "fallbackUsed": True,
        }
    }

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0, stdout=json.dumps(trace_payload), stderr=""
        )

    outcome = spawn_specialist(
        task_id="t496-glm",
        message_path=msg,
        timeout_seconds=60,
        runner=fake_run,
    )
    assert outcome.effective_model == "zai/glm-5.2"
    assert outcome.effective_model.count("/") == 1
    assert outcome.fallback_used is True
    assert outcome.fallback_layer is FallbackLayer.NATIVE_PROVIDER


def test_trace_model_bare_name_still_gets_provider_prefix() -> None:
    """Regression guard: the legacy bare-name trace form (winnerModel=k3,
    winnerProvider=kimi) must keep producing kimi/k3 exactly as before."""
    from trader.k3_dispatch import _trace_model

    effective, fallback_used, layer = _trace_model(
        {
            "winnerProvider": "kimi",
            "winnerModel": "k3",
            "fallbackUsed": False,
        }
    )
    assert effective == "kimi/k3"
    assert fallback_used is False
    assert layer is FallbackLayer.NONE


def test_trace_model_fully_qualified_used_as_is() -> None:
    from trader.k3_dispatch import _trace_model

    effective, _, _ = _trace_model(
        {
            "winnerProvider": "kimi",
            "winnerModel": "kimi/kimi-for-coding",
            "fallbackUsed": False,
        }
    )
    assert effective == "kimi/kimi-for-coding"


def test_trace_model_empty_remains_fail_closed() -> None:
    from trader.k3_dispatch import _trace_model

    effective, _, _ = _trace_model(
        {"winnerProvider": "", "winnerModel": "", "fallbackUsed": False}
    )
    assert effective == ""


# --- PR #574 review: P2-1/P2-2/P3-1 edge-case hardening ----------------------


def test_trace_model_bare_name_empty_provider_stays_fail_closed() -> None:
    """P2-1: bare winnerModel with an empty winnerProvider must yield an
    empty effective (fail-closed), never a dangling single-segment ref."""
    from trader.k3_dispatch import _trace_model

    effective, _, _ = _trace_model(
        {"winnerProvider": "", "winnerModel": "k3", "fallbackUsed": False}
    )
    assert effective == ""


def test_trace_model_provider_only_yields_empty() -> None:
    """P3-1 hardening: provider present, model empty -> empty effective."""
    from trader.k3_dispatch import _trace_model

    effective, _, _ = _trace_model(
        {"winnerProvider": "kimi", "winnerModel": "", "fallbackUsed": False}
    )
    assert effective == ""


def test_trace_model_provider_model_prefix_mismatch_fails_closed() -> None:
    """P2-2: fully-qualified winnerModel whose prefix disagrees with
    winnerProvider is an inconsistent trace — fail closed (empty)."""
    from trader.k3_dispatch import _trace_model

    effective, _, _ = _trace_model(
        {
            "winnerProvider": "zai",
            "winnerModel": "kimi/kimi-for-coding",
            "fallbackUsed": False,
        }
    )
    assert effective == ""


def test_trace_model_padding_stripped() -> None:
    """P3-2: gateway-side whitespace padding is tolerated."""
    from trader.k3_dispatch import _trace_model

    effective, _, _ = _trace_model(
        {
            "winnerProvider": " kimi ",
            "winnerModel": " kimi-for-coding ",
            "fallbackUsed": False,
        }
    )
    assert effective == "kimi/kimi-for-coding"
