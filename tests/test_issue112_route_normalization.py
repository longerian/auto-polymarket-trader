"""Issue #112 R3 (ChatGPT triage comment 5452419542): proven mid-session
native fallback normalization — runner-side Option B.

Production incident fixture (session b67a1257-199a-410a-9890-2b3519d76ef0):
a fresh dispatch-scoped specialist session starts on kimi/k3, K3 hits a
structured weekly-quota permission_error, the OpenClaw gateway continues
the SAME session on zai/glm-5.2 which produces the final answer, while
the top-level trace still reports fallbackUsed=false (mid-session
failover is invisible to that flag).

Required regression set (triage §Required regressions):

1. exact production fixture: K3 start → structured quota error → GLM
   switch → final GLM + fallbackUsed=false; runner normalizes to
   truthful native_provider/quota, validates, promotes.
2. GLM final + fallbackUsed=false but no K3-start event → still
   spawn_model_route_mismatch fail-closed.
3. K3 start + error but no sanctioned GLM switch → fail closed.
4. K3 start in one session, GLM result bound to another session/key →
   fail closed (cross-session/unbound evidence).
5. Unsanctioned intermediate/final model in the route → fail closed.
6. Proven native fallback + schema-invalid artifact → ordinary
   invalid-artifact handling; validator never bypassed.
7. Crash/reconcile consumes the SAME normalized durable identity
   (7a) and can re-derive it from the same session evidence (7b),
   never re-interpreting raw fallbackUsed=false on its own.
8. No secrets/model message content copied into ledger/sidecar; only
   bounded routing metadata + proof hash.
"""

import json
from pathlib import Path
from types import SimpleNamespace

from trader.delegation import (
    DelegationStatus,
    FallbackLayer,
    FallbackReason,
    default_ledger_path,
    parse_ledger,
)
from trader.k3_dispatch import (
    GLM_FALLBACK_MODEL_REF,
    K3_MODEL_REF,
    SPAWN_SIDECAR_DIRNAME,
    _merge_execution_identity,
    _persist_pre_spawn_provenance,
    delegate_t24_candidate,
    reconcile_terminal_accounting,
    spawn_specialist,
    t24_session_key,
    t24_task_id,
)
from trader.k3_route_proof import classify_provider_error
from trader.delegation import DelegationRecord, append_delegation_record, utc_now_iso
from test_k3_dispatch import _candidate, _valid_research_payload

#: distinctive sentinel that mimics provider-error message content and
#: model message content — must NEVER be copied into ledger/sidecar.
SECRET_ERROR_TEXT = "SECRET-QUOTA-MESSAGE weekly (7-day) usage limit reached"

_QUOTA_ERROR_JSON = json.dumps(
    {"error": {"type": "permission_error", "message": SECRET_ERROR_TEXT}}
)


def _glm_no_fallback_trace():
    return {
        "effective_model": GLM_FALLBACK_MODEL_REF,
        "fallback_used": False,
        "fallback_layer": FallbackLayer.NONE,
        "fallback_reason": None,
    }


