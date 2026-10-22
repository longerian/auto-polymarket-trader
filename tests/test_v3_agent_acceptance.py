"""V3-03C2a: durable Agent acceptance and replay fencing
(trader/persistence/agent_acceptance.py, agent_receipt.py, gateway marker).

Hermetic tmp_path coverage for the Codex-approved C2a contract in
``docs/architecture/v3-03c2a-agent-acceptance-plan.md``, following its
acceptance and adversarial matrix:

1. primary/fallback, VALID/UNVALIDATED gateway successes persist
   complete exact receipts; backend self-report, bare result/bundle,
   rejected outcome, forged outcome, wrong/subclass values, mutated
   private markers, and invalid idempotency keys fail before any DB
   write;
2. every task/result/invocation/schema/output/checked-at field changes
   the semantic fingerprint while operational ``recorded_at`` and the
   idempotency key never do;
3. same key/same semantics replays the original receipt without a
   second row, same key/different semantics raises the typed
   fixed secret-safe conflict, distinct keys may store equal
   semantics, and restart replay is identical;
4. genuinely concurrent same-key/same-semantic and
   same-key/different-semantic races on separate connections — with
   the follower's ``BEGIN IMMEDIATE`` provably submitted while the
   leader still holds the write transaction — leave at most one
   insert and deterministic replay/conflict results;
5. corrupt payload fields, duplicated lookup columns, digests,
   receipt ids, JSON keys/containers/enums/integers/timestamps/
   versions (bool included) and canonical forms all fail closed
   without repair or leaked values — including parser-breaking
   recursion-depth nesting, which is the same typed corruption and
   never an untyped escape;
6. injected failure before insert, after insert before commit, at
   commit, and a real cross-connection DB lock leave no callable
   success receipt — the acceptance outcome is unknown and durable
   state is resolved by exact replay or read; a failure raised after
   the underlying commit landed returns no receipt yet leaves the
   committed row durable, with exact replay/read returning the
   original committed receipt without duplication;
   ``BaseException`` propagates after rollback, and a rollback
   attempt that itself fails never replaces the typed error or the
   propagated ``BaseException`` and never leaks rollback text;
7. no filesystem/network/subprocess/OpenClaw/V2/production-data
   access: AST/import tests prove no production consumer, the
   repository's public API is exactly ``accept`` plus the two
   non-mutating lookups, the receipt value is exported from
   ``trader.persistence`` as the read handoff, the receipt carries
   the exact integer ``receipt_schema_version`` 1, the capability is
   immutable under ordinary operations, and no receipt surface is
   named promoted or authoritative;
8. the schema generation 7 migration evidence: a genuine synthetic
   v6 store built directly from the test-owned frozen v6 schema
   fixture — the exact baseline v6 DDL copied from commit
   80647eb077da41d14ea775b48c665296980fe633, proven independent of
   the current cumulative/v7 DDL helpers by poisoning them, and never
   built by initializing v7 and deleting v7 state — with
   representative candidate, candidate-event, legacy-import, job,
   job-event and due-selection rows upgrades to v7 preserving every
   row byte-for-byte, DDL and ledger roll back together, fresh
   initialization and exact-current no-op reopen, one exact v7
   generation from a concurrent exact-v6 open, partial v7 tables
   under lower ledgers, gapped/duplicated/unknown/newer histories,
   and the older-binary v6 view all fail closed without lower
   migration or repair.

The V2-shaped, mixed-marker, foreign-application, live-V2-path and
symlink refusals remain covered green by the candidate-store suite.
The live V2 ``data/trader.db`` is never opened, moved, or written.
"""

import ast
import dataclasses
import json
import sqlite3
import threading
import traceback
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.agents import (
    AgentGateway,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    GatewayOutcome,
    GatewayReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    Usage,
    ValidationState,
)
from trader.domain import (
    CandidateState,
    CandidateTransition,
    EvidenceRef,
)
from trader.domain.candidate_events import CANDIDATE_EVENT_SCHEMA_VERSION
from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    apply_job_transition,
)
from trader.persistence import (
    V3_SCHEMA_VERSION,
    AgentAcceptanceConflict,
    AgentAcceptanceCorruption,
    AgentAcceptanceRejection,
    AgentAcceptanceStoreError,
    CandidateStore,
    job_transition_semantic_fingerprint,
    legacy_record_json,
    legacy_semantic_fingerprint,
    transition_semantic_fingerprint,
)
from trader.persistence import agent_acceptance as agent_acceptance_module
from trader.persistence import agent_receipt as agent_receipt_module
from trader.persistence import schema as schema_module
from trader.persistence.agent_acceptance import (
    _ACCEPTANCE_REPOSITORY_CAPABILITY,
    AgentAcceptanceRepository,
)
from trader.persistence.agent_receipt import (
    AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX,
    AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
    AgentAcceptanceReceipt,
    agent_acceptance_semantic_fingerprint,
    decode_agent_acceptance_receipt,
    derive_agent_acceptance_receipt_id,
    encode_agent_acceptance_payload,
)
from trader.persistence.errors import V3StoreIdentityError
from trader.persistence.job_due_selection import (
    JobDueSelectionRequest,
    encode_selection_request,
    job_due_selection_semantic_fingerprint,
)
from trader.persistence.job_events import (
    JOB_TRANSITION_EVENT_SCHEMA_VERSION,
    encode_event_payloads,
)
from trader.persistence.legacy_import import LegacyCandidateExport
from trader.persistence.serialization import (
    canonical_json,
    evidence_payload,
    format_utc,
)

# ---------------------------------------------------------------------- --
# Hermetic scene: one accepted gateway invocation over fake ports.
# ---------------------------------------------------------------------- --

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 12, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 9, 12, 8, 20, tzinfo=UTC)
FINISHED = datetime(2026, 9, 12, 8, 40, tzinfo=UTC)
# dispatch, post-return, post-schema, post-artifact-reads, post-evidence,
# post-validator clock reads.
T1 = datetime(2026, 9, 12, 8, 10, tzinfo=UTC)
T2 = datetime(2026, 9, 12, 8, 50, tzinfo=UTC)
T3 = datetime(2026, 9, 12, 8, 51, tzinfo=UTC)
T4 = datetime(2026, 9, 12, 8, 52, tzinfo=UTC)
T5 = datetime(2026, 9, 12, 8, 53, tzinfo=UTC)
T6 = datetime(2026, 9, 12, 8, 54, tzinfo=UTC)
T7 = datetime(2026, 9, 12, 8, 55, tzinfo=UTC)
CHECKED_AT = T7
MICROSECOND = timedelta(microseconds=1)
SECRET = "s3cr3t-SENTINEL-zzz"

PRIMARY = ModelIdentity(provider="openclaw", model="research-pro")
FALLBACK_MODEL = ModelIdentity(provider="openclaw", model="research-lite")
SCHEMA_BYTES = json.dumps(
    {"name": "football_1x2_research", "version": 3, "required": ["ranking"]},
    sort_keys=True,
).encode("utf-8")
OTHER_SCHEMA_BYTES = json.dumps(
    {"name": "football_1x2_research", "version": 4, "required": ["ranking"]},
    sort_keys=True,
).encode("utf-8")
PROMPT = ArtifactRef(ref="run-42-brief", sha256="a" * 64)
INPUT_REF = ArtifactRef(ref="run-42-input", sha256="d" * 64)
EXEC_BYTES = b'{"invocation":"inv-7f3a"}'
PROOF_BYTES = b'{"layer":"native_provider"}'
OUT_1_BYTES = b'{"subject_id":"cand-9","ranking":{"home":5}}'
OUT_2_BYTES = b'{"subject_id":"cand-9","ranking":{"home":4}}'
CHECKED_LATER = CHECKED_AT + MICROSECOND


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _schema() -> SchemaIdentity:
    return SchemaIdentity(
        name="football_1x2_research", version=3, sha256=_digest(SCHEMA_BYTES)
    )


def _scene(
    *,
    task_id: str = "task-1",
    task_type: str = "t24_research",
    subject_id: str = "cand-9",
    provider: str = "openclaw",
    model: str = "research-pro",
    capability: str | None = "deep-research",
    fallbacks: tuple[ModelIdentity, ...] = (FALLBACK_MODEL,),
    input_refs: tuple[ArtifactRef, ...] = (INPUT_REF,),
    created_at: datetime = CREATED,
    decision_cutoff: datetime = CUTOFF,
    deadline: datetime = DEADLINE,
    tools: tuple[ToolCapability, ...] = (
        ToolCapability.READ_INPUT,
        ToolCapability.WEB_SEARCH,
    ),
    output_schema: SchemaIdentity | None = None,
    invocation_id: str = "inv-7f3a",
    prompt: ArtifactRef = PROMPT,
    code_revision: str = "b" * 40,
    effective: ModelIdentity | None = None,
    fallback: tuple[FallbackLayer, FallbackReason] | None = None,
    validation_state: ValidationState = ValidationState.VALID,
    outputs: tuple[bytes, ...] = (OUT_1_BYTES,),
    usage: Usage | None = None,
    checked_at: datetime = CHECKED_AT,
) -> SimpleNamespace:
    """Build one internally consistent accepted-invocation scene."""

    schema = output_schema or _schema()
    primary = ModelIdentity(provider=provider, model=model)
    effective = effective or primary
    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity(task_id, task_type, subject_id),
        model_request=ModelRequest(
            primary=ModelIdentity(provider=provider, model=model),
            capability=capability,
            fallbacks=fallbacks,
        ),
        input_refs=input_refs,
        created_at=created_at,
        decision_cutoff=decision_cutoff,
        deadline=deadline,
        tool_policy=ToolPolicy(tools),
        output_schema=schema,
        expected_provenance=ExpectedProvenance(
            invocation_id=invocation_id, prompt=prompt, code_revision=code_revision
        ),
    )
    contents: dict[str, bytes] = {}
    output_artifacts = []
    for index, content in enumerate(outputs, start=1):
        ref_id = f"run-42-output-{index}"
        contents[ref_id] = content
        output_artifacts.append(
            OutputArtifact(
                schema=schema, artifact=ArtifactRef(ref_id, _digest(content))
            )
        )
    fallback_evidence = FallbackEvidence(FallbackLayer.NONE)
    if fallback is not None:
        layer, reason = fallback
        proof = ArtifactRef("run-42-proof", _digest(PROOF_BYTES))
        contents[proof.ref] = PROOF_BYTES
        fallback_evidence = FallbackEvidence(layer, reason, proof)
    execution = ArtifactRef("run-42-execution", _digest(EXEC_BYTES))
    contents[execution.ref] = EXEC_BYTES
    errors: tuple[SafeErrorCode, ...] = ()
    if validation_state is ValidationState.INVALID:
        errors = (SafeErrorCode.INVALID_OUTPUT,)
    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=validation_state,
        errors=errors,
        fallback_evidence=fallback_evidence,
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=primary,
            effective=effective,
            execution=execution,
        ),
        outputs=tuple(output_artifacts),
        usage=usage,
    )
    return SimpleNamespace(
        task=task,
        result=result,
        schema=schema,
        artifacts=contents,
        checked_at=checked_at,
    )


class _SequencedClock:
    """Test-only clock advancing through the scripted gateway reads."""

    def __init__(self, reads: list[datetime]) -> None:
        self._reads = reads
        self._index = 0

    def now(self) -> datetime:
        value = self._reads[min(self._index, len(self._reads) - 1)]
        self._index += 1
        return value


class _StaticBackend:
    """Test-only backend returning one canned completed result."""

    def __init__(self, template: AgentResult) -> None:
        self.template = template

    def run(self, task: AgentTask) -> AgentResult:
        return dataclasses.replace(self.template, task=task)


class _RefSource:
    """Test-only ref->bytes and schema-registry source."""

    def __init__(self, mapping: dict) -> None:
        self._mapping = dict(mapping)

    def read(self, ref) -> bytes:
        return self._mapping[ref.ref if hasattr(ref, "ref") else ref]


