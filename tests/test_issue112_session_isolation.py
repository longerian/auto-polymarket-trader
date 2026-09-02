"""Issue #112: session isolation + route-truthfulness regressions.

ChatGPT triage R2 (comment 5447546198) — the canary defect is NOT
quarantine: the K3 delegate reused stateful OpenClaw session keys
derived from the stable task id, so a later occurrence started
directly on GLM with ``fallbackUsed=false`` and was laundered as a
K3-routed COMPLETED_VALID with ``fallback_layer=none``.

Required regression set (triage §Required regression set):

1. exact production failure fixture: attempt1 effective=GLM +
   fallbackUsed=false + valid staging → fail route integrity,
   quarantine bytes, no authoritative promote, truthful terminal
   accounting, no semantic-retry consumption.
2. proven native fallback: attempt1 GLM + fallbackUsed=true → may
   validate/promote, ledger fallback_used=true,
   fallback_layer=native_provider; never counted as K3-effective.
3. normal K3: attempt1 K3/no-fallback → valid stays valid.
4. session isolation: same stable task across two occurrences gets
   distinct session keys.
5. attempt isolation: semantic retry a2 never shares a1 session key.
6. per-attempt schema provenance survives; K3/GLM schema
   id/version/hash equality directly auditable from sidecars.
7. existing #108 quarantine/crash-durability regressions stay green
   (separate module: tests/test_issue108_schema_contract.py).
"""

import json
from datetime import datetime, UTC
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
    research_staging_path,
)
from trader.k3_dispatch import (
    GLM_FALLBACK_MODEL_REF,
    K3_MODEL_REF,
    SPAWN_SIDECAR_DIRNAME,
    T24_DELEGATION_PHASE,
    _merge_execution_identity,
    _persist_pre_spawn_provenance,
    _sidecar_path,
    candidate_has_valid_delegation_receipt,
    delegate_t24_candidate,
    new_dispatch_id,
    reconcile_terminal_accounting,
    spawn_specialist,
    t24_session_key,
    t24_task_id,
)
from trader.research_contract import research_schema_descriptor
from test_k3_dispatch import (
    _candidate,
    _k3_trace,
    _valid_research_payload,
)