def _session_events(
    *,
    session_id: str = "sess-fixture-uuid-1",
    error_json: str | None = None,
    k3_start: bool = True,
    k3_error: bool = True,
    glm_switch: bool = True,
    glm_final: bool = True,
    unsanctioned_model: bool = False,
    final_on_k3: bool = False,
) -> list[dict]:
    """Session event stream replicating the production shapes:
    type=session / model_change / message (assistant provider/model/
    stopReason/errorMessage) / custom model-snapshot (provider/modelId).
    """
    events: list[dict] = [
        {"type": "session", "version": "3", "id": session_id}
    ]
    if k3_start:
        events.append(
            {"type": "model_change", "provider": "kimi", "modelId": "k3"}
        )
    if k3_error:
        events.append(
            {
                "type": "message",
                "id": "m-k3-err",
                "message": {
                    "role": "assistant",
                    "provider": "kimi",
                    "model": "k3",
                    "stopReason": "error",
                    "errorMessage": error_json or _QUOTA_ERROR_JSON,
                },
            }
        )
    if unsanctioned_model:
        events.append(
            {"type": "model_change", "provider": "openai", "modelId": "gpt-5"}
        )
    if glm_switch:
        events.append(
            {
                "type": "custom",
                "customType": "model-snapshot",
                "data": {"provider": "zai", "modelId": "glm-5.2"},
            }
        )
    if final_on_k3:
        events.append(
            {
                "type": "message",
                "id": "m-k3-final",
                "message": {
                    "role": "assistant",
                    "provider": "kimi",
                    "model": "k3",
                    "stopReason": "stop",
                },
            }
        )
    elif glm_final:
        events.append(
            {
                "type": "message",
                "id": "m-glm-final",
                "message": {
                    "role": "assistant",
                    "provider": "zai",
                    "model": "glm-5.2",
                    "stopReason": "stop",
                },
            }
        )
    return events


