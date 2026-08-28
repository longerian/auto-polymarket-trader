"""Issue #108: delegated producer/validator API contract regression.

Triage (ChatGPT, 2026-08-27) acceptance covered here:

1. K3 structural invalid -> quarantine -> GLM valid (promote, receipt truthful)
2. K3 invalid -> GLM invalid (both attempts quarantined, no overwrite)
3. genuinely missing staging -> staging_artifact_missing (not schema)
4. valid normal path (no quarantine, receipt OK)
5. schema projection lock (envelope schema == model_json_schema(mode="validation"))
6. version guard (snapshot v1 matches current projection; historical
   snapshots never silently rewritten)
7. quarantine authority isolation (.invalid invisible to scan/receipt)
8. cleanup/reference integrity (ledger quarantine_artifact pointer never
   dangles)
9. promote OSError -> artifact_promotion_io_error, NO semantic retry
10. unexpected exception -> dispatcher_internal_error, artifact kept
"""

import json
from datetime import datetime, UTC
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.delegation import (
    DelegationStatus,
    quarantine_invalid_research,
)
from trader.k3_dispatch import (
    build_t24_envelope,
    delegate_t24_candidate,
)
from trader.models import ResearchAssessment
from trader.research_contract import (
    RESEARCH_ASSESSMENT_CONTRACT_VERSION,
    current_research_json_schema,
    research_schema_descriptor,
    research_schema_hash,
    snapshot_path,
)

from test_k3_dispatch import (
    _WritingSpawn,
    _candidate,
    _k3_trace,
    _valid_research_payload,
)

FIXTURE = (
    Path(__file__).parent / "fixtures" / "issue108" / "m013-invalid-research.json"
)


def _m013_payload() -> str:
    """The REAL production failure artifact (5752 bytes, 18 pydantic
    errors) extracted from the 2026-08-27 m013 session log."""
    return FIXTURE.read_text(encoding="utf-8")


# --- 5. schema projection lock -------------------------------------------


def test_issue108_envelope_schema_matches_validation_projection(
    tmp_path: Path,
) -> None:
    task_id, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    assert task_id
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["output_schema_id"] == "research-assessment"
    assert envelope["output_schema_version"] == (
        RESEARCH_ASSESSMENT_CONTRACT_VERSION
    )
    assert envelope["output_schema_hash"] == research_schema_hash()
    assert envelope["output_schema"] == current_research_json_schema()
    serialized = json.dumps(envelope["output_schema"])
    assert "$ref" not in serialized and "$defs" not in serialized
    # exact enum strings — the trap behind all 18 real violations
    props = envelope["output_schema"]["properties"]
    assert props["confidence"]["enum"] == ["low", "medium", "high"]
    assert props["ranking"]["type"] == "array"
    assert props["researched_at"]["format"] == "date-time"


# --- 6. version guard -----------------------------------------------------


def test_issue108_snapshot_matches_current_projection() -> None:
    """CI guard: ResearchAssessment shape drift without updating the
    generated snapshot must fail. The snapshot is a derivative — update
    it explicitly for compatible changes; bump the contract version for
    breaking ones (v1 never silently rewritten)."""
    snapshot = snapshot_path()
    assert snapshot.is_file(), (
        f"missing generated snapshot {snapshot}; regenerate explicitly"
    )
    on_disk = json.loads(snapshot.read_text(encoding="utf-8"))
    assert on_disk["schema_hash"] == research_schema_hash()
    assert on_disk["json_schema"] == current_research_json_schema()


def test_issue08_descriptor_deterministic() -> None:
    d1, d2 = research_schema_descriptor(), research_schema_descriptor()
    assert d1 == d2
    assert d1["schema_hash"] == research_schema_hash()


# --- quarantine unit behavior ---------------------------------------------