def _glm_no_fallback_trace():
    """The exact production canary identity: GLM effective, session
    state leaked via a prior GLM turn, so THIS turn reports
    fallbackUsed=false."""
    return {
        "effective_model": GLM_FALLBACK_MODEL_REF,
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


class _RecordingSpawn:
    """Spawn stub that records the dispatch/attempt/session kwargs it
    receives and optionally writes a staged artifact."""

    def __init__(self, traces, payloads):
        self.traces = list(traces)
        self.payloads = list(payloads)
        self.calls: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        self.calls.append(
            {
                "task_id": task_id,
                "message_path": str(message_path),
                "dispatch_id": kwargs.get("dispatch_id"),
                "attempt": kwargs.get("attempt"),
                "model_override": kwargs.get("model_override"),
            }
        )
        idx = min(len(self.calls) - 1, len(self.payloads) - 1)
        payload = self.payloads[idx]
        trace = self.traces[min(len(self.calls) - 1, len(self.traces) - 1)]
        if payload is not None:
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            out = Path(envelope["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(payload, encoding="utf-8")
        return SimpleNamespace(
            returncode=0,
            effective_model=trace["effective_model"],
            fallback_used=trace["fallback_used"],
            fallback_layer=trace["fallback_layer"],
            fallback_reason=trace.get("fallback_reason"),
            raw_trace={},
        )


_INVALID_RESEARCH = json.dumps(
    {
        "market_id": "market-1",
        "researched_at": "2026-08-25T00:00:00Z",
        "ranking": [],
        "confidence": "nope-not-in-enum",
        "summary": "broken on purpose to trigger the semantic retry",
    }
)


def _sidecar(runs_dir, run_id, task_id, attempt):
    suffix = "" if attempt <= 1 else f".attempt{attempt}"
    return (
        Path(runs_dir)
        / run_id
        / SPAWN_SIDECAR_DIRNAME
        / f"{task_id}{suffix}.json"
    )


# --- 1. exact production failure fixture ----------------------------------


@pytest.mark.v3_characterization
def test_issue112_regression1_glm_without_fallback_fails_closed(tmp_path):
    """Attempt1 requested K3 but executed GLM with fallbackUsed=false
    (stateful session leak) + a schema-VALID staged artifact: must
    fail route integrity, quarantine the bytes, never promote, record
    truthful terminal accounting, and not consume the semantic-retry
    budget."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _RecordingSpawn(
        [_glm_no_fallback_trace()], [json.dumps(_valid_research_payload("market-1"))]
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    # fail closed on route integrity
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    # truthful accounting: actual GLM identity, no fabricated fallback
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is False
    assert record.fallback_layer is FallbackLayer.NONE
    # no authoritative promote / no receipt
    assert record.output_artifact is None
    assert not (research_dir / "epl-a-b.json").is_file()
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
    )
    # the (valid) staged bytes are quarantined as negative evidence
    assert record.quarantine_artifacts, "route mismatch must quarantine bytes"
    assert all(Path(p).is_file() for p in record.quarantine_artifacts)
    # NOT a schema failure: the semantic retry budget is untouched
    ledger = default_ledger_path(runs_dir, "run-1")
    rows = parse_ledger(ledger)
    assert not any(
        r.fallback_layer is FallbackLayer.SEMANTIC_RETRY for r in rows
    ), "route mismatch must not consume the semantic retry budget"
    assert len(spawn.calls) == 1


# --- 2. proven native fallback --------------------------------------------


def test_issue112_regression2_proven_native_fallback_promotes(tmp_path):
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _RecordingSpawn(
        [_glm_fallback_trace()], [json.dumps(_valid_research_payload("market-1"))]
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    # never counted as a K3-effective result
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.effective_model != K3_MODEL_REF
    assert (research_dir / "epl-a-b.json").is_file()


# --- 3. normal K3 ----------------------------------------------------------


def test_issue112_regression3_normal_k3_stays_valid(tmp_path):
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _RecordingSpawn(
        [_k3_trace()], [json.dumps(_valid_research_payload("market-1"))]
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.effective_model == K3_MODEL_REF
    assert record.fallback_used is False
    assert record.fallback_layer is FallbackLayer.NONE
    assert candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
    )


def _scoped_sidecar(runs_dir, run_id, task_id, dispatch_id, attempt):
    """Dispatch-scoped attempt sidecar path (R2 P0-2)."""
    return _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )


def _legacy_sidecar(runs_dir, run_id, task_id, attempt):
    """Pre-#112-R2 legacy task+attempt sidecar path."""
    return _sidecar_path(runs_dir, run_id, task_id, attempt=attempt)


def _k3_outcome():
    return SimpleNamespace(
        returncode=0,
        effective_model=K3_MODEL_REF,
        fallback_used=False,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=None,
        raw_trace={},
    )


def _write_valid_staging(research_dir, candidate_key="epl-a-b"):
    staging = research_staging_path(research_dir, candidate_key)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    return staging


def _append_spawned_row(
    runs_dir, run_id, task_id, *, attempt, dispatch_id, retry=False
):
    record = DelegationRecord(
        task_id=task_id,
        phase=T24_DELEGATION_PHASE,
        subject_id="epl-a-b",
        run_id=run_id,
        workflow_id="wf-1",
        requested_model=K3_MODEL_REF,
        effective_model=(
            GLM_FALLBACK_MODEL_REF if retry else K3_MODEL_REF
        ),
        status=DelegationStatus.SPAWNED,
        fallback_used=retry,
        fallback_layer=(
            FallbackLayer.SEMANTIC_RETRY if retry else FallbackLayer.NONE
        ),
        dispatch_id=dispatch_id,
        attempt=attempt,
        started_at="2026-08-28T04:00:00+00:00",
    )
    append_delegation_record(
        record, default_ledger_path(runs_dir, run_id)
    )
    return record


# --- R2 P0-1: reconcile must apply the attempt-1 route matrix -------


def test_issue112_r2_p01_reconcile_route_mismatch_never_promotes(tmp_path):
    """ChatGPT R2 P0-1: crash AFTER the attempt-1 execution identity
    (requested=K3, effective=GLM, fallback_used=false) and a valid
    staged artifact are durable, but BEFORE the synchronous terminal
    row: reconcile_terminal_accounting() must apply the SAME route
    matrix as the live dispatch loop — quarantine the bytes, terminal
    FAILED_PROVIDER with the truthful spawn_model_route_mismatch
    class, no authoritative output, no valid receipt, and the
    semantic-retry budget stays untouched (no #112 resurrection via
    the crash window)."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    dispatch_id = new_dispatch_id()
    _append_spawned_row(
        runs_dir, "run-1", task_id, attempt=1, dispatch_id=dispatch_id
    )
    _persist_pre_spawn_provenance(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        authoritative_absent=True,
        authoritative_stat=None,
        attempt=1,
        dispatch_id=dispatch_id,
        requested_model=K3_MODEL_REF,
    )
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=GLM_FALLBACK_MODEL_REF,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={},
        ),
        attempt=1,
        dispatch_id=dispatch_id,
    )
    _write_valid_staging(research_dir)

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    # truthful accounting: GLM executed, fallback NOT proven
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is False
    assert record.fallback_layer is FallbackLayer.NONE
    # never promoted, no receipt
    assert record.output_artifact is None
    assert not (research_dir / "epl-a-b.json").is_file()
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
    )
    # valid staged bytes quarantined as negative evidence, never unlinked
    assert record.quarantine_artifacts
    assert all(Path(p).is_file() for p in record.quarantine_artifacts)
    # route mismatch is not a schema failure: retry budget untouched
    rows = parse_ledger(default_ledger_path(runs_dir, "run-1"))
    assert not any(
        r.fallback_layer is FallbackLayer.SEMANTIC_RETRY for r in rows
    )


# --- R2 P0-2: occurrence-scoped durable identity ---------------------


def _leave_legacy_attempt2_history(runs_dir, run_id, task_id):
    """Simulate a pre-R2 occurrence that ran the GLM semantic retry
    under the OLD naming: legacy attempt-2 sidecar with a GLM identity
    plus durable semantic-retry ledger rows."""
    sidecar = _legacy_sidecar(runs_dir, run_id, task_id, 2)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(
        json.dumps(
            {
                "task_id": task_id,
                "returncode": 0,
                "effective_model": GLM_FALLBACK_MODEL_REF,
                "fallback_used": True,
                "fallback_layer": FallbackLayer.NATIVE_PROVIDER.value,
                "pre_spawn_authoritative_absent": True,
                "attempt": 2,
            }
        ),
        encoding="utf-8",
    )
    _append_spawned_row(
        runs_dir,
        run_id,
        task_id,
        attempt=2,
        dispatch_id=new_dispatch_id(),
        retry=True,
    )


def test_issue112_r2_p02_stale_retry_history_never_reconciles_new_occurrence(
    tmp_path,
):
    """ChatGPT R2 P0-2: SAME runs_dir + SAME stable task + SAME
    research lineage. Occurrence A leaves semantic-retry history (GLM
    attempt-2 sidecar + retry SPAWNED rows). Occurrence B starts a
    FRESH K3 attempt-1 and crashes after its identity + valid staging
    are durable. Reconciling B must use B/a1 identity (K3, B's
    dispatch-id/session-key) — never A's stale GLM attempt-2 identity
    — and both occurrences' provenance must survive (no overwrite)."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")

    # occurrence A: full lifecycle, K3 attempt-1 invalid → GLM retry
    spawn_a = _RecordingSpawn(
        [_k3_trace(), _glm_fallback_trace()],
        [_INVALID_RESEARCH, json.dumps(_valid_research_payload("market-1"))],
    )
    record_a = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn_a,
    )
    assert record_a.status is DelegationStatus.COMPLETED_VALID
    dispatch_a = spawn_a.calls[0]["dispatch_id"]
    # pre-R2-format history: legacy attempt-2 sidecar + retry SPAWNED
    # rows (what the #112 production lineage actually looks like)
    _leave_legacy_attempt2_history(runs_dir, "run-1", task_id)
    # candidate returns to pending for the re-dispatch
    (research_dir / "epl-a-b.json").unlink()

    # occurrence B: fresh K3 attempt-1, crash AFTER durable execution
    # identity + valid staging, BEFORE the terminal row
    dispatch_b = new_dispatch_id()
    _append_spawned_row(
        runs_dir, "run-1", task_id, attempt=1, dispatch_id=dispatch_b
    )
    session_b = t24_session_key(task_id, dispatch_b, 1)
    _persist_pre_spawn_provenance(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        authoritative_absent=True,
        authoritative_stat=None,
        attempt=1,
        dispatch_id=dispatch_b,
        requested_model=K3_MODEL_REF,
        session_key=session_b,
    )
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=task_id,
        outcome=_k3_outcome(),
        attempt=1,
        dispatch_id=dispatch_b,
    )
    _write_valid_staging(research_dir)

    record_b = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    # reconciled with B/a1 identity: K3 clean attempt, promoted as such
    assert record_b.status is DelegationStatus.COMPLETED_VALID
    assert record_b.effective_model == K3_MODEL_REF
    assert record_b.fallback_used is False
    assert record_b.fallback_layer is FallbackLayer.NONE
    assert record_b.dispatch_id == dispatch_b
    assert (research_dir / "epl-a-b.json").is_file()
    # recovery used the CURRENT occurrence's session key
    b_sidecar = json.loads(
        _scoped_sidecar(runs_dir, "run-1", task_id, dispatch_b, 1)
        .read_text(encoding="utf-8")
    )
    assert b_sidecar["session_key"] == session_b
    # both occurrences' provenance auditable, never overwritten
    a1 = _scoped_sidecar(runs_dir, "run-1", task_id, dispatch_a, 1)
    a2 = _scoped_sidecar(runs_dir, "run-1", task_id, dispatch_a, 2)
    legacy_a2 = _legacy_sidecar(runs_dir, "run-1", task_id, 2)
    b1 = _scoped_sidecar(runs_dir, "run-1", task_id, dispatch_b, 1)
    assert a1.is_file() and a2.is_file() and legacy_a2.is_file() and b1.is_file()
    payloads = {
        p: json.loads(p.read_text(encoding="utf-8"))
        for p in (a1, a2, legacy_a2, b1)
    }
    assert payloads[a1]["effective_model"] == K3_MODEL_REF
    assert (
        payloads[a2]["effective_model"] == GLM_FALLBACK_MODEL_REF
    )
    assert payloads[b1]["effective_model"] == K3_MODEL_REF
    assert payloads[b1]["session_key"] != payloads[a2].get(
        "session_key", ""
    )


def test_issue112_r2_p02_hardkill_before_provenance_fails_closed(tmp_path):
    """ChatGPT R2 P0-2 hard-kill window: the new SPAWNED intent row
    (dispatch B) is durable but the process dies BEFORE
    _persist_pre_spawn_provenance() writes B's scoped sidecar, while
    the previous occurrence's legacy sidecars still exist. Reconcile
    must NOT resurrect the stale occurrence identity — identity is
    unknown for B → fail closed (quarantine + FAILED_PROVIDER), never
    promote, never read A's sidecar."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    _leave_legacy_attempt2_history(runs_dir, "run-1", task_id)
    # also seed the legacy attempt-1 sidecar (stale K3 identity of A)
    legacy_a1 = _legacy_sidecar(runs_dir, "run-1", task_id, 1)
    legacy_a1.parent.mkdir(parents=True, exist_ok=True)
    legacy_a1.write_text(
        json.dumps(
            {
                "task_id": task_id,
                "returncode": 0,
                "effective_model": K3_MODEL_REF,
                "fallback_used": False,
                "fallback_layer": FallbackLayer.NONE.value,
                "pre_spawn_authoritative_absent": True,
                "attempt": 1,
            }
        ),
        encoding="utf-8",
    )
    # occurrence B SPAWNED row durable, killed BEFORE provenance write
    dispatch_b = new_dispatch_id()
    _append_spawned_row(
        runs_dir, "run-1", task_id, attempt=1, dispatch_id=dispatch_b
    )
    _write_valid_staging(research_dir)

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "reconciled_identity_unknown"
    assert record.output_artifact is None
    assert not (research_dir / "epl-a-b.json").is_file()
    assert record.quarantine_artifacts
    assert all(Path(p).is_file() for p in record.quarantine_artifacts)


# --- 4. session isolation across occurrences ------------------------------


def test_issue112_regression4_same_task_occurrences_get_distinct_sessions(
    tmp_path,
):
    """The stable ledger task_id stays identical, but two physical
    occurrences of delegate_t24_candidate() for that same task must
    spawn with distinct OpenClaw session identities. R2 strengthening:
    both occurrences now share ONE real lineage (same runs_dir +
    research_dir + run_id) so the sidecar/provenance overwrite hazard
    is exercised — each occurrence's attempt-1 sidecar must survive
    the later occurrence (dispatch-scoped, never overwritten)."""
    task_id = t24_task_id("run-1", "epl-a-b")
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    seen_sessions = []
    dispatch_ids = []
    for occurrence in range(2):
        spawn = _RecordingSpawn(
            [_k3_trace()], [json.dumps(_valid_research_payload("market-1"))]
        )
        delegate_t24_candidate(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=research_dir,
            runs_dir=runs_dir,
            spawn=spawn,
        )
        call = spawn.calls[0]
        assert call["task_id"] == task_id, "stable ledger task_id unchanged"
        assert call["dispatch_id"], "dispatch-id must reach the spawn"
        assert call["attempt"] == 1
        seen_sessions.append(
            t24_session_key(task_id, call["dispatch_id"], call["attempt"])
        )
        dispatch_ids.append(call["dispatch_id"])
        # candidate returns to pending between occurrences
        (research_dir / "epl-a-b.json").unlink()
    assert seen_sessions[0] != seen_sessions[1]
    assert dispatch_ids[0] != dispatch_ids[1]
    # session keys are attempt-scoped, not the bare stable task id
    for key in seen_sessions:
        assert key.startswith("agent:polymarket-specialist:")
        assert key != f"agent:polymarket-specialist:{task_id}"
        assert ":a1" in key
    # shared lineage: BOTH occurrences' attempt-1 provenance survives
    sidecars = [
        _scoped_sidecar(runs_dir, "run-1", task_id, d, 1)
        for d in dispatch_ids
    ]
    assert all(s.is_file() for s in sidecars)
    payloads = [
        json.loads(s.read_text(encoding="utf-8")) for s in sidecars
    ]
    assert payloads[0]["dispatch_id"] != payloads[1]["dispatch_id"]
    assert payloads[0]["session_key"] != payloads[1]["session_key"]


def test_issue112_spawn_specialist_cli_uses_attempt_scoped_session_key(tmp_path):
    """The real CLI adapter must pass the dispatch-scoped session key
    on the command line (not the bare stable task id)."""
    msg = tmp_path / "envelope.json"
    msg.write_text("{}", encoding="utf-8")
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "executionTrace": {
                        "winnerProvider": "kimi",
                        "winnerModel": "k3",
                        "fallbackUsed": False,
                    }
                }
            ),
            stderr="",
        )

    outcome = spawn_specialist(
        task_id="run-1-t24-epl-a-b",
        message_path=msg,
        timeout_seconds=60,
        runner=fake_run,
        dispatch_id="d0abc123",
        attempt=1,
    )
    assert outcome.returncode == 0
    key = captured["cmd"][
        captured["cmd"].index("--session-key") + 1
    ]
    assert key == "agent:polymarket-specialist:run-1-t24-epl-a-b:d0abc123:a1"


# --- 5. attempt isolation --------------------------------------------------


def test_issue112_regression5_semantic_retry_a2_never_shares_a1_session(
    tmp_path,
):
    """Invalid K3 attempt-1 → one GLM semantic retry: the retry round
    must spawn under a different session key than attempt 1."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _RecordingSpawn(
        # attempt1: valid trace, schema-INVALID payload → retry;
        # attempt2: GLM-enforced retry, valid payload
        [_k3_trace(), _glm_fallback_trace()],
        [_INVALID_RESEARCH, json.dumps(_valid_research_payload("market-1"))],
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert len(spawn.calls) == 2
    a1, a2 = spawn.calls
    task_id = a1["task_id"]
    s1 = t24_session_key(task_id, a1["dispatch_id"], a1["attempt"])
    s2 = t24_session_key(task_id, a2["dispatch_id"], a2["attempt"])
    assert s1 != s2
    assert a1["attempt"] == 1 and a2["attempt"] == 2
    assert a2["model_override"] == GLM_FALLBACK_MODEL_REF
    # same physical delegation occurrence shares the dispatch-id, but
    # the attempt suffix keeps the session identities distinct
    assert s1 == f"agent:polymarket-specialist:{task_id}:{a1['dispatch_id']}:a1"
    assert s2 == f"agent:polymarket-specialist:{task_id}:{a2['dispatch_id']}:a2"


# --- 6. per-attempt schema provenance --------------------------------------


def test_issue112_regression6_per_attempt_schema_provenance_survives(tmp_path):
    """After a K3 attempt + GLM semantic retry, BOTH attempt sidecars
    carry durable producer-contract provenance (requested model, schema
    id/version/hash, message path + sha256, actual session key) and the
    attempt-scoped message files both survive — K3/GLM schema parity is
    auditable without relying on an overwritten latest envelope."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _RecordingSpawn(
        [_k3_trace(), _glm_fallback_trace()],
        [_INVALID_RESEARCH, json.dumps(_valid_research_payload("market-1"))],
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    task_id = t24_task_id("run-1", "epl-a-b")

    descriptor = research_schema_descriptor()
    provenance = {}
    dispatch_id = spawn.calls[0]["dispatch_id"]
    for attempt, requested in ((1, K3_MODEL_REF), (2, GLM_FALLBACK_MODEL_REF)):
        sidecar = _scoped_sidecar(
            runs_dir, "run-1", task_id, dispatch_id, attempt
        )
        assert sidecar.is_file(), f"attempt {attempt} sidecar missing"
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        assert payload["requested_model"] == requested
        assert payload["output_schema_id"] == descriptor["schema_id"]
        assert payload["output_schema_version"] == descriptor["schema_version"]
        assert payload["output_schema_hash"] == descriptor["schema_hash"]
        assert payload["session_key"], "actual session key must be durable"
        msg = Path(payload["message_path"])
        assert msg.is_file(), f"attempt {attempt} message file must survive"
        assert "attempt-1" in str(msg) or "attempt-2" in str(msg)
        import hashlib

        digest = hashlib.sha256(msg.read_bytes()).hexdigest()
        assert payload["message_sha256"] == digest
        provenance[attempt] = payload

    # attempt-scoped session identities are recorded and distinct
    assert (
        provenance[1]["session_key"] != provenance[2]["session_key"]
    )
    # K3/GLM parity: identical schema identity across both attempts
    assert (
        provenance[1]["output_schema_id"]
        == provenance[2]["output_schema_id"]
        == descriptor["schema_id"]
    )
    assert (
        provenance[1]["output_schema_hash"]
        == provenance[2]["output_schema_hash"]
        == descriptor["schema_hash"]
    )
    # dispatch-id persisted BEFORE spawn (durable in both sidecars)
    assert provenance[1]["dispatch_id"]
    assert provenance[1]["dispatch_id"] == provenance[2]["dispatch_id"]


# --- P0-B matrix edge: untrusted identities still fail closed --------------


def test_issue112_unknown_effective_model_fails_closed(tmp_path):
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _RecordingSpawn(
        [
            {
                "effective_model": "other/model",
                "fallback_used": False,
                "fallback_layer": FallbackLayer.NONE,
                "fallback_reason": None,
            }
        ],
        [json.dumps(_valid_research_payload("market-1"))],
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        spawn=spawn,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_identity_untrusted"
    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=runs_dir,
        research_dir=research_dir,
    )