class _SessionEvidenceSpawn:
    """Spawn stub that (like production OpenClaw) writes the specialist
    session event stream + session-key index during the invocation, then
    writes the staged artifact and returns the top-level trace.

    ``key_suffix`` corrupts the session-key binding (regression 4)."""

    def __init__(
        self,
        *,
        events: list[dict],
        payloads: list[str | None],
        sessions_root: Path,
        traces: list[dict] | None = None,
        key_suffix: str = "",
        index_session_id: str | None = None,
        index_key_transform=None,
        index_case_twin: bool = False,
        dead_case_variant: bool = False,
    ):
        self.events = events
        self.payloads = list(payloads)
        self.sessions_root = sessions_root
        self.traces = list(traces or [])
        self.key_suffix = key_suffix
        self.index_session_id = index_session_id
        self.index_key_transform = index_key_transform
        self.index_case_twin = index_case_twin
        self.dead_case_variant = dead_case_variant
        self.calls: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        self.calls.append(
            {
                "task_id": task_id,
                "dispatch_id": kwargs.get("dispatch_id"),
                "attempt": kwargs.get("attempt"),
                "model_override": kwargs.get("model_override"),
            }
        )
        idx = len(self.calls) - 1
        attempt = int(kwargs.get("attempt") or 1)
        dispatch_id = kwargs.get("dispatch_id")
        # the session FILE id is the id inside the event stream itself
        # (type=session event); the INDEXED id defaults to the same id so
        # the fixture is internally consistent (R4 P0-1), and can be
        # deliberately mismatched via ``index_session_id`` for the
        # index↔file binding regression.
        file_session_id = next(
            (
                str(e.get("id"))
                for e in self.events
                if e.get("type") == "session" and e.get("id")
            ),
            "sess-fixture-uuid-1",
        )
        session_file = self.sessions_root / f"{file_session_id}.jsonl"
        session_file.parent.mkdir(parents=True, exist_ok=True)
        with session_file.open("w", encoding="utf-8") as fh:
            for event in self.events:
                fh.write(json.dumps(event) + "\n")
        session_key = t24_session_key(task_id, dispatch_id, attempt)
        if self.key_suffix:
            session_key = session_key + self.key_suffix
        indexed_session_id = self.index_session_id or file_session_id
        index_key = (
            self.index_key_transform(session_key)
            if self.index_key_transform
            else session_key
        )
        index_payload = {
            index_key: {
                "sessionId": indexed_session_id,
                "sessionFile": str(session_file),
            }
        }
        if self.index_case_twin and index_key.upper() != index_key:
            # a SECOND index key differing only by case → ambiguous
            index_payload[index_key.upper()] = index_payload[index_key]
        if self.dead_case_variant and index_key.lower() != index_key:
            # a case-fold twin pointing at a non-existent session file
            index_payload[index_key.lower()] = {
                "sessionId": "sess-dead",
                "sessionFile": str(self.sessions_root / "sess-dead.jsonl"),
            }
        index = self.sessions_root / "sessions.json"
        index.write_text(json.dumps(index_payload), encoding="utf-8")
        payload = self.payloads[min(idx, len(self.payloads) - 1)]
        if payload is not None:
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            out = Path(envelope["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(payload, encoding="utf-8")
        trace = self.traces[min(idx, max(len(self.traces) - 1, 0))]
        return SimpleNamespace(
            returncode=0,
            effective_model=trace["effective_model"],
            fallback_used=trace["fallback_used"],
            fallback_layer=trace["fallback_layer"],
            fallback_reason=trace.get("fallback_reason"),
        )


def _delegate(tmp_path, spawn, **kwargs):
    return delegate_t24_candidate(
        run_id=kwargs.pop("run_id", "run-1"),
        workflow_id="wf-1",
        candidate=kwargs.pop("candidate", _candidate()),
        research_dir=kwargs.pop("research_dir", tmp_path / "research"),
        runs_dir=kwargs.pop("runs_dir", tmp_path / "runs"),
        spawn=spawn,
        **kwargs,
    )


# --- error classification (deterministic mapping) -------------------------


def test_r3_classify_provider_error_deterministic_mapping():
    assert (
        classify_provider_error(
            error_type="permission_error", error_text=SECRET_ERROR_TEXT
        )
        is FallbackReason.QUOTA
    )
    assert (
        classify_provider_error(error_type="", error_text="rate limit exceeded")
        is FallbackReason.RATE_LIMIT
    )
    assert (
        classify_provider_error(error_type="", error_text="request timed out")
        is FallbackReason.TIMEOUT
    )
    assert (
        classify_provider_error(error_type="authentication_error", error_text="")
        is FallbackReason.AUTH
    )
    assert (
        classify_provider_error(error_type="weird_error", error_text="")
        is FallbackReason.PROVIDER
    )


# --- 1. exact production fixture ------------------------------------------


def test_r3_reg1_production_fixture_normalizes_and_promotes(tmp_path):
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path,
        spawn,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    # normalized to the TRUTHFUL native fallback identity
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    assert record.fallback_reason is FallbackReason.QUOTA
    assert record.attempt == 1
    # valid artifact promoted through the ordinary validation path
    assert (research_dir / "epl-a-b.json").is_file()
    # Layer A only: the Layer-B semantic retry budget is NOT consumed
    ledger = default_ledger_path(runs_dir, "run-1")
    rows = parse_ledger(ledger)
    assert not any(
        r.fallback_layer is FallbackLayer.SEMANTIC_RETRY for r in rows
    ), "proven native fallback must not consume the semantic retry budget"
    assert len(spawn.calls) == 1
    # the durable sidecar carries the normalized identity + bounded proof
    task_id = record.task_id
    sidecar = (
        runs_dir / "run-1" / SPAWN_SIDECAR_DIRNAME
        / f"{task_id}.{spawn.calls[0]['dispatch_id']}.attempt1.json"
    )
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    assert payload["fallback_used"] is True
    assert payload["fallback_layer"] == "native_provider"
    proof = payload["native_fallback_proof"]
    assert proof["proven"] is True
    assert proof["fallback_reason"] == "quota"
    assert proof["session_key"] == t24_session_key(
        task_id, spawn.calls[0]["dispatch_id"], 1
    )
    assert len(proof["session_file_sha256"]) == 64
    assert proof["error_type"] == "permission_error"


# --- 2. no K3 start --------------------------------------------------------


def test_r3_reg2_no_k3_start_still_route_mismatch(tmp_path):
    runs_dir = tmp_path / "runs"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(k3_start=False, k3_error=False),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path, spawn, runs_dir=runs_dir, sessions_root=sessions_root
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False
    assert record.output_artifact is None


# --- 3. K3 start + error, no sanctioned GLM switch -------------------------


def test_r3_reg3_k3_error_without_glm_switch_fails_closed(tmp_path):
    runs_dir = tmp_path / "runs"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(glm_switch=False, glm_final=False, final_on_k3=True),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path, spawn, runs_dir=runs_dir, sessions_root=sessions_root
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


# --- 4. cross-session / unbound evidence -----------------------------------


def test_r3_reg4_cross_session_binding_fails_closed(tmp_path):
    """The GLM-winning session is indexed under a DIFFERENT session key
    than this invocation's exact dispatch/attempt identity — unbound
    evidence must never prove the route."""
    runs_dir = tmp_path / "runs"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
        key_suffix=":other-task",
    )
    record = _delegate(
        tmp_path, spawn, runs_dir=runs_dir, sessions_root=sessions_root
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


def test_r3_reg4_missing_session_index_fails_closed(tmp_path):
    """No session index at all (unbound) → fail closed."""
    runs_dir = tmp_path / "runs"
    sessions_root = tmp_path / "sessions"  # never written

    class _PlainSpawn:
        def __init__(self):
            self.calls = []

        def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
            self.calls.append(kwargs)
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            out = Path(envelope["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(
                json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
            )
            t = _glm_no_fallback_trace()
            return SimpleNamespace(
                returncode=0,
                effective_model=t["effective_model"],
                fallback_used=t["fallback_used"],
                fallback_layer=t["fallback_layer"],
                fallback_reason=None,
            )

    spawn = _PlainSpawn()
    record = _delegate(
        tmp_path, spawn, runs_dir=runs_dir, sessions_root=sessions_root
    )
    assert record.error_class == "spawn_model_route_mismatch"


# --- 5. unsanctioned model -------------------------------------------------


def test_r3_reg5_unsanctioned_model_fails_closed(tmp_path):
    runs_dir = tmp_path / "runs"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(unsanctioned_model=True),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path, spawn, runs_dir=runs_dir, sessions_root=sessions_root
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


# --- 6. proven fallback + schema-invalid artifact ---------------------------


def test_r3_reg6_proven_fallback_schema_invalid_ordinary_path(tmp_path):
    """Proven native fallback NEVER bypasses the validator: an invalid
    artifact goes through the ordinary schema-invalid handling (quarantine
    + the normal one-shot GLM semantic retry decision)."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    sessions_root = tmp_path / "sessions"
    invalid = json.dumps({"not": "a valid research payload"})
    spawn = _SessionEvidenceSpawn(
        events=_session_events(),
        payloads=[invalid, invalid],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace(), _glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path,
        spawn,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "schema_invalid_after_retry"
    assert record.validation_result == "invalid"
    assert not (research_dir / "epl-a-b.json").is_file()
    # the ordinary invalid-artifact path ran: quarantine + retry round
    assert record.quarantine_artifacts
    assert len(spawn.calls) == 2
    assert spawn.calls[1]["model_override"] == GLM_FALLBACK_MODEL_REF


# --- 7. crash/reconcile parity ---------------------------------------------


def _crash_state(
    tmp_path,
    *,
    normalized: bool,
    sessions_root: Path | None = None,
):
    """Dangling occurrence: SPAWNED attempt-1 row + sidecar + valid
    staged artifact, as if the parent died before terminal accounting."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    run_id = "run-1"
    candidate = _candidate()
    task_id = t24_task_id(run_id, candidate.candidate_key)
    dispatch_id = "d" * 32
    ledger = default_ledger_path(runs_dir, run_id)
    append_delegation_record(
        DelegationRecord(
            task_id=task_id,
            phase="t24_research",
            subject_id=candidate.candidate_key,
            run_id=run_id,
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
            dispatch_id=dispatch_id,
            attempt=1,
            started_at=utc_now_iso(),
        ),
        ledger,
    )
    final_path = research_dir / f"{candidate.candidate_key}.json"
    staging = research_dir / ".staging" / f"{candidate.candidate_key}.json"
    from trader.delegation import research_staging_path

    staging = research_staging_path(research_dir, candidate.candidate_key)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    assert not final_path.exists()
    _persist_pre_spawn_provenance(
        runs_dir=runs_dir,
        run_id=run_id,
        task_id=task_id,
        authoritative_absent=True,
        authoritative_stat=None,
        attempt=1,
        dispatch_id=dispatch_id,
        requested_model=K3_MODEL_REF,
        session_key=t24_session_key(task_id, dispatch_id, 1),
    )
    if normalized:
        outcome = SimpleNamespace(
            returncode=0,
            effective_model=GLM_FALLBACK_MODEL_REF,
            fallback_used=True,
            fallback_layer=FallbackLayer.NATIVE_PROVIDER,
            fallback_reason=FallbackReason.QUOTA,
        )
    else:
        outcome = SimpleNamespace(
            returncode=0,
            effective_model=GLM_FALLBACK_MODEL_REF,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
        )
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id=run_id,
        task_id=task_id,
        outcome=outcome,
        attempt=1,
        dispatch_id=dispatch_id,
        route_proof=(
            {
                "proven": True,
                "fallback_layer": "native_provider",
                "fallback_reason": "quota",
                "session_key": t24_session_key(task_id, dispatch_id, 1),
                "session_file_sha256": "a" * 64,
                "error_event_id": "m-k3-err",
                "error_type": "permission_error",
            }
            if normalized
            else None
        ),
    )
    return runs_dir, research_dir, run_id, candidate, dispatch_id


def test_r3_reg7a_reconcile_consumes_normalized_durable_identity(tmp_path):
    """The sidecar already holds the NORMALIZED identity (crash after
    the normalized merge): reconcile must promote with the truthful
    native-fallback accounting — never reinterpret fallbackUsed=false
    (there is none) and never route-mismatch. No session evidence is
    even needed: the durable identity is the authority."""
    runs_dir, research_dir, run_id, candidate, _ = _crash_state(
        tmp_path, normalized=True
    )
    record = reconcile_terminal_accounting(
        run_id=run_id,
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=tmp_path / "no-sessions-here",
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    assert record.fallback_reason is FallbackReason.QUOTA
    assert (research_dir / "epl-a-b.json").is_file()


def test_r3_reg7b_reconcile_rederives_same_normalized_identity(tmp_path):
    """Crash BEFORE the normalized merge: the sidecar holds the RAW
    GLM/fallbackUsed=false identity, but the durable session evidence
    still proves the chain — reconcile re-derives the SAME normalized
    identity (same evidence, same result) and promotes truthfully."""
    sessions_root = tmp_path / "sessions"
    runs_dir, research_dir, run_id, candidate, dispatch_id = _crash_state(
        tmp_path, normalized=False, sessions_root=sessions_root
    )
    # make the durable session evidence available for re-derivation
    session_id = "sess-fixture-uuid-2"
    session_file = sessions_root / f"{session_id}.jsonl"
    session_file.parent.mkdir(parents=True, exist_ok=True)
    with session_file.open("w", encoding="utf-8") as fh:
        for event in _session_events(session_id=session_id):
            fh.write(json.dumps(event) + "\n")
    task_id = t24_task_id(run_id, candidate.candidate_key)
    session_key = t24_session_key(task_id, dispatch_id, 1)
    (sessions_root / "sessions.json").write_text(
        json.dumps(
            {session_key: {"sessionId": session_id, "sessionFile": str(session_file)}}
        ),
        encoding="utf-8",
    )
    record = reconcile_terminal_accounting(
        run_id=run_id,
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    assert record.fallback_reason is FallbackReason.QUOTA
    # the sidecar was rewritten with the normalized durable identity
    sidecar = (
        runs_dir / run_id / SPAWN_SIDECAR_DIRNAME
        / f"{task_id}.{dispatch_id}.attempt1.json"
    )
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    assert payload["fallback_used"] is True
    assert payload["fallback_layer"] == "native_provider"
    assert payload["native_fallback_proof"]["fallback_reason"] == "quota"


def test_r3_reg7c_reconcile_unprovable_still_fails_closed(tmp_path):
    """Raw fallbackUsed=false sidecar and NO provable session evidence:
    reconcile keeps the fail-closed route-mismatch accounting."""
    runs_dir, research_dir, run_id, candidate, _ = _crash_state(
        tmp_path, normalized=False
    )
    record = reconcile_terminal_accounting(
        run_id=run_id,
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=tmp_path / "empty-sessions",
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


# --- 8. no secrets / message content persisted ------------------------------


def test_r3_reg8_no_message_content_in_ledger_or_sidecar(tmp_path):
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path,
        spawn,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    ledger = default_ledger_path(runs_dir, "run-1")
    durable_blobs = [ledger.read_text(encoding="utf-8")]
    durable_blobs.extend(
        p.read_text(encoding="utf-8")
        for p in (runs_dir / "run-1" / SPAWN_SIDECAR_DIRNAME).iterdir()
    )
    for blob in durable_blobs:
        assert SECRET_ERROR_TEXT not in blob, (
            "provider error message content must never be persisted"
        )
    # the bounded proof hash IS persisted (audit reference, no content)
    sidecar_files = list((runs_dir / "run-1" / SPAWN_SIDECAR_DIRNAME).iterdir())
    assert any(
        '"native_fallback_proof"' in p.read_text(encoding="utf-8")
        for p in sidecar_files
    )


# --- 9. R4 P0-1: index sessionId ↔ file session id binding ------------------


_TIMEOUT_ERROR_JSON = json.dumps(
    {"error": {"type": "timeout_error", "message": "upstream request timed out"}}
)


def test_r4_reg9a_index_session_id_mismatch_fails_closed(tmp_path):
    """Exact dispatch key exists, index sessionId=A points at a file whose
    in-file session id=B (with an otherwise PERFECT K3→quota→GLM chain):
    a stale/inconsistent index must never prove the route — the outcome
    stays spawn_model_route_mismatch and nothing is promoted."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
        index_session_id="sess-stale-index-uuid",
    )
    record = _delegate(
        tmp_path,
        spawn,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False
    assert not (research_dir / "epl-a-b.json").is_file()


def test_r4_reg9b_conflicting_session_ids_in_file_fails_closed(tmp_path):
    """Multiple conflicting type=session ids inside the resolved stream
    are ambiguous evidence → fail closed (no promote)."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    sessions_root = tmp_path / "sessions"
    events = _session_events()
    events.append({"type": "session", "version": "3", "id": "sess-other-uuid"})
    spawn = _SessionEvidenceSpawn(
        events=events,
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path,
        spawn,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


def test_r4_reg9c_matching_index_and_file_ids_prove_route(tmp_path):
    """Consistent index sessionId == in-file session id (with an explicit
    sessionFile) proves the route — positive control for the binding."""
    runs_dir = tmp_path / "runs"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path, spawn, runs_dir=runs_dir, sessions_root=sessions_root
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER


# --- 10. R4 P1: proven K3 timeout→GLM must not be re-classified TIMED_OUT --


def test_r4_reg10_proven_k3_timeout_glm_completes_valid(tmp_path):
    """K3 starts → K3 structured timeout error → sanctioned GLM switch →
    final valid GLM artifact, top-level trace GLM + fallbackUsed=false.
    After normalization the terminal status must be COMPLETED_VALID with
    native_provider/timeout identity — NOT whole-spawn TIMED_OUT."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    sessions_root = tmp_path / "sessions"
    spawn = _SessionEvidenceSpawn(
        events=_session_events(error_json=_TIMEOUT_ERROR_JSON),
        payloads=[json.dumps(_valid_research_payload("market-1"))],
        sessions_root=sessions_root,
        traces=[_glm_no_fallback_trace()],
    )
    record = _delegate(
        tmp_path,
        spawn,
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.error_class is None
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    assert record.fallback_reason is FallbackReason.TIMEOUT
    assert (research_dir / "epl-a-b.json").is_file()