class _SchemaRegistry:
    """Test-only schema source binding exact (name, version) pairs."""

    def __init__(self, registry: dict) -> None:
        self._registry = dict(registry)

    def read(self, schema: SchemaIdentity) -> bytes:
        return self._registry[(schema.name, schema.version)]


class _TrustedPort:
    """Test-only trusted evidence/validator port answering True."""

    def verify(self, *args) -> bool:
        return True

    def validate(self, *args) -> bool:
        return True


def _gateway_for(scene: SimpleNamespace) -> AgentGateway:
    return AgentGateway(
        backend=_StaticBackend(scene.result),
        artifacts=_RefSource(scene.artifacts),
        schemas=_SchemaRegistry(
            {(scene.schema.name, scene.schema.version): SCHEMA_BYTES}
        ),
        evidence=_TrustedPort(),
        validator=_TrustedPort(),
        clock=_SequencedClock([T1, T2, T3, T4, T5, T6, scene.checked_at]),
    )


def _accepted(scene: SimpleNamespace) -> GatewayOutcome:
    """Run the trusted gateway once and prove the outcome accepted."""

    outcome = _gateway_for(scene).run(scene.task)
    assert outcome.reason is GatewayReason.ACCEPTED
    assert outcome.bundle is not None
    return outcome


def _open(tmp_path: Path, name: str = "v3-acceptance.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _rows(store: CandidateStore) -> list[tuple]:
    return [
        tuple(row)
        for row in store.conn.execute(
            "SELECT * FROM agent_acceptance_receipts ORDER BY recorded_at, receipt_id"
        )
    ]


RECEIPT_COLUMNS = (
    "receipt_id",
    "idempotency_key",
    "semantic_fingerprint",
    "task_id",
    "invocation_id",
    "schema_name",
    "schema_version",
    "schema_sha256",
    "checked_at",
    "recorded_at",
    "payload_json",
)

#: The one fixed secret-safe commit-uncertainty text every failed
#: ``accept`` surfaces: the outcome is never claimed unrecorded — the
#: failure may sit exactly at the commit boundary — no receipt is
#: returned, and durable state is resolved by replay or read.
COMMIT_UNCERTAINTY_TEXT = (
    "the agent acceptance commit outcome is unknown; no receipt is "
    "returned; durable state must be resolved by replay or read"
)


# ---------------------------------------------------------------------- --
# Matrix 1: gateway-source fencing and exact persistence.
# ---------------------------------------------------------------------- --


def test_primary_valid_gateway_success_persists_the_exact_receipt(tmp_path):
    scene = _scene()
    outcome = _accepted(scene)

    with _open(tmp_path) as store:
        receipt = store.acceptance_repository().accept("key-1", outcome)

        assert receipt.receipt_id == derive_agent_acceptance_receipt_id(
            "key-1", receipt.semantic_fingerprint
        )
        assert receipt.receipt_id.startswith(AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX)
        assert type(receipt.receipt_schema_version) is int
        assert receipt.receipt_schema_version == (
            AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION
        )
        assert receipt.idempotency_key == "key-1"
        assert receipt.semantic_fingerprint == (
            agent_acceptance_semantic_fingerprint(
                scene.task, scene.result, scene.checked_at
            )
        )
        assert receipt.task == scene.task
        assert receipt.result == scene.result
        assert receipt.output_schema == scene.task.output_schema
        assert receipt.outputs == tuple(
            output.artifact for output in scene.result.outputs
        )
        assert receipt.checked_at == scene.checked_at
        assert isinstance(receipt.recorded_at, datetime)

        rows = _rows(store)
        assert len(rows) == 1
        row = store.conn.execute(
            "SELECT * FROM agent_acceptance_receipts WHERE idempotency_key = 'key-1'"
        ).fetchone()
        assert row["payload_json"] == encode_agent_acceptance_payload(
            scene.task, scene.result, scene.checked_at
        )
        assert row["semantic_fingerprint"] == receipt.semantic_fingerprint
        assert row["task_id"] == scene.task.identity.task_id
        assert row["invocation_id"] == (scene.task.expected_provenance.invocation_id)
        assert row["schema_name"] == scene.task.output_schema.name
        assert row["schema_version"] == scene.task.output_schema.version
        assert row["schema_sha256"] == scene.task.output_schema.sha256
        assert row["checked_at"] == format_utc(scene.checked_at)
        assert row["recorded_at"] == format_utc(receipt.recorded_at)


def test_fallback_and_unvalidated_gateway_successes_persist(tmp_path):
    scenes = {
        "native-fallback": _scene(
            effective=FALLBACK_MODEL,
            fallback=(FallbackLayer.NATIVE_PROVIDER, FallbackReason.TIMEOUT),
        ),
        "unvalidated": _scene(validation_state=ValidationState.UNVALIDATED),
        "multi-output-with-usage": _scene(
            outputs=(OUT_1_BYTES, OUT_2_BYTES),
            usage=Usage(input_tokens=120, output_tokens=80),
        ),
    }
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        for index, (label, scene) in enumerate(scenes.items()):
            receipt = repo.accept(f"key-{index}", _accepted(scene))
            assert receipt.result == scene.result, label
            assert receipt.outputs == tuple(
                output.artifact for output in scene.result.outputs
            ), label
        assert len(_rows(store)) == len(scenes)


def test_backend_self_report_and_constructed_bundle_are_not_evidence(tmp_path):
    scene = _scene()
    outcome = _accepted(scene)
    # Structural validity alone is not proof the trusted gateway ran: a
    # bare bundle, a constructed accepted outcome over that same bundle,
    # and a backend-style bare result are all refused before any write.
    forged = GatewayOutcome(reason=GatewayReason.ACCEPTED, bundle=outcome.bundle)

    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        with pytest.raises(TypeError, match="requires a GatewayOutcome"):
            repo.accept("key-1", outcome.bundle)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="requires a GatewayOutcome"):
            repo.accept("key-1", scene.result)  # type: ignore[arg-type]
        with pytest.raises(AgentAcceptanceRejection) as excinfo:
            repo.accept("key-1", forged)
        assert "gateway's private acceptance proof" in str(excinfo.value)
        assert _rows(store) == []


def test_rejected_outcome_and_outcome_subclass_fail_before_write(tmp_path):
    scene = _scene()
    accepted = _accepted(scene)

    class _OutcomeSubclass(GatewayOutcome):
        pass

    subclass_outcome = _OutcomeSubclass(
        reason=GatewayReason.ACCEPTED, bundle=accepted.bundle
    )

    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        rejected = GatewayOutcome(reason=GatewayReason.BACKEND_ERROR)
        with pytest.raises(AgentAcceptanceRejection) as excinfo:
            repo.accept("key-1", rejected)
        assert "accepted gateway outcome" in str(excinfo.value)
        with pytest.raises(TypeError, match="requires a GatewayOutcome"):
            repo.accept("key-1", subclass_outcome)
        assert _rows(store) == []


def test_mutated_marker_and_replayed_capability_fail_before_write(tmp_path):
    # A genuine capability belongs to exactly one accepted outcome and
    # its exact bundle: cross-outcome replay, a stripped marker, a
    # swapped bundle object, and a bundle-subclass substitution all
    # fail the gateway-source check. Reflective mutation is not a
    # supported API; these tests prove the checker refuses its results.
    scene_a = _scene()
    scene_b = _scene(task_id="task-2")
    outcome_a = _accepted(scene_a)
    outcome_b = _accepted(scene_b)

    replayed = outcome_a
    object.__setattr__(replayed, "_acceptance", outcome_b._acceptance)
    stripped = outcome_b
    object.__setattr__(stripped, "_acceptance", None)

    class _BundleSubclass(type(outcome_a.bundle)):
        pass

    swapped = _accepted(_scene(task_id="task-3"))
    object.__setattr__(swapped, "bundle", outcome_a.bundle)
    subclassed = _accepted(_scene(task_id="task-4"))
    object.__setattr__(
        subclassed,
        "bundle",
        _BundleSubclass(
            result=subclassed.bundle.result,
            schema=subclassed.bundle.schema,
            outputs=subclassed.bundle.outputs,
            checked_at=subclassed.bundle.checked_at,
        ),
    )

    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        for label, outcome in (
            ("replayed", replayed),
            ("stripped", stripped),
            ("swapped", swapped),
            ("subclassed", subclassed),
        ):
            with pytest.raises(AgentAcceptanceRejection) as excinfo:
                repo.accept(f"key-{label}", outcome)
            # The marker-bound failures carry the gateway-proof text;
            # the bundle-subclass substitution is fenced even earlier,
            # by the exact-bundle check.
            if label != "subclassed":
                assert "gateway's private acceptance proof" in str(excinfo.value), label
        assert _rows(store) == []


def test_mutated_bundle_with_genuine_marker_fails_revalidation(tmp_path):
    scene = _scene()
    outcome = _accepted(scene)
    # The capability still binds this exact bundle object, but the
    # bundle itself no longer satisfies the validated-bundle
    # invariants: acceptance revalidates them at call time and refuses.
    object.__setattr__(outcome.bundle, "checked_at", DEADLINE)

    with _open(tmp_path) as store:
        with pytest.raises(AgentAcceptanceRejection) as excinfo:
            store.acceptance_repository().accept("key-1", outcome)
        assert "validated-bundle invariants" in str(excinfo.value)
        assert _rows(store) == []


def test_genuine_capability_is_immutable_under_ordinary_operations(tmp_path):
    # Direct regression: a genuine capability binds its exact bundle
    # permanently, and supported Python operations cannot rebind it.
    # Only reflection outside the supported API could — and that is
    # explicitly not the sandbox claim.
    outcome = _accepted(_scene())
    other_bundle = _accepted(_scene(task_id="task-2")).bundle
    acceptance = outcome._acceptance

    with pytest.raises(ValueError, match="immutable"):
        acceptance._bundle = other_bundle
    with pytest.raises(ValueError, match="immutable"):
        acceptance._bundle = None
    with pytest.raises(ValueError, match="immutable"):
        del acceptance._bundle

    # Every rejected mutation left the binding exactly as minted, and
    # the genuine outcome still accepts.
    assert acceptance._bundle is outcome.bundle
    assert acceptance._bundle is not other_bundle
    with _open(tmp_path) as store:
        assert store.acceptance_repository().accept("key-1", outcome) is not None
        assert len(_rows(store)) == 1


def test_invalid_idempotency_keys_reject_before_write(tmp_path):
    scene = _scene()
    outcome = _accepted(scene)
    invalid_keys = ("", " ", "\t", "a b", "key\n1", "\x01key", "k" * 257, 5, None)
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        for key in invalid_keys:
            with pytest.raises(AgentAcceptanceRejection) as excinfo:
                repo.accept(key, outcome)
            assert "idempotency_key" in str(excinfo.value), repr(key)
        assert _rows(store) == []


# ---------------------------------------------------------------------- --
# Matrix 2: canonical semantics and fingerprint sensitivity.
# ---------------------------------------------------------------------- --