def test_issue108_quarantine_moves_preserves_bytes_and_meta(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "research" / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    original = _m013_payload()
    staging.write_text(original, encoding="utf-8")

    destination = quarantine_invalid_research(
        staging,
        task_id="run-1-t24-epl-a-b",
        attempt=1,
        effective_model="kimi/k3",
        error_class="schema_invalid",
        validation_errors=("18 validation errors for ResearchAssessment",),
        schema_version=1,
        schema_hash=research_schema_hash(),
    )
    assert destination is not None
    assert not staging.exists()
    assert destination.parent.name == "run-1-t24-epl-a-b"
    assert destination.name == "attempt-1.json"
    assert destination.read_text(encoding="utf-8") == original

    meta = json.loads(
        (destination.parent / "attempt-1.meta.json").read_text(
            encoding="utf-8"
        )
    )
    assert meta["task_id"] == "run-1-t24-epl-a-b"
    assert meta["attempt"] == 1
    assert meta["effective_model"] == "kimi/k3"
    assert meta["error_class"] == "schema_invalid"
    assert meta["issue"] == 108
    assert meta["sha256"]


def test_issue108_quarantine_missing_file_returns_none(tmp_path) -> None:
    result = quarantine_invalid_research(
        tmp_path / "research" / ".staging" / "absent.json",
        task_id="t",
        attempt=1,
        effective_model="",
        error_class="staging_artifact_missing",
    )
    assert result is None


# --- 1. K3 invalid -> GLM valid -------------------------------------------


def test_issue108_k3_invalid_glm_valid_promotes(tmp_path: Path) -> None:
    """K3 attempt-1 invalid bytes survive in quarantine; the GLM
    semantic retry returns a valid artifact which promotes; the
    terminal receipt truthfully records the semantic retry; the K3
    file is never authoritative."""
    research_dir = tmp_path / "research"

    class _K3InvalidThenGlmValid:
        def __init__(self):
            self.calls = 0

        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            self.calls += 1
            envelope = json.loads(
                Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
            )
            out = Path(envelope["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            if self.calls == 1:
                out.write_text(_m013_payload(), encoding="utf-8")
                from test_k3_dispatch import _k3_trace

                t = _k3_trace()
            else:
                out.write_text(
                    json.dumps(_valid_research_payload("market-1")),
                    encoding="utf-8",
                )
                from test_k3_dispatch import _glm_fallback_trace

                t = _glm_fallback_trace()
            from types import SimpleNamespace

            return SimpleNamespace(
                returncode=0,
                effective_model=t["effective_model"],
                fallback_used=t["fallback_used"],
                fallback_layer=t["fallback_layer"],
                fallback_reason=t.get("fallback_reason"),
                raw_trace={"winnerProvider": t["effective_model"].split("/")[0]},
            )

    spawn = _K3InvalidThenGlmValid()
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
    # K3 attempt-1 invalid bytes preserved verbatim
    quarantined = (
        research_dir / ".staging" / ".invalid" / "run-1-t24-epl-a-b" / "attempt-1.json"
    )
    assert quarantined.read_text(encoding="utf-8") == _m013_payload()
    # only attempt-1 quarantined (attempt-2 promoted)
    assert not (
        quarantined.parent / "attempt-2.json"
    ).exists()


# --- 2. K3 invalid -> GLM invalid -----------------------------------------


def test_issue108_both_attempts_quarantined_no_overwrite(
    tmp_path: Path,
) -> None:
    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(_m013_payload(), _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "schema_invalid_after_retry"
    task_dir = research_dir / ".staging" / ".invalid" / "run-1-t24-epl-a-b"
    a1 = task_dir / "attempt-1.json"
    a2 = task_dir / "attempt-2.json"
    assert a1.is_file() and a2.is_file()
    assert a1.read_text(encoding="utf-8") == _m013_payload()
    m1 = json.loads((task_dir / "attempt-1.meta.json").read_text(encoding="utf-8"))
    m2 = json.loads((task_dir / "attempt-2.meta.json").read_text(encoding="utf-8"))
    assert m1["effective_model"] == "kimi/k3"
    assert m2["effective_model"] == "zai/glm-5.2"
    assert m1["sha256"] == m2["sha256"]  # same payload, distinct files
    # ledger carries the durable pointer (last quarantine)
    assert record.quarantine_artifact == str(a2)
    assert not (research_dir / "epl-a-b.json").exists()


# --- 3. genuinely missing staging ----------------------------------------


def test_issue108_missing_staging_not_schema_invalid(tmp_path: Path) -> None:
    research_dir = tmp_path / "research"

    class _NoWriteSpawn:
        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            from types import SimpleNamespace
            from trader.delegation import FallbackLayer

            return SimpleNamespace(
                returncode=0,
                effective_model="kimi/k3",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace={"winnerProvider": "kimi"},
            )

    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=_NoWriteSpawn(),
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "staging_artifact_missing"
    assert record.quarantine_artifact is None
    assert not (
        research_dir / ".staging" / ".invalid"
    ).exists()


# --- 4. valid normal path -------------------------------------------------


def test_issue108_valid_path_no_quarantine(tmp_path: Path) -> None:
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
    assert record.quarantine_artifact is None
    assert (research_dir / "epl-a-b.json").is_file()
    assert not (research_dir / ".staging" / ".invalid").exists()


# --- 9. OSError during promote -------------------------------------------


def test_issue108_promote_io_error_no_semantic_retry(tmp_path, monkeypatch):
    """Validator PASSES but the atomic rename fails: error_class is the
    I/O bucket, the staged artifact is retained in place, and the GLM
    semantic retry is NOT consumed (only one spawn call happens)."""
    import trader.k3_dispatch as k3

    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    calls = {"n": 0}
    real_promote = k3.promote_valid_research

    from trader.research import load_research

    def _failing_promote(staging, final, market_id):
        calls["n"] += 1
        load_research(Path(staging), market_id)  # validator passes
        # simulate the atomic rename failing AFTER validation
        raise OSError("disk quota exceeded")

    monkeypatch.setattr(k3, "promote_valid_research", _failing_promote)
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "artifact_promotion_io_error"
    assert calls["n"] == 1  # no semantic retry consumed
    assert (research_dir / ".staging" / "epl-a-b.json").is_file()  # retained


# --- 10. unexpected exception fail closed --------------------------------


def test_issue108_internal_error_fail_closed(tmp_path, monkeypatch):
    import trader.k3_dispatch as k3

    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )

    def _buggy_promote(staging, final, market_id):
        raise RuntimeError("unexpected dispatcher bug")

    monkeypatch.setattr(k3, "promote_valid_research", _buggy_promote)
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "dispatcher_internal_error"
    assert record.validation_result is None  # not labeled a schema failure
    assert (research_dir / ".staging" / "epl-a-b.json").is_file()  # kept
    assert not (research_dir / "epl-a-b.json").exists()  # never promoted


# --- 7. quarantine authority isolation -----------------------------------


def test_issue108_quarantine_invisible_to_authority(tmp_path: Path) -> None:
    """Files under .invalid never count as authoritative outputs for
    the receipt gate (scan_batch_view only scans research_dir/*.json)."""
    research_dir = tmp_path / "research"
    task_dir = research_dir / ".staging" / ".invalid" / "t-1"
    task_dir.mkdir(parents=True)
    (task_dir / "attempt-1.json").write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    # authoritative scan must see nothing (hidden dirs are skipped by
    # design; the receipt gate resolves the authoritative path only)
    from trader.k3_dispatch import candidate_has_valid_delegation_receipt

    assert not candidate_has_valid_delegation_receipt(
        run_id="run-1",
        candidate_key="epl-a-b",
        runs_dir=tmp_path / "runs",
        research_dir=research_dir,
    )
    assert not (research_dir / "epl-a-b.json").exists()


# --- R1 P0-1: producer contract must predict runtime acceptance -------


def test_issue108_r1_schema_projects_runtime_constraints() -> None:
    """The canonical schema-valid-but-runtime-invalid traps from R1:
    duplicate ranking and empty evidence must be rejected by the
    machine-readable contract itself (manual constraint check — no
    jsonschema dependency, scope stays minimal)."""
    schema = current_research_json_schema()
    assert schema["properties"]["ranking"]["uniqueItems"] is True
    assert schema["properties"]["evidence"]["minItems"] == 1

    def _passes_projection(payload: dict) -> bool:
        # minimal structural check mirroring the projection constraints
        from trader.models import ResearchAssessment

        ranking = payload.get("ranking")
        if not (
            isinstance(ranking, list)
            and len(ranking) == 3
            and len(set(ranking)) == 3
        ):
            return False
        evidence = payload.get("evidence")
        if not isinstance(evidence, list) or len(evidence) < 1:
            return False
        # full model-level shape check (the projection's basis)
        try:
            ResearchAssessment.model_validate(payload)
        except Exception:
            return False
        return True

    base = json.loads(FIXTURE.read_text(encoding="utf-8"))
    ok = json.loads(json.dumps(_valid_research_payload("market-1")))
    dup_ranking = dict(ok, ranking=["home", "home", "draw"])
    no_evidence = dict(ok, evidence=[])
    assert _passes_projection(ok)
    assert not _passes_projection(dup_ranking)
    assert not _passes_projection(no_evidence)
    assert not _passes_projection(base)  # the real m013 artifact


def test_issue108_r1_envelope_carries_expected_market_id(tmp_path) -> None:
    task_id, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(market_id="market-42"),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["output_constraints"]["expected_market_id"] == "market-42"


# --- R1 P0-3: quarantine is append-only across occurrences -------------


def test_issue108_r1_quarantine_append_only_across_occurrences(
    tmp_path: Path,
) -> None:
    """Same task/attempt recurring across scans with DIFFERENT bytes:
    every occurrence must survive (no overwrite)."""
    staging = tmp_path / "research" / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    first = json.dumps({"occurrence": 1})
    second = json.dumps({"occurrence": 2, "note": "different bytes"})
    staging.write_text(first, encoding="utf-8")
    q1 = quarantine_invalid_research(
        staging, task_id="t-1", attempt=1, effective_model="kimi/k3",
        error_class="schema_invalid",
    )
    staging.write_text(second, encoding="utf-8")
    q2 = quarantine_invalid_research(
        staging, task_id="t-1", attempt=1, effective_model="kimi/k3",
        error_class="schema_invalid",
    )
    assert q1 != q2
    assert q1.read_text(encoding="utf-8") == first
    assert q2.read_text(encoding="utf-8") == second
    assert q2.name == "attempt-1.r2.json"


# --- R1 P0-4: every quarantined attempt durably referenced --------------


def test_issue108_r1_all_quarantines_referenced_by_ledger(
    tmp_path: Path,
) -> None:
    from trader.delegation import default_ledger_path, parse_ledger

    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(_m013_payload(), _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    # reference completeness: both attempts durably reachable
    assert record.quarantine_artifacts and len(record.quarantine_artifacts) == 2
    quarantine_dir = research_dir / ".staging" / ".invalid"
    referenced = set()
    ledger = default_ledger_path(tmp_path / "runs", "run-1")
    for row in parse_ledger(ledger):
        referenced.update(row.quarantine_artifacts)
    on_disk = {
        str(p)
        for p in quarantine_dir.rglob("*.json")
        if not p.name.endswith(".meta.json")
    }
    assert on_disk == referenced  # no orphans, no dangling references
    assert all(Path(p).is_file() for p in referenced)


# --- R1 P0-2: reconcile paths never unlink evidence ---------------------


def test_issue108_r1_reconcile_invalid_staging_quarantines(tmp_path) -> None:
    """Crash with a schema-invalid staged artifact + trusted identity:
    reconcile must quarantine (not unlink) and classify truthfully."""
    from trader.delegation import append_delegation_record, default_ledger_path
    from trader.k3_dispatch import (
        _merge_execution_identity,
        _persist_pre_spawn_provenance,
        reconcile_terminal_accounting,
        t24_task_id,
    )
    from test_k3_dispatch import _spawned_row

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    append_delegation_record(
        _spawned_row(task_id, "2026-08-25T00:00:00+00:00"),
        default_ledger_path(runs_dir, "run-1"),
    )
    _persist_pre_spawn_provenance(
        runs_dir=runs_dir, run_id="run-1", task_id=task_id,
        authoritative_absent=True, authoritative_stat=None, attempt=1,
    )
    _merge_execution_identity(
        runs_dir=runs_dir, run_id="run-1", task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0, effective_model="kimi/k3", fallback_used=False,
            fallback_layer="none", fallback_reason=None, raw_trace={},
        ),
        attempt=1,
    )
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.error_class == "reconciled_schema_invalid"
    assert not staging.exists()  # moved, not unlinked
    quarantined = [
        p
        for p in (research_dir / ".staging" / ".invalid").rglob("attempt-*.json")
        if not p.name.endswith(".meta.json")
    ]
    assert len(quarantined) == 1
    assert quarantined[0].read_text(encoding="utf-8") == _m013_payload()
    assert str(quarantined[0]) in record.quarantine_artifacts


def test_issue108_r1_reconcile_identity_unknown_keeps_evidence(
    tmp_path,
) -> None:
    """Staging output + missing execution identity: quarantined for
    audit, never unlinked (R1 P0-2 fourth bullet)."""
    from trader.delegation import append_delegation_record, default_ledger_path
    from trader.k3_dispatch import (
        reconcile_terminal_accounting,
        t24_task_id,
    )
    from test_k3_dispatch import _spawned_row

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    append_delegation_record(
        _spawned_row(task_id, "2026-08-25T00:00:00+00:00"),
        default_ledger_path(runs_dir, "run-1"),
    )
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.error_class == "reconciled_identity_unknown"
    assert not staging.exists()
    quarantined = [
        p
        for p in (research_dir / ".staging" / ".invalid").rglob("attempt-*.json")
        if not p.name.endswith(".meta.json")
    ]
    assert len(quarantined) == 1
    assert str(quarantined[0]) in record.quarantine_artifacts


# --- R1 P0-5: read-side OSError never counts as semantic invalid -------


def test_issue108_r1_read_io_error_not_semantic_invalid(
    tmp_path, monkeypatch
) -> None:
    import trader.k3_dispatch as k3
    from trader.research import ResearchError

    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    calls = {"n": 0}

    def _raising_promote(staging, final, market_id):
        calls["n"] += 1
        err = ResearchError("read error")
        err.__cause__ = OSError("permission denied")
        raise err

    monkeypatch.setattr(k3, "promote_valid_research", _raising_promote)
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.error_class == "artifact_read_io_error"
    assert calls["n"] == 1  # no semantic retry consumed
    assert (research_dir / ".staging" / "epl-a-b.json").is_file()  # kept
    assert record.quarantine_artifacts == []  # never quarantined as invalid


# --- R1 P1: snapshot registry immutability ------------------------------


def test_issue108_r1_snapshot_registry_immutable() -> None:
    """Every retained snapshot must match its registered hash forever;
    the CURRENT projection must match the current registered version."""
    from trader.research_contract import (
        RESEARCH_ASSESSMENT_CONTRACT_VERSION,
        RESEARCH_SNAPSHOT_HASHES,
        snapshot_path,
    )

    snapshot_dir = snapshot_path().parent
    files = sorted(snapshot_dir.glob("v*.json"))
    assert {f.stem.lstrip("v") for f in files} == {
        str(v) for v in RESEARCH_SNAPSHOT_HASHES
    }
    import hashlib

    for f in files:
        version = int(f.stem.lstrip("v"))
        data = json.loads(f.read_text(encoding="utf-8"))
        assert data["schema_hash"] == RESEARCH_SNAPSHOT_HASHES[version]
        canonical = json.dumps(
            data["json_schema"], sort_keys=True, separators=(",", ":"),
            ensure_ascii=False,
        )
        assert (
            "sha256:"
            + hashlib.sha256(canonical.encode()).hexdigest()
        ) == RESEARCH_SNAPSHOT_HASHES[version]
    current = RESEARCH_SNAPSHOT_HASHES[RESEARCH_ASSESSMENT_CONTRACT_VERSION]
    assert current == research_schema_hash()


# --- R5 (ChatGPT R2 review 5046732233) crash/provenance regressions ------


def _retry_spawned_row(task_id: str, started_at: str):
    from trader.delegation import FallbackReason, FallbackLayer
    from test_k3_dispatch import _spawned_row

    return _spawned_row(
        task_id,
        started_at,
        effective_model="zai/glm-4.6",
        fallback_used=True,
        fallback_layer=FallbackLayer.SEMANTIC_RETRY,
        fallback_reason=FallbackReason.INVALID_ARTIFACT,
        validation_result="invalid",
    )


def test_issue108_r5_untrusted_identity_with_staging_no_crash(
    tmp_path,
) -> None:
    """R5 P0-1 regression: identity PRESENT but untrusted (retry round
    executed by non-GLM model) + staging exists. The old code passed
    `effective or ""` in the early-return branch where `effective` was
    never assigned -> UnboundLocalError. Reconcile must quarantine +
    record a terminal failure, never raise."""
    from trader.delegation import append_delegation_record, default_ledger_path
    from trader.k3_dispatch import (
        _merge_execution_identity,
        reconcile_terminal_accounting,
        t24_task_id,
    )

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    ledger = default_ledger_path(runs_dir, "run-1")
    append_delegation_record(
        _retry_spawned_row(task_id, "2026-08-25T00:00:00+00:00"), ledger
    )
    # attempt-2 identity sidecar exists but records a K3 (non-GLM)
    # trace: retry round routing violation -> untrusted identity
    _merge_execution_identity(
        runs_dir=runs_dir, run_id="run-1", task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0, effective_model="kimi/k3", fallback_used=False,
            fallback_layer="none", fallback_reason=None, raw_trace={},
        ),
        attempt=2,
    )
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record is not None
    assert record.status is DelegationStatus.FAILED_PROVIDER
    assert record.error_class == "semantic_retry_model_violation"
    assert not staging.exists()
    assert record.quarantine_artifacts  # quarantined, durably referenced
    assert all(Path(p).is_file() for p in record.quarantine_artifacts)


def test_issue108_r5_quarantine_sidecars_append_only_paired(
    tmp_path: Path,
) -> None:
    """R5 P0-2 regression: a second occurrence must keep BOTH artifacts
    AND BOTH paired sidecars (old code overwrote attempt-N.meta.json);
    each sidecar's sha256 must match its paired artifact bytes."""
    import hashlib

    staging = tmp_path / "research" / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    first = json.dumps({"occurrence": 1})
    second = json.dumps({"occurrence": 2})
    staging.write_text(first, encoding="utf-8")
    q1 = quarantine_invalid_research(
        staging, task_id="t-1", attempt=1, effective_model="kimi/k3",
        error_class="schema_invalid",
    )
    staging.write_text(second, encoding="utf-8")
    q2 = quarantine_invalid_research(
        staging, task_id="t-1", attempt=1, effective_model="kimi/k3",
        error_class="schema_invalid",
    )
    task_dir = q1.parent
    expected = {
        "attempt-1.json",
        "attempt-1.meta.json",
        "attempt-1.r2.json",
        "attempt-1.r2.meta.json",
    }
    assert {p.name for p in task_dir.iterdir() if p.is_file()} == expected
    for artifact in (q1, q2):
        sidecar = artifact.with_suffix(".meta.json")
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
        assert meta["sha256"] == hashlib.sha256(
            artifact.read_bytes()
        ).hexdigest()


def test_issue108_r5_quarantine_reference_survives_parent_crash(
    tmp_path,
) -> None:
    """R5 P0-3 crash regression: K3 invalid artifact quarantined, then
    the parent dies BEFORE any terminal ledger row. reconcile must
    re-project the durable quarantine event log into the terminal row's
    accounting references."""
    from trader.delegation import append_delegation_record, default_ledger_path
    from trader.k3_dispatch import reconcile_terminal_accounting, t24_task_id
    from test_k3_dispatch import _spawned_row

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    # simulate the live dispatch loop up to (and including) the
    # quarantine move, then a hard kill — no terminal row is written
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")
    quarantined = quarantine_invalid_research(
        staging, task_id=task_id, attempt=1, effective_model="kimi/k3",
        error_class="schema_invalid",
    )
    assert quarantined is not None and quarantined.is_file()
    # only the durable SPAWNED row survives the crash
    append_delegation_record(
        _spawned_row(task_id, "2026-08-25T00:00:00+00:00"),
        default_ledger_path(runs_dir, "run-1"),
    )

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record is not None
    assert str(quarantined) in record.quarantine_artifacts
    assert record.quarantine_artifact == str(quarantined)


def test_issue108_r6_quarantine_reference_survives_crash_between_move_and_event(
    tmp_path,
) -> None:
    """R3-review P0-1 crash regression: a hard kill between the
    staging.replace(destination) rename and the meta sidecar /
    _append_quarantine_event writes leaves NO event-log reference — the
    artifact is on disk but nothing durable points at it. The task-id
    quarantine namespace itself must be durable truth: reconcile must
    re-discover the moved artifact from the directory and record it in
    the terminal row's accounting references."""
    from trader.delegation import (
        INVALID_QUARANTINE_DIRNAME,
        append_delegation_record,
        collect_quarantine_artifacts,
        default_ledger_path,
    )
    from trader.k3_dispatch import reconcile_terminal_accounting, t24_task_id
    from test_k3_dispatch import _spawned_row

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")
    # crash simulation: ONLY the artifact rename happened — no meta
    # sidecar, no quarantine-events.jsonl line
    task_dir = staging.parent / INVALID_QUARANTINE_DIRNAME / task_id
    task_dir.mkdir(parents=True)
    destination = task_dir / "attempt-1.json"
    staging.replace(destination)
    # the task-id namespace alone must make the artifact discoverable
    assert collect_quarantine_artifacts(staging, task_id) == [str(destination)]
    # only the durable SPAWNED row survives the crash
    append_delegation_record(
        _spawned_row(task_id, "2026-08-28T00:00:00+00:00"),
        default_ledger_path(runs_dir, "run-1"),
    )

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record is not None
    assert str(destination) in record.quarantine_artifacts
    assert record.quarantine_artifact == str(destination)
    assert destination.is_file()
    # the orphaned artifact got a backfilled minimal sidecar — never
    # a metadata-less orphan
    sidecar = destination.with_suffix(".meta.json")
    assert sidecar.is_file()
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    assert meta["task_id"] == task_id
    assert meta["error_class"] == "recovered_quarantine_missing_metadata"


def test_issue108_r6_quarantine_event_write_failure_fails_closed(
    tmp_path, monkeypatch
) -> None:
    """R3-review P0-1: after the artifact is ALREADY moved, a
    sidecar/event persistence failure must fail closed — the function
    must NOT raise (the live dispatch loop calls it inside an
    ``except ResearchError`` handler where an escaping exception would
    launder the real error class), the bytes stay quarantined, and the
    task-dir namespace keeps the reference discoverable."""
    import trader.delegation as delegation_mod

    staging = tmp_path / "research" / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")

    def _boom(root, event):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(delegation_mod, "_append_quarantine_event", _boom)
    destination = quarantine_invalid_research(
        staging, task_id="t-1", attempt=1, effective_model="kimi/k3",
        error_class="schema_invalid",
    )
    assert destination is not None and destination.is_file()
    assert not staging.exists()
    # durable reference still discoverable from the task-id namespace
    assert delegation_mod.collect_quarantine_artifacts(staging, "t-1") == [
        str(destination)
    ]


def test_issue108_r5_reconcile_quarantine_carries_parsed_attempt(
    tmp_path,
) -> None:
    """R5 P0-4 regression: durable semantic-retry SPAWNED row + trusted
    attempt-2 GLM identity + invalid staging. Reconcile must name and
    account the quarantine as attempt=2 / effective model GLM (the
    in-flight artifact's provenance), not a hardcoded attempt 1."""
    from trader.delegation import (
        GLM_FALLBACK_MODEL_REF,
        append_delegation_record,
        default_ledger_path,
    )
    from trader.k3_dispatch import (
        _merge_execution_identity,
        reconcile_terminal_accounting,
        t24_task_id,
    )

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    task_id = t24_task_id("run-1", "epl-a-b")
    append_delegation_record(
        _retry_spawned_row(task_id, "2026-08-25T00:00:00+00:00"),
        default_ledger_path(runs_dir, "run-1"),
    )
    _merge_execution_identity(
        runs_dir=runs_dir, run_id="run-1", task_id=task_id,
        outcome=SimpleNamespace(
            returncode=0, effective_model=GLM_FALLBACK_MODEL_REF,
            fallback_used=True, fallback_layer="semantic_retry",
            fallback_reason=None, raw_trace={},
        ),
        attempt=2,
    )
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    staging.write_text(_m013_payload(), encoding="utf-8")

    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=runs_dir,
    )
    assert record.error_class == "reconciled_schema_invalid"
    assert record.effective_model == GLM_FALLBACK_MODEL_REF
    quarantine_dir = research_dir / ".staging" / ".invalid" / task_id
    assert (quarantine_dir / "attempt-2.json").is_file()
    meta = json.loads(
        (quarantine_dir / "attempt-2.meta.json").read_text(encoding="utf-8")
    )
    assert meta["attempt"] == 2
    assert meta["effective_model"] == GLM_FALLBACK_MODEL_REF
    assert str(quarantine_dir / "attempt-2.json") in record.quarantine_artifacts
