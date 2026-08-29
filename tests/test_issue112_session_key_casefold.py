"""Issue #112 (ChatGPT triage comment 5454420399): deterministic
case-fold session-index lookup in ``resolve_session_file()``.

Production shape (run 20260828T144244Z): the runner requests the
dispatch-scoped session key with the run/task id's original case
(``...20260828T144244Z-t24-m001:<hex>:a1``) while the OpenClaw
sessions.json index stores the same key's task segment lowercased
(``...20260828t144244z...``). The exact lookup missed, so 8/8 batches
with COMPLETE K3→quota→GLM event chains failed closed on
``spawn_model_route_mismatch``.

Approved narrow fix: case-folding is allowed ONLY at the session-index
lookup boundary. Exact lookup first; on an exact miss, accept a UNIQUE
``casefold()`` match; zero or multiple case-fold matches, or any
sessionId binding mismatch, still fail closed. Session ids are never
case-folded.

Required regressions (triage §Required regressions):
1. production-shaped key: requested ``...T...``, indexed ``...t...`` →
   proven ``native_provider/quota`` + ordinary validate/promote.
2. exact match still wins over a case-fold variant.
3. exact miss + two index keys differing only by case → fail closed.
4. case-fold match but indexed sessionId != in-file session id →
   fail closed.
5. near-match (different dispatch_id / attempt / task suffix) →
   fail closed.
"""

import json

from trader.delegation import DelegationStatus, FallbackLayer, FallbackReason
from trader.k3_dispatch import (
    GLM_FALLBACK_MODEL_REF,
    SPAWN_SIDECAR_DIRNAME,
    t24_session_key,
)
from test_k3_dispatch import _valid_research_payload
from test_issue112_route_normalization import (
    _SessionEvidenceSpawn,
    _delegate,
    _glm_no_fallback_trace,
    _session_events,
)


def _run_id() -> str:
    """Production-shaped run id preserving the ``T``/``Z`` case."""
    return "20260828T144244Z"


def _production_spawn(tmp_path, **kwargs):
    kwargs.setdefault(
        "events", _session_events(session_id="sess-casefold-uuid-1")
    )
    kwargs.setdefault(
        "payloads", [json.dumps(_valid_research_payload("market-1"))]
    )
    kwargs.setdefault("traces", [_glm_no_fallback_trace()])
    return _SessionEvidenceSpawn(sessions_root=tmp_path / "sessions", **kwargs)


def _sidecar_proof(runs_dir, record, dispatch_id):
    sidecar = (
        runs_dir / record.run_id / SPAWN_SIDECAR_DIRNAME
        / f"{record.task_id}.{dispatch_id}.attempt1.json"
    )
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    return payload["native_fallback_proof"]


# --- 1. production-shaped key: indexed lowercase, requested uppercase ----


def test_casefold_reg1_production_key_proves_and_promotes(tmp_path):
    """Requested key ``...20260828T144244Z-t24-...``, index stores the
    same key lowercased; the session has the full K3→quota→GLM chain →
    proven native_provider/quota and ordinary validate/promote."""
    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    spawn = _production_spawn(
        tmp_path, index_key_transform=str.lower
    )
    record = _delegate(
        tmp_path,
        spawn,
        run_id=_run_id(),
        research_dir=research_dir,
        runs_dir=runs_dir,
        sessions_root=tmp_path / "sessions",
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    assert record.fallback_used is True
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    assert record.fallback_reason is FallbackReason.QUOTA
    assert (research_dir / "epl-a-b.json").is_file()
    # audit: provenance keeps the runner-REQUESTED (uppercase) key and
    # records the actually-matched lowercase index key
    dispatch_id = spawn.calls[0]["dispatch_id"]
    proof = _sidecar_proof(runs_dir, record, dispatch_id)
    requested_key = t24_session_key(record.task_id, dispatch_id, 1)
    assert proof["session_key"] == requested_key
    assert "T" in proof["session_key"].split(":")[2]
    assert proof["matched_index_key"] == requested_key.lower()
    assert proof["proven"] is True


# --- 2. exact match still wins --------------------------------------------


def test_casefold_reg2_exact_match_takes_priority(tmp_path):
    """Both the exact key AND a case-fold variant exist in the index;
    the exact entry (valid chain) must be used, not the variant
    (which points at a dead session file)."""
    sessions_root = tmp_path / "sessions"
    # run id with an uppercase segment so a case-fold twin exists,
    # but the EXACT requested key is also indexed (no transform)
    spawn = _production_spawn(
        tmp_path, dead_case_variant=True
    )
    record = _delegate(
        tmp_path,
        spawn,
        run_id=_run_id(),
        runs_dir=tmp_path / "runs",
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.fallback_layer is FallbackLayer.NATIVE_PROVIDER
    dispatch_id = spawn.calls[0]["dispatch_id"]
    proof = _sidecar_proof(tmp_path / "runs", record, dispatch_id)
    assert proof["matched_index_key"] == proof["session_key"]


# --- 3. two case-only index keys → fail closed -----------------------------


def test_casefold_reg3_two_case_variants_fail_closed(tmp_path):
    """Exact miss plus TWO index keys differing only by case: the
    lookup is ambiguous → fail closed (no silent lowercase-dict
    overwrite)."""
    sessions_root = tmp_path / "sessions"
    spawn = _production_spawn(
        tmp_path, index_key_transform=str.lower, index_case_twin=True
    )
    record = _delegate(
        tmp_path,
        spawn,
        run_id=_run_id(),
        runs_dir=tmp_path / "runs",
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


# --- 4. case-fold match + sessionId binding mismatch → fail closed ---------


def test_casefold_reg4_session_id_mismatch_still_fails_closed(tmp_path):
    """Case-fold match resolves the file, but the indexed sessionId
    differs from the in-file ``type=session`` id → the strict
    index↔file binding (R4 P0-1) still fails closed. Session ids are
    never case-folded."""
    sessions_root = tmp_path / "sessions"
    spawn = _production_spawn(
        tmp_path,
        index_key_transform=str.lower,
        index_session_id="sess-stale-index-uuid",
    )
    record = _delegate(
        tmp_path,
        spawn,
        run_id=_run_id(),
        runs_dir=tmp_path / "runs",
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False


# --- 5. near-match (different dispatch/attempt/task) → fail closed ---------


def test_casefold_reg5_near_match_keys_fail_closed(tmp_path):
    """Index keys with a DIFFERENT dispatch id, attempt, or task suffix
    do NOT case-fold-match the requested key → fail closed."""
    sessions_root = tmp_path / "sessions"
    spawn = _production_spawn(
        tmp_path,
        index_key_transform=lambda key: key.replace(":a1", ":a2").lower(),
    )
    record = _delegate(
        tmp_path,
        spawn,
        runs_dir=tmp_path / "runs",
        sessions_root=sessions_root,
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "spawn_model_route_mismatch"
    assert record.fallback_used is False