def _fingerprint_variants() -> dict[str, SimpleNamespace]:
    other_schema = SchemaIdentity(
        name="football_1x2_research",
        version=4,
        sha256=_digest(OTHER_SCHEMA_BYTES),
    )
    return {
        "task-id": _scene(task_id="task-2"),
        "task-type": _scene(task_type="t2_research"),
        "subject-id": _scene(subject_id="cand-10"),
        "primary-provider": _scene(provider="othercloud"),
        "primary-model": _scene(model="research-max"),
        "capability": _scene(capability=None),
        "fallbacks": _scene(
            fallbacks=(
                FALLBACK_MODEL,
                ModelIdentity(provider="openclaw", model="research-mini"),
            )
        ),
        "input-ref-id": _scene(
            input_refs=(ArtifactRef("run-42-input-2", INPUT_REF.sha256),)
        ),
        "input-ref-digest": _scene(input_refs=(ArtifactRef(INPUT_REF.ref, "e" * 64),)),
        "created-at": _scene(created_at=CREATED + MICROSECOND),
        "decision-cutoff": _scene(decision_cutoff=CUTOFF - MICROSECOND),
        "deadline": _scene(deadline=DEADLINE - MICROSECOND),
        "tool-policy": _scene(tools=(ToolCapability.READ_INPUT,)),
        "empty-tool-policy": _scene(tools=()),
        "schema-identity": _scene(output_schema=other_schema),
        "invocation-id": _scene(invocation_id="inv-8888"),
        "prompt-ref": _scene(prompt=ArtifactRef("run-43-brief", PROMPT.sha256)),
        "prompt-digest": _scene(prompt=ArtifactRef(PROMPT.ref, "c" * 64)),
        "code-revision": _scene(code_revision="f" * 40),
        "validation-state": _scene(validation_state=ValidationState.UNVALIDATED),
        "fallback-evidence": _scene(
            effective=FALLBACK_MODEL,
            fallback=(FallbackLayer.NATIVE_PROVIDER, FallbackReason.RATE_LIMIT),
        ),
        "native-fallback-proof": _scene(
            effective=FALLBACK_MODEL,
            fallback=(FallbackLayer.NATIVE_PROVIDER, FallbackReason.QUOTA),
        ),
        "outputs-bytes": _scene(outputs=(OUT_2_BYTES,)),
        "outputs-count": _scene(outputs=(OUT_1_BYTES, OUT_2_BYTES)),
        "usage": _scene(usage=Usage(input_tokens=1, output_tokens=2)),
        "checked-at": _scene(checked_at=CHECKED_LATER),
    }


def test_every_semantic_field_changes_the_fingerprint():
    base_scene = _scene()
    base = agent_acceptance_semantic_fingerprint(
        base_scene.task, base_scene.result, base_scene.checked_at
    )
    for label, scene in _fingerprint_variants().items():
        variant = agent_acceptance_semantic_fingerprint(
            scene.task, scene.result, scene.checked_at
        )
        assert variant != base, label


def test_operational_time_and_key_never_change_the_fingerprint(tmp_path):
    scene = _scene()
    outcome = _accepted(scene)
    # recorded_at is store-observed operational time and the
    # idempotency key is caller routing: neither belongs to receipt
    # semantics, so distinct keys record one identical fingerprint.
    payload_text = encode_agent_acceptance_payload(
        scene.task, scene.result, scene.checked_at
    )
    assert "recorded_at" not in payload_text

    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        first = repo.accept("key-1", outcome)
        second = repo.accept("key-2", outcome)
        assert first.semantic_fingerprint == second.semantic_fingerprint
        assert first.receipt_id != second.receipt_id
        assert len(_rows(store)) == 2


