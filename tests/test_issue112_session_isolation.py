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

from trader.delegation import (
    DelegationStatus,
    FallbackLayer,
    default_ledger_path,
    parse_ledger,
)
from trader.k3_dispatch import (
    GLM_FALLBACK_MODEL_REF,
    K3_MODEL_REF,
    SPAWN_SIDECAR_DIRNAME,
    candidate_has_valid_delegation_receipt,
    delegate_t24_candidate,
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


# --- 4. session isolation across occurrences ------------------------------


def test_issue112_regression4_same_task_occurrences_get_distinct_sessions(
    tmp_path,
):
    """The stable ledger task_id stays identical, but two physical
    occurrences of delegate_t24_candidate() for that same task must
    spawn with distinct OpenClaw session identities."""
    task_id = t24_task_id("run-1", "epl-a-b")
    seen_sessions = []
    for occurrence in range(2):
        # fresh state per occurrence (a later batch re-dispatches)
        base = tmp_path / f"occ{occurrence}"
        spawn = _RecordingSpawn(
            [_k3_trace()], [json.dumps(_valid_research_payload("market-1"))]
        )
        delegate_t24_candidate(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=base / "research",
            runs_dir=base / "runs",
            spawn=spawn,
        )
        call = spawn.calls[0]
        assert call["task_id"] == task_id, "stable ledger task_id unchanged"
        assert call["dispatch_id"], "dispatch-id must reach the spawn"
        assert call["attempt"] == 1
        seen_sessions.append(
            t24_session_key(task_id, call["dispatch_id"], call["attempt"])
        )
    assert seen_sessions[0] != seen_sessions[1]
    # session keys are attempt-scoped, not the bare stable task id
    for key in seen_sessions:
        assert key.startswith("agent:polymarket-specialist:")
        assert key != f"agent:polymarket-specialist:{task_id}"
        assert ":a1" in key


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
    for attempt, requested in ((1, K3_MODEL_REF), (2, GLM_FALLBACK_MODEL_REF)):
        sidecar = _sidecar(runs_dir, "run-1", task_id, attempt)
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