def test_canonical_payload_is_exact_sorted_compact_and_unicode_true():
    scene = _scene(subject_id="cand-é-9")
    payload = encode_agent_acceptance_payload(
        scene.task, scene.result, scene.checked_at
    )
    decoded = json.loads(payload)
    assert decoded["$schema"] == "v3.agent-acceptance.receipt.v1"
    assert decoded["receipt_schema_version"] == (
        AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION
    )
    # Sorted keys, compact separators, raw unicode, re-encode stability.
    assert payload == json.dumps(
        decoded,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    assert "é" in payload
    assert "\\u" not in payload


def test_receipt_id_derivation_is_domain_separated():
    fingerprint_a = "0" * 64
    fingerprint_b = "1" * 64
    first = derive_agent_acceptance_receipt_id("key-1", fingerprint_a)
    second = derive_agent_acceptance_receipt_id("key-2", fingerprint_a)
    third = derive_agent_acceptance_receipt_id("key-1", fingerprint_b)
    assert len({first, second, third}) == 3
    for derived in (first, second, third):
        assert derived.startswith(AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX)
        assert len(derived) == len(AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX) + 64
    with pytest.raises(ValueError):
        derive_agent_acceptance_receipt_id("key-1", "not-a-digest")
    with pytest.raises(ValueError):
        derive_agent_acceptance_receipt_id("", fingerprint_a)


# ---------------------------------------------------------------------- --
# Matrix 3: same-key replay, typed conflict, distinct keys, restart.
# ---------------------------------------------------------------------- --


def test_same_key_same_semantics_replays_the_original_receipt(tmp_path):
    scene = _scene()
    first_outcome = _accepted(scene)
    # A second physical invocation with identical semantics: equal
    # reconstructed task/result and the identical gateway checked_at.
    second_outcome = _accepted(scene)

    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        first = repo.accept("key-1", first_outcome)
        second = repo.accept("key-1", second_outcome)
        assert second == first
        assert second.receipt_id == first.receipt_id
        assert second.recorded_at == first.recorded_at
        assert len(_rows(store)) == 1


def test_same_key_different_semantics_raises_typed_conflict(tmp_path):
    outcome = _accepted(_scene())
    differing = _accepted(_scene(task_id="task-2"))

    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        first = repo.accept("key-1", outcome)
        with pytest.raises(AgentAcceptanceConflict) as excinfo:
            repo.accept("key-1", differing)
        assert str(excinfo.value) == (
            "the acceptance idempotency key is already recorded with "
            "different semantic content"
        )
        # The fixed conflict text echoes no key, ref, hash, or value.
        assert "task-1" not in str(excinfo.value)
        assert len(_rows(store)) == 1
        assert repo.accept("key-1", outcome) == first


def test_conflict_survives_restart(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene()
    with _open(tmp_path) as store:
        store.acceptance_repository().accept("key-1", _accepted(scene))

    differing = _accepted(_scene(code_revision="0" * 40))
    with CandidateStore.open(path) as store:
        with pytest.raises(AgentAcceptanceConflict):
            store.acceptance_repository().accept("key-1", differing)
        assert len(_rows(store)) == 1


def test_restart_replay_returns_the_originally_recorded_receipt(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene()
    outcome = _accepted(scene)
    with _open(tmp_path) as store:
        original = store.acceptance_repository().accept("key-1", outcome)

    with CandidateStore.open(path) as store:
        replayed = store.acceptance_repository().accept("key-1", _accepted(scene))
        assert replayed == original
        assert replayed.recorded_at == original.recorded_at
        assert len(_rows(store)) == 1


# ---------------------------------------------------------------------- --
# Matrix 3b: the public read handoff — get / get_by_idempotency_key.
# ---------------------------------------------------------------------- --


def test_receipt_value_is_the_public_package_handoff():
    import trader.persistence

    assert trader.persistence.AgentAcceptanceReceipt is AgentAcceptanceReceipt
    assert "AgentAcceptanceReceipt" in trader.persistence.__all__


def test_lookups_read_the_committed_receipt_after_restart(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene()
    with _open(tmp_path) as store:
        original = store.acceptance_repository().accept("key-1", _accepted(scene))

    # Restart: the audit caller holds only durable identifiers — no
    # gateway, no bundle, no resubmission — and both routes return the
    # exact committed receipt with its original recorded_at.
    with CandidateStore.open(path) as store:
        repo = store.acceptance_repository()
        by_key = repo.get_by_idempotency_key("key-1")
        assert by_key == original
        assert by_key.recorded_at == original.recorded_at
        by_id = repo.get(original.receipt_id)
        assert by_id == original
        assert by_id.task == scene.task
        assert by_id.outputs == tuple(
            output.artifact for output in scene.result.outputs
        )
        # An unknown identifier is a plain miss, never a created row.
        assert repo.get("agrec_" + "0" * 64) is None
        assert repo.get_by_idempotency_key("key-absent") is None
        assert len(_rows(store)) == 1


def test_c2b_consumer_reads_by_receipt_id_without_gateway_evidence(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene()
    with _open(tmp_path) as store:
        recorded = store.acceptance_repository().accept("key-1", _accepted(scene))
    # The only handoff artifact crossing the process boundary is the
    # durable receipt id string; a publication consumer must never
    # resubmit a gateway bundle to rediscover durable acceptance.
    receipt_id = str(recorded.receipt_id)

    with CandidateStore.open(path) as store:
        repo = store.acceptance_repository()
        receipt = repo.get(receipt_id)
        assert receipt is not None
        assert receipt.idempotency_key == "key-1"
        assert receipt.semantic_fingerprint == recorded.semantic_fingerprint
        assert receipt.task == scene.task
        assert receipt.result == scene.result
        assert receipt.outputs == tuple(
            output.artifact for output in scene.result.outputs
        )
        assert receipt.checked_at == scene.checked_at
        assert receipt.receipt_schema_version == 1
        assert repo.get_by_idempotency_key(receipt.idempotency_key) == receipt
        # Reads never create, update, or replace the row.
        assert len(_rows(store)) == 1


def test_invalid_lookup_identifiers_fail_safely_before_any_sql(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        statements: list[str] = []
        store.conn.set_trace_callback(statements.append)
        try:
            invalid_ids = (
                "",
                "agrec_",
                "agrec_" + "0" * 63,
                "agrec_" + "0" * 65,
                "agrec_" + "g" * 64,
                "agrec_" + "A" * 64,
                "AGREC_" + "0" * 64,
                "x" * 70,
                5,
                None,
            )
            for bad in invalid_ids:
                with pytest.raises(AgentAcceptanceRejection) as excinfo:
                    repo.get(bad)
                assert "receipt id" in str(excinfo.value), repr(bad)
            invalid_keys = ("", " ", "key\n1", "k" * 257, 5, None)
            for bad in invalid_keys:
                with pytest.raises(AgentAcceptanceRejection) as excinfo:
                    repo.get_by_idempotency_key(bad)
                assert "idempotency_key" in str(excinfo.value), repr(bad)
        finally:
            store.conn.set_trace_callback(None)
        # Every rejection fired before any SQL reached SQLite.
        assert statements == []
        assert _rows(store) == []


def test_corrupt_rows_raise_typed_corruption_on_both_read_routes(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    with _open(tmp_path) as store:
        recorded = store.acceptance_repository().accept("key-1", _accepted(_scene()))
    _corrupt(path, "UPDATE agent_acceptance_receipts SET task_id = 'zzz'")

    with CandidateStore.open(path) as store:
        repo = store.acceptance_repository()
        with pytest.raises(AgentAcceptanceCorruption) as key_error:
            repo.get_by_idempotency_key("key-1")
        with pytest.raises(AgentAcceptanceCorruption) as id_error:
            repo.get(recorded.receipt_id)
        assert str(key_error.value) == str(id_error.value)
        # A read never repairs the corrupt row.
        row = store.conn.execute(
            "SELECT task_id FROM agent_acceptance_receipts"
        ).fetchone()
        assert row["task_id"] == "zzz"


# ---------------------------------------------------------------------- --
# Matrix 4: genuine concurrency on separate connections.
# ---------------------------------------------------------------------- --


def _run_concurrent_accepts(
    path: Path, key: str, outcomes: dict[str, GatewayOutcome]
) -> dict[str, object]:
    """Two threads, two connections, one provable write overlap.

    The leader signals from inside ``_insert_receipt`` — reached only
    after its ``accept`` has acquired ``BEGIN IMMEDIATE`` — and holds
    the write transaction until the follower's ``BEGIN IMMEDIATE``
    has actually been submitted to SQLite (proven by a connection
    trace callback firing at submission). Every wait and join is
    bounded; a timeout fails the test rather than hanging it.
    """
    leader_holds_write_tx = threading.Event()
    follower_begin_attempted = threading.Event()
    overlap_proven = threading.Event()
    results: dict[str, object] = {}
    guard = threading.Lock()

    def record(name: str, value: object) -> None:
        with guard:
            results[name] = value

    def leader() -> None:
        store = CandidateStore.open(path)
        try:
            repo = store.acceptance_repository()
            original_insert = repo._insert_receipt

            def holding_insert(receipt, payload_text):
                # The leader provably holds the write transaction here.
                leader_holds_write_tx.set()
                if not follower_begin_attempted.wait(timeout=30):
                    raise AssertionError(
                        "the follower's BEGIN IMMEDIATE was never "
                        "submitted while the leader held the write "
                        "transaction"
                    )
                overlap_proven.set()
                return original_insert(receipt, payload_text)

            repo._insert_receipt = holding_insert
            record("leader", repo.accept(key, outcomes["leader"]))
        except BaseException as error:  # noqa: BLE001
            record("leader", error)
        finally:
            store.close()

    def follower() -> None:
        store = CandidateStore.open(path)
        try:
            if not leader_holds_write_tx.wait(timeout=30):
                raise AssertionError("the leader never acquired the write transaction")

            def on_statement(statement: str) -> None:
                if statement.strip().upper() == "BEGIN IMMEDIATE":
                    follower_begin_attempted.set()

            store.conn.set_trace_callback(on_statement)
            try:
                record(
                    "follower",
                    store.acceptance_repository().accept(key, outcomes["follower"]),
                )
            finally:
                store.conn.set_trace_callback(None)
        except BaseException as error:  # noqa: BLE001
            record("follower", error)
        finally:
            store.close()

    threads = [
        threading.Thread(target=leader, name="accept-leader", daemon=True),
        threading.Thread(target=follower, name="accept-follower", daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads)
    assert overlap_proven.is_set()
    assert set(results) == {"leader", "follower"}
    return results


def test_concurrent_same_key_same_semantics_leave_one_exact_row(tmp_path):
    path = tmp_path / "race-same.db"
    with _open(tmp_path, "race-same.db"):
        pass
    scene = _scene()
    results = _run_concurrent_accepts(
        path,
        "key-1",
        {"leader": _accepted(scene), "follower": _accepted(scene)},
    )

    # At most one inserted winner: the loser observed and returned the
    # exact committed row — same receipt id, same original recorded_at.
    leader, follower = results["leader"], results["follower"]
    assert isinstance(leader, AgentAcceptanceReceipt), repr(leader)
    assert isinstance(follower, AgentAcceptanceReceipt), repr(follower)
    assert follower.receipt_id == leader.receipt_id
    assert follower.recorded_at == leader.recorded_at

    with CandidateStore.open(path) as store:
        assert len(_rows(store)) == 1
        replayed = store.acceptance_repository().accept("key-1", _accepted(scene))
        assert replayed == leader


def test_concurrent_same_key_different_semantics_one_winner(tmp_path):
    path = tmp_path / "race-differing.db"
    with _open(tmp_path, "race-differing.db"):
        pass
    results = _run_concurrent_accepts(
        path,
        "key-1",
        {
            "leader": _accepted(_scene()),
            "follower": _accepted(_scene(task_id="task-2")),
        },
    )

    leader, follower = results["leader"], results["follower"]
    assert isinstance(leader, AgentAcceptanceReceipt), repr(leader)
    assert isinstance(follower, AgentAcceptanceConflict), repr(follower)

    with CandidateStore.open(path) as store:
        assert len(_rows(store)) == 1
        # The committed winner is durable and replays exactly.
        replayed = store.acceptance_repository().accept("key-1", _accepted(_scene()))
        assert replayed == leader


# ---------------------------------------------------------------------- --
# Matrix 5: strict decoding fails closed on every corruption.
# ---------------------------------------------------------------------- --


def _stored_payload(path: Path) -> str:
    conn = sqlite3.connect(str(path))
    try:
        return str(
            conn.execute(
                "SELECT payload_json FROM agent_acceptance_receipts"
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _corrupt(path: Path, statement: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _insert_raw_receipt(path: Path, row: dict) -> None:
    conn = sqlite3.connect(str(path))
    try:
        columns = ", ".join(row)
        placeholders = ", ".join("?" for _ in row)
        conn.execute(
            f"INSERT INTO agent_acceptance_receipts ({columns}) "
            f"VALUES ({placeholders})",
            tuple(row.values()),
        )
        conn.commit()
    finally:
        conn.close()


def _raw_receipt_row(path: Path) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            f"SELECT {', '.join(RECEIPT_COLUMNS)} FROM agent_acceptance_receipts"
        ).fetchone()
        return dict(zip(RECEIPT_COLUMNS, row, strict=True))
    finally:
        conn.close()


def _payload_mutations(payload: str) -> dict[str, str]:
    """One noncanonical or inconsistent payload spelling per entry."""

    decoded = json.loads(payload)

    def replace(value: object) -> str:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

    def with_key(new_key: str, value: object) -> str:
        mutated = dict(decoded)
        mutated[new_key] = value
        return replace(mutated)

    def drop_key(removed: str) -> str:
        mutated = dict(decoded)
        del mutated[removed]
        return replace(mutated)

    def set_path(*path, value: object) -> str:
        mutated = json.loads(payload)
        target = mutated
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value
        return replace(mutated)

    checked_text = decoded["checked_at"]
    reversed_order = dict(reversed(list(decoded.items())))
    return {
        "unknown-key": with_key("extra", 1),
        "missing-key": drop_key("result"),
        "wrong-schema-tag": set_path("$schema", value="v3.other.v9"),
        "wrong-version": set_path(
            "receipt_schema_version",
            value=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION + 1,
        ),
        "bool-version": set_path("receipt_schema_version", value=True),
        "bool-contract-version": set_path("task", "contract_version", value=True),
        "float-schema-version": set_path("task", "output_schema", "version", value=3.5),
        "string-int": set_path("task", "output_schema", "version", value="3"),
        "unknown-status": set_path("result", "status", value="vanished"),
        "unknown-validation-state": set_path(
            "result", "validation_state", value="maybe"
        ),
        "unknown-tool-capability": set_path(
            "task", "tool_policy", "capabilities", value=["shell"]
        ),
        "unknown-fallback-layer": set_path(
            "result", "fallback_evidence", "layer", value="teleport"
        ),
        "empty-identifier": set_path("task", "identity", "task_id", value=""),
        "noncanonical-checked-at": set_path(
            "checked_at", value=checked_text.replace("T", " ")
        ),
        "offset-checked-at": set_path(
            "checked_at", value=checked_text.replace("Z", "+08:00")
        ),
        "unsorted-keys": json.dumps(
            reversed_order,
            sort_keys=False,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ),
        "trailing-whitespace": replace(decoded) + " ",
        "spelled-separators": json.dumps(decoded, ensure_ascii=False),
        "duplicate-json-key": (
            '{"$schema":"v3.agent-acceptance.receipt.v1",'
            '"$schema":"v3.agent-acceptance.receipt.v1",'
            + replace(decoded)[len('{"$schema":"v3.agent-acceptance.receipt.v1"') :]
        ),
        "uppercase-digest": set_path("task", "output_schema", "sha256", value="F" * 64),
        "negative-usage": set_path(
            "result", "usage", value={"input_tokens": -1, "output_tokens": 2}
        ),
        "conflicting-input-refs": set_path(
            "task",
            "input_refs",
            value=[
                {"ref": "run-42-input", "sha256": "d" * 64},
                {"ref": "run-42-input", "sha256": "e" * 64},
            ],
        ),
        "reordered-outputs": set_path(
            "result",
            "outputs",
            value=list(reversed(decoded["result"]["outputs"])),
        ),
        "nan-constant": replace(decoded).replace(
            decoded["task"]["output_schema"]["sha256"], "NaN", 1
        ),
    }


def test_every_payload_corruption_fails_closed_without_repair(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene(outputs=(OUT_1_BYTES, OUT_2_BYTES))
    with _open(tmp_path) as store:
        store.acceptance_repository().accept("key-1", _accepted(scene))
    payload = _stored_payload(path)

    for label, mutated_payload in _payload_mutations(payload).items():
        _corrupt(
            path,
            "UPDATE agent_acceptance_receipts SET payload_json = '"
            + mutated_payload.replace("'", "''")
            + "'",
        )
        with CandidateStore.open(path) as store:
            with pytest.raises(AgentAcceptanceCorruption) as excinfo:
                store.acceptance_repository().accept("key-1", _accepted(scene))
            assert str(excinfo.value) == (
                "a persisted agent acceptance receipt does not reconstruct "
                "as its canonical frozen semantics; corrupt receipts are "
                "never normalized or repaired"
            ), label
            # Nothing is repaired: the corrupt text stays byte-for-byte.
            assert _stored_payload(path) == mutated_payload, label


def test_every_duplicated_lookup_column_corruption_fails_closed(tmp_path):
    scene = _scene()
    columns = {
        "receipt_id": "'agrec_" + "0" * 64 + "'",
        "semantic_fingerprint": "'" + "0" * 64 + "'",
        "task_id": "'task-other'",
        "invocation_id": "'inv-x'",
        "schema_name": "'other_name'",
        "schema_version": "9",
        "schema_sha256": "'" + "9" * 64 + "'",
        "checked_at": "'" + format_utc(scene.checked_at).replace("Z", "+00:00") + "'",
        "recorded_at": "'"
        + format_utc(datetime(2026, 9, 12, 9, 0, tzinfo=UTC)).replace("Z", "+00:00")
        + "'",
    }
    for column, value in columns.items():
        fresh = tmp_path / f"{column}.db"
        with _open(tmp_path, f"{column}.db") as store:
            repo = store.acceptance_repository()
            repo.accept("key-1", _accepted(scene))
            original = dict(
                store.conn.execute("SELECT * FROM agent_acceptance_receipts").fetchone()
            )
        _corrupt(
            fresh,
            f"UPDATE agent_acceptance_receipts SET {column} = {value}",
        )
        with CandidateStore.open(fresh) as store:
            with pytest.raises(AgentAcceptanceCorruption) as excinfo:
                store.acceptance_repository().accept("key-1", _accepted(scene))
            assert "canonical frozen semantics" in str(excinfo.value), column
            row = dict(
                store.conn.execute("SELECT * FROM agent_acceptance_receipts").fetchone()
            )
            # No normalization or repair: exactly the tested column moved.
            assert row["payload_json"] == original["payload_json"], column
            del row[column]
            del original[column]
            assert row == original, column


def test_corrupted_key_column_fails_closed_on_every_route(tmp_path):
    # A corrupted idempotency_key column makes the row invisible to its
    # original key: replaying that key cannot insert a second receipt
    # (the derived receipt id collides with the stored primary key), so
    # it fails closed as a typed store failure — and the mutated key
    # itself decodes to a receipt id that no longer matches, failing
    # closed as corruption. No route repairs or overwrites the row.
    path = tmp_path / "v3-acceptance.db"
    scene = _scene()
    with _open(tmp_path) as store:
        store.acceptance_repository().accept("key-1", _accepted(scene))
    _corrupt(
        path,
        "UPDATE agent_acceptance_receipts SET idempotency_key = 'key-9'",
    )
    with CandidateStore.open(path) as store:
        repo = store.acceptance_repository()
        with pytest.raises(AgentAcceptanceStoreError):
            repo.accept("key-1", _accepted(scene))
        with pytest.raises(AgentAcceptanceCorruption):
            repo.accept("key-9", _accepted(scene))
        assert len(_rows(store)) == 1


def test_self_consistent_rows_outside_the_time_window_fail_closed(tmp_path):
    # The gateway bundle's time invariant is receipt semantics, not
    # only a write-time gateway check: a manually corrupted row whose
    # canonical payload, checked_at lookup column, semantic
    # fingerprint, and derived receipt id are all recomputed to be
    # fully self-consistent — every duplicated column agreeing, the
    # fingerprint matching the payload, the id derived from both —
    # still fails closed on get, get_by_idempotency_key, and replay
    # whenever the stored checked_at precedes the result finished_at
    # or reaches the task deadline. No route repairs the row.
    scene = _scene()
    recorded_at = CHECKED_AT + timedelta(minutes=1)
    invalid_windows = {
        "before-finished": FINISHED - MICROSECOND,
        "at-deadline": DEADLINE,
        "after-deadline": DEADLINE + MICROSECOND,
    }
    for label, checked_at in invalid_windows.items():
        path = tmp_path / f"window-{label}.db"
        with _open(tmp_path, f"window-{label}.db"):
            pass
        inserted = {
            "receipt_id": derive_agent_acceptance_receipt_id(
                "key-1",
                agent_acceptance_semantic_fingerprint(
                    scene.task, scene.result, checked_at
                ),
            ),
            "idempotency_key": "key-1",
            "semantic_fingerprint": agent_acceptance_semantic_fingerprint(
                scene.task, scene.result, checked_at
            ),
            "task_id": scene.task.identity.task_id,
            "invocation_id": scene.task.expected_provenance.invocation_id,
            "schema_name": scene.task.output_schema.name,
            "schema_version": scene.task.output_schema.version,
            "schema_sha256": scene.task.output_schema.sha256,
            "checked_at": format_utc(checked_at),
            "recorded_at": format_utc(recorded_at),
            "payload_json": encode_agent_acceptance_payload(
                scene.task, scene.result, checked_at
            ),
        }
        _insert_raw_receipt(path, inserted)

        with CandidateStore.open(path) as store:
            repo = store.acceptance_repository()
            with pytest.raises(AgentAcceptanceCorruption) as by_id:
                repo.get(inserted["receipt_id"])
            with pytest.raises(AgentAcceptanceCorruption):
                repo.get_by_idempotency_key("key-1")
            # Replay of the genuine accepted outcome under the same key
            # hits the stored row first: its decode fails closed before
            # any semantic comparison could turn into a conflict.
            with pytest.raises(AgentAcceptanceCorruption):
                repo.accept("key-1", _accepted(scene))
            assert str(by_id.value) == (
                "a persisted agent acceptance receipt does not reconstruct "
                "as its canonical frozen semantics; corrupt receipts are "
                "never normalized or repaired"
            ), label

        # Nothing was repaired: the stored row is byte-for-byte the
        # self-consistent corruption that was inserted.
        assert _raw_receipt_row(path) == inserted, label


def test_decode_re_encodes_byte_identically_and_reconstructs(tmp_path):
    scene = _scene()
    with _open(tmp_path) as store:
        accepted = store.acceptance_repository().accept("key-1", _accepted(scene))
        row = store.conn.execute("SELECT * FROM agent_acceptance_receipts").fetchone()

    decoded = decode_agent_acceptance_receipt(row)
    assert decoded == accepted
    assert (
        encode_agent_acceptance_payload(
            decoded.task, decoded.result, decoded.checked_at
        )
        == row["payload_json"]
    )
    # A dict row with identical text decodes to the same receipt.
    assert decode_agent_acceptance_receipt(dict(row)) == accepted


def test_decode_rejects_noncanonical_and_mistyped_rows_directly():
    scene = _scene()
    payload = encode_agent_acceptance_payload(
        scene.task, scene.result, scene.checked_at
    )
    receipt_id = derive_agent_acceptance_receipt_id(
        "key-1",
        agent_acceptance_semantic_fingerprint(
            scene.task, scene.result, scene.checked_at
        ),
    )
    base = {
        "receipt_id": receipt_id,
        "idempotency_key": "key-1",
        "semantic_fingerprint": agent_acceptance_semantic_fingerprint(
            scene.task, scene.result, scene.checked_at
        ),
        "task_id": scene.task.identity.task_id,
        "invocation_id": scene.task.expected_provenance.invocation_id,
        "schema_name": scene.task.output_schema.name,
        "schema_version": scene.task.output_schema.version,
        "schema_sha256": scene.task.output_schema.sha256,
        "checked_at": format_utc(scene.checked_at),
        "recorded_at": format_utc(CHECKED_AT + timedelta(minutes=1)),
        "payload_json": payload,
    }
    assert isinstance(decode_agent_acceptance_receipt(base), AgentAcceptanceReceipt)
    wrong = dict(base, payload_json="{not json")
    with pytest.raises(AgentAcceptanceCorruption):
        decode_agent_acceptance_receipt(wrong)
    with pytest.raises(AgentAcceptanceCorruption):
        decode_agent_acceptance_receipt(dict(base, schema_version="3"))
    with pytest.raises(AgentAcceptanceCorruption):
        decode_agent_acceptance_receipt(dict(base, payload_json=5))


def test_corruption_failures_are_secret_safe_including_tracebacks(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene(subject_id=f"cand-{SECRET}")
    with _open(tmp_path) as store:
        store.acceptance_repository().accept("key-1", _accepted(scene))
    _corrupt(path, "UPDATE agent_acceptance_receipts SET task_id = 'zzz'")

    try:
        raise RuntimeError(f"outer {SECRET}")
    except RuntimeError:
        with CandidateStore.open(path) as store:
            with pytest.raises(AgentAcceptanceCorruption) as excinfo:
                store.acceptance_repository().accept("key-1", _accepted(scene))
    rendered = "\n".join(
        traceback.format_exception(
            type(excinfo.value), excinfo.value, excinfo.value.__traceback__
        )
    )
    assert SECRET not in str(excinfo.value)
    assert SECRET not in repr(excinfo.value)
    assert SECRET not in rendered
    assert excinfo.value.__cause__ is None


def test_parser_breaking_nesting_fails_typed_not_recursion(tmp_path):
    # A payload that breaks the JSON parser itself — recursion-depth
    # nesting — must surface as the typed secret-safe corruption on
    # every repository read route, never as an untyped
    # RecursionError escaping the codec.
    path = tmp_path / "v3-acceptance.db"
    with _open(tmp_path) as store:
        recorded = store.acceptance_repository().accept("key-1", _accepted(_scene()))
    nested = "[" * 200_000 + "]" * 200_000
    _corrupt(
        path,
        "UPDATE agent_acceptance_receipts SET payload_json = '"
        + nested.replace("'", "''")
        + "'",
    )

    with CandidateStore.open(path) as store:
        repo = store.acceptance_repository()
        with pytest.raises(AgentAcceptanceCorruption):
            repo.get(recorded.receipt_id)
        with pytest.raises(AgentAcceptanceCorruption):
            repo.get_by_idempotency_key("key-1")
        with pytest.raises(AgentAcceptanceCorruption):
            repo.accept("key-1", _accepted(_scene()))
        row = store.conn.execute(
            "SELECT * FROM agent_acceptance_receipts"
        ).fetchone()
        with pytest.raises(AgentAcceptanceCorruption):
            decode_agent_acceptance_receipt(row)


# ---------------------------------------------------------------------- --
# Matrix 6: failure injection — no receipt unless the row committed.
# ---------------------------------------------------------------------- --


def test_failure_before_insert_rolls_back_and_wraps_typed(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        scene = _scene()
        outcome = _accepted(scene)
        original_insert = repo._insert_receipt

        def failing_insert(receipt, payload_text):
            raise RuntimeError(f"insert {SECRET}")

        repo._insert_receipt = failing_insert
        with pytest.raises(AgentAcceptanceStoreError) as excinfo:
            repo.accept("key-1", outcome)
        assert str(excinfo.value) == COMMIT_UNCERTAINTY_TEXT
        assert SECRET not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        repo._insert_receipt = original_insert
        assert _rows(store) == []
        # The store remains usable and the next accept commits.
        assert repo.accept("key-1", outcome).task == scene.task
        assert len(_rows(store)) == 1


def test_failure_after_insert_before_commit_rolls_back(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        scene = _scene()
        outcome = _accepted(scene)
        original_insert = repo._insert_receipt

        def insert_then_fail(receipt, payload_text):
            original_insert(receipt, payload_text)
            raise RuntimeError(f"after insert {SECRET}")

        repo._insert_receipt = insert_then_fail
        with pytest.raises(AgentAcceptanceStoreError):
            repo.accept("key-1", outcome)
        repo._insert_receipt = original_insert
        assert _rows(store) == []
        assert not store.conn.in_transaction
        assert repo.accept("key-1", outcome).result == scene.result


class _FailingCommitConnection:
    """Proxy failing exactly the COMMIT statement."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        if statement.strip().upper() == "COMMIT":
            raise RuntimeError(f"commit {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_failure_at_commit_wraps_typed_and_rolls_back(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        scene = _scene()
        outcome = _accepted(scene)
        original_conn = repo._conn
        repo._conn = _FailingCommitConnection(original_conn)
        with pytest.raises(AgentAcceptanceStoreError):
            repo.accept("key-1", outcome)
        repo._conn = original_conn
        assert not original_conn.in_transaction
        assert _rows(store) == []
        assert repo.accept("key-1", outcome).task == scene.task


class _CommitThenRaiseConnection:
    """Proxy committing the underlying COMMIT, then failing above it."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        if statement.strip().upper() == "COMMIT":
            self._conn.execute(statement, *args)
            raise RuntimeError(f"after commit {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_failure_after_underlying_commit_leaves_durable_exact_replay(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    scene = _scene()
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        original_conn = repo._conn
        repo._conn = _CommitThenRaiseConnection(original_conn)
        with pytest.raises(AgentAcceptanceStoreError) as excinfo:
            repo.accept("key-1", _accepted(scene))
        # The wording claims commit uncertainty, never "unrecorded":
        # no receipt is returned even though the row is durable.
        assert str(excinfo.value) == COMMIT_UNCERTAINTY_TEXT
        assert SECRET not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        repo._conn = original_conn
        assert not original_conn.in_transaction

        # The underlying COMMIT landed: exactly one durable row exists,
        # and both public reads resolve it without any resubmission.
        assert len(_rows(store)) == 1
        committed = repo.get_by_idempotency_key("key-1")
        assert committed is not None
        assert repo.get(committed.receipt_id) == committed

        # Exact replay of the same key and semantics returns the
        # originally committed receipt — its original recorded_at —
        # with no second row.
        replayed = repo.accept("key-1", _accepted(scene))
        assert replayed == committed
        assert replayed.recorded_at == committed.recorded_at
        assert len(_rows(store)) == 1

    # Durability across restart: one row, the same committed receipt.
    with CandidateStore.open(path) as store:
        repo = store.acceptance_repository()
        assert repo.get_by_idempotency_key("key-1") == committed
        assert len(_rows(store)) == 1


def test_real_database_lock_fails_typed_then_recovers(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    with _open(tmp_path):
        pass
    scene = _scene()
    outcome = _accepted(scene)

    blocker = sqlite3.connect(str(path), isolation_level=None)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        with CandidateStore.open(path) as store:
            # A short, explicit busy timeout keeps the locked failure
            # fast; the blocker verifiably holds the write lock.
            store.conn.execute("PRAGMA busy_timeout = 150")
            with pytest.raises(AgentAcceptanceStoreError) as excinfo:
                store.acceptance_repository().accept("key-1", outcome)
            assert str(excinfo.value) == COMMIT_UNCERTAINTY_TEXT
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    with CandidateStore.open(path) as store:
        assert len(_rows(store)) == 0
        assert store.acceptance_repository().accept("key-1", outcome) is not None


def test_base_exception_propagates_after_rollback(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        outcome = _accepted(_scene())

        class _Injected(BaseException):
            pass

        injected = _Injected()

        def interrupting_insert(receipt, payload_text):
            raise injected

        repo._insert_receipt = interrupting_insert
        with pytest.raises(_Injected) as excinfo:
            repo.accept("key-1", outcome)
        # Unchanged: the same object propagates, never a wrapper.
        assert excinfo.value is injected
        assert not store.conn.in_transaction
        assert _rows(store) == []


class _FailingRollbackConnection:
    """Proxy forwarding everything except ROLLBACK, which fails."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        if statement.strip().upper() == "ROLLBACK":
            raise RuntimeError(f"rollback {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_rollback_failure_cannot_replace_the_typed_primary_failure(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        scene = _scene()
        outcome = _accepted(scene)
        original_insert = repo._insert_receipt
        original_conn = repo._conn

        def failing_insert(receipt, payload_text):
            raise RuntimeError(f"insert {SECRET}")

        repo._insert_receipt = failing_insert
        repo._conn = _FailingRollbackConnection(store.conn)
        with pytest.raises(AgentAcceptanceStoreError) as excinfo:
            repo.accept("key-1", outcome)
        # The rollback's own failure neither escaped untyped, replaced
        # the typed commit-uncertainty error, nor leaked its text into
        # the message, the repr, or the rendered traceback.
        assert str(excinfo.value) == COMMIT_UNCERTAINTY_TEXT
        assert SECRET not in str(excinfo.value)
        assert SECRET not in repr(excinfo.value)
        assert SECRET not in "\n".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert excinfo.value.__cause__ is None
        # The rollback genuinely failed: the write transaction is still
        # open on the real connection and nothing was committed.
        assert store.conn.in_transaction
        store.conn.execute("ROLLBACK")
        assert _rows(store) == []

        # With both faults lifted, the same acceptance commits once.
        repo._insert_receipt = original_insert
        repo._conn = original_conn
        assert repo.accept("key-1", outcome).task == scene.task
        assert len(_rows(store)) == 1


def test_rollback_failure_cannot_replace_a_primary_base_exception(tmp_path):
    with _open(tmp_path) as store:
        repo = store.acceptance_repository()
        outcome = _accepted(_scene())

        class _Injected(BaseException):
            pass

        injected = _Injected()

        def interrupting_insert(receipt, payload_text):
            raise injected

        repo._insert_receipt = interrupting_insert
        repo._conn = _FailingRollbackConnection(store.conn)
        with pytest.raises(BaseException) as excinfo:
            repo.accept("key-1", outcome)
        # The primary BaseException propagates unchanged — the same
        # object, with no rollback failure chained into it.
        assert excinfo.value is injected
        assert injected.__context__ is None
        assert SECRET not in "\n".join(
            traceback.format_exception(type(injected), injected, injected.__traceback__)
        )
        # Best-effort means exactly that: the rollback failed, the
        # write transaction stays open, and nothing was committed.
        assert store.conn.in_transaction
        store.conn.execute("ROLLBACK")
        assert _rows(store) == []


# ---------------------------------------------------------------------- --
# Matrix 7: repository fencing, exact API surface, value strictness.
# ---------------------------------------------------------------------- --


def test_accepted_outcome_public_shape_stays_compatible():
    scene = _scene()
    outcome = _accepted(scene)
    # The private capability is excluded from repr, equality, and hash:
    # the accepted-outcome public shape stays exactly as it was.
    assert outcome == GatewayOutcome(
        reason=GatewayReason.ACCEPTED, bundle=outcome.bundle
    )
    assert hash(outcome) == hash(
        GatewayOutcome(reason=GatewayReason.ACCEPTED, bundle=outcome.bundle)
    )
    assert "_acceptance" not in repr(outcome)
    assert "GatewayAcceptance" not in repr(outcome)
    rejected = GatewayOutcome(reason=GatewayReason.BACKEND_ERROR)
    assert rejected == GatewayOutcome(reason=GatewayReason.BACKEND_ERROR)


def test_repository_direct_construction_refused_and_not_public():
    import trader.persistence

    conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError, match="constructed only through"):
            AgentAcceptanceRepository(conn)
        # The imported capability token is a naming convention, not a
        # capability: an unvalidated connection still fails closed.
        with pytest.raises(V3StoreIdentityError):
            AgentAcceptanceRepository(conn, _ACCEPTANCE_REPOSITORY_CAPABILITY)
    finally:
        conn.close()
    assert not hasattr(trader.persistence, "AgentAcceptanceRepository")
    assert "AgentAcceptanceRepository" not in trader.persistence.__all__


def test_repository_token_rejects_unvalidated_and_fk_off_connections(
    tmp_path,
):
    path = tmp_path / "v3-acceptance.db"
    with _open(tmp_path):
        pass
    # A foreign-key-disabled connection over a real V3 file is refused
    # even with the imported capability token: an arbitrary SQLite
    # connection can never become a second writer.
    conn = sqlite3.connect(str(path))
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            AgentAcceptanceRepository(conn, _ACCEPTANCE_REPOSITORY_CAPABILITY)
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()

    foreign = sqlite3.connect(":memory:")
    try:
        with pytest.raises(V3StoreIdentityError):
            AgentAcceptanceRepository(foreign, _ACCEPTANCE_REPOSITORY_CAPABILITY)
    finally:
        foreign.close()


def test_repository_public_api_is_exactly_accept_and_two_lookups():
    public = {
        name for name in vars(AgentAcceptanceRepository) if not name.startswith("_")
    }
    assert public == {"accept", "get", "get_by_idempotency_key"}


def test_receipt_value_construction_is_strict():
    scene = _scene()
    fingerprint = agent_acceptance_semantic_fingerprint(
        scene.task, scene.result, scene.checked_at
    )
    receipt_id = derive_agent_acceptance_receipt_id("key-1", fingerprint)
    recorded_at = CHECKED_AT + timedelta(minutes=1)
    receipt = AgentAcceptanceReceipt(
        receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        receipt_id=receipt_id,
        idempotency_key="key-1",
        semantic_fingerprint=fingerprint,
        task=scene.task,
        result=scene.result,
        output_schema=scene.task.output_schema,
        outputs=tuple(output.artifact for output in scene.result.outputs),
        checked_at=scene.checked_at,
        recorded_at=recorded_at,
    )
    assert receipt == AgentAcceptanceReceipt(
        receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        receipt_id=receipt_id,
        idempotency_key="key-1",
        semantic_fingerprint=fingerprint,
        task=scene.task,
        result=scene.result,
        output_schema=scene.task.output_schema,
        outputs=tuple(output.artifact for output in scene.result.outputs),
        checked_at=scene.checked_at,
        recorded_at=recorded_at,
    )
    assert hash(receipt) == receipt.__hash__()

    def build(**overrides):
        fields = dict(
            receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
            receipt_id=receipt_id,
            idempotency_key="key-1",
            semantic_fingerprint=fingerprint,
            task=scene.task,
            result=scene.result,
            output_schema=scene.task.output_schema,
            outputs=tuple(output.artifact for output in scene.result.outputs),
            checked_at=scene.checked_at,
            recorded_at=recorded_at,
        )
        fields.update(overrides)
        return AgentAcceptanceReceipt(**fields)

    with pytest.raises(ValueError):
        build(receipt_id="not-a-derived-id")
    with pytest.raises(ValueError):
        build(semantic_fingerprint="0" * 64)
    with pytest.raises(ValueError):
        build(idempotency_key="")
    with pytest.raises(ValueError):
        build(
            output_schema=SchemaIdentity(
                name="other", version=1, sha256=_digest(OTHER_SCHEMA_BYTES)
            )
        )
    with pytest.raises(ValueError):
        build(outputs=())
    with pytest.raises(ValueError):
        build(task=_scene(task_id="task-2").task)
    with pytest.raises(ValueError):
        build(checked_at=datetime(2026, 9, 12, 8, 55))
    with pytest.raises(ValueError):
        build(recorded_at="2026-09-12T09:00:00Z")  # type: ignore[arg-type]
    # The receipt schema version is the exact integer 1: a bool, an
    # unknown version, a wrong version, and a coerced spelling all
    # fail closed at the value itself.
    with pytest.raises(ValueError):
        build(receipt_schema_version=True)
    with pytest.raises(ValueError):
        build(receipt_schema_version=0)
    with pytest.raises(ValueError):
        build(receipt_schema_version=2)
    with pytest.raises(ValueError):
        build(receipt_schema_version="1")  # type: ignore[arg-type]


def test_receipt_construction_rejects_checked_at_outside_the_bundle_window():
    # The receipt re-checks the gateway bundle's own time invariant —
    # result.finished_at <= checked_at < task.deadline — with fixed
    # value-free rejections, so even a receipt whose fingerprint and
    # receipt id were recomputed for the invalid checked_at (every
    # other invariant self-consistent) still fails closed.
    scene = _scene()
    recorded_at = CHECKED_AT + timedelta(minutes=1)

    def build(checked_at: datetime) -> AgentAcceptanceReceipt:
        fingerprint = agent_acceptance_semantic_fingerprint(
            scene.task, scene.result, checked_at
        )
        return AgentAcceptanceReceipt(
            receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
            receipt_id=derive_agent_acceptance_receipt_id("key-1", fingerprint),
            idempotency_key="key-1",
            semantic_fingerprint=fingerprint,
            task=scene.task,
            result=scene.result,
            output_schema=scene.task.output_schema,
            outputs=tuple(output.artifact for output in scene.result.outputs),
            checked_at=checked_at,
            recorded_at=recorded_at,
        )

    # The window is inclusive at finished_at and exclusive at deadline:
    # both boundary spellings still construct.
    assert build(FINISHED).checked_at == FINISHED
    assert build(DEADLINE - MICROSECOND).checked_at == DEADLINE - MICROSECOND

    invalid_windows = {
        "before-finished": (
            FINISHED - MICROSECOND,
            "checked_at cannot precede the result finished_at",
        ),
        "at-deadline": (
            DEADLINE,
            "checked_at must precede the task deadline",
        ),
        "after-deadline": (
            DEADLINE + MICROSECOND,
            "checked_at must precede the task deadline",
        ),
    }
    for label, (checked_at, message) in invalid_windows.items():
        with pytest.raises(ValueError) as excinfo:
            build(checked_at)
        # The fixed rejection never echoes a timestamp or any value.
        assert str(excinfo.value) == message, label
        assert str(checked_at) not in str(excinfo.value), label


def test_receipt_schema_version_field_and_payload_stay_consistent(tmp_path):
    scene = _scene()
    with _open(tmp_path) as store:
        receipt = store.acceptance_repository().accept("key-1", _accepted(scene))
        row = store.conn.execute(
            "SELECT * FROM agent_acceptance_receipts"
        ).fetchone()

    payload = json.loads(row["payload_json"])
    assert payload["receipt_schema_version"] == (
        AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION
    )
    assert payload["receipt_schema_version"] == receipt.receipt_schema_version
    decoded = decode_agent_acceptance_receipt(row)
    assert decoded.receipt_schema_version == receipt.receipt_schema_version
    assert type(decoded.receipt_schema_version) is int


def test_receipt_exposes_no_promotion_or_authority_surface():
    receipt_names = set(vars(AgentAcceptanceReceipt))
    for name in receipt_names:
        lowered = name.lower()
        assert "promot" not in lowered, name
        assert "authorit" not in lowered, name
        assert "publish" not in lowered, name
    for module in (agent_receipt_module, agent_acceptance_module):
        for name in vars(module):
            lowered = name.lower()
            assert "promot" not in lowered, name
    for attribute in dir(AgentAcceptanceReceipt):
        lowered = attribute.lower()
        assert "promot" not in lowered, attribute
        assert "authorit" not in lowered, attribute


def test_schema_check_constraints_reject_invalid_receipt_writes(tmp_path):
    path = tmp_path / "v3-acceptance.db"
    with _open(tmp_path):
        pass
    scene = _scene()
    payload = encode_agent_acceptance_payload(
        scene.task, scene.result, scene.checked_at
    )
    valid = {
        "receipt_id": derive_agent_acceptance_receipt_id(
            "key-1",
            agent_acceptance_semantic_fingerprint(
                scene.task, scene.result, scene.checked_at
            ),
        ),
        "idempotency_key": "key-1",
        "semantic_fingerprint": agent_acceptance_semantic_fingerprint(
            scene.task, scene.result, scene.checked_at
        ),
        "task_id": scene.task.identity.task_id,
        "invocation_id": scene.task.expected_provenance.invocation_id,
        "schema_name": scene.task.output_schema.name,
        "schema_version": scene.task.output_schema.version,
        "schema_sha256": scene.task.output_schema.sha256,
        "checked_at": format_utc(scene.checked_at),
        "recorded_at": format_utc(CHECKED_AT + timedelta(minutes=1)),
        "payload_json": payload,
    }
    conn = sqlite3.connect(str(path))
    try:

        def insert(**overrides):
            row = dict(valid)
            row.update(overrides)
            columns = ", ".join(row)
            placeholders = ", ".join("?" for _ in row)
            conn.execute(
                f"INSERT INTO agent_acceptance_receipts ({columns}) "
                f"VALUES ({placeholders})",
                tuple(row.values()),
            )
            conn.commit()

        insert()
        with pytest.raises(sqlite3.IntegrityError):
            insert(
                idempotency_key="key-2",
                receipt_id=derive_agent_acceptance_receipt_id(
                    "key-2", valid["semantic_fingerprint"]
                ),
                semantic_fingerprint="F" * 64,
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert(
                idempotency_key="key-3",
                receipt_id=derive_agent_acceptance_receipt_id(
                    "key-3", valid["semantic_fingerprint"]
                ),
                schema_version="three",
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert(
                idempotency_key="key-4",
                receipt_id=derive_agent_acceptance_receipt_id(
                    "key-4", valid["semantic_fingerprint"]
                ),
                schema_version=0,
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert(
                idempotency_key="key-5",
                receipt_id=derive_agent_acceptance_receipt_id(
                    "key-5", valid["semantic_fingerprint"]
                ),
                schema_sha256="A" * 64,
            )
        with pytest.raises(sqlite3.IntegrityError):
            # The unique idempotency key is the replay edge.
            insert()
    finally:
        conn.rollback()
        conn.close()


ACCEPTANCE_FORBIDDEN_FRAGMENTS = (
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "os.system",
    "shutil",
    "Popen",
    "pathlib",
    "write_text",
    "read_text",
    "os.replace",
    "os.rename",
    "os.remove",
    "os.unlink",
    "tempfile",
)


def test_acceptance_modules_do_no_file_network_or_process_io():
    for module in (agent_receipt_module, agent_acceptance_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for fragment in ACCEPTANCE_FORBIDDEN_FRAGMENTS:
            assert fragment not in source, (module.__name__, fragment)


def test_acceptance_modules_import_only_stdlib_and_v3_contracts():
    allowed_stdlib = {
        "__future__",
        "json",
        "dataclasses",
        "datetime",
        "typing",
        "sqlite3",
    }
    for module in (agent_receipt_module, agent_acceptance_module):
        tree = ast.parse(
            Path(module.__file__).read_text(encoding="utf-8"),
            filename=str(module.__file__),
        )
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        for name in imported:
            assert name in allowed_stdlib or name.startswith(
                ("trader.agents", "trader.persistence")
            ), (module.__name__, name)
    # The codec owns no connection or transaction.
    assert "sqlite3" not in {
        alias.name
        for node in ast.walk(
            ast.parse(Path(agent_receipt_module.__file__).read_text(encoding="utf-8"))
        )
        if isinstance(node, ast.Import)
        for alias in node.names
    }


def test_no_v2_production_module_imports_the_acceptance_authority():
    v3_packages = {"application", "compat", "domain", "jobs", "persistence"}
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    forbidden = (
        "agent_acceptance",
        "agent_receipt",
        "AgentAcceptanceRepository",
        "AgentAcceptanceReceipt",
        "acceptance_repository",
    )
    violations: list[str] = []

    def imported_modules(tree: ast.AST) -> set[str]:
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
                names.update(
                    f"{node.module}.{alias.name}"
                    for alias in node.names
                    if alias.name != "*"
                )
        return names

    scanned: set[str] = set()
    for path in sorted(trader_root.rglob("*.py")):
        relative = path.relative_to(trader_root).parts
        if relative[0] in v3_packages:
            continue
        scanned.add("/".join(relative))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for name in sorted(imported_modules(tree)):
            if any(fragment in name for fragment in forbidden):
                violations.append(f"{path}: imports {name}")

    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(root_entry.read_text(encoding="utf-8"), filename="trader.py")
    for name in sorted(imported_modules(tree)):
        if any(fragment in name for fragment in forbidden):
            violations.append(f"{root_entry}: imports {name}")

    assert {
        "cli.py",
        "operations.py",
        "automation.py",
        "storage.py",
        "execution.py",
        "approvals.py",
    } <= scanned
    assert violations == []


# ---------------------------------------------------------------------- --
# Matrix 8: schema generation 7 — the exact v6 -> v7 migration evidence.
# ---------------------------------------------------------------------- --

NOW_JOBS = datetime(2026, 9, 10, 0, 0, tzinfo=UTC)
SCAN_AT = NOW_JOBS + timedelta(minutes=30)
SCHEDULED_AT = NOW_JOBS + timedelta(minutes=10)
LEASE_UNTIL = NOW_JOBS + timedelta(minutes=45)
JOB_SHA = "a" * 64
JOB_INPUT_REF = "runs/run-1/research/candidate-1.json"
FULL_LEDGER = [
    (1, "candidate-store-v1"),
    (2, "job-store-v1"),
    (3, "job-transition-events-v1"),
    (4, "job-lease-renewal-v1"),
    (5, "job-expired-lease-reclaim-v1"),
    (6, "job-deadline-due-selection-v1"),
    (7, "agent-acceptance-receipts-v1"),
    (8, "agent-artifact-publications-v1"),
    (9, "daily-review-sidecar-checkpoints-v1"),
    (10, "daily-review-sidecar-prepare-manifests-v1"),
    (11, "daily-review-sidecar-spawn-attempt-requests-v1"),
    (12, "daily-review-sidecar-spawn-provider-outcomes-v1"),
    (13, "daily-review-sidecar-spawn-provider-reconciliations-v1"),
    (14, "daily-review-sidecar-child-job-bindings-v1"),
    (15, "daily-review-sidecar-prepare-task-binding-evidence-v1"),
]
V6_LEDGER = FULL_LEDGER[:6]
V6_RECORDED_AT = NOW_JOBS + timedelta(minutes=2)


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _ledger(path: Path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            (row[0], row[1])
            for row in conn.execute(
                "SELECT version, name FROM v3_schema_migrations ORDER BY version"
            )
        ]
    finally:
        conn.close()


def _table_names(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()


def _dump_tables(path: Path, tables: tuple[str, ...]) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            table: [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
            for table in tables
        }
    finally:
        conn.close()


#: The frozen v6 schema fixture: test-owned immutable SQL holding the
#: exact 13 DDL statements rendered from
#: ``trader/persistence/schema.py`` at the baseline v6 commit
#: 80647eb077da41d14ea775b48c665296980fe633 (``V3_SCHEMA_VERSION = 6``,
#: the last v6 binary). The fixture is copied, never derived: it is
#: not regenerated from current code and the builder below never
#: consults the current cumulative initializer, ``_ddl_statements``,
#: the per-generation DDL helpers, or any v7 statement set, and never
#: initializes v7 and deletes/drops v7 state.
_V6_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v6.sql"

#: The v6-era application id (big-endian ASCII ``"V3C1"``), frozen with
#: the baseline schema instead of read from the current schema module.
_V6_APPLICATION_ID = 0x56334331


def _frozen_v6_ddl_statements() -> tuple[str, ...]:
    """Read the frozen fixture as its exact ordered v6 statements.

    The split is deterministic for this fixture: the frozen DDL carries
    no semicolon inside any string literal, so each separator terminates
    exactly one statement, in the baseline's cumulative order.
    """
    text = _V6_SCHEMA_FIXTURE.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _build_v6_store(path: Path) -> Path:
    """Create a genuine synthetic schema-v6 store directly.

    The file is built the way a v6-era binary left it: the frozen
    baseline v6 schema statements and the exact v1..v6 ledger rows are
    applied over one raw connection — never through the current v7
    cumulative initializer or DDL helpers, and never by deleting or
    dropping v7 state — with representative committed candidate,
    candidate-event, legacy-import, job, job-event and due-selection
    rows written through the pre-v7 codecs (the candidate, event,
    import, job-transition and due-selection contracts all predate
    schema v7), exactly as the v6-era writers produced them.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"PRAGMA application_id = {_V6_APPLICATION_ID}")
        for statement in _frozen_v6_ddl_statements():
            conn.execute(statement)
        for version, name in V6_LEDGER:
            conn.execute(
                "INSERT INTO v3_schema_migrations(version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (version, name, format_utc(NOW_JOBS)),
            )
        _insert_representative_v6_rows(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return path


def _insert_representative_v6_rows(conn) -> None:
    """Fill every pre-v7 surface with representative committed rows."""

    # One native candidate projection at version 1...
    conn.execute(
        """
        INSERT INTO candidates (
          candidate_id, workflow_id, candidate_key, market_id, event_id,
          state, terminal_reason_code, terminal_reason_detail, version,
          strategy_id, approval_fingerprint, origin_kind, created_at,
          updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "cand-m001",
            "workflow-1",
            "m001",
            "market-m001",
            "event-1",
            CandidateState.T24_RESEARCH_PENDING.value,
            None,
            None,
            1,
            None,
            None,
            "native",
            format_utc(NOW_JOBS),
            format_utc(NOW_JOBS + timedelta(minutes=1)),
        ),
    )
    # ...with its one transition event, fingerprinted through the
    # pre-v7 candidate codec exactly as the v6 writer did.
    command = CandidateTransition(
        target_state=CandidateState.T24_RESEARCH_PENDING,
        expected_version=0,
        idempotency_key="k1",
        input_fingerprint=JOB_SHA,
        evidence=(EvidenceRef(ref="artifact://step-1", sha256="b" * 64),),
        occurred_at=NOW_JOBS + timedelta(minutes=1),
        actor="test-kernel",
        originating_job_id="job-a",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )
    conn.execute(
        """
        INSERT INTO candidate_events (
          schema_version, candidate_id, prior_state, result_state,
          prior_version, result_version, idempotency_key,
          semantic_fingerprint, input_fingerprint, evidence_json,
          occurred_at, actor, terminal_reason_code,
          terminal_reason_detail, strategy_id, approval_fingerprint,
          originating_job_id, originating_attempt, occurrence_id,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            CANDIDATE_EVENT_SCHEMA_VERSION,
            "cand-m001",
            CandidateState.DISCOVERED.value,
            CandidateState.T24_RESEARCH_PENDING.value,
            0,
            1,
            command.idempotency_key,
            transition_semantic_fingerprint(command),
            command.input_fingerprint,
            canonical_json(evidence_payload(command.evidence)),
            format_utc(command.occurred_at),
            command.actor,
            None,
            None,
            None,
            None,
            command.originating_job_id,
            command.originating_attempt,
            command.occurrence_id,
            format_utc(V6_RECORDED_AT),
        ),
    )
    # One legacy-import audit row the v6 writer left unresolved.
    export = LegacyCandidateExport(
        source_ref="export://20260910/m001",
        source_hash="b" * 64,
        workflow_id="workflow-2",
        candidate_key="m001x",
        market_id="market-m001x",
        event_id="event-2",
        state=CandidateState.NO_TRADE,
        version=7,
        terminal_reason=None,
        strategy_id=None,
        approval_fingerprint=None,
        created_at=NOW_JOBS,
        updated_at=NOW_JOBS,
        snapshot_hash=JOB_SHA,
    )
    conn.execute(
        """
        INSERT INTO legacy_imports (
          source_ref, source_hash, status, candidate_id, snapshot_hash,
          semantic_fingerprint, record_json, reason, imported_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            export.source_ref,
            export.source_hash,
            "legacy_unresolved",
            None,
            export.snapshot_hash,
            legacy_semantic_fingerprint(export),
            legacy_record_json(export),
            "invalid_snapshot_hash",
            format_utc(V6_RECORDED_AT),
        ),
    )

    # Two scheduled jobs, each claimed once through the pure kernel:
    # job-a by an explicit claim command, job-b by the recorded
    # due-selection outcome referencing its transition event.
    def scheduled_job(job_id: str, deadline: datetime) -> DomainJob:
        return DomainJob(
            identity=JobIdentity(
                job_id=job_id,
                job_type="t2.research",
                subject_type=JobSubjectType.CANDIDATE,
                subject_id=f"candidate-{job_id}",
                idempotency_key=f"idem-{job_id}",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=deadline,
            attempt_count=0,
            max_attempts=3,
            input_ref=JOB_INPUT_REF,
            input_hash=JOB_SHA,
            created_at=NOW_JOBS - timedelta(minutes=5),
        )

    def claim(key: str, token: str) -> JobTransition:
        return JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key=key,
            expected_attempt_count=0,
            occurred_at=SCAN_AT,
            lease_owner="worker-v6",
            claim_token=token,
            lease_until=LEASE_UNTIL,
        )

    selection = JobDueSelectionRequest(
        idempotency_key="sel-v6",
        occurred_at=SCAN_AT,
        lease_owner="worker-v6",
        claim_token="token-v6b",
        lease_until=LEASE_UNTIL,
        error_classification=ErrorClassification(
            error_class=ErrorClass.DEADLINE_EXPIRED,
            error_scope=ErrorScope.OCCURRENCE,
        ),
    )
    claims = (
        ("job-a", NOW_JOBS + timedelta(hours=1), claim("claim-1", "token-v6"), None),
        (
            "job-b",
            NOW_JOBS + timedelta(hours=2),
            claim("sel-v6", "token-v6b"),
            selection,
        ),
    )
    selection_event_id: int | None = None
    for job_id, deadline, job_command, request in claims:
        prior = scheduled_job(job_id, deadline)
        result = apply_job_transition(prior, job_command)
        _insert_v6_job_row(conn, result.job)
        event_id = _insert_v6_transition_event(conn, prior, job_command, result)
        if request is not None:
            selection_event_id = event_id
    conn.execute(
        """
        INSERT INTO job_due_selections (
          idempotency_key, fingerprint, request_json, outcome, event_id,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            selection.idempotency_key,
            job_due_selection_semantic_fingerprint(selection),
            encode_selection_request(selection),
            "claimed",
            selection_event_id,
            format_utc(V6_RECORDED_AT),
        ),
    )


def _insert_v6_job_row(conn, job: DomainJob) -> None:
    """The v6 job-projection writer: one typed column per field."""
    classification = job.error_classification
    conn.execute(
        """
        INSERT INTO jobs (
          job_id, job_type, subject_type, subject_id, idempotency_key,
          status, scheduled_at, deadline_at, attempt_count, max_attempts,
          lease_owner, claim_token, lease_until, input_ref, input_hash,
          output_ref, output_hash, error_class, error_scope, runtime_ref,
          created_at, started_at, completed_at
        ) VALUES (
          ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
          ?, ?, ?
        )
        """,
        (
            job.identity.job_id,
            job.identity.job_type,
            job.identity.subject_type.value,
            job.identity.subject_id,
            job.identity.idempotency_key,
            job.status.value,
            format_utc(job.scheduled_at),
            format_utc(job.deadline_at),
            job.attempt_count,
            job.max_attempts,
            job.lease_owner,
            job.claim_token,
            None if job.lease_until is None else format_utc(job.lease_until),
            job.input_ref,
            job.input_hash,
            job.output_ref,
            job.output_hash,
            None
            if classification is None
            else classification.error_class.value,
            None
            if classification is None
            else classification.error_scope.value,
            job.runtime_ref,
            format_utc(job.created_at),
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
        ),
    )


def _insert_v6_transition_event(conn, prior, command, result) -> int:
    """The v6 transition-event ledger writer; returns the event id."""
    prior_json, command_json, result_json = encode_event_payloads(
        prior, command, result
    )
    cursor = conn.execute(
        """
        INSERT INTO job_transition_events (
          schema_version, job_id, sequence, idempotency_key, fingerprint,
          prior_job_json, command_json, result_json, prior_status,
          result_status, prior_attempt_count, result_attempt_count,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            JOB_TRANSITION_EVENT_SCHEMA_VERSION,
            prior.identity.job_id,
            1,
            command.idempotency_key,
            job_transition_semantic_fingerprint(command),
            prior_json,
            command_json,
            result_json,
            result.prior_status.value,
            result.result_status.value,
            result.prior_attempt_count,
            result.result_attempt_count,
            format_utc(V6_RECORDED_AT),
        ),
    )
    return int(cursor.lastrowid)


REPRESENTATIVE_TABLES = (
    "candidates",
    "candidate_events",
    "legacy_imports",
    "legacy_import_quarantine",
    "jobs",
    "job_transition_events",
    "job_due_selections",
)


def test_v6_builder_is_frozen_independently_of_current_ddl_helpers(
    tmp_path, monkeypatch
):
    # Adversarial proof that the v6 fixture never derives from the
    # current schema code: with the cumulative initializer, the
    # cumulative DDL, the frozen module-level _DDL tuple, and every
    # per-generation DDL helper (v7 included) poisoned to fail, the
    # frozen fixture still builds a genuine exact-v6 store.
    def poisoned(*args, **kwargs):
        raise AssertionError(
            "the frozen v6 fixture must not call the current DDL helpers"
        )

    class _PoisonedDDL:
        def __iter__(self):
            raise AssertionError(
                "the frozen v6 fixture must not read the current _DDL"
            )

    monkeypatch.setattr(schema_module, "_ddl_statements", poisoned)
    monkeypatch.setattr(schema_module, "_DDL", _PoisonedDDL())
    monkeypatch.setattr(
        schema_module, "_agent_acceptance_receipts_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_job_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_job_transition_events_ddl_statements", poisoned
    )
    monkeypatch.setattr(
        schema_module, "_job_due_selections_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "initialize_store", poisoned)
    monkeypatch.setattr(schema_module, "upgrade_store", poisoned)

    path = _build_v6_store(tmp_path / "frozen-v6.db")
    assert "agent_acceptance_receipts" not in _table_names(path)
    assert _ledger(path) == V6_LEDGER
    conn = sqlite3.connect(str(path))
    try:
        stamped = conn.execute("PRAGMA application_id").fetchone()[0]
    finally:
        conn.close()
    # The v6-era marker itself, not a value read from current code.
    assert stamped == 0x56334331

    # The poison is lifted only for the current binary's own open path:
    # the frozen v6 store still upgrades through the registered v7 step.
    monkeypatch.undo()
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "agent_acceptance_receipts" in _table_names(path)
        assert store.job_repository().get("job-a") is not None


def test_exact_v6_store_upgrades_to_v7_preserving_every_row(tmp_path):
    path = _build_v6_store(tmp_path / "migrate-v6.db")

    # The fixture is a genuine exact-v6 store: no v7 table, exact
    # v1..v6 ledger, created without ever initializing v7.
    assert "agent_acceptance_receipts" not in _table_names(path)
    assert _ledger(path) == V6_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)
    assert len(before["candidates"]) == 1
    assert len(before["candidate_events"]) == 1
    assert len(before["legacy_imports"]) == 1
    assert len(before["jobs"]) == 2
    assert len(before["job_transition_events"]) == 2
    assert len(before["job_due_selections"]) == 1

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "agent_acceptance_receipts" in _table_names(path)
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        # The pre-v7 rows stay readable through the current readers.
        assert store.job_repository().get("job-a") is not None
        assert store.job_repository().get("job-b") is not None
        # The migrated v7 store accepts and replays receipts.
        scene = _scene()
        receipt = store.acceptance_repository().accept("key-1", _accepted(scene))
        assert (
            store.acceptance_repository().accept("key-1", _accepted(scene)) == receipt
        )

    # An exact v7 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_v6_to_v7_migration_rolls_back_ddl_and_ledger_together(tmp_path):
    path = _build_v6_store(tmp_path / "rollback-v6.db")

    original = schema_module.format_utc

    def injected(moment):
        raise RuntimeError("injected migration failure")

    schema_module.format_utc = injected
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        with pytest.raises(RuntimeError, match="injected"):
            schema_module.upgrade_store(conn)
    finally:
        schema_module.format_utc = original
        conn.close()

    # The failed migration wrote neither the table nor the ledger row.
    assert "agent_acceptance_receipts" not in _table_names(path)
    assert _ledger(path) == V6_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER
        assert "agent_acceptance_receipts" in _table_names(path)


def test_fresh_initialization_and_exact_v7_reopen(tmp_path):
    path = tmp_path / "fresh-v7.db"
    with _open(tmp_path, "fresh-v7.db") as store:
        assert V3_SCHEMA_VERSION == 15
        columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(agent_acceptance_receipts)"
            )
        }
        assert columns == frozenset(RECEIPT_COLUMNS)
        assert _ledger(path) == FULL_LEDGER

    def ledger_with_timestamps():
        conn = sqlite3.connect(str(path))
        try:
            return [
                tuple(row)
                for row in conn.execute(
                    "SELECT version, name, applied_at FROM "
                    "v3_schema_migrations ORDER BY version"
                )
            ]
        finally:
            conn.close()

    first = ledger_with_timestamps()
    with CandidateStore.open(path) as store:
        assert ledger_with_timestamps() == first
        store.acceptance_repository()
    assert ledger_with_timestamps() == first


def test_partial_v7_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v6 ledger already carrying the v7-owned table is an ambiguous
    # partial future generation: rejected before any write.
    path = _build_v6_store(tmp_path / "partial-v6.db")
    _mutate(
        path,
        "CREATE TABLE agent_acceptance_receipts ("
        "receipt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, "
        "semantic_fingerprint TEXT NOT NULL, task_id TEXT NOT NULL, "
        "invocation_id TEXT NOT NULL, schema_name TEXT NOT NULL, "
        "schema_version INTEGER NOT NULL, schema_sha256 TEXT NOT NULL, "
        "checked_at TEXT NOT NULL, recorded_at TEXT NOT NULL, "
        "payload_json TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == V6_LEDGER

    # A far-lower ledger carrying the v7 table is equally rejected
    # before any lower migration commits: the mutated file is the
    # deliberately ambiguous fixture, never a migration input.
    far = _build_v6_store(tmp_path / "partial-v2.db")
    _mutate(
        far,
        "DELETE FROM v3_schema_migrations WHERE version >= 3",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
        "CREATE TABLE agent_acceptance_receipts (receipt_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(far)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(far) == FULL_LEDGER[:2]


def test_v7_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 7",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'agent-acceptance-receipts-v1' WHERE version = 6",
            "malformed_schema",
        ),
        "newer": (
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (16, 'future', '2027-01-01T00:00:00Z')",
            "newer_schema",
        ),
    }
    for label, (statement, reason) in cases.items():
        path = tmp_path / f"ledger-{label}.db"
        with _open(tmp_path, f"ledger-{label}.db"):
            pass
        _mutate(path, statement)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == reason, label
        # Never mutated toward repair: the ambiguous history stands.
        assert _ledger(path) != FULL_LEDGER, label


def test_older_binary_v6_view_fences_a_v7_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v7.db"
    with _open(tmp_path, "fence-v7.db"):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 6)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:6]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER


def test_concurrent_exact_v6_opens_leave_one_exact_v7_generation(tmp_path, monkeypatch):
    path = _build_v6_store(tmp_path / "race-v6.db")

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            # The rival completes the whole v6 -> v7 upgrade (and
            # closes cleanly) while the observed ledger read is in
            # flight; this opener re-reads under the write lock.
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-a") is not None
        finally:
            state["injecting"] = False
        # The stale observation this opener actually made.
        return list(schema_module.V3_LEDGER_HISTORY[:6])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 7"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0] == 15
        )
    finally:
        conn.close()

    # A third open of the single exact current generation is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER
