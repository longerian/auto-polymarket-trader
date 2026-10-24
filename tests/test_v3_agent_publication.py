"""V3-03C2b: immutable filesystem publication and crash recovery
(trader/persistence/agent_publication.py, publication_repository.py).

Hermetic tmp_path coverage for the Codex-approved C2b contract in
``docs/architecture/v3-03c2b-immutable-publication-plan.md``, following
its acceptance and adversarial matrix:

1. only a same-store committed, strictly decoded C2a receipt can
   prepare; fresh gateway/result/bundle/receipt objects, backend
   declarations, and caller proofs are absent from the API and fail
   static and runtime boundary tests;
2. every receipt/source/output/root/target semantic changes the intent
   fingerprint while the key, the nonce, and timestamps follow their
   excluded/operational roles;
3. the full ordered source set is reopened and hash-verified on every
   attempt — missing, changed, reordered, duplicate, aliased,
   hard-linked, non-regular, or unstable sources never publish or
   commit;
4. same-key replay/restart returns the original PREPARED/COMMITTED
   values; different semantics conflict; the output and target unique
   edges fence alternate keys;
5. genuine separate-connection races prove at most one publisher and
   exact same/different-semantics outcomes;
6. path traversal, absolute/UNC/drive paths, slash variants, case and
   Unicode aliases, reserved Windows names, symlink/junction/reparse
   aliases, root escapes, non-regular files, parent swaps, and
   uncontrolled directories fail closed on Windows and Linux (native
   tests plus explicit platform-branch fakes where required);
7. pre-existing targets of different or identical bytes, target/source
   aliases, and target mutation after commit never trigger overwrite,
   adoption, or repair;
8. failure injection covers every row of the plan's crash matrix,
   including commit uncertainty, a real database lock, owner/temp
   creation, partial writes, file fsync, the hard link, directory
   fsync (both platform branches — including a swap-open-restore of
   the bound parent pathname and symlink/non-regular leaf swaps at
   the durability reopen), reopen/stat/hash, and cleanup;
   recovery never invokes a backend or gateway;
9. corrupt intent/commit canonical payloads and duplicated
   lookup/stat columns fail closed without normalization, repair, or
   leaked values;
10. AST/import tests prove no V2, OpenClaw/subprocess/network,
    production data, Candidate/Job, scheduler, strategy/risk/approval/
    execution, or other production consumer; COMMITTED grants no
    downstream authority;
11. the schema generation 8 migration evidence: a genuine frozen v7
    store built directly from the test-owned frozen v7 schema fixture
    (the exact baseline v7 DDL rendered from commit
    f97b83ef3a966b99aac949152227482fbd222062, proven independent of
    the current cumulative/v8 DDL helpers by poisoning) with
    representative candidate, candidate-event, legacy-import, job,
    job-event, due-selection and C2a receipt rows upgrades to v8
    preserving every row byte-for-byte, DDL and ledger roll back
    together, fresh initialization and exact-current no-op reopen,
    one exact v8 generation from a concurrent exact-v7 open, partial
    v8 tables under lower ledgers, gapped/duplicated/unknown/newer
    histories, and the older-binary v7 view all fail closed without
    lower migration or repair.

The V2-shaped, mixed-marker, foreign-application, live-V2-path and
symlink refusals remain covered green by the candidate-store suite.
The live V2 ``data/trader.db`` is never opened, moved, or written.
"""

import ast
import dataclasses
import json
import os
import sqlite3
import threading
import traceback
import tracemalloc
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
    GatewayOutcome,
    GatewayReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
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
    AgentPublicationRecord,
    AgentPublicationState,
    CandidateStore,
    job_transition_semantic_fingerprint,
    legacy_record_json,
    legacy_semantic_fingerprint,
    transition_semantic_fingerprint,
)
from trader.persistence import agent_publication as agent_publication_module
from trader.persistence import publication_repository as publication_module
from trader.persistence import schema as schema_module
from trader.persistence.agent_publication import (
    AGENT_PUBLICATION_ID_PREFIX,
    AGENT_PUBLICATION_INTENT_SCHEMA_VERSION,
    AgentPublicationBoundSource,
    AgentPublicationIntent,
    AgentPublicationRequestV1,
    AgentPublicationSourceBinding,
    build_publication_intent,
    decode_publication_commit,
    decode_publication_intent,
    derive_agent_publication_id,
    derive_publication_target_identity,
    derive_publication_temp_paths,
    encode_publication_intent_payload,
    publication_intent_semantic_fingerprint,
    require_publication_source_path,
    require_publication_target_path,
)
from trader.persistence.agent_receipt import (
    AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
    AgentAcceptanceReceipt,
    agent_acceptance_semantic_fingerprint,
    decode_agent_acceptance_receipt,
    derive_agent_acceptance_receipt_id,
    encode_agent_acceptance_payload,
)
from trader.persistence.errors import (
    AgentPublicationConflict,
    AgentPublicationCorruption,
    AgentPublicationError,
    AgentPublicationFilesystemError,
    AgentPublicationReason,
    AgentPublicationRejection,
    AgentPublicationSourceFailure,
    AgentPublicationStage,
    AgentPublicationStoreError,
    V3StoreIdentityError,
)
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
from trader.persistence.publication_repository import (
    _PUBLICATION_REPOSITORY_CAPABILITY,
    AgentPublicationRepository,
)
from trader.persistence.serialization import (
    canonical_json,
    evidence_payload,
    format_utc,
)

# ---------------------------------------------------------------------- --
# Hermetic scene: one accepted gateway invocation over fake ports,
# its committed C2a receipt, and one controlled publication root.
# ---------------------------------------------------------------------- --

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 12, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 9, 12, 8, 20, tzinfo=UTC)
FINISHED = datetime(2026, 9, 12, 8, 40, tzinfo=UTC)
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
PROMPT = ArtifactRef(ref="run-42-brief", sha256="a" * 64)
INPUT_REF = ArtifactRef(ref="run-42-input", sha256="d" * 64)
EXEC_BYTES = b'{"invocation":"inv-7f3a"}'
OUT_1_BYTES = b'{"subject_id":"cand-9","ranking":{"home":5}}'
OUT_2_BYTES = b'{"subject_id":"cand-9","ranking":{"home":4}}'
OUT_1_REF = "run-42-output-1"
OUT_2_REF = "run-42-output-2"

SOURCE_1_PATH = "staging/run-42/out-1.json"
SOURCE_2_PATH = "staging/run-42/out-2.json"
TARGET_PATH = "published/run-42/out-2.json"


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _schema() -> SchemaIdentity:
    return SchemaIdentity(
        name="football_1x2_research", version=3, sha256=_digest(SCHEMA_BYTES)
    )


def _scene(
    *,
    task_id: str = "task-1",
    outputs: tuple[bytes, ...] = (OUT_1_BYTES, OUT_2_BYTES),
) -> SimpleNamespace:
    schema = _schema()
    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity(task_id, "t24_research", "cand-9"),
        model_request=ModelRequest(
            primary=PRIMARY, capability="deep-research", fallbacks=(FALLBACK_MODEL,)
        ),
        input_refs=(INPUT_REF,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=DEADLINE,
        tool_policy=ToolPolicy((ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)),
        output_schema=schema,
        expected_provenance=ExpectedProvenance(
            invocation_id="inv-7f3a", prompt=PROMPT, code_revision="b" * 40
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
    execution = ArtifactRef("run-42-execution", _digest(EXEC_BYTES))
    contents[execution.ref] = EXEC_BYTES
    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.VALID,
        errors=(),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=PRIMARY,
            effective=PRIMARY,
            execution=execution,
        ),
        outputs=tuple(output_artifacts),
        usage=None,
    )
    return SimpleNamespace(
        task=task,
        result=result,
        schema=schema,
        artifacts=contents,
        checked_at=CHECKED_AT,
    )


class _SequencedClock:
    def __init__(self, reads: list[datetime]) -> None:
        self._reads = reads
        self._index = 0

    def now(self) -> datetime:
        value = self._reads[min(self._index, len(self._reads) - 1)]
        self._index += 1
        return value


class _StaticBackend:
    def __init__(self, template: AgentResult) -> None:
        self.template = template

    def run(self, task: AgentTask) -> AgentResult:
        return dataclasses.replace(self.template, task=task)


class _RefSource:
    def __init__(self, mapping: dict) -> None:
        self._mapping = dict(mapping)

    def read(self, ref) -> bytes:
        return self._mapping[ref.ref if hasattr(ref, "ref") else ref]


class _SchemaRegistry:
    def __init__(self, registry: dict) -> None:
        self._registry = dict(registry)

    def read(self, schema: SchemaIdentity) -> bytes:
        return self._registry[(schema.name, schema.version)]


class _TrustedPort:
    def verify(self, *args) -> bool:
        return True

    def validate(self, *args) -> bool:
        return True


def _accepted(scene: SimpleNamespace) -> GatewayOutcome:
    outcome = AgentGateway(
        backend=_StaticBackend(scene.result),
        artifacts=_RefSource(scene.artifacts),
        schemas=_SchemaRegistry(
            {(scene.schema.name, scene.schema.version): SCHEMA_BYTES}
        ),
        evidence=_TrustedPort(),
        validator=_TrustedPort(),
        clock=_SequencedClock([T1, T2, T3, T4, T5, T6, scene.checked_at]),
    ).run(scene.task)
    assert outcome.reason is GatewayReason.ACCEPTED
    return outcome


def _root(tmp_path: Path, *, name: str = "pubroot") -> Path:
    """One controlled publication root with staged source bytes."""
    root = tmp_path / name
    for sub in ("staging", "published", ".publication-tmp"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "staging" / "run-42").mkdir(exist_ok=True)
    (root / "published" / "run-42").mkdir(exist_ok=True)
    (root / "staging" / "run-42" / "out-1.json").write_bytes(OUT_1_BYTES)
    (root / "staging" / "run-42" / "out-2.json").write_bytes(OUT_2_BYTES)
    return root


def _committed_store(
    tmp_path: Path, *, name: str = "v3-publication.db", key: str = "key-1"
):
    """Open a store holding one committed C2a receipt for the scene."""
    scene = _scene()
    path = tmp_path / name
    with CandidateStore.open(path) as store:
        receipt = store.acceptance_repository().accept(key, _accepted(scene))
    return path, receipt, scene


def _request(receipt_id: str, **overrides) -> AgentPublicationRequestV1:
    fields = dict(
        idempotency_key="pub-1",
        receipt_id=receipt_id,
        selected_output_ref=OUT_2_REF,
        sources=(
            AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
            AgentPublicationSourceBinding(OUT_2_REF, SOURCE_2_PATH),
        ),
        target_path=TARGET_PATH,
    )
    fields.update(overrides)
    return AgentPublicationRequestV1(**fields)


def _tmp_names(root: Path) -> list[str]:
    temporary = root / ".publication-tmp"
    return sorted(item.name for item in temporary.iterdir())


def _intents(store: CandidateStore) -> list[tuple]:
    return [
        tuple(row)
        for row in store.conn.execute(
            "SELECT * FROM agent_publication_intents ORDER BY publication_id"
        )
    ]


def _commits(store: CandidateStore) -> list[tuple]:
    return [
        tuple(row)
        for row in store.conn.execute(
            "SELECT * FROM agent_publication_commits ORDER BY publication_id"
        )
    ]


class _Injected(BaseException):
    """Stands in for process death: rollback, durable facts remain."""


class _InjectedError(Exception):
    """Ordinary injected failure: typed commit-uncertainty wrapping."""


# ---------------------------------------------------------------------- --
# Matrix 1: the sole input authority.
# ---------------------------------------------------------------------- --


def test_publish_persists_the_exact_immutable_publication(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        record = repo.publish(_request(receipt.receipt_id))

        assert record.state is AgentPublicationState.COMMITTED
        intent = record.intent
        assert intent.publication_id.startswith(AGENT_PUBLICATION_ID_PREFIX)
        assert type(intent.intent_schema_version) is int
        assert intent.intent_schema_version == AGENT_PUBLICATION_INTENT_SCHEMA_VERSION
        assert intent.receipt_id == receipt.receipt_id
        assert intent.receipt_fingerprint == receipt.semantic_fingerprint
        assert intent.sources == (
            AgentPublicationBoundSource(OUT_1_REF, _digest(OUT_1_BYTES), SOURCE_1_PATH),
            AgentPublicationBoundSource(OUT_2_REF, _digest(OUT_2_BYTES), SOURCE_2_PATH),
        )
        assert intent.selected_index == 1
        assert intent.selected_output_ref == OUT_2_REF
        assert intent.selected_output_sha256 == _digest(OUT_2_BYTES)
        assert len(intent.nonce) == 32
        assert isinstance(intent.prepared_at, datetime)

        commit = record.commit
        assert commit is not None
        assert commit.intent_fingerprint == intent.semantic_fingerprint
        assert commit.target_bytes == len(OUT_2_BYTES)
        assert commit.target_identity == derive_publication_target_identity(
            intent.root_identity, intent.target_path
        )
        assert isinstance(commit.committed_at, datetime)

        # The exact immutable bytes are the target; the temporary pair
        # is cleaned; the sources are untouched.
        target = root / "published" / "run-42" / "out-2.json"
        assert target.read_bytes() == OUT_2_BYTES
        assert _tmp_names(root) == []
        assert (root / "staging" / "run-42" / "out-1.json").read_bytes() == OUT_1_BYTES
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 1
        # The durable rows carry the canonical payload texts.
        row = store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        assert row["payload_json"] == encode_publication_intent_payload(intent)
        assert row["target_identity"] == commit.target_identity


def test_publish_requires_the_exact_request_type_and_committed_receipt(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        # A gateway outcome, bundle, result, or bare receipt value is
        # not a publication request.
        with pytest.raises(AgentPublicationRejection):
            repo.publish(_accepted(scene))  # type: ignore[arg-type]
        with pytest.raises(AgentPublicationRejection):
            repo.publish(receipt)  # type: ignore[arg-type]
        # No committed receipt under this identity in this store.
        with pytest.raises(AgentPublicationRejection) as excinfo:
            repo.publish(_request("agrec_" + "0" * 64))
        assert excinfo.value.reason is AgentPublicationReason.RECEIPT
        assert _intents(store) == []
        assert _tmp_names(root) == []


def test_source_bindings_must_equal_the_complete_ordered_receipt_outputs(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        # Reordered bindings, a dropped binding, an extra binding, and
        # a foreign ref all fail before any row or file appears.
        reorder = _request(
            receipt.receipt_id,
            sources=(
                AgentPublicationSourceBinding(OUT_2_REF, SOURCE_2_PATH),
                AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
            ),
        )
        # Every request-semantic refusal is the typed fixed-text
        # rejection: a raw ValueError never escapes the public API.
        with pytest.raises(AgentPublicationRejection) as reorder_error:
            repo.publish(reorder)
        assert reorder_error.value.reason is AgentPublicationReason.REQUEST
        assert reorder_error.value.stage is AgentPublicationStage.REQUEST
        with pytest.raises(AgentPublicationRejection):
            repo.publish(
                _request(
                    receipt.receipt_id,
                    selected_output_ref=OUT_1_REF,
                    sources=(AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),),
                )
            )
        with pytest.raises(AgentPublicationRejection):
            repo.publish(
                _request(
                    receipt.receipt_id,
                    sources=(
                        AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
                        AgentPublicationSourceBinding(OUT_2_REF, SOURCE_2_PATH),
                        AgentPublicationSourceBinding(
                            "run-42-output-9", "staging/x.json"
                        ),
                    ),
                )
            )
        # A selected ref that identifies no binding is refused by the
        # frozen request value itself, before the repository API.
        with pytest.raises(ValueError, match="exactly one"):
            _request(receipt.receipt_id, selected_output_ref="run-42-output-9")
        assert _intents(store) == []
        assert _tmp_names(root) == []
        assert not (root / "published" / "run-42" / "out-2.json").exists()


def test_public_request_surface_carries_no_gateway_or_caller_proof():
    # The frozen request value exposes exactly its five semantic
    # fields; no bundle, result, outcome, boolean, digest assertion, or
    # separately constructed receipt can be attached to it.
    fields = {
        name
        for name in vars(AgentPublicationRequestV1)
        if not name.startswith("_") and not name.startswith("__")
    }
    assert fields == {
        "idempotency_key",
        "receipt_id",
        "selected_output_ref",
        "sources",
        "target_path",
    }
    for name in fields:
        lowered = name.lower()
        assert "bundle" not in lowered, name
        assert "outcome" not in lowered, name
        assert "gateway" not in lowered, name
        assert "proof" not in lowered, name


# ---------------------------------------------------------------------- --
# Matrix 2: canonical semantics and fingerprint sensitivity.
# ---------------------------------------------------------------------- --


def _intent_for(
    tmp_path,
    *,
    target_path: str = TARGET_PATH,
    root_suffix: str = "",
    exact_root_suffix: str = "",
    root_inode: int = 0x22,
    selected_output_ref: str = OUT_2_REF,
    source_2_path: str = SOURCE_2_PATH,
) -> AgentPublicationIntent:
    path, receipt, scene = _committed_store(tmp_path, name="fp.db")
    root = _root(tmp_path, name="fp-root")
    request = AgentPublicationRequestV1(
        idempotency_key="pub-1",
        receipt_id=receipt.receipt_id,
        selected_output_ref=selected_output_ref,
        sources=(
            AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
            AgentPublicationSourceBinding(OUT_2_REF, source_2_path),
        ),
        target_path=target_path,
    )
    return build_publication_intent(
        idempotency_key=request.idempotency_key,
        receipt=receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_identity=str(root).replace(os.sep, "/").casefold() + root_suffix,
        resolved_root=str(root).replace(os.sep, "/") + exact_root_suffix,
        root_device=0x11,
        root_inode=root_inode,
        target_path=request.target_path,
        nonce="0" * 32,
        prepared_at=CHECKED_AT,
    )


def test_every_semantic_field_changes_the_fingerprint(tmp_path):
    base = _intent_for(tmp_path)
    differing = {
        "source-path": _intent_for(
            tmp_path, source_2_path="staging/run-42/out-2b.json"
        ),
        "target-path": _intent_for(
            tmp_path, target_path="published/run-42/out-2b.json"
        ),
        "root-identity": _intent_for(tmp_path, root_suffix="x"),
        "root-identity-word": _intent_for(tmp_path, root_inode=0x23),
        "selected-output": _intent_for(tmp_path, selected_output_ref=OUT_1_REF),
    }
    for label, variant in differing.items():
        assert variant.semantic_fingerprint != base.semantic_fingerprint, label

    # The receipt binding itself: another accepted invocation with a
    # different identity (task id) carries a different receipt
    # fingerprint and therefore changes the intent fingerprint.
    path, receipt, scene = _committed_store(tmp_path, name="fp2.db")
    other_scene = _scene(task_id="task-2")
    other_fingerprint = agent_acceptance_semantic_fingerprint(
        other_scene.task, other_scene.result, other_scene.checked_at
    )
    assert other_fingerprint != receipt.semantic_fingerprint
    root = _root(tmp_path, name="fp2-root")
    request = _request(receipt.receipt_id)
    with_receipt = build_publication_intent(
        idempotency_key=request.idempotency_key,
        receipt=receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_identity=str(root).replace(os.sep, "/").casefold(),
        resolved_root=str(root).replace(os.sep, "/"),
        root_device=0x11,
        root_inode=0x22,
        target_path=request.target_path,
        nonce="0" * 32,
        prepared_at=CHECKED_AT,
    )
    other_receipt = AgentAcceptanceReceipt(
        receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        receipt_id=derive_agent_acceptance_receipt_id("key-2", other_fingerprint),
        idempotency_key="key-2",
        semantic_fingerprint=other_fingerprint,
        task=other_scene.task,
        result=other_scene.result,
        output_schema=other_scene.schema,
        outputs=tuple(output.artifact for output in other_scene.result.outputs),
        checked_at=other_scene.checked_at,
        recorded_at=other_scene.checked_at,
    )
    with_other = build_publication_intent(
        idempotency_key=request.idempotency_key,
        receipt=other_receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_identity=str(root).replace(os.sep, "/").casefold(),
        resolved_root=str(root).replace(os.sep, "/"),
        root_device=0x11,
        root_inode=0x22,
        target_path=request.target_path,
        nonce="0" * 32,
        prepared_at=CHECKED_AT,
    )
    assert with_receipt.semantic_fingerprint != with_other.semantic_fingerprint


def test_key_nonce_and_timestamps_never_change_the_fingerprint(tmp_path):
    path, receipt, scene = _committed_store(tmp_path, name="operational.db")
    root = _root(tmp_path, name="operational-root")
    request = _request(receipt.receipt_id)
    common = dict(
        idempotency_key=request.idempotency_key,
        receipt=receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_identity=str(root).replace(os.sep, "/").casefold(),
        resolved_root=str(root).replace(os.sep, "/"),
        root_device=0x11,
        root_inode=0x22,
        target_path=request.target_path,
    )
    first = build_publication_intent(nonce="1" * 32, prepared_at=CHECKED_AT, **common)
    second = build_publication_intent(
        nonce="2" * 32, prepared_at=CHECKED_AT + MICROSECOND, **common
    )
    assert first.semantic_fingerprint == second.semantic_fingerprint
    assert first.nonce != second.nonce
    assert first.prepared_at != second.prepared_at
    # The key redirects the derived publication id but not semantics.
    third = build_publication_intent(
        nonce="1" * 32,
        prepared_at=CHECKED_AT,
        **{**common, "idempotency_key": "pub-2"},
    )
    assert third.semantic_fingerprint == first.semantic_fingerprint
    assert third.publication_id != first.publication_id
    # Nonce and prepared_at stay out of the semantic payload entirely.
    payload_text = encode_publication_intent_payload(first)
    semantic = json.loads(payload_text)
    assert set(semantic) == {
        "$schema",
        "idempotency_key",
        "intent_schema_version",
        "nonce",
        "prepared_at",
        "publication_id",
        "receipt_fingerprint",
        "receipt_id",
        "resolved_root",
        "root_device",
        "root_identity",
        "root_inode",
        "selected",
        "semantic_fingerprint",
        "sources",
        "target_path",
    }


def test_canonical_payload_is_exact_sorted_compact_and_unicode_true(tmp_path):
    path, receipt, scene = _committed_store(tmp_path, name="canon.db")
    root = _root(tmp_path, name="canon-root")
    request = _request(receipt.receipt_id)
    intent = build_publication_intent(
        idempotency_key=request.idempotency_key,
        receipt=receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_identity=str(root).replace(os.sep, "/").casefold(),
        resolved_root=str(root).replace(os.sep, "/"),
        root_device=0x11,
        root_inode=0x22,
        target_path=request.target_path,
        nonce="f" * 32,
        prepared_at=CHECKED_AT,
    )
    payload = encode_publication_intent_payload(intent)
    decoded = json.loads(payload)
    assert decoded["$schema"] == "v3.agent-publication.intent.v1"
    assert payload == json.dumps(
        decoded,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def test_publication_id_derivation_is_domain_separated():
    fingerprint = "0" * 64
    first = derive_agent_publication_id("key-1", fingerprint)
    second = derive_agent_publication_id("key-2", fingerprint)
    third = derive_agent_publication_id("key-1", "1" * 64)
    assert len({first, second, third}) == 3
    for derived in (first, second, third):
        assert derived.startswith(AGENT_PUBLICATION_ID_PREFIX)
        assert len(derived) == len(AGENT_PUBLICATION_ID_PREFIX) + 64
    with pytest.raises(ValueError):
        derive_agent_publication_id("", fingerprint)
    with pytest.raises(ValueError):
        derive_agent_publication_id("key-1", "not-a-digest")


def test_temporary_paths_bind_the_persisted_nonce():
    # The protocol-owned temporary marker/snapshot names are functions
    # of the derived publication id AND the persisted random nonce: no
    # id-only deterministic spelling can squat or predict them, and a
    # replay must resolve to exactly the persisted nonce's names.
    publication_id = AGENT_PUBLICATION_ID_PREFIX + "0" * 64
    first = derive_publication_temp_paths(publication_id, "1" * 32)
    second = derive_publication_temp_paths(publication_id, "2" * 32)
    assert first == derive_publication_temp_paths(publication_id, "1" * 32)
    assert first != second
    for marker, snapshot in (first, second):
        assert marker.startswith(".publication-tmp/")
        assert marker.endswith(".marker")
        assert snapshot.startswith(".publication-tmp/")
        assert snapshot.endswith(".snapshot")
    # Neither name is derivable from the publication id alone.
    assert first[0] != f".publication-tmp/{publication_id}.marker"
    assert second[1] != f".publication-tmp/{publication_id}.snapshot"
    with pytest.raises(ValueError):
        derive_publication_temp_paths(publication_id, "not-a-nonce")
    with pytest.raises(ValueError):
        derive_publication_temp_paths(publication_id, "")
    with pytest.raises(ValueError):
        derive_publication_temp_paths("agpub_malformed", "1" * 32)


def test_intent_binds_the_exact_resolved_root_beside_the_folded_identity(
    tmp_path,
):
    # Root authority: the intent persists the exact resolved root as its
    # own binding while the case-folded identity keeps carrying the
    # portable collision semantics — the exact text never redirects the
    # fingerprint or the derived publication id.
    path, receipt, scene = _committed_store(tmp_path, name="exact-root.db")
    root = _root(tmp_path, name="ExactRoot")
    request = _request(receipt.receipt_id)
    common = dict(
        idempotency_key=request.idempotency_key,
        receipt=receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_device=0x11,
        root_inode=0x22,
        target_path=request.target_path,
        nonce="0" * 32,
        prepared_at=CHECKED_AT,
    )
    exact = str(root).replace(os.sep, "/")
    first = build_publication_intent(
        root_identity=exact.casefold(), resolved_root=exact, **common
    )
    variant = build_publication_intent(
        root_identity=exact.casefold(), resolved_root=exact.upper(), **common
    )
    assert variant.semantic_fingerprint == first.semantic_fingerprint
    assert variant.publication_id == first.publication_id
    assert variant.resolved_root != first.resolved_root
    # The exact binding rides the canonical payload and is revalidated
    # on decode; a malformed binding never constructs.
    payload = json.loads(encode_publication_intent_payload(first))
    assert payload["resolved_root"] == exact
    with pytest.raises(ValueError):
        build_publication_intent(
            root_identity=exact.casefold(), resolved_root="", **common
        )
    with pytest.raises(ValueError):
        build_publication_intent(
            root_identity=exact.casefold(), resolved_root="back\\slash", **common
        )


def test_intent_binds_the_root_filesystem_identity(tmp_path):
    # Root authority beyond text: every intent persists the publication
    # root's own filesystem identity — device and inode, canonical
    # bounded lowercase hex in the payload — as semantic fingerprint
    # material, so a same-path replacement directory is a different
    # root, never a silent redirect of a PREPARED intent.
    path, receipt, scene = _committed_store(tmp_path, name="root-id.db")
    root = _root(tmp_path, name="root-id-root")
    request = _request(receipt.receipt_id)
    common = dict(
        idempotency_key=request.idempotency_key,
        receipt=receipt,
        sources=request.sources,
        selected_output_ref=request.selected_output_ref,
        root_identity=str(root).replace(os.sep, "/").casefold(),
        resolved_root=str(root).replace(os.sep, "/"),
        root_device=0x11,
        root_inode=0x22,
        target_path=request.target_path,
        nonce="0" * 32,
        prepared_at=CHECKED_AT,
    )
    first = build_publication_intent(**common)
    variant = build_publication_intent(**{**common, "root_inode": 0x23})
    assert variant.semantic_fingerprint != first.semantic_fingerprint
    assert variant.publication_id != first.publication_id
    assert first.root_device == 0x11 and first.root_inode == 0x22
    payload = json.loads(encode_publication_intent_payload(first))
    assert payload["root_device"] == "11"
    assert payload["root_inode"] == "22"
    # Only exact 64-bit nonnegative integers are identity words.
    for bad_device in (-1, 2**64, True, "11", 17.5):
        with pytest.raises(ValueError):
            build_publication_intent(**{**common, "root_device": bad_device})
    for bad_inode in (-1, 2**64, True, "22"):
        with pytest.raises(ValueError):
            build_publication_intent(**{**common, "root_inode": bad_inode})

    # A real publication freezes the constructing repository's captured
    # root handle identity into the durable intent.
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        record = repo.publish(_request(receipt.receipt_id))
        assert (record.intent.root_device, record.intent.root_inode) == (
            repo._root_file_identity
        )


def test_root_replaced_after_prepared_fails_closed(tmp_path):
    # Same-path root replacement after PREPARED: the resolved text is
    # unchanged, so text alone cannot tell the directories apart — the
    # persisted device/inode binding can. Both the still-open repository
    # (revalidation before the filesystem attempt) and a repository
    # reconstructed over the replacement (binding check) fail closed
    # with the typed ROOT conflict, and nothing is published into the
    # replacement tree.
    root = _root(tmp_path, name="replaced-root")
    path, receipt, scene = _committed_store(tmp_path, name="replaced.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_identity = repo._root_file_identity
        repo._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        publication_id = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        ).publication_id

        # Replace the root at the exact same path: same resolved text,
        # different filesystem directory.
        moved = tmp_path / "replaced-root-original"
        root.rename(moved)
        replacement = _root(tmp_path, name="replaced-root")
        assert (
            repo._resolved_root
            == store.publication_repository(replacement)._resolved_root
        )

        # The still-open repository revalidates before any filesystem
        # attempt: the current root identity no longer equals the
        # construction-time one.
        with pytest.raises(AgentPublicationConflict) as same_instance:
            repo.recover(publication_id)
        assert same_instance.value.reason is AgentPublicationReason.ROOT

        # A repository reconstructed over the replacement is refused by
        # the persisted binding itself.
        fresh_repo = store.publication_repository(replacement)
        assert fresh_repo._root_file_identity != original_identity
        with pytest.raises(AgentPublicationConflict) as get_error:
            fresh_repo.get(publication_id)
        assert get_error.value.reason is AgentPublicationReason.ROOT
        with pytest.raises(AgentPublicationConflict) as recover_error:
            fresh_repo.recover(publication_id)
        assert recover_error.value.reason is AgentPublicationReason.ROOT
        with pytest.raises(AgentPublicationConflict) as publish_error:
            fresh_repo.publish(_request(receipt.receipt_id))
        assert publish_error.value.reason in (
            AgentPublicationReason.ROOT,
            AgentPublicationReason.REPLAY,
        )
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        assert not (replacement / "published" / "run-42" / "out-2.json").exists()
        assert _tmp_names(replacement) == []
        # The original tree, renamed away intact, was never touched.
        assert not (moved / "published" / "run-42" / "out-2.json").exists()


def test_reopen_same_root_completes_the_prepared_intent(tmp_path):
    # The complement of replacement: closing and reopening the store and
    # reconstructing the repository over the same unchanged root sees
    # the same filesystem identity, so the PREPARED intent still
    # belongs to it and recovery completes.
    root = _root(tmp_path, name="reopen-root")
    path, receipt, scene = _committed_store(tmp_path, name="reopen.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        captured = repo._root_file_identity
        repo._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        publication_id = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        ).publication_id

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert repo._root_file_identity == captured
        record = repo.recover(publication_id)
        assert record.state is AgentPublicationState.COMMITTED
        assert (record.intent.root_device, record.intent.root_inode) == captured
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )


# ---------------------------------------------------------------------- --
# Matrix 3: exact ordered source verification on every attempt.
# ---------------------------------------------------------------------- --


def _publish_once(tmp_path, root, receipt_id):
    with CandidateStore.open(tmp_path / "v3-publication.db") as store:
        return store.publication_repository(root).publish(_request(receipt_id))


def test_missing_changed_and_directory_sources_fail_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        source_1 = root / "staging" / "run-42" / "out-1.json"
        original = source_1.read_bytes()

        source_1.unlink()
        with pytest.raises(AgentPublicationSourceFailure) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.stage is AgentPublicationStage.SOURCES

        source_1.write_bytes(b"changed-bytes")
        with pytest.raises(AgentPublicationSourceFailure):
            repo.publish(_request(receipt.receipt_id))

        source_1.unlink()
        source_1.mkdir()
        with pytest.raises(AgentPublicationSourceFailure):
            repo.publish(_request(receipt.receipt_id))
        source_1.rmdir()

        # Every failure left the durable PREPARED intent and no
        # filesystem residue: no target, no temporary pair.
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        source_1.write_bytes(original)
        assert not (root / "published" / "run-42" / "out-2.json").exists()
        assert _tmp_names(root) == []

        # The source healing is external; with exact bytes restored a
        # later attempt publishes from the same PREPARED intent.
        record = repo.publish(_request(receipt.receipt_id))
        assert record.state is AgentPublicationState.COMMITTED
        assert len(_intents(store)) == 1


def test_hard_linked_and_symlinked_sources_fail_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    source_1 = root / "staging" / "run-42" / "out-1.json"
    original = source_1.read_bytes()

    def restore():
        if source_1.is_symlink() or source_1.exists():
            if source_1.is_dir():
                source_1.rmdir()
            else:
                source_1.unlink()
        source_1.write_bytes(original)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)

        # A hard-link alias (st_nlink == 2) never verifies.
        source_1.unlink()
        source_1.write_bytes(original)
        alias = root / "staging" / "run-42" / "out-1-alias.json"
        os.link(source_1, alias)
        try:
            with pytest.raises(AgentPublicationSourceFailure):
                repo.publish(_request(receipt.receipt_id))
        finally:
            alias.unlink()

        # A leaf symlink source never verifies.
        source_1.unlink()
        real = root / "staging" / "run-42" / "out-1-real.json"
        real.write_bytes(original)
        try:
            source_1.symlink_to(real)
            with pytest.raises(AgentPublicationSourceFailure):
                repo.publish(_request(receipt.receipt_id))
        except OSError:
            pytest.skip("symlinks unavailable on this platform")
        finally:
            if source_1.is_symlink():
                source_1.unlink()
            real.unlink()
            restore()

        # A symlinked parent directory inside the chain never verifies.
        run_dir = root / "staging" / "run-42"
        moved = root / "staging" / "run-42-real"
        run_dir.rename(moved)
        try:
            run_dir.symlink_to(moved, target_is_directory=True)
        except OSError:
            moved.rename(run_dir)
            pytest.skip("directory symlinks unavailable on this platform")
        try:
            with pytest.raises(AgentPublicationSourceFailure):
                repo.publish(_request(receipt.receipt_id))
        finally:
            run_dir.unlink()
            moved.rename(run_dir)

        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        assert _tmp_names(root) == []
        assert repo.publish(_request(receipt.receipt_id)).state is (
            AgentPublicationState.COMMITTED
        )


def test_duplicate_output_refs_in_bindings_fail_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    with CandidateStore.open(path) as store:
        # A duplicated selected ref is refused by the frozen request
        # value itself.
        with pytest.raises(ValueError, match="exactly one"):
            AgentPublicationRequestV1(
                idempotency_key="pub-1",
                receipt_id=receipt.receipt_id,
                selected_output_ref=OUT_1_REF,
                sources=(
                    AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
                    AgentPublicationSourceBinding(
                        OUT_1_REF, "staging/run-42/out-1b.json"
                    ),
                ),
                target_path=TARGET_PATH,
            )
        # A duplicated non-selected ref constructs but never matches
        # the complete ordered receipt outputs: the typed rejection.
        with pytest.raises(AgentPublicationRejection) as excinfo:
            store.publication_repository(root).publish(
                _request(
                    receipt.receipt_id,
                    sources=(
                        AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
                        AgentPublicationSourceBinding(
                            OUT_1_REF, "staging/run-42/out-1b.json"
                        ),
                        AgentPublicationSourceBinding(OUT_2_REF, SOURCE_2_PATH),
                    ),
                )
            )
        assert excinfo.value.reason is AgentPublicationReason.REQUEST
        assert _intents(store) == []


def test_deterministic_squatting_markers_are_not_ownership(tmp_path):
    # Ownership: zero-byte files planted at every name derivable from
    # public data (the publication id alone, the pre-nonce derivation)
    # prove nothing — the protocol's temporary names bind the persisted
    # random nonce, so a squatter cannot pre-create them, and the
    # planted files are left untouched.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="squat.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        # The id the publication will carry, derivable from public
        # request data before PREPARED — the pre-nonce derivation the
        # squatter can compute.
        probe = build_publication_intent(
            idempotency_key="pub-1",
            receipt=receipt,
            sources=_request(receipt.receipt_id).sources,
            selected_output_ref=OUT_2_REF,
            root_identity=repo._root_identity,
            resolved_root=repo._resolved_root,
            root_device=repo._root_file_identity[0],
            root_inode=repo._root_file_identity[1],
            target_path=TARGET_PATH,
            nonce="0" * 32,
            prepared_at=CHECKED_AT,
        )
        squatter_marker = root / ".publication-tmp" / (f"{probe.publication_id}.marker")
        squatter_snapshot = (
            root / ".publication-tmp" / (f"{probe.publication_id}.snapshot")
        )
        squatter_marker.write_bytes(b"")
        squatter_snapshot.write_bytes(b"")

        record = repo.publish(_request(receipt.receipt_id))
        assert record.state is AgentPublicationState.COMMITTED
        intent = record.intent
        assert intent.publication_id == probe.publication_id
        assert intent.marker_path != f".publication-tmp/{probe.publication_id}.marker"
        assert intent.snapshot_path != (
            f".publication-tmp/{probe.publication_id}.snapshot"
        )
        # The squatters were never adopted, removed, or rewritten.
        assert squatter_marker.read_bytes() == b""
        assert squatter_snapshot.read_bytes() == b""
        assert _tmp_names(root) == sorted(
            [squatter_marker.name, squatter_snapshot.name]
        )
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )


def test_replay_derives_temporary_names_from_the_persisted_nonce(tmp_path):
    # Replay: a PREPARED intent's temporary names resolve through its
    # persisted nonce — a fresh publish attempt allocates a different
    # nonce, yet recovery touches exactly the stored intent's names.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="nonce.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        assert (intent.marker_path, intent.snapshot_path) == (
            derive_publication_temp_paths(intent.publication_id, intent.nonce)
        )

        # Keep the temporary pair visible: the recovered attempt must
        # have created marker and snapshot at exactly those names.
        repo._cleanup_owned_temporary = lambda intent, commit: None
        del repo._ensure_owner_marker
        record = repo.recover(intent.publication_id)
        assert record.state is AgentPublicationState.COMMITTED
        assert _tmp_names(root) == sorted(
            [Path(intent.marker_path).name, Path(intent.snapshot_path).name]
        )
        # A different nonce derives different names: the persisted one
        # is load-bearing, not cosmetic.
        assert (intent.marker_path, intent.snapshot_path) != (
            derive_publication_temp_paths(intent.publication_id, "f" * 32)
        )


def test_only_the_selected_output_is_retained_in_memory(tmp_path):
    # Streaming: every receipt output is hash-verified, but only the
    # selected output's bytes are retained — a multi-megabyte
    # non-selected source never accumulates in memory.
    big = b"\x5a" * (8 << 20)
    scene = _scene(outputs=(big, OUT_2_BYTES))
    path = tmp_path / "stream.db"
    with CandidateStore.open(path) as store:
        receipt = store.acceptance_repository().accept("key-1", _accepted(scene))
    root = _root(tmp_path)
    (root / "staging" / "run-42" / "out-1.json").write_bytes(big)
    tracemalloc.start()
    try:
        with CandidateStore.open(path) as store:
            record = store.publication_repository(root).publish(
                _request(receipt.receipt_id)
            )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert record.state is AgentPublicationState.COMMITTED
    assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (OUT_2_BYTES)
    assert peak < (4 << 20), peak


# ---------------------------------------------------------------------- --
# Matrix 4: replay, restart, and the unique claim edges.
# ---------------------------------------------------------------------- --


def test_exact_replay_returns_the_original_committed_record(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        first = repo.publish(_request(receipt.receipt_id))
        second = repo.publish(_request(receipt.receipt_id))
        assert second == first
        assert second.intent.nonce == first.intent.nonce
        assert second.intent.prepared_at == first.intent.prepared_at
        assert second.commit is not None
        assert second.commit.committed_at == first.commit.committed_at
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 1

    # Restart: get, recover, and publish all return the original.
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert repo.get(first.publication_id) == first
        assert repo.recover(first.publication_id) == first
        assert repo.publish(_request(receipt.receipt_id)) == first
        assert len(_commits(store)) == 1


def test_same_key_different_semantics_conflicts_without_fs_mutation(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    (root / "published" / "run-43").mkdir()
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        first = repo.publish(_request(receipt.receipt_id))
        with pytest.raises(AgentPublicationConflict) as excinfo:
            repo.publish(
                _request(
                    receipt.receipt_id,
                    target_path="published/run-43/out-2.json",
                )
            )
        assert excinfo.value.reason is AgentPublicationReason.REPLAY
        assert excinfo.value.stage is AgentPublicationStage.PREPARE
        # The loser mutated nothing: no second target, no temp residue.
        assert not (root / "published" / "run-43" / "out-2.json").exists()
        assert _tmp_names(root) == []
        assert len(_intents(store)) == 1
        assert repo.publish(_request(receipt.receipt_id)) == first


def test_output_and_target_claims_fence_alternate_keys(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    (root / "published" / "run-43").mkdir()
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo.publish(_request(receipt.receipt_id))

        # Another key cannot redirect the same accepted output.
        with pytest.raises(AgentPublicationConflict) as output_error:
            repo.publish(_request(receipt.receipt_id, idempotency_key="pub-2"))
        assert output_error.value.reason is AgentPublicationReason.CLAIM
        assert output_error.value.stage is AgentPublicationStage.PREPARE

        # Another key cannot claim the same canonical target while
        # selecting the other output of the same receipt.
        request = _request(
            receipt.receipt_id,
            idempotency_key="pub-3",
            selected_output_ref=OUT_1_REF,
            sources=(
                AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
                AgentPublicationSourceBinding(OUT_2_REF, SOURCE_2_PATH),
            ),
        )
        with pytest.raises(AgentPublicationConflict) as target_claim:
            repo.publish(request)
        assert target_claim.value.reason is AgentPublicationReason.CLAIM
        assert target_claim.value.stage is AgentPublicationStage.PREPARE

        assert len(_intents(store)) == 1
        assert _tmp_names(root) == []

    # A second receipt (distinct key, equal semantics allowed by C2a)
    # cannot claim the same canonical target through another key.
    with CandidateStore.open(path) as store:
        second_receipt = store.acceptance_repository().accept("key-2", _accepted(scene))
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationConflict) as target_error:
            repo.publish(_request(second_receipt.receipt_id, idempotency_key="pub-x"))
        assert target_error.value.reason is AgentPublicationReason.CLAIM
        assert target_error.value.stage is AgentPublicationStage.PREPARE
        assert len(_intents(store)) == 1
        assert not (root / "published" / "run-43" / "out-2.json").exists()


def test_lookups_refuse_malformed_ids_before_any_sql(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        statements: list[str] = []
        store.conn.set_trace_callback(statements.append)
        try:
            for bad in (
                "",
                "agpub_",
                "agpub_" + "0" * 63,
                "agpub_" + "0" * 65,
                "agpub_" + "g" * 64,
                "AGPUB_" + "0" * 64,
                "x" * 70,
                5,
                None,
            ):
                with pytest.raises(AgentPublicationRejection) as excinfo:
                    repo.get(bad)
                assert excinfo.value.reason is AgentPublicationReason.REQUEST, repr(bad)
                with pytest.raises(AgentPublicationRejection):
                    repo.recover(bad)
        finally:
            store.conn.set_trace_callback(None)
        assert statements == []
        assert repo.get("agpub_" + "0" * 64) is None
        assert repo.recover("agpub_" + "0" * 64) is None


def test_get_and_recover_return_the_reconstructed_record(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        published = repo.publish(_request(receipt.receipt_id))
        assert repo.get(published.publication_id) == published
        # recover() after COMMITTED re-verifies the target and replays.
        assert repo.recover(published.publication_id) == published
        # A publication with no durable intent has no record.
        assert repo.recover("agpub_" + "1" * 64) is None


# ---------------------------------------------------------------------- --
# Matrix 5: genuine separate-connection races.
# ---------------------------------------------------------------------- --


def _run_concurrent_publishes(
    path: Path, root: Path, requests: dict[str, AgentPublicationRequestV1]
) -> dict[str, object]:
    """Two threads, two connections, one provable write overlap.

    The leader signals from inside ``_attempt_publication`` — reached
    only inside its ``BEGIN IMMEDIATE`` publication transaction — and
    holds that transaction until the follower's ``BEGIN IMMEDIATE``
    has actually been submitted to SQLite (proven by a connection
    trace callback firing at submission). Every wait and join is
    bounded.
    """
    leader_holds_tx = threading.Event()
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
            repo = store.publication_repository(root)
            original = repo._attempt_publication

            def holding_attempt(intent, receipt):
                leader_holds_tx.set()
                if not follower_begin_attempted.wait(timeout=30):
                    raise AssertionError(
                        "the follower's BEGIN IMMEDIATE was never submitted "
                        "while the leader held the publication transaction"
                    )
                overlap_proven.set()
                return original(intent, receipt)

            repo._attempt_publication = holding_attempt
            record("leader", repo.publish(requests["leader"]))
        except BaseException as error:  # noqa: BLE001
            record("leader", error)
        finally:
            store.close()

    def follower() -> None:
        store = CandidateStore.open(path)
        try:
            if not leader_holds_tx.wait(timeout=30):
                raise AssertionError(
                    "the leader never acquired the publication transaction"
                )

            def on_statement(statement: str) -> None:
                if statement.strip().upper() == "BEGIN IMMEDIATE":
                    follower_begin_attempted.set()

            store.conn.set_trace_callback(on_statement)
            try:
                record(
                    "follower",
                    store.publication_repository(root).publish(requests["follower"]),
                )
            finally:
                store.conn.set_trace_callback(None)
        except BaseException as error:  # noqa: BLE001
            record("follower", error)
        finally:
            store.close()

    threads = [
        threading.Thread(target=leader, name="publish-leader", daemon=True),
        threading.Thread(target=follower, name="publish-follower", daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert overlap_proven.is_set()
    assert set(results) == {"leader", "follower"}
    return results


def test_concurrent_same_publication_leaves_one_exact_commit(tmp_path):
    root = _root(tmp_path, name="race-root")
    path, receipt, scene = _committed_store(tmp_path, name="race-same.db")
    results = _run_concurrent_publishes(
        path,
        root,
        {
            "leader": _request(receipt.receipt_id),
            "follower": _request(receipt.receipt_id),
        },
    )
    leader, follower = results["leader"], results["follower"]
    assert isinstance(leader, AgentPublicationRecord), repr(leader)
    assert isinstance(follower, AgentPublicationRecord), repr(follower)
    assert follower == leader
    with CandidateStore.open(path) as store:
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 1


def test_concurrent_same_key_different_target_one_winner(tmp_path):
    root = _root(tmp_path, name="race-diff-root")
    (root / "published" / "run-43").mkdir()
    path, receipt, scene = _committed_store(tmp_path, name="race-diff.db")
    results = _run_concurrent_publishes(
        path,
        root,
        {
            "leader": _request(receipt.receipt_id),
            "follower": _request(
                receipt.receipt_id, target_path="published/run-43/out-2.json"
            ),
        },
    )
    leader, follower = results["leader"], results["follower"]
    assert isinstance(leader, AgentPublicationRecord), repr(leader)
    assert isinstance(follower, AgentPublicationConflict), repr(follower)
    with CandidateStore.open(path) as store:
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 1
        # The loser's target was never created.
    assert not (root / "published" / "run-43" / "out-2.json").exists()


def test_database_lock_fails_typed_with_no_filesystem_mutation(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path)
    blocker = sqlite3.connect(str(path), isolation_level=None)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        with CandidateStore.open(path) as store:
            store.conn.execute("PRAGMA busy_timeout = 150")
            repo = store.publication_repository(root)
            with pytest.raises(AgentPublicationStoreError) as excinfo:
                repo.publish(_request(receipt.receipt_id))
            assert excinfo.value.stage is AgentPublicationStage.PREPARE
            # A database lock before the transaction causes no
            # filesystem mutation: nothing appeared anywhere.
            assert _tmp_names(root) == []
            assert not (root / "published" / "run-42" / "out-2.json").exists()
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
        assert record.state is AgentPublicationState.COMMITTED


# ---------------------------------------------------------------------- --
# Matrix 6: root, path, and file ownership fencing (Windows + Linux).
# ---------------------------------------------------------------------- --


def test_root_must_be_absolute_existing_ordinary_directory(tmp_path):
    path, receipt, scene = _committed_store(tmp_path, name="roots.db")
    with CandidateStore.open(path) as store:
        for bad in (None, "", "   ", 5, "relative/root"):
            with pytest.raises(AgentPublicationRejection) as excinfo:
                store.publication_repository(bad)
            assert excinfo.value.reason is AgentPublicationReason.ROOT

        missing = tmp_path / "absent-root"
        with pytest.raises(AgentPublicationRejection):
            store.publication_repository(missing)

        plain_file = tmp_path / "plain-file"
        plain_file.write_text("x", encoding="utf-8")
        with pytest.raises(AgentPublicationRejection):
            store.publication_repository(plain_file)

        # Missing or non-directory controlled subtrees fail closed.
        no_staging = tmp_path / "no-staging"
        (no_staging / "published").mkdir(parents=True)
        (no_staging / ".publication-tmp").mkdir()
        with pytest.raises(AgentPublicationRejection):
            store.publication_repository(no_staging)

        staging_file = tmp_path / "staging-file"
        staging_file.mkdir()
        (staging_file / "staging").write_text("x", encoding="utf-8")
        (staging_file / "published").mkdir()
        (staging_file / ".publication-tmp").mkdir()
        with pytest.raises(AgentPublicationRejection):
            store.publication_repository(staging_file)


def test_symlinked_or_junctioned_root_components_fail_closed(tmp_path):
    path, receipt, scene = _committed_store(tmp_path, name="alias.db")
    real = _root(tmp_path, name="alias-real")
    alias = tmp_path / "alias-link"
    try:
        alias.symlink_to(real, target_is_directory=True)
    except OSError:
        alias = None

    with CandidateStore.open(path) as store:
        if alias is not None:
            with pytest.raises(AgentPublicationRejection) as link_error:
                store.publication_repository(alias)
            assert link_error.value.reason is AgentPublicationReason.ROOT
        # A symlink deeper in the chain is equally refused.
        deep_real = tmp_path / "deep-real"
        deep_real.mkdir()
        try:
            (deep_real / "pubroot").symlink_to(real, target_is_directory=True)
        except OSError:
            pass
        else:
            with pytest.raises(AgentPublicationRejection):
                store.publication_repository(deep_real / "pubroot")

    # A Windows junction inside the chain is refused (reparse point).
    junction = tmp_path / "junction-root"
    junction_parent = tmp_path / "junction-parent"
    junction_parent.mkdir()
    try:
        import _winapi

        _winapi.CreateJunction(str(real), str(junction))
    except (ImportError, OSError):
        pytest.skip("junction creation unavailable on this platform")
    with CandidateStore.open(path) as store:
        with pytest.raises(AgentPublicationRejection) as junction_error:
            store.publication_repository(junction)
        assert junction_error.value.reason is AgentPublicationReason.ROOT


def test_case_folded_root_identity_lets_windows_spellings_alias(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fold.db")
    variant = str(root)
    # A differently-cased spelling of the same directory (only meaningful
    # on a case-insensitive filesystem) must resolve to one identity.
    flipped = variant.replace("pubroot", "PubRoot")
    if os.path.normcase(flipped) != os.path.normcase(variant):
        pytest.skip("case-insensitive filesystem spelling unavailable")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        first = repo.publish(_request(receipt.receipt_id))
        other = store.publication_repository(flipped)
        assert other._root_identity == repo._root_identity
        assert other.publish(_request(receipt.receipt_id)) == first


def test_a_prepared_intent_cannot_be_redirected_through_another_root(tmp_path):
    # Root authority: a PREPARED intent is bound to the exact resolved
    # root it was prepared under. get, recover, and publish through any
    # other constructed root fail closed before that root's filesystem
    # is touched; only the original root may complete the publication.
    root_a = _root(tmp_path, name="root-a")
    root_b = _root(tmp_path, name="root-b")
    path, receipt, scene = _committed_store(tmp_path, name="two-root.db")
    with CandidateStore.open(path) as store:
        repo_a = store.publication_repository(root_a)
        repo_a._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo_a.publish(_request(receipt.receipt_id))
        publication_id = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        ).publication_id

        repo_b = store.publication_repository(root_b)
        with pytest.raises(AgentPublicationConflict) as get_error:
            repo_b.get(publication_id)
        assert get_error.value.reason is AgentPublicationReason.ROOT
        with pytest.raises(AgentPublicationConflict) as recover_error:
            repo_b.recover(publication_id)
        assert recover_error.value.reason is AgentPublicationReason.ROOT
        assert recover_error.value.stage is AgentPublicationStage.REPLAY
        with pytest.raises(AgentPublicationConflict) as publish_error:
            repo_b.publish(_request(receipt.receipt_id))
        assert publish_error.value.reason in (
            AgentPublicationReason.ROOT,
            AgentPublicationReason.REPLAY,
        )
        # The second root was never touched, and no second intent or
        # commit row appeared.
        assert _tmp_names(root_b) == []
        assert not (root_b / "published" / "run-42" / "out-2.json").exists()
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0

        del repo_a._ensure_owner_marker
        record = repo_a.recover(publication_id)
        assert record.state is AgentPublicationState.COMMITTED
        assert (root_a / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
        assert not (root_b / "published" / "run-42" / "out-2.json").exists()
        assert _tmp_names(root_b) == []


def test_case_alias_roots_collide_instead_of_redirecting(tmp_path):
    # On a case-sensitive filesystem two distinct roots differing only
    # by case fold to one canonical target identity: the claim edge
    # makes them collide, and the exact root binding keeps the second
    # construction from redirecting the first intent's publication.
    lower = _root(tmp_path, name="case-root")
    upper = tmp_path / "Case-Root"
    try:
        for sub in ("staging", "published", ".publication-tmp"):
            (upper / sub).mkdir(parents=True)
        (upper / "staging" / "run-42").mkdir()
        (upper / "published" / "run-42").mkdir()
        (upper / "staging" / "run-42" / "out-1.json").write_bytes(OUT_1_BYTES)
        (upper / "staging" / "run-42" / "out-2.json").write_bytes(OUT_2_BYTES)
    except FileExistsError:
        pytest.skip("case-insensitive filesystem: distinct-case roots unavailable")
    assert os.path.realpath(str(upper)) != os.path.realpath(str(lower))

    path, receipt, scene = _committed_store(tmp_path, name="case-alias.db")
    with CandidateStore.open(path) as store:
        lower_repo = store.publication_repository(lower)
        lower_repo._ensure_owner_marker = lambda intent, temporary: (
            _ for _ in ()
        ).throw(_Injected())
        with pytest.raises(_Injected):
            lower_repo.publish(_request(receipt.receipt_id))
        publication_id = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        ).publication_id

        upper_repo = store.publication_repository(upper)
        assert upper_repo._root_identity == lower_repo._root_identity
        with pytest.raises(AgentPublicationConflict) as recover_error:
            upper_repo.recover(publication_id)
        assert recover_error.value.reason is AgentPublicationReason.ROOT
        with pytest.raises(AgentPublicationConflict) as get_error:
            upper_repo.get(publication_id)
        assert get_error.value.reason is AgentPublicationReason.ROOT
        # The same key replay refuses to redirect through the alias:
        # the alias directory's own filesystem identity is intent
        # semantics now, so the same key under it is different
        # semantics — the typed REPLAY conflict at PREPARE on a
        # case-sensitive host, never a redirect.
        with pytest.raises(AgentPublicationConflict) as replay_error:
            upper_repo.publish(_request(receipt.receipt_id))
        assert replay_error.value.reason in (
            AgentPublicationReason.ROOT,
            AgentPublicationReason.REPLAY,
        )
        # A second key cannot claim the folded-equal target identity.
        with pytest.raises(AgentPublicationConflict) as claim_error:
            upper_repo.publish(_request(receipt.receipt_id, idempotency_key="pub-2"))
        assert claim_error.value.reason is AgentPublicationReason.CLAIM
        assert _tmp_names(upper) == []
        assert not (upper / "published" / "run-42" / "out-2.json").exists()

        del lower_repo._ensure_owner_marker
        assert lower_repo.recover(publication_id).state is (
            AgentPublicationState.COMMITTED
        )
        assert (lower / "published" / "run-42" / "out-2.json").exists()
        assert not (upper / "published" / "run-42" / "out-2.json").exists()


def test_roots_at_or_inside_the_live_v2_data_directory_are_refused(
    tmp_path, monkeypatch
):
    # Hermetic and path-only: the live V2 production data directory is
    # refused as (or above) a publication root by textual identity —
    # including case aliases — without the directory ever being read,
    # stat'ed, created, or mutated; it does not even have to exist.
    live = tmp_path / "repo" / "data"
    monkeypatch.setattr(publication_module, "_LIVE_V2_DATA_DIRECTORY", live)
    path, receipt, scene = _committed_store(tmp_path, name="live-v2.db")
    inside = live / "pubroot"
    case_alias = str(inside).replace("data", "DATA")
    with CandidateStore.open(path) as store:
        for bad in (live, inside, str(inside), case_alias):
            with pytest.raises(AgentPublicationRejection) as excinfo:
                store.publication_repository(bad)
            assert excinfo.value.reason is AgentPublicationReason.ROOT
        # A controlled root outside the live tree still constructs.
        assert store.publication_repository(_root(tmp_path)) is not None
    # The refused tree was never created or touched.
    assert not live.exists()

    # The discriminating case: a fully valid controlled root that
    # already exists inside the live tree is refused by the live-tree
    # identity itself, not by any existence or component check.
    valid_inside = _root(live, name="pubroot")
    with CandidateStore.open(path) as store:
        with pytest.raises(AgentPublicationRejection) as excinfo:
            store.publication_repository(valid_inside)
        assert excinfo.value.reason is AgentPublicationReason.ROOT


def test_live_v2_guard_points_at_the_checkout_data_directory():
    # Non-monkeypatched: the guarded tree is this checkout's own
    # repository-root ``data/`` directory — the one AGENTS.md fences —
    # never a module-relative neighbor such as ``trader/data``.
    repository_root = Path(__file__).resolve().parents[1]
    assert publication_module._LIVE_V2_DATA_DIRECTORY == repository_root / "data"


def test_the_real_live_v2_tree_is_refused_hermetically(tmp_path):
    # Hermetic against the real checkout: the actual guarded directory
    # and paths inside it are refused by textual identity before any
    # component or existence check, so the test itself never reads,
    # stats, creates, or mutates the live tree — it does not even have
    # to exist, and the outcome is identical in a live checkout.
    live = publication_module._LIVE_V2_DATA_DIRECTORY
    path, receipt, scene = _committed_store(tmp_path, name="real-live.db")
    with CandidateStore.open(path) as store:
        for bad in (live, live / "pubroot", str(live).casefold()):
            with pytest.raises(AgentPublicationRejection) as excinfo:
                store.publication_repository(bad)
            assert excinfo.value.reason is AgentPublicationReason.ROOT
        # A controlled root outside the live tree still constructs.
        assert store.publication_repository(_root(tmp_path)) is not None


def test_direct_published_children_are_valid_targets(tmp_path):
    # The path contract allows ``published/<name>`` directly: a target
    # whose parent is the controlled ``published`` subtree itself is a
    # valid publication, not a parent anomaly.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="direct.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id, target_path="published/out-2.json")
        )
    assert record.state is AgentPublicationState.COMMITTED
    assert (root / "published" / "out-2.json").read_bytes() == OUT_2_BYTES


def test_source_parent_swap_with_exact_bytes_fails_closed(tmp_path):
    # Parent-swap race: the staging parent directory is replaced — with
    # exact-hash source bytes planted in the replacement — between the
    # chain validation and the open. Exact bytes never legitimize a
    # swapped parent: the attempt fails closed with no commit.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-src.db")
    source_1 = root / "staging" / "run-42" / "out-1.json"
    run_dir = root / "staging" / "run-42"
    swapped = root / "staging" / "run-42-swapped"
    original_open = publication_module.os.open
    fired: list[str] = []

    def swapping_open(file, flags, *args, **kwargs):
        if str(file) in (str(source_1), str(run_dir)) and not fired:
            fired.append("swapped")
            run_dir.rename(swapped)
            run_dir.mkdir()
            (run_dir / "out-1.json").write_bytes(OUT_1_BYTES)
            (run_dir / "out-2.json").write_bytes(OUT_2_BYTES)
        return original_open(file, flags, *args, **kwargs)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.open = swapping_open
        try:
            with pytest.raises(AgentPublicationSourceFailure):
                repo.publish(_request(receipt.receipt_id))
        finally:
            publication_module.os.open = original_open
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        # No target was published and no commit row appeared; the
        # planted exact bytes were never adopted.
        assert not (root / "published" / "run-42" / "out-2.json").exists()


def test_target_parent_swap_during_link_fails_closed(tmp_path, monkeypatch):
    # Parent-swap race at the no-replace link: the target parent is
    # replaced between validation and the link. The attempt fails
    # closed — no commit row — and nothing already published is ever
    # deleted or repaired. Covers the non-dir-fd fallback branch: the
    # absolute-path link hook only fires there, and the native pinned
    # branch's ABA coverage lives in the dedicated pinned tests.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-dst.db")
    target = root / "published" / "run-42" / "out-2.json"
    parent = root / "published" / "run-42"
    swapped = root / "published" / "run-42-swapped"
    original_link = publication_module.os.link

    def swapping_link(src, dst, *args, **kwargs):
        if str(dst) == str(target):
            parent.rename(swapped)
            parent.mkdir()
        return original_link(src, dst, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.link = swapping_link
        try:
            with pytest.raises(
                (AgentPublicationConflict, AgentPublicationFilesystemError)
            ) as excinfo:
                repo.publish(_request(receipt.receipt_id))
            assert excinfo.value.reason is AgentPublicationReason.TARGET
        finally:
            publication_module.os.link = original_link
        assert len(_commits(store)) == 0


def test_temporary_parent_swap_during_marker_create_fails_closed(tmp_path, monkeypatch):
    # Temporary-parent swap at the marker's exclusive create: the exact
    # ``.publication-tmp`` proven at the attempt's temporary binding is
    # replaced — by an uncontrolled directory — between that binding and
    # the marker create, so the create itself is redirected into the
    # replacement. The attempt must fail closed with the typed TEMPORARY
    # outcome before any commit or target: a swapped temporary parent is
    # never adopted as the protocol's. (Revalidation branch: native on
    # Windows, exercised on POSIX through the forced flag.)
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-m.db")
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    original_open = publication_module.os.open
    fired: list[str] = []

    def swapping_open(file, flags, *args, **kwargs):
        if (
            str(file).endswith(".marker")
            and flags & os.O_CREAT
            and flags & os.O_EXCL
            and not fired
        ):
            fired.append("swapped")
            temporary.rename(replaced)
            temporary.mkdir()
        return original_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.open = swapping_open
        try:
            with pytest.raises(AgentPublicationFilesystemError) as excinfo:
                repo.publish(_request(receipt.receipt_id))
            assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
            assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        finally:
            publication_module.os.open = original_open
        assert fired == ["swapped"]
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert not (root / "published" / "run-42" / "out-2.json").exists()


def test_temporary_parent_swap_during_snapshot_create_fails_closed(
    tmp_path, monkeypatch
):
    # The same swap at the snapshot's exclusive create: the marker was
    # proven inside the bound parent, then the parent is replaced before
    # the snapshot bytes are written. The write lands in the replacement
    # and hashes exact there — and still proves nothing: the typed
    # TEMPORARY outcome fires before any link, commit, or target.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-s.db")
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    original_open = publication_module.os.open
    fired: list[str] = []

    def swapping_open(file, flags, *args, **kwargs):
        if (
            str(file).endswith(".snapshot")
            and flags & os.O_CREAT
            and flags & os.O_EXCL
            and not fired
        ):
            fired.append("swapped")
            temporary.rename(replaced)
            temporary.mkdir()
        return original_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.open = swapping_open
        try:
            with pytest.raises(AgentPublicationFilesystemError) as excinfo:
                repo.publish(_request(receipt.receipt_id))
            assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
            assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        finally:
            publication_module.os.open = original_open
        assert fired == ["swapped"]
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert not (root / "published" / "run-42" / "out-2.json").exists()


def test_temporary_parent_swap_during_snapshot_reuse_fails_closed(
    tmp_path, monkeypatch
):
    # The same swap at the reuse proof of an already-complete snapshot:
    # after a crashed attempt leaves the owned marker and the exact
    # snapshot, the temporary parent is replaced — carrying exact-hash
    # bytes at the protocol-owned name — between the binding and the
    # reuse hash open. Hash-exact bytes in a swapped parent are never
    # reused: the typed TEMPORARY outcome fires before any commit, and
    # neither the planted bytes nor the genuine owned pair is deleted.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-r.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._publish_target = lambda *args: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
    snapshot_name = Path(intent.snapshot_path).name
    marker_name = Path(intent.marker_path).name
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (temporary / marker_name).exists()
    original_open = publication_module.os.open
    fired: list[str] = []

    def swapping_open(file, flags, *args, **kwargs):
        writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
        if (
            str(file) == str(temporary / snapshot_name)
            and not flags & writes
            and not fired
        ):
            fired.append("swapped")
            temporary.rename(replaced)
            temporary.mkdir()
            # The replacement carries the exact selected bytes at the
            # protocol-owned name: the worst case for the reuse proof.
            (temporary / snapshot_name).write_bytes(OUT_2_BYTES)
        return original_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.open = swapping_open
        try:
            with pytest.raises(AgentPublicationFilesystemError) as excinfo:
                repo.recover(intent.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
            assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        finally:
            publication_module.os.open = original_open
        assert fired == ["swapped"]
        assert len(_commits(store)) == 0
    assert not (root / "published" / "run-42" / "out-2.json").exists()
    # The planted bytes were never consumed, and the genuine owned pair
    # — renamed away with its parent — was never deleted.
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (replaced / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (replaced / marker_name).exists()


def test_fallback_temporary_helpers_bracket_their_own_operations(tmp_path, monkeypatch):
    # Call-order proof on the revalidation branch (native on Windows,
    # forced here on POSIX): every bounded marker/snapshot helper
    # brackets its own path-based operation — the bound temporary
    # parent's identity is lstat'ed immediately before and immediately
    # after the operation — instead of relying on a caller's later
    # check. Each helper is driven directly against one binding with
    # the exact leaf kind it governs.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="brackets.db")
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    temporary_dir = root / ".publication-tmp"
    leaf = temporary_dir / "probe.snapshot"
    leaf.write_bytes(b"probe-bytes")
    order: list[str] = []
    real_lstat = os.lstat
    real_open = os.open

    def recording_lstat(target, *args, **kwargs):
        order.append("parent" if str(target) == str(temporary_dir) else "leaf")
        return real_lstat(target, *args, **kwargs)

    def recording_open(file, flags, *args, **kwargs):
        order.append("create" if flags & os.O_CREAT else "open")
        return real_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(publication_module.os, "lstat", recording_lstat)
    monkeypatch.setattr(publication_module.os, "open", recording_open)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)

        def lstat_probe(binding):
            return repo._temporary_lstat(binding, leaf.name, str(leaf))

        def create_probe(binding):
            handle = repo._temporary_open_exclusive(
                binding, "created.marker", str(temporary_dir / "created.marker")
            )
            os.close(handle)

        def hash_probe(binding):
            return repo._temporary_hash_regular(binding, leaf.name, str(leaf))

        def stat_probe(binding):
            return repo._temporary_stat_regular(binding, leaf.name, str(leaf))

        for name, probe in (
            ("lstat", lstat_probe),
            ("create", create_probe),
            ("hash", hash_probe),
            ("stat", stat_probe),
        ):
            binding = repo._bind_temporary_parent()
            order.clear()
            probe(binding)
            binding.close()
            assert order[0] == "parent", (name, order)
            assert order[-1] == "parent", (name, order)
            assert order.count("parent") == 2, (name, order)
            assert any(step != "parent" for step in order), (name, order)


def test_temporary_parent_swap_at_the_marker_lstat_fails_before_any_create(
    tmp_path, monkeypatch
):
    # The lstat fallback's own bracket: the parent is replaced — an
    # empty uncontrolled replacement installed — at the marker's
    # absence check itself, and the immediate post-lstat revalidation
    # fails closed. The absence verdict of a swapped parent is never
    # borrowed: no marker is created in the replacement (the create is
    # never reached), no target is published, and no commit is
    # returned.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-l.db")
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    original_lstat = os.lstat
    fired: list[str] = []

    def swapping_lstat(target, *args, **kwargs):
        if str(target).endswith(".marker") and not fired:
            fired.append("swapped")
            temporary.rename(replaced)
            temporary.mkdir()
        return original_lstat(target, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        monkeypatch.setattr(publication_module.os, "lstat", swapping_lstat)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        assert fired == ["swapped"]
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert not (root / "published" / "run-42" / "out-2.json").exists()
    # The failure preceded the create: no marker exists anywhere — not
    # in the replacement and not in the renamed-away bound parent.
    assert _tmp_names(root) == []
    assert list(replaced.glob("*.marker")) == []


def test_post_create_revalidation_failure_closes_the_created_handle(
    tmp_path, monkeypatch
):
    # The exclusive-create fallback's post-open bracket is
    # failure-contained: when the immediate post-create revalidation
    # fails, the handle the create just opened is closed before the
    # typed failure propagates, so the unproven create leaks no
    # descriptor. The identity change is produced by tampering the
    # post-check's stat result because Windows refuses the real
    # directory rename while the just-created handle is open — and that
    # OS refusal would be an open failure, not a bracket proof.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-o.db")
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    temporary_dir = root / ".publication-tmp"
    marker = temporary_dir / "created.marker"
    real_lstat = os.lstat
    real_open = os.open
    real_close = os.close
    parent_lstats = 0
    created: list[int] = []
    closed: list[int] = []

    def tampering_lstat(target, *args, **kwargs):
        nonlocal parent_lstats
        info = real_lstat(target, *args, **kwargs)
        if str(target) == str(temporary_dir):
            parent_lstats += 1
            if parent_lstats == 2:
                # The post-create revalidation: report a real ordinary
                # directory other than the one the binding proved.
                info = real_lstat(root)
        return info

    def recording_open(file, flags, *args, **kwargs):
        handle = real_open(file, flags, *args, **kwargs)
        if str(file) == str(marker):
            created.append(handle)
        return handle

    def recording_close(fd, *args, **kwargs):
        closed.append(fd)
        return real_close(fd, *args, **kwargs)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        binding = repo._bind_temporary_parent()
        monkeypatch.setattr(publication_module.os, "lstat", tampering_lstat)
        monkeypatch.setattr(publication_module.os, "open", recording_open)
        monkeypatch.setattr(publication_module.os, "close", recording_close)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo._temporary_open_exclusive(binding, marker.name, str(marker))
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        # The create ran bracketed: identity proven before it, checked
        # after it — and the after check is what failed.
        assert parent_lstats == 2
        assert created
        assert all(handle in closed for handle in created)
        binding.close()
    # The create itself succeeded on disk — only the identity bracket
    # failed — and the closed descriptor proves nothing leaked.
    assert marker.exists()


def test_temporary_parent_swap_after_the_reuse_hash_fails_closed(tmp_path, monkeypatch):
    # The hash fallback's own bracket, after side: after a crashed
    # attempt leaves the owned pair, the reuse hash proves exact bytes
    # through every leaf-level check — and the parent is then replaced,
    # carrying a hard link to the exact proven inode at the
    # protocol-owned name, so every leaf-level check would still pass.
    # Only the bound parent's immediate post-hash revalidation catches
    # the swap: the planted entry is never reused, no commit is
    # returned, and neither the genuine owned pair nor the planted link
    # is deleted. The swap fires at that post-hash revalidation — after
    # the hash handle closed — because Windows refuses renaming a
    # parent while a child handle is open.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-h.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._publish_target = lambda *args: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
    snapshot_name = Path(intent.snapshot_path).name
    marker_name = Path(intent.marker_path).name
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES
    real_lstat = os.lstat
    fired: list[str] = []
    leaf_lstats = 0
    armed = False

    def swapping_lstat(target, *args, **kwargs):
        nonlocal leaf_lstats, armed
        text = str(target)
        if text == str(temporary / snapshot_name):
            leaf_lstats += 1
            if leaf_lstats == 3:
                # The hash's post-read path recheck passed: the bytes
                # are proven exact.
                armed = True
        elif armed and text == str(temporary) and not fired:
            fired.append("swapped")
            temporary.rename(replaced)
            temporary.mkdir()
            # The replacement carries a hard link to the exact proven
            # inode: every leaf-level check would still pass.
            os.link(replaced / snapshot_name, temporary / snapshot_name)
        return real_lstat(target, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        monkeypatch.setattr(publication_module.os, "lstat", swapping_lstat)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.recover(intent.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        assert fired == ["swapped"]
        assert len(_commits(store)) == 0
    assert not (root / "published" / "run-42" / "out-2.json").exists()
    # The genuine owned pair — renamed away with its parent — and the
    # planted exact-inode link are both exactly where the swap left
    # them: nothing was consumed, reused, or deleted.
    assert (replaced / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (replaced / marker_name).exists()
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES


def test_temporary_parent_swap_at_the_snapshot_stat_fails_closed(tmp_path, monkeypatch):
    # The stat fallback brackets its own operation: with the owned pair
    # and a visible same-file target left by a crashed attempt,
    # recovery reaches the ownership proof's snapshot stat and proves
    # it — and the parent is then replaced before the post-stat
    # revalidation. The immediate post-stat check fails closed: the
    # replacement's emptiness is never lent as the ownership proof, no
    # commit is returned, and no file is deleted. The swap fires at
    # that post-stat revalidation — after the stat handle closed —
    # because Windows refuses renaming a parent while a child handle
    # is open.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-st.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        del repo._insert_commit
    snapshot_name = Path(intent.snapshot_path).name
    marker_name = Path(intent.marker_path).name
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    target = root / "published" / "run-42" / "out-2.json"
    assert target.read_bytes() == OUT_2_BYTES
    real_open = os.open
    real_lstat = os.lstat
    fired: list[str] = []
    reads = 0
    armed = False
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC

    def counting_open(file, flags, *args, **kwargs):
        nonlocal reads, armed
        handle = real_open(file, flags, *args, **kwargs)
        if str(file) == str(temporary / snapshot_name) and not flags & writes:
            reads += 1
            if reads == 2:
                # The second snapshot read-open is the ownership
                # proof's stat; the first was the reuse hash.
                armed = True
        return handle

    def swapping_lstat(target, *args, **kwargs):
        nonlocal armed
        if armed and str(target) == str(temporary) and not fired:
            fired.append("swapped")
            temporary.rename(replaced)
            temporary.mkdir()
        return real_lstat(target, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        monkeypatch.setattr(publication_module.os, "open", counting_open)
        monkeypatch.setattr(publication_module.os, "lstat", swapping_lstat)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.recover(intent.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        assert fired == ["swapped"]
        assert len(_commits(store)) == 0
    # The visible target from the crashed attempt and the genuine owned
    # pair are untouched; the empty replacement contributed nothing.
    assert target.read_bytes() == OUT_2_BYTES
    assert (replaced / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (replaced / marker_name).exists()
    assert not (temporary / snapshot_name).exists()


class _PinnedParentPlatform:
    """Test double forcing the pinned-parent branch of every bound open.

    The repository's pinned branch is native on POSIX; where the host
    has no directory-fd contract (Windows) this double emulates it. A
    directory pin becomes a real sentinel descriptor mapped to the
    proven directory's path and stat identity, and every fd-relative
    open, stat, unlink, or link resolves the basename through that
    mapping — failing closed once the pinned directory no longer sits
    at its recorded path, the conservative stand-in for a POSIX
    descriptor, which keeps reading the pinned directory itself after a
    rename or swap. The double also observes every issued pin and every
    close so tests can prove no pinned descriptor is ever discarded,
    and can fire one adversarial parent swap exactly at the pinned
    verification open — or, on demand, the pinned unlink — of an armed
    (parent, basename) pair.
    """

    _WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TRUNC

    def __init__(self) -> None:
        self._native = publication_module._PARENT_DIRFD_OPERATIONS
        self._pins: dict[int, str] = {}
        self._identities: dict[int, tuple[int, int]] = {}
        self._live: set[int] = set()
        self._armed: tuple[str, str, object, str] | None = None
        self._fired = False
        self._real_open = os.open
        self._real_lstat = os.lstat
        self._real_link = os.link
        self._real_unlink = os.unlink
        self._real_close = os.close
        self._real_fstat = os.fstat
        self._real_stat = os.stat

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(publication_module.os, "open", self._open)
        monkeypatch.setattr(publication_module.os, "lstat", self._lstat)
        monkeypatch.setattr(publication_module.os, "link", self._link)
        monkeypatch.setattr(publication_module.os, "unlink", self._unlink)
        monkeypatch.setattr(publication_module.os, "close", self._close)
        if not self._native:
            monkeypatch.setattr(publication_module.os, "fstat", self._fstat)

    def arm_parent_swap(
        self, parent: Path, basename: str, attack, *, at: str = "open"
    ) -> None:
        self._armed = (str(parent), basename, attack, at)

    def assert_every_pin_closed(self) -> None:
        assert not self._live, "a pinned parent descriptor was discarded unclosed"

    def _open(self, file, flags, *args, **kwargs):
        dir_fd = kwargs.get("dir_fd")
        if dir_fd is None:
            if not flags & self._WRITES and os.path.isdir(str(file)):
                return self._pin(str(file), flags)
            return self._real_open(file, flags, *args, **kwargs)
        self._fire_if_armed(dir_fd, str(file), at="open")
        if self._native:
            return self._real_open(file, flags, *args, **kwargs)
        return self._real_open(self._resolve(str(file), dir_fd), flags)

    def _pin(self, path: str, flags: int) -> int:
        if self._native:
            handle = self._real_open(path, flags)
        else:
            handle = self._real_open(
                os.devnull, os.O_RDONLY | getattr(os, "O_BINARY", 0)
            )
            info = self._real_stat(path)
            self._identities[handle] = (info.st_dev, info.st_ino)
        self._pins[handle] = path
        self._live.add(handle)
        return handle

    def _lstat(self, path, *args, **kwargs):
        dir_fd = kwargs.get("dir_fd")
        if self._native or dir_fd is None:
            return self._real_lstat(path, *args, **kwargs)
        return self._real_lstat(self._resolve(str(path), dir_fd))

    def _link(self, src, dst, *args, **kwargs):
        if self._native or (
            kwargs.get("src_dir_fd") is None and kwargs.get("dst_dir_fd") is None
        ):
            return self._real_link(src, dst, *args, **kwargs)
        source = str(src)
        destination = str(dst)
        src_fd = kwargs.get("src_dir_fd")
        dst_fd = kwargs.get("dst_dir_fd")
        if src_fd is not None:
            source = self._resolve(source, src_fd)
        if dst_fd is not None:
            destination = self._resolve(destination, dst_fd)
        return self._real_link(source, destination)

    def _unlink(self, path, *args, **kwargs):
        dir_fd = kwargs.get("dir_fd")
        if dir_fd is not None:
            self._fire_if_armed(dir_fd, str(path), at="unlink")
        if self._native or dir_fd is None:
            return self._real_unlink(path, *args, **kwargs)
        return self._real_unlink(self._resolve(str(path), dir_fd))

    def _fstat(self, fd, *args, **kwargs):
        if fd in self._pins:
            return self._real_stat(self._pins[fd])
        return self._real_fstat(fd, *args, **kwargs)

    def _close(self, fd, *args, **kwargs):
        # Descriptors are recycled: a closed pin's number may be reused
        # by an ordinary file, so its registration must go with it.
        self._live.discard(fd)
        self._pins.pop(fd, None)
        self._identities.pop(fd, None)
        return self._real_close(fd, *args, **kwargs)

    def _resolve(self, name: str, dir_fd) -> str:
        path = self._pins.get(dir_fd)
        if path is None:
            raise OSError("no pinned directory is bound to the descriptor")
        try:
            current = self._real_stat(path)
        except OSError:
            raise OSError("the pinned directory is unreachable") from None
        if (current.st_dev, current.st_ino) != self._identities[dir_fd]:
            # A POSIX descriptor would keep reading the pinned
            # directory's own contents after a swap; this emulation
            # cannot reach them, so it fails closed instead of ever
            # resolving through the replacement.
            raise OSError("the pinned directory was swapped") from None
        return os.path.join(path, name)

    def _fire_if_armed(self, dir_fd, name: str, *, at: str) -> None:
        if self._armed is None or self._fired:
            return
        parent, basename, attack, armed_at = self._armed
        if armed_at == at and self._pins.get(dir_fd) == parent and name == basename:
            self._fired = True
            attack()


class _FsyncObservingPlatform(_PinnedParentPlatform):
    """The pinned-parent double plus directory-fsync observation.

    Records every fsync by pinned parent path and raw descriptor, and
    lets a test fire one attack exactly when a chosen pinned parent is
    about to be fsynced — after the link or the ownership proof
    resolved through it — so a test can prove the durability pass
    fsyncs the bound descriptor itself, exactly once, and never a
    later reopen of a swapped path. Recorded fsyncs are no-ops: these
    tests observe which descriptor is flushed, not flush semantics.
    """

    def __init__(self) -> None:
        super().__init__()
        self.fsynced: list[tuple[int, str | None]] = []
        self.link_destination_fds: list[int] = []
        self.pins_at_fsync: list[int] = []
        self._attack_path: str | None = None
        self._attack = None

    def install(self, monkeypatch) -> None:
        super().install(monkeypatch)
        monkeypatch.setattr(publication_module.os, "fsync", self._fsync)

    def arm_at_parent_fsync(self, parent: Path, attack) -> None:
        self._attack = attack
        self._attack_path = str(parent)

    def _fsync(self, fd):
        pinned = self._pins.get(fd)
        if (
            self._attack is not None
            and pinned is not None
            and pinned == self._attack_path
        ):
            attack, self._attack = self._attack, None
            self.pins_at_fsync = [
                registered
                for registered, path in self._pins.items()
                if path == self._attack_path
            ]
            attack()
        self.fsynced.append((fd, pinned))
        return None

    def _link(self, src, dst, *args, **kwargs):
        result = super()._link(src, dst, *args, **kwargs)
        if kwargs.get("dst_dir_fd") is not None:
            self.link_destination_fds.append(kwargs["dst_dir_fd"])
        return result


class _SnapshotSwapAtLinkPlatform(_FsyncObservingPlatform):
    """The fsync-observing double plus one adversarial snapshot-leaf
    swap fired exactly after the publication link resolves.

    The link is the last operation that still names the attempt-proven
    owned snapshot; the durability pass's reopen of that leaf is the
    next one that touches it. Firing the swap between the two —
    replacing the leaf with a same-bytes decoy symlink or a non-regular
    entry — lets a test prove the reopen is refused by handle (never
    followed into the decoy, never flushing a non-regular entry) before
    any fsync. Fsyncs issued after the swap are recorded separately
    from the ordinary pre-link durability fsyncs.
    """

    def __init__(self) -> None:
        super().__init__()
        self._link_attack = None
        self._attack_fired = False
        self.fsynced_after_swap: list[int] = []

    def arm_snapshot_swap_at_link(self, attack) -> None:
        self._link_attack = attack

    def reset_swap_observation(self) -> None:
        """Drop the fired flag and post-swap fsync record so a second
        armed attempt under the same double observes only its own
        post-swap fsyncs."""

        self._attack_fired = False
        self.fsynced_after_swap.clear()

    def _link(self, src, dst, *args, **kwargs):
        result = super()._link(src, dst, *args, **kwargs)
        if self._link_attack is not None:
            attack, self._link_attack = self._link_attack, None
            self._attack_fired = True
            attack()
        return result

    def _fsync(self, fd):
        super()._fsync(fd)
        if self._attack_fired:
            self.fsynced_after_swap.append(fd)


class _ParentReopenAbaPlatform:
    """A swap-open-restore ABA double for the non-dir-fd target-parent
    fallback open of the durability pass.

    The plain directory open of the bound target parent is served a
    real stand-in descriptor standing for a freshly created replacement
    directory — the original parent renamed away first — and the
    original spelling is restored before the open returns, so the
    caller's path revalidation re-lstats the bound original and passes.
    The stand-in keeps naming the replacement through the replacement's
    own live path: only an ``fstat`` identity proof on the handle itself
    can refuse it. Every fsync is recorded as a no-op together with
    whether it targeted a stand-in, and every issued stand-in is
    tracked so a test can prove the replacement directory is never
    flushed and every issued descriptor is closed.
    """

    def __init__(self, parent: Path) -> None:
        self._parent = str(parent)
        self._standins: dict[int, Path] = {}
        self._live: set[int] = set()
        self._real_open = os.open
        self._real_close = os.close
        self._real_fstat = os.fstat
        self._real_stat = os.stat
        self.fired: list[str] = []
        self.issued_standins: list[int] = []
        self.fsynced: list[tuple[int, bool]] = []
        self.replacement: Path | None = None

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(publication_module.os, "open", self._open)
        monkeypatch.setattr(publication_module.os, "fstat", self._fstat)
        monkeypatch.setattr(publication_module.os, "close", self._close)
        monkeypatch.setattr(publication_module.os, "fsync", self._fsync)

    def assert_every_handle_closed(self) -> None:
        assert not self._live, "an issued stand-in descriptor was left unclosed"

    def _open(self, file, flags, *args, **kwargs):
        if (
            kwargs.get("dir_fd") is None
            and str(file) == self._parent
            and not self.fired
        ):
            self.fired.append("swapped")
            original = Path(self._parent)
            hidden = original.with_name(original.name + "-aba-hidden")
            fresh = original.with_name(original.name + "-aba-new")
            self.replacement = original.with_name(original.name + "-aba-scrapped")
            original.rename(hidden)
            fresh.mkdir()
            handle = self._real_open(
                os.devnull, os.O_RDONLY | getattr(os, "O_BINARY", 0)
            )
            # Restore the original spelling before returning, so the
            # caller's path revalidation sees the bound directory again;
            # the stand-in keeps naming the replacement directory.
            fresh.rename(self.replacement)
            hidden.rename(original)
            self._standins[handle] = self.replacement
            self._live.add(handle)
            self.issued_standins.append(handle)
            return handle
        return self._real_open(file, flags, *args, **kwargs)

    def _fstat(self, fd, *args, **kwargs):
        standin = self._standins.get(fd)
        if standin is not None:
            return self._real_stat(standin)
        return self._real_fstat(fd, *args, **kwargs)

    def _close(self, fd, *args, **kwargs):
        self._live.discard(fd)
        self._standins.pop(fd, None)
        return self._real_close(fd, *args, **kwargs)

    def _fsync(self, fd):
        self.fsynced.append((fd, fd in self._standins))
        return None


def test_pinned_target_verification_publishes_on_the_fake_platform(
    tmp_path, monkeypatch
):
    # The pinned-parent branch of the strict target verification —
    # native on POSIX, emulated by the platform double on hosts
    # without directory-fd support — publishes correctly end to end,
    # and every pinned descriptor it issues is closed again: none is
    # ever discarded.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="pinned-clean.db")
    platform = _PinnedParentPlatform()
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    assert record.state is AgentPublicationState.COMMITTED
    assert (root / "published" / "run-42" / "out-2.json").read_bytes() == OUT_2_BYTES
    assert _tmp_names(root) == []
    platform.assert_every_pin_closed()


def test_pinned_target_verify_cannot_pass_an_aba_parent_swap(tmp_path, monkeypatch):
    # ABA at the strict verification: the pinned target parent is
    # swapped away — the replacement planted with a hard link to the
    # exact snapshot inode at the canonical path, and the pinned
    # directory's own entry removed — between the parent binding and
    # the verification open. The pinned open resolves inside the bound
    # directory and finds nothing: no commit ever describes the
    # replacement's planted entry, and the pinned descriptor is closed
    # on the failure path.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="pinned-aba.db")
    target = root / "published" / "run-42" / "out-2.json"
    parent = root / "published" / "run-42"
    swapped = root / "published" / "run-42-aba-old"
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        parent.rename(swapped)
        parent.mkdir()
        # The replacement's planted entry carries the exact snapshot
        # inode and bytes — identity-perfect at the canonical path.
        snapshot = next((root / ".publication-tmp").glob("*.snapshot"))
        os.link(snapshot, target)
        # The pinned directory no longer names the target: a pinned
        # open finds nothing, and an absolute-path open would find
        # only the planted entry.
        os.unlink(swapped / "out-2.json")

    platform = _PinnedParentPlatform()
    platform.arm_parent_swap(parent, "out-2.json", attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.VERIFY
        assert len(_commits(store)) == 0
    assert fired == ["swapped"]
    # The planted exact-inode entry was never adopted: no commit row
    # exists and the owned temporary pair remains in place.
    assert target.read_bytes() == OUT_2_BYTES
    assert len(_tmp_names(root)) == 2
    platform.assert_every_pin_closed()


def test_pinned_committed_replay_cannot_pass_an_aba_parent_swap(tmp_path, monkeypatch):
    # The same ABA against exact replay: after COMMITTED, the target
    # parent is swapped between the replay binding and its pinned
    # verification open, the replacement planted with a hard link to
    # the committed inode carrying the exact committed bytes, and the
    # pinned directory's own entry removed. Replay fails closed with
    # the typed durable corruption — a parent swap, however exact its
    # planted entry, never passes as the committed target — and the
    # pinned descriptor is closed.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="pinned-aba-replay.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    assert _tmp_names(root) == []
    target = root / "published" / "run-42" / "out-2.json"
    parent = root / "published" / "run-42"
    swapped = root / "published" / "run-42-aba-old"
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        parent.rename(swapped)
        parent.mkdir()
        os.link(swapped / "out-2.json", target)
        os.unlink(swapped / "out-2.json")

    platform = _PinnedParentPlatform()
    platform.arm_parent_swap(parent, "out-2.json", attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.REPLAY
    assert fired == ["swapped"]
    # The planted committed twin stays exactly as planted — untouched.
    assert target.read_bytes() == OUT_2_BYTES
    platform.assert_every_pin_closed()


def test_pinned_temporary_reuse_cannot_pass_an_aba_parent_swap(tmp_path, monkeypatch):
    # ABA at the snapshot reuse: after a crashed attempt leaves the
    # owned marker and the exact snapshot, the pinned temporary parent
    # is swapped away — the replacement planted with exact-hash bytes
    # at the protocol-owned name, and the pinned directory's own
    # snapshot entry removed — between the attempt's temporary binding
    # and the reuse hash open. The pinned open resolves inside the
    # bound directory and finds nothing to hash: the replacement's
    # planted bytes are never reused, no commit describes them, and the
    # pinned descriptor is closed on the failure path.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="pinned-tmp-aba.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._publish_target = lambda *args: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-aba-old"
    snapshot_name = Path(intent.snapshot_path).name
    marker_name = Path(intent.marker_path).name
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (temporary / marker_name).exists()
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        temporary.rename(replaced)
        temporary.mkdir()
        # The replacement's planted entry carries the exact selected
        # bytes at the protocol-owned name — hash-perfect there — while
        # the pinned directory no longer names any snapshot: a pinned
        # open finds nothing, and an absolute-path open would find only
        # the planted bytes.
        (temporary / snapshot_name).write_bytes(OUT_2_BYTES)
        os.unlink(replaced / snapshot_name)

    platform = _PinnedParentPlatform()
    platform.arm_parent_swap(temporary, snapshot_name, attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationConflict) as excinfo:
            repo.recover(intent.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        assert len(_commits(store)) == 0
    assert fired == ["swapped"]
    # The planted exact bytes were never consumed or deleted, no target
    # was published, and the genuine owned marker survives beside them.
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (replaced / marker_name).exists()
    assert not (root / "published" / "run-42" / "out-2.json").exists()
    platform.assert_every_pin_closed()


def test_pinned_cleanup_parent_swap_deletes_no_foreign_file(tmp_path, monkeypatch):
    # The pinned-branch cleanup race: the temporary parent is swapped —
    # between the cleanup's pinned binding and its snapshot unlink —
    # for a replacement carrying a hard link to the very committed
    # target at the protocol-owned snapshot name plus a zero-byte
    # marker. The pinned unlink resolves inside the bound directory,
    # never the replacement: the committed result is returned unchanged
    # and no file of the replacement is deleted.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="pinned-tmp-clean.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        record = repo.publish(_request(receipt.receipt_id))
    intent = record.intent
    target = root / "published" / "run-42" / "out-2.json"
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-aba-old"
    snapshot_name = Path(intent.snapshot_path).name
    marker_name = Path(intent.marker_path).name
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        temporary.rename(replaced)
        temporary.mkdir()
        # The replacement's snapshot entry is identity-perfect — the
        # committed target's own inode and bytes — and its marker is
        # the exact zero-byte shape: only the parent binding
        # distinguishes them from the owned pair.
        os.link(target, temporary / snapshot_name)
        (temporary / marker_name).write_bytes(b"")

    platform = _PinnedParentPlatform()
    platform.arm_parent_swap(temporary, snapshot_name, attack, at="unlink")
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        # Committed success is returned unchanged; only the cleanup
        # behavior is at stake.
        assert repo.recover(record.publication_id) == record
    assert fired == ["swapped"]
    # Nothing in the replacement was deleted and the target is intact.
    assert (temporary / snapshot_name).read_bytes() == OUT_2_BYTES
    assert (temporary / marker_name).exists()
    assert target.read_bytes() == OUT_2_BYTES
    platform.assert_every_pin_closed()


BAD_RELATIVE_PATHS = (
    "",
    "/absolute/out.json",
    "\\absolute\\out.json",
    "C:/out.json",
    "C:\\out.json",
    "\\\\server\\share\\out.json",
    "//server/share/out.json",
    "staging\\out.json",
    "staging//out.json",
    "staging//",
    "staging/./out.json",
    "staging/../published/out.json",
    "staging/out.json/..",
    "staging/out.json:x",
    "staging/out.json:$DATA",
    "staging/out.json.",
    "staging/out.json ",
    "staging/out.json\x00",
    "staging/out\x1b.json",
    "staging/outé.json",
    "Staging/out.json",
    "staging/Out.JSON",
    "staging",
    "staging/CON",
    "staging/con.json",
    "staging/com1",
    "staging/lpt9.txt",
    "staging/nul.json",
    "staging/aux",
    "staging/prn.json",
    ".publication-tmp/x.marker",
    "published/out.json",
    "data/out.json",
    "staging/" + "a" * 65,
    "staging/" + "/".join(f"d{index}" for index in range(20)),
    "staging/a/../b",
    "staging/a..b.json",
)


def test_canonical_relative_path_grammar_fails_closed():
    for bad in BAD_RELATIVE_PATHS:
        with pytest.raises(ValueError, match=r"path|subtree|bounded"):
            require_publication_source_path("source_path", bad)
    for bad in (
        "/published/out.json",
        "staging/out.json",
        ".publication-tmp/x",
        "published",
        "PUBLISHED/out.json",
        "published/out.json\\x",
    ):
        with pytest.raises(ValueError):
            require_publication_target_path("target_path", bad)
    # The accepted canonical spellings.
    assert require_publication_source_path("p", "staging/a") is None
    assert require_publication_source_path("p", "staging/run-42/out-2.json") is None
    assert require_publication_target_path("p", "published/run-42/out-2.json") is None


def test_request_grammar_is_enforced_at_the_value(tmp_path):
    path, receipt, scene = _committed_store(tmp_path, name="grammar.db")
    for bad_source in BAD_RELATIVE_PATHS:
        with pytest.raises(ValueError):
            AgentPublicationSourceBinding(OUT_1_REF, bad_source)
    with pytest.raises(ValueError):
        AgentPublicationRequestV1(
            idempotency_key="pub-1",
            receipt_id=receipt.receipt_id,
            selected_output_ref=OUT_1_REF,
            sources=(AgentPublicationSourceBinding(OUT_1_REF, "staging/a.json"),),
            target_path="staging/a.json",
        )


def test_target_parent_must_be_ordinary_preexisting_directories(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="parent.db")
    # A target whose parent does not exist is refused: C2b creates no
    # parent directory.
    request = _request(receipt.receipt_id, target_path="published/absent/out-2.json")
    with CandidateStore.open(path) as store:
        with pytest.raises(AgentPublicationFilesystemError):
            store.publication_repository(root).publish(request)
    assert not (root / "published" / "absent").exists()


def test_directory_fsync_branches_are_explicit(tmp_path, monkeypatch):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync.db")
    with CandidateStore.open(path) as store:
        second_receipt = store.acceptance_repository().accept(
            "key-2", _accepted(_scene(task_id="task-2"))
        )
        repo = store.publication_repository(root)
        calls: list[tuple[str, int | None]] = []

        def recorder(intent, parent, temporary, *, pinned_parent_fd=None):
            calls.append((parent, pinned_parent_fd))
            return None

        repo._fsync_snapshot_and_parent = recorder
        monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", False)
        repo.publish(_request(receipt.receipt_id))
        assert calls == []

        # The second publication exercises the POSIX branch dispatch
        # with the flag forced on: the durability hook runs exactly
        # once — through the link's own pinned target-parent descriptor
        # on the pinned platform, through the identity-bound fallback
        # otherwise.
        (root / "published" / "run-43").mkdir()
        repo2_request = _request(
            second_receipt.receipt_id,
            idempotency_key="pub-2",
            target_path="published/run-43/out-2.json",
        )
        monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
        repo.publish(repo2_request)
        assert len(calls) == 1
        parent, pinned = calls[0]
        assert parent == str(root / "published" / "run-43")
        assert (pinned is not None) is publication_module._PARENT_DIRFD_OPERATIONS


def test_parent_binding_branches_are_explicit(tmp_path, monkeypatch):
    # The parent-pinning dispatch is named and both sides are
    # exercisable: forcing the revalidation branch on a POSIX host
    # proves the bind/revalidate path publishes correctly, and the
    # native flag states which branch the platform really runs.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="pbind.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        native = publication_module._PARENT_DIRFD_OPERATIONS
        monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
        record = repo.publish(_request(receipt.receipt_id))
        assert record.state is AgentPublicationState.COMMITTED
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
    assert native is (os.name == "posix")


@pytest.mark.skipif(os.name != "posix", reason="native POSIX directory fsync")
def test_native_posix_directory_fsync_runs(tmp_path, monkeypatch):
    # On POSIX the flag is natively true and the real durability hook
    # runs: fsync fires for the snapshot write, the snapshot re-fsync,
    # and the target parent directory before the commit row.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-posix.db")
    assert publication_module._DIRECTORY_FSYNC_SUPPORTED is True
    original_fsync = publication_module.os.fsync
    handles: list[int] = []

    def counting_fsync(fd):
        handles.append(fd)
        return original_fsync(fd)

    monkeypatch.setattr(publication_module.os, "fsync", counting_fsync)
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    assert record.state is AgentPublicationState.COMMITTED
    assert len(handles) >= 3


def test_post_link_parent_swap_cannot_redirect_the_directory_fsync(
    tmp_path, monkeypatch
):
    # POSIX durability is bound to the directory the link actually
    # used: the exact pinned target-parent descriptor the no-replace
    # link resolved through is the descriptor fsynced before COMMITTED
    # — before it is closed. The parent path is swapped away exactly at
    # that fsync (native POSIX plus the platform double on hosts
    # without directory-fd support): the pinned descriptor still names
    # the directory the link modified, exactly one pin of the parent
    # path exists at fsync time — no unpinned absolute reopen for the
    # durability pass — and the strict verification then fails closed
    # on the replacement, which names no target: no commit is returned
    # and no pinned descriptor is discarded.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-swap.db")
    parent = root / "published" / "run-42"
    renamed = root / "published" / "run-42-fsync-old"
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        parent.rename(renamed)
        parent.mkdir()

    platform = _FsyncObservingPlatform()
    platform.arm_at_parent_fsync(parent, attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.VERIFY
        assert len(_commits(store)) == 0
    assert fired == ["swapped"]
    # Exactly one publication link, and its own pinned destination
    # descriptor is the one — and only — parent fsync.
    assert platform.link_destination_fds
    parent_fsyncs = [fd for fd, pinned in platform.fsynced if pinned == str(parent)]
    assert parent_fsyncs == platform.link_destination_fds
    assert platform.pins_at_fsync == platform.link_destination_fds
    platform.assert_every_pin_closed()
    # The published entry stayed inside the renamed-away pinned parent.
    assert (renamed / "out-2.json").read_bytes() == OUT_2_BYTES
    assert not (parent / "out-2.json").exists()


def test_recovery_parent_fsync_rides_a_bound_pin_not_a_reopen(tmp_path, monkeypatch):
    # The pre-existing-owned-target recovery branch fsyncs the exact
    # current target parent through a bound, pinned descriptor — never
    # an unpinned absolute reopen. The parent is swapped away exactly
    # at that fsync: the bound descriptor still names the directory the
    # crashed attempt's link modified, exactly one pin of the parent
    # path exists at fsync time, the replacement is never fsynced, and
    # the strict verification fails closed on it — recovery never
    # re-links the proven target, and no commit is returned.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-rec.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
    parent = root / "published" / "run-42"
    renamed = root / "published" / "run-42-fsync-old"
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        parent.rename(renamed)
        parent.mkdir()

    platform = _FsyncObservingPlatform()
    platform.arm_at_parent_fsync(parent, attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.recover(intent.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.VERIFY
        assert len(_commits(store)) == 0
    assert fired == ["swapped"]
    # One bound pin of the parent, fsynced through itself; the
    # replacement pin the verification later takes is never fsynced.
    parent_fsyncs = [fd for fd, pinned in platform.fsynced if pinned == str(parent)]
    assert len(parent_fsyncs) == 1
    assert platform.pins_at_fsync == parent_fsyncs
    assert platform.link_destination_fds == []
    # The pinned parent's entry stayed exactly where the crashed
    # attempt published it.
    assert (renamed / "out-2.json").read_bytes() == OUT_2_BYTES
    assert not (parent / "out-2.json").exists()
    platform.assert_every_pin_closed()


def test_directory_fsync_failure_is_typed_and_closes_the_pinned_parent(
    tmp_path, monkeypatch
):
    # A failing directory fsync is the typed target failure before any
    # COMMIT (the crash matrix's fsync row), and the pinned
    # target-parent descriptor the link resolved through is closed on
    # that failure path — never discarded.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-fail.db")
    parent = root / "published" / "run-42"

    def attack() -> None:
        raise OSError("injected directory fsync failure")

    platform = _FsyncObservingPlatform()
    platform.arm_at_parent_fsync(parent, attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.PUBLISH
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    # The link itself succeeded — the target is visible — but the
    # parent fsync never completed and the pinned descriptor was
    # closed on the failure path.
    assert platform.link_destination_fds
    assert [pinned for _, pinned in platform.fsynced if pinned == str(parent)] == []
    assert (root / "published" / "run-42" / "out-2.json").read_bytes() == OUT_2_BYTES
    platform.assert_every_pin_closed()


def test_fsync_parent_reopen_rejects_a_swap_open_restore_replacement(
    tmp_path, monkeypatch
):
    # The non-dir-fd fallback open of the bound target parent is proven
    # by handle, not by pathname: the open is served a descriptor bound
    # to a freshly created replacement directory while the original
    # parent is renamed away, and the original spelling is restored
    # before the caller's revalidation lstat — swap-open-restore ABA.
    # The re-lstat sees the bound directory and passes; only the
    # handle's own fstat identity can refuse the replacement. The
    # attempt fails typed before COMMIT, the replacement directory is
    # never fsynced, and every issued descriptor is closed.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-aba.db")
    parent = root / "published" / "run-42"
    platform = _ParentReopenAbaPlatform(parent)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.PUBLISH
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert platform.fired == ["swapped"]
    # The replacement directory's stand-in descriptor was issued — and
    # never fsynced — and it was closed on the failure path.
    assert platform.issued_standins
    assert not any(for_standin for _, for_standin in platform.fsynced)
    platform.assert_every_handle_closed()
    # The link already resolved before the durability pass, so the
    # published entry is visible with the exact bytes and the original
    # parent spelling is restored.
    assert (parent / "out-2.json").read_bytes() == OUT_2_BYTES


def _require_symlink_capability(tmp_path: Path, decoy: Path) -> None:
    """Skip the test when the platform refuses to create file symlinks."""

    probe = tmp_path / "symlink-probe"
    try:
        probe.symlink_to(decoy)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    else:
        probe.unlink()


def test_snapshot_fsync_reopen_refuses_a_swapped_symlink_pinned(tmp_path, monkeypatch):
    # The durability reopen of the owned snapshot on the pinned branch
    # is a no-follow open proven by handle: after the attempt has
    # hash-proven the snapshot and the no-replace link has resolved —
    # the last operation naming the proven file — the leaf is swapped
    # for a symlink to a decoy carrying the exact selected bytes. The
    # reopen never follows the symlink nor flushes the decoy: the
    # attempt fails typed before any post-swap fsync, no commit row
    # appears, the linked target keeps its exact bytes, and the
    # attacker's leaf and decoy are left exactly in place.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-sym-p.db")
    target = root / "published" / "run-42" / "out-2.json"
    decoy = root / ".publication-tmp" / "attacker-decoy.json"
    decoy.write_bytes(OUT_2_BYTES)
    _require_symlink_capability(tmp_path, decoy)
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        snapshot = next((root / ".publication-tmp").glob("*.snapshot"))
        snapshot.unlink()
        snapshot.symlink_to(decoy)

    platform = _SnapshotSwapAtLinkPlatform()
    platform.arm_snapshot_swap_at_link(attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", True)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert fired == ["swapped"]
    # Nothing was flushed after the swap — the decoy was never opened
    # for durability — and no pinned descriptor was discarded.
    assert platform.fsynced_after_swap == []
    platform.assert_every_pin_closed()
    # The linked target keeps the exact bytes; the swapped leaf and the
    # decoy are untouched.
    assert target.read_bytes() == OUT_2_BYTES
    snapshot = next((root / ".publication-tmp").glob("*.snapshot"))
    assert snapshot.is_symlink()
    assert decoy.read_bytes() == OUT_2_BYTES


def test_snapshot_fsync_reopen_refuses_a_swapped_symlink_fallback(
    tmp_path, monkeypatch
):
    # The same symlink swap on the identity-bound fallback branch: the
    # durability reopen is no-follow and identity-proven there too, so
    # following the decoy — even one carrying the exact selected bytes
    # — or flushing it can never stand in for the durability proof.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-sym-f.db")
    target = root / "published" / "run-42" / "out-2.json"
    decoy = root / ".publication-tmp" / "attacker-decoy.json"
    decoy.write_bytes(OUT_2_BYTES)
    _require_symlink_capability(tmp_path, decoy)
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        snapshot = next((root / ".publication-tmp").glob("*.snapshot"))
        snapshot.unlink()
        snapshot.symlink_to(decoy)

    platform = _SnapshotSwapAtLinkPlatform()
    platform.arm_snapshot_swap_at_link(attack)
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationFilesystemError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert fired == ["swapped"]
    assert platform.fsynced_after_swap == []
    platform.assert_every_pin_closed()
    assert target.read_bytes() == OUT_2_BYTES
    snapshot = next((root / ".publication-tmp").glob("*.snapshot"))
    assert snapshot.is_symlink()
    assert decoy.read_bytes() == OUT_2_BYTES


def test_snapshot_fsync_reopen_refuses_a_non_regular_leaf(tmp_path, monkeypatch):
    # The same durability-reopen proof against a non-regular swap: the
    # proven snapshot leaf is replaced by a directory after the link on
    # both platform branches — each attempt must refuse it by handle
    # before any fsync, commit nothing, and rewrite neither the linked
    # target nor anything else.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="fsync-dir.db")
    with CandidateStore.open(path) as store:
        second_receipt = store.acceptance_repository().accept(
            "key-2", _accepted(_scene(task_id="task-2"))
        )
    (root / "published" / "run-43").mkdir()
    platform = _SnapshotSwapAtLinkPlatform()
    platform.install(monkeypatch)
    monkeypatch.setattr(publication_module, "_DIRECTORY_FSYNC_SUPPORTED", True)
    fired: list[str] = []

    def attack() -> None:
        fired.append("swapped")
        snapshot = next(
            item
            for item in (root / ".publication-tmp").glob("*.snapshot")
            if item.is_file()
        )
        snapshot.unlink()
        snapshot.mkdir()

    cases = (
        (True, receipt.receipt_id, "published/run-42/out-2.json"),
        (False, second_receipt.receipt_id, "published/run-43/out-2.json"),
    )
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        for pinned, receipt_id, target_path in cases:
            platform.reset_swap_observation()
            platform.arm_snapshot_swap_at_link(attack)
            monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", pinned)
            with pytest.raises(AgentPublicationFilesystemError) as excinfo:
                repo.publish(
                    _request(
                        receipt_id,
                        idempotency_key=f"pub-dir-{pinned}",
                        target_path=target_path,
                    )
                )
            assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
            assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
            assert platform.fsynced_after_swap == []
            target = root / target_path
            assert target.read_bytes() == OUT_2_BYTES
        assert len(_intents(store)) == 2
        assert len(_commits(store)) == 0
    assert fired == ["swapped", "swapped"]
    # Each swapped leaf is still the attacker's directory: nothing was
    # removed or rewritten through it.
    assert sum(
        1 for item in (root / ".publication-tmp").glob("*.snapshot") if item.is_dir()
    ) == len(cases)
    platform.assert_every_pin_closed()


# ---------------------------------------------------------------------- --
# Matrix 7: targets are never adopted, overwritten, or repaired.
# ---------------------------------------------------------------------- --


def test_pre_existing_target_of_different_bytes_is_a_conflict(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="occupied.db")
    target = root / "published" / "run-42" / "out-2.json"
    target.write_bytes(b"someone-elses-bytes")
    with CandidateStore.open(path) as store:
        with pytest.raises(AgentPublicationConflict) as excinfo:
            store.publication_repository(root).publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.PUBLISH
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
    assert target.read_bytes() == b"someone-elses-bytes"


def test_pre_existing_target_of_identical_bytes_is_never_adopted(tmp_path):
    # Hash equality alone is never ownership: a target with the exact
    # selected bytes but no owned marker/snapshot stays a conflict.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="twin.db")
    target = root / "published" / "run-42" / "out-2.json"
    target.write_bytes(OUT_2_BYTES)
    with CandidateStore.open(path) as store:
        with pytest.raises(AgentPublicationConflict) as excinfo:
            store.publication_repository(root).publish(_request(receipt.receipt_id))
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert len(_commits(store)) == 0
    assert target.read_bytes() == OUT_2_BYTES


def test_target_and_source_paths_cannot_alias(tmp_path):
    # The grammar pins sources under staging/ and targets under
    # published/, so a target/source alias is refused at the value.
    path, receipt, scene = _committed_store(tmp_path, name="alias-ts.db")
    with pytest.raises(ValueError):
        _request(
            receipt.receipt_id,
            sources=(AgentPublicationSourceBinding(OUT_2_REF, TARGET_PATH),),
        )
    with pytest.raises(ValueError):
        _request(receipt.receipt_id, target_path=SOURCE_2_PATH)


def test_committed_target_mutation_is_durable_corruption(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="mutated.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        record = repo.publish(_request(receipt.receipt_id))
    target = root / "published" / "run-42" / "out-2.json"

    target.write_bytes(b"tampered")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        for route in ("publish", "recover"):
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                if route == "publish":
                    repo.publish(_request(receipt.receipt_id))
                else:
                    repo.recover(record.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.TARGET
            assert excinfo.value.stage is AgentPublicationStage.REPLAY
        # The pure lookup still returns the durable record, and the
        # tampered bytes were never restored from source or temporary.
        assert repo.get(record.publication_id) == record
        assert target.read_bytes() == b"tampered"
        assert len(_commits(store)) == 1

    target.unlink()
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption):
            repo.recover(record.publication_id)
        assert repo.get(record.publication_id) == record


def test_committed_replay_rejects_a_swapped_same_hash_target(tmp_path):
    # A swapped file with the exact committed bytes is not the committed
    # file: replay proves the opened handle's identity against the
    # commit row, never merely path-equal bytes.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swapped.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    original = target.read_bytes()
    target.unlink()
    target.write_bytes(original)  # exact bytes, different inode
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        for route in ("publish", "recover"):
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                if route == "publish":
                    repo.publish(_request(receipt.receipt_id))
                else:
                    repo.recover(record.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.TARGET
            assert excinfo.value.stage is AgentPublicationStage.REPLAY
        assert repo.get(record.publication_id) == record


def test_committed_replay_parent_swap_with_hardlink_fails_closed(tmp_path, monkeypatch):
    # Adversarial replay: the target's parent directory is swapped —
    # between the committed verification's parent binding and the
    # target open — for a replacement carrying a hard link to the very
    # committed inode. Same device, same inode, same bytes: only a
    # parent bound and revalidated exactly as the pre-commit verifier
    # does can expose the swap, so replay fails closed instead of
    # certifying a replaced directory tree. Covers the non-dir-fd
    # fallback branch: the absolute-path open hook only fires there,
    # and the native pinned branch's ABA coverage lives in the
    # dedicated pinned tests.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-replay.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    parent = root / "published" / "run-42"
    swapped = root / "published" / "run-42-swapped"
    original_open = publication_module.os.open
    fired: list[str] = []

    def swapping_open(file, flags, *args, **kwargs):
        if str(file) == str(target) and not fired:
            fired.append("swapped")
            parent.rename(swapped)
            parent.mkdir()
            os.link(swapped / "out-2.json", target)
        return original_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.open = swapping_open
        try:
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                repo.recover(record.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.TARGET
            assert excinfo.value.stage is AgentPublicationStage.REPLAY
        finally:
            publication_module.os.open = original_open
        assert fired == ["swapped"]
        # The replacement tree stays exactly as planted — never
        # deleted, quarantined, or repaired — and the durable commit
        # row still decodes to the original record.
        assert target.read_bytes() == OUT_2_BYTES
        assert (swapped / "out-2.json").read_bytes() == OUT_2_BYTES
        assert repo.get(record.publication_id) == record


def test_committed_replay_rejects_a_symlinked_target(tmp_path):
    # A symlink carrying the exact committed bytes is never accepted:
    # the replay path is opened no-follow and proven regular.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="linkrep.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    twin = root / "published" / "run-42" / "out-2-twin.json"
    original = target.read_bytes()
    target.rename(twin)
    try:
        target.symlink_to(twin)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    assert target.read_bytes() == original
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert repo.get(record.publication_id) == record


def test_handle_based_hashing_rejects_swap_identity_and_instability(tmp_path):
    # The strict hashing primitive: a no-follow open, a proven regular
    # handle, an exact expected identity, and pre/post-read stability —
    # a symlink, a foreign identity, or an unstable file proves nothing.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="strict-hash.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        real = root / "staging" / "run-42" / "out-1.json"
        twin = root / "staging" / "run-42" / "out-1-twin.json"
        twin.write_bytes(OUT_1_BYTES)
        digest, opened = repo._open_hash_regular_file(str(real))
        assert digest == _digest(OUT_1_BYTES)
        assert opened.st_size == len(OUT_1_BYTES)

        # An exact expected identity that is not the opened file.
        assert repo._open_hash_regular_file(
            str(real),
            expected_identity=(twin.stat().st_dev, twin.stat().st_ino),
        ) == (None, None)

        # A symlink leaf never opens.
        link = root / "staging" / "run-42" / "out-1-link.json"
        try:
            link.symlink_to(real)
        except OSError:
            pytest.skip("symlinks unavailable on this platform")
        try:
            assert repo._open_hash_regular_file(str(link)) == (None, None)
        finally:
            link.unlink()
            twin.unlink()

        # An unstable file (metadata changed mid-read) proves nothing.
        touched: list[str] = []
        original_read = publication_module.os.read

        def mutating_read(fd, size):
            data = original_read(fd, size)
            if data and not touched:
                touched.append("mutated")
                os.utime(str(real), None)
            return data

        publication_module.os.read = mutating_read
        try:
            assert repo._open_hash_regular_file(str(real)) == (None, None)
        finally:
            publication_module.os.read = original_read
        assert touched == ["mutated"]


# ---------------------------------------------------------------------- --
# V3-04V3f1b1: the committed replay cumulative read bound. The shared
# reader's optional trusted expected-size argument is rejection-only:
# it is supplied solely from the decoded commit's ``target_bytes`` on
# the committed replay path, and every other shared-reader caller —
# source, temporary, pre-commit, and cleanup hashing — keeps its
# existing read-to-end-of-file semantics and strict failure mapping.
# ---------------------------------------------------------------------- --


def test_committed_replay_rejects_a_size_mismatch_before_any_read(
    tmp_path, monkeypatch
):
    # A committed target already larger or smaller than the committed
    # byte count is rejected on the initial handle metadata — the read
    # function is never called for either case.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="size-precheck.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    original_read = publication_module.os.read
    reads: list[int] = []

    def recording_read(fd, size):
        reads.append(size)
        return original_read(fd, size)

    monkeypatch.setattr(publication_module.os, "read", recording_read)
    # Larger than committed.
    target.write_bytes(OUT_2_BYTES + b"-appended")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        for label, contents in (
            ("oversize", OUT_2_BYTES + b"-appended"),
            ("undersize", OUT_2_BYTES[:-2]),
        ):
            target.write_bytes(contents)
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                repo.recover(record.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.TARGET, label
            assert excinfo.value.stage is AgentPublicationStage.REPLAY, label
            assert reads == [], label
        # The durable record is untouched by either rejection.
        assert repo.get(record.publication_id) == record
    assert target.read_bytes() == OUT_2_BYTES[:-2]


def test_committed_replay_never_reads_beyond_the_committed_bytes(tmp_path, monkeypatch):
    # Deterministic concurrent growth: every read call appends one more
    # byte to the committed target, so the file keeps growing for as
    # long as replay keeps reading. The bounded stream must still
    # request and consume exactly the committed byte count — never one
    # byte more — and the growth itself must fail the existing
    # post-read stability proof as durable corruption.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-growth.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    committed_bytes = record.commit.target_bytes
    chunk = 5
    monkeypatch.setattr(publication_module, "_READ_CHUNK", chunk)
    original_read = publication_module.os.read
    requested: list[int] = []
    returned: list[int] = []

    def growing_read(fd, size):
        requested.append(size)
        data = original_read(fd, size)
        returned.append(len(data))
        os.write(growth, b"g")
        return data

    growth = os.open(
        str(target), os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0)
    )
    try:
        monkeypatch.setattr(publication_module.os, "read", growing_read)
        with CandidateStore.open(path) as store:
            repo = store.publication_repository(root)
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                repo.recover(record.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.TARGET
            assert excinfo.value.stage is AgentPublicationStage.REPLAY
    finally:
        os.close(growth)
    # The request schedule is exactly the clamped remainder: full chunks
    # to the boundary, then the final partial chunk, and nothing beyond
    # the committed count.
    schedule = []
    remaining = committed_bytes
    while remaining:
        take = min(chunk, remaining)
        schedule.append(take)
        remaining -= take
    assert requested == schedule
    assert sum(requested) == committed_bytes
    assert sum(returned) == committed_bytes
    # The attack was real — the target grew once per read — and its
    # committed prefix is still exactly where it was.
    assert target.stat().st_size == committed_bytes + len(requested)
    assert target.read_bytes()[:committed_bytes] == OUT_2_BYTES


def test_committed_replay_shrink_during_the_read_fails_closed(tmp_path, monkeypatch):
    # A shrink mid-read ends the stream short of the committed count:
    # exactly that count is the only passing length, and the failure is
    # the same fixed durable-corruption surface.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-shrink.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    committed_bytes = record.commit.target_bytes
    monkeypatch.setattr(publication_module, "_READ_CHUNK", 5)
    original_read = publication_module.os.read
    returned: list[int] = []
    fired: list[str] = []

    def shrinking_read(fd, size):
        data = original_read(fd, size)
        returned.append(len(data))
        if data and not fired:
            fired.append("shrank")
            target.write_bytes(OUT_2_BYTES[:2])
        return data

    monkeypatch.setattr(publication_module.os, "read", shrinking_read)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.REPLAY
    assert fired == ["shrank"]
    assert sum(returned) < committed_bytes
    assert target.read_bytes() == OUT_2_BYTES[:2]


def test_committed_replay_link_count_change_during_the_read_fails_closed(
    tmp_path, monkeypatch
):
    # A hard link created to the target during the bounded stream is a
    # real link-count mutation of the opened inode, and ctime alone
    # cannot prove it: its meaning is platform-dependent — Windows has
    # reported the creation time, which a link-count change never
    # moves — so the stability proof compares the link count itself.
    # The mutation is driven for real — a second link is created to the
    # opened target mid-read — and the post-read fstat reports the
    # opened file's own metadata carrying the really observed
    # post-mutation link count: exactly what a platform whose ctime
    # stays untouched presents, indistinguishable from the opened stat
    # in every other compared field. Only the explicit link-count
    # comparison can reject it.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-nlink.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    extra = root / "published" / "run-42" / "out-2-extra.json"
    monkeypatch.setattr(publication_module, "_READ_CHUNK", 5)
    original_read = publication_module.os.read
    original_fstat = publication_module.os.fstat
    fired: list[str] = []
    streamed: set[int] = set()
    opened: dict[int, os.stat_result] = {}

    def linking_read(fd, size):
        data = original_read(fd, size)
        if data:
            streamed.add(fd)
            if not fired:
                fired.append("linked")
                os.link(str(target), str(extra))
        return data

    def substituting_fstat(fd, *args, **kwargs):
        info = original_fstat(fd, *args, **kwargs)
        if fd not in streamed:
            # The helper's opened stat, captured per handle before any
            # byte of the stream.
            opened[fd] = info
            return info
        # The post-read stability recheck of the streamed target: the
        # opened stat's own metadata with the really observed
        # post-mutation link count — identical in every compared field
        # except st_nlink.
        base = opened[fd]
        observed = os.stat(str(extra)).st_nlink
        return os.stat_result(
            (
                base.st_mode,
                base.st_ino,
                base.st_dev,
                observed,
                base.st_uid,
                base.st_gid,
                base.st_size,
                base.st_atime,
                base.st_mtime,
                base.st_ctime,
            ),
            {
                "st_atime_ns": base.st_atime_ns,
                "st_mtime_ns": base.st_mtime_ns,
                "st_ctime_ns": base.st_ctime_ns,
            },
        )

    monkeypatch.setattr(publication_module.os, "read", linking_read)
    monkeypatch.setattr(publication_module.os, "fstat", substituting_fstat)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.REPLAY
        assert repo.get(record.publication_id) == record
    assert fired == ["linked"]
    # The mutation was real and nothing was repaired or deleted: the
    # target still carries its injected second link and its exact
    # committed bytes.
    assert target.stat().st_nlink == 2
    assert target.read_bytes() == OUT_2_BYTES
    assert extra.read_bytes() == OUT_2_BYTES


def test_committed_replay_metadata_drift_during_the_read_fails_closed(
    tmp_path, monkeypatch
):
    # The bound adds nothing to and removes nothing from the stability
    # proof: an mtime touch mid-read still proves nothing even though
    # the byte count itself is exactly right.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-mtime.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    original_read = publication_module.os.read
    fired: list[str] = []

    def touching_read(fd, size):
        data = original_read(fd, size)
        if data and not fired:
            fired.append("touched")
            os.utime(str(target), None)
        return data

    monkeypatch.setattr(publication_module.os, "read", touching_read)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.REPLAY
    assert fired == ["touched"]
    assert target.read_bytes() == OUT_2_BYTES


def test_committed_replay_injected_read_error_fails_closed_without_leaks(
    tmp_path, monkeypatch
):
    # An I/O error inside the bounded stream is the same rejection the
    # unbounded callers map today: the closed corruption surface, with
    # no exception cause, payload, or private value traveling out.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-readerr.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )

    def failing_read(fd, size):
        raise OSError(f"injected {SECRET}")

    monkeypatch.setattr(publication_module.os, "read", failing_read)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.REPLAY
        assert SECRET not in str(excinfo.value)
        assert SECRET not in repr(excinfo.value)
        assert excinfo.value.__cause__ is None


def test_committed_replay_path_recheck_refuses_a_replaced_entry(tmp_path, monkeypatch):
    # The post-read path recheck is retained under the bound: the path
    # must still name the opened file after the stream. Windows cannot
    # replace or unlink a target a read handle holds open, so the
    # replacement is driven the way this suite drives unreachable
    # Windows races — the recheck's lstat is substituted with a real
    # different-inode file's stat, exactly what a completed
    # rename-over replacement leaves behind. The target reaches that
    # lstat by its absolute path where directory descriptors are
    # unsupported and by its basename relative to the pinned parent
    # descriptor where they are, so the substitution recognizes both
    # name forms.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-recheck.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    target = root / "published" / "run-42" / "out-2.json"
    twin = root / "published" / "run-42" / "out-2-twin.json"
    twin.write_bytes(OUT_2_BYTES)
    original_lstat = os.lstat
    target_lstats = 0

    def substituting_lstat(target_path, *args, **kwargs):
        nonlocal target_lstats
        info = original_lstat(target_path, *args, **kwargs)
        # The absolute-path form or the pinned-parent basename form.
        named_target = str(target_path) == str(target) or (
            kwargs.get("dir_fd") is not None
            and str(target_path) == os.path.basename(str(target))
        )
        if named_target:
            target_lstats += 1
            if target_lstats == 2:
                # The post-read recheck: a real regular file that is
                # provably not the opened one.
                return original_lstat(twin)
        return info

    monkeypatch.setattr(publication_module.os, "lstat", substituting_lstat)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption) as excinfo:
            repo.recover(record.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert excinfo.value.stage is AgentPublicationStage.REPLAY
    assert target_lstats == 2
    # Nothing was repaired or deleted: the target and the decoy twin are
    # exactly as they were.
    assert target.read_bytes() == OUT_2_BYTES
    assert twin.read_bytes() == OUT_2_BYTES


def test_open_hash_regular_file_honors_the_trusted_expected_size(tmp_path, monkeypatch):
    # Helper-level semantics of the optional bound: without it the read
    # is unchanged (stream to end-of-file, including the end-of-file
    # probe); with it the schedule is clamped to the remainder and stops
    # exactly at the trusted count — never requesting the probe.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="helper-bound.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        leaf = root / "staging" / "run-42" / "probe.json"
        payload = b"0123456789ab"
        leaf.write_bytes(payload)
        chunk = 5
        monkeypatch.setattr(publication_module, "_READ_CHUNK", chunk)
        original_read = publication_module.os.read
        requested: list[int] = []

        def recording_read(fd, size):
            requested.append(size)
            return original_read(fd, size)

        monkeypatch.setattr(publication_module.os, "read", recording_read)

        # Unbounded (every non-replay caller): the existing semantics,
        # reading to and through end-of-file — every request is the full
        # chunk, the short final data read included.
        digest, opened = repo._open_hash_regular_file(str(leaf))
        assert digest == _digest(payload)
        assert opened.st_size == len(payload)
        assert requested == [chunk, chunk, chunk, chunk]

        # The exact trusted size: the same digest from exactly that many
        # bytes, with the clamped schedule and no end-of-file probe.
        requested.clear()
        digest, opened = repo._open_hash_regular_file(
            str(leaf), expected_size=len(payload)
        )
        assert digest == _digest(payload)
        assert opened.st_size == len(payload)
        assert requested == [chunk, chunk, 2]

        # A trusted size larger than the file: an initially smaller file
        # is the same pre-read size-mismatch rejection — no byte of it
        # is ever read.
        requested.clear()
        assert repo._open_hash_regular_file(
            str(leaf), expected_size=len(payload) + 1
        ) == (None, None)
        assert requested == []

        # A trusted size smaller than the file: rejected on the initial
        # handle metadata, before a single byte is read.
        requested.clear()
        assert repo._open_hash_regular_file(
            str(leaf), expected_size=len(payload) - 1
        ) == (None, None)
        assert requested == []

        # The zero-byte edge: exactly zero requests, the empty digest —
        # and a non-empty file under a zero bound is a pre-read
        # rejection.
        empty = root / "staging" / "run-42" / "empty.json"
        empty.write_bytes(b"")
        requested.clear()
        digest, opened = repo._open_hash_regular_file(str(empty), expected_size=0)
        assert digest == _digest(b"")
        assert opened.st_size == 0
        assert requested == []
        assert repo._open_hash_regular_file(str(leaf), expected_size=0) == (
            None,
            None,
        )


def test_expected_size_bound_is_supplied_only_by_committed_replay(tmp_path):
    # The full-caller inventory proof: across a crashed-attempt
    # recovery (snapshot reuse hash, ownership stat, pre-commit target
    # verification) and then exact committed replay plus cleanup, the
    # shared reader receives the trusted expected size exactly once —
    # from the committed replay verification, with the decoded commit's
    # exact byte count and filesystem identity — and every other call
    # stays unbounded.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="bound-inventory.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original = repo._open_hash_regular_file
        calls: list[tuple[int | None, tuple[int, int] | None]] = []

        def recording(target_path, **kwargs):
            calls.append((kwargs.get("expected_size"), kwargs.get("expected_identity")))
            return original(target_path, **kwargs)

        repo._open_hash_regular_file = recording
        # Window: the attempt died after the no-replace link, so the
        # marker, the exact snapshot, and the visible target all exist.
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        del repo._insert_commit
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        record = repo.recover(intent.publication_id)
        assert record.state is AgentPublicationState.COMMITTED
        assert repo.recover(record.publication_id) == record
        assert calls
        bounded = [call for call in calls if call[0] is not None]
        assert bounded == [
            (
                record.commit.target_bytes,
                (record.commit.target_device, record.commit.target_inode),
            )
        ]
        # Every other shared-reader call of the whole scenario — the
        # snapshot reuse hash, the pre-commit verification, and both
        # cleanup hashes — ran unbounded.
        assert len(calls) >= 4
        assert sum(1 for call in calls if call[0] is not None) == 1


def test_committed_replay_passes_with_a_leftover_owned_snapshot_link(tmp_path):
    # Publication publishes by hard link, and a failure-contained
    # cleanup may legitimately leave the owned snapshot beside the
    # committed target — the target then carries exactly two links.
    # Replay must still pass: no blanket link-count rule exists, and
    # the bound rejects nothing about this valid state.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="leftover-link.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        record = repo.publish(_request(receipt.receipt_id))
    target = root / "published" / "run-42" / "out-2.json"
    snapshot_name = Path(record.intent.snapshot_path).name
    marker_name = Path(record.intent.marker_path).name
    snapshot = root / ".publication-tmp" / snapshot_name
    marker = root / ".publication-tmp" / marker_name
    assert snapshot.read_bytes() == OUT_2_BYTES
    assert marker.exists()
    assert target.stat().st_nlink == 2
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        # Exact replay over the two-linked target proves and returns
        # the original record without touching anything.
        assert repo.recover(record.publication_id) == record
        assert target.stat().st_nlink == 2
        # With cleanup enabled again, the next replay removes only the
        # provably owned pair.
        del repo._cleanup_owned_temporary
        assert repo.recover(record.publication_id) == record
    assert target.read_bytes() == OUT_2_BYTES
    assert target.stat().st_nlink == 1
    assert not snapshot.exists()
    assert not marker.exists()
    assert _tmp_names(root) == []


# ---------------------------------------------------------------------- --
# Matrix 8: failure injection — every crash window.
# ---------------------------------------------------------------------- --


def test_failure_before_prepared_commit_rolls_back_cleanly(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w1.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)

        def failing_insert(intent):
            raise _InjectedError(f"insert {SECRET}")

        repo._insert_intent = failing_insert
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.stage is AgentPublicationStage.PREPARE
        assert SECRET not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert not store.conn.in_transaction
        assert _intents(store) == []
        assert _tmp_names(root) == []
        # Exact retry may prepare.
        del repo._insert_intent
        assert repo.publish(_request(receipt.receipt_id)).state is (
            AgentPublicationState.COMMITTED
        )


class _FailingCommitConnection:
    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        if statement.strip().upper() == "COMMIT":
            raise RuntimeError(f"commit {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_prepare_commit_uncertainty_returns_no_success(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w2.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_conn = repo._conn
        repo._conn = _FailingCommitConnection(original_conn)
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.stage is AgentPublicationStage.PREPARE
        repo._conn = original_conn
        assert not original_conn.in_transaction
        # The outcome was unknown and nothing was mutated; lookup
        # decides — no row, no file — and exact retry prepares.
        assert _intents(store) == []
        assert _tmp_names(root) == []
        assert repo.publish(_request(receipt.receipt_id)).state is (
            AgentPublicationState.COMMITTED
        )


def test_recovery_after_prepared_before_marker(tmp_path):
    # Window: PREPARED committed, no protocol file exists yet.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w3.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        assert not store.conn.in_transaction
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        assert _tmp_names(root) == []

        # Recovery creates the exact owner marker and republishes from
        # the receipt plus current source facts only.
        del repo._ensure_owner_marker
        record = repo.recover(
            decode_publication_intent(
                store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
            ).publication_id
        )
        assert record.state is AgentPublicationState.COMMITTED
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
        assert _tmp_names(root) == []


def test_recovery_removes_only_the_owned_partial_snapshot(tmp_path):
    # Window: marker created, partial snapshot from a crashed write.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w4.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original = repo._write_snapshot_exclusive

        def partial_write(intent, snapshot, payload, temporary):
            Path(snapshot).write_bytes(payload[:3])
            raise _Injected()

        repo._write_snapshot_exclusive = partial_write
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        marker = root / ".publication-tmp" / Path(intent.marker_path).name
        snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name
        assert marker.exists() and marker.stat().st_size == 0
        assert snapshot.read_bytes() == OUT_2_BYTES[:3]
        assert not (root / "published" / "run-42" / "out-2.json").exists()

        # A foreign file inside .publication-tmp is never removed.
        foreign = root / ".publication-tmp" / "foreign.txt"
        foreign.write_text("keep", encoding="utf-8")

        repo._write_snapshot_exclusive = original
        record = repo.recover(intent.publication_id)
        assert record.state is AgentPublicationState.COMMITTED
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
        assert foreign.read_text(encoding="utf-8") == "keep"
        assert _tmp_names(root) == ["foreign.txt"]


def test_recovery_after_missing_marker_recreates_marker_and_resumes(tmp_path):
    # Window: PREPARED committed, marker never created, but a snapshot
    # (from an externally planted or misplaced attempt) sits at the
    # exact protocol-owned name. Recovery creates the exact owner
    # marker first, then either reuses the hash-exact bytes or removes
    # the owned partial and rewrites it; the name is protocol-owned
    # after PREPARED, so only this intent's exact name is touched.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w4b.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name

        # Hash-exact snapshot: reused without removal or rewrite — the
        # published target is the planted snapshot's exact inode.
        snapshot.write_bytes(OUT_2_BYTES)
        planted = snapshot.stat()
        del repo._ensure_owner_marker
        record = repo.recover(intent.publication_id)
        assert record.state is AgentPublicationState.COMMITTED
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
        assert record.commit is not None
        assert (record.commit.target_device, record.commit.target_inode) == (
            planted.st_dev,
            planted.st_ino,
        )


def test_conflicting_marker_proves_nothing(tmp_path):
    # A non-zero marker at the exact protocol name while the intent is
    # still PREPARED proves nothing: recovery fails closed without
    # removing, truncating, or rewriting the conflicting file.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w4c.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        marker = root / ".publication-tmp" / Path(intent.marker_path).name
        marker.write_bytes(b"not-zero")
        del repo._insert_commit
        with pytest.raises(AgentPublicationConflict) as excinfo:
            repo.recover(intent.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
        assert marker.read_bytes() == b"not-zero"
        assert len(_commits(store)) == 0


def test_link_succeeded_before_commit_recovers_by_proving_ownership(tmp_path):
    # Window: hard link created, target visible, commit row absent.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w5.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        target = root / "published" / "run-42" / "out-2.json"
        snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name
        marker = root / ".publication-tmp" / Path(intent.marker_path).name
        assert target.exists() and target.read_bytes() == OUT_2_BYTES
        assert snapshot.exists() and marker.exists()
        assert len(_commits(store)) == 0

        # Recovery revalidates all sources, proves the target is the
        # same file as the owned snapshot with the exact hash, and
        # commits without re-linking.
        original_link = os.link

        def failing_link(src, dst, *args, **kwargs):
            raise AssertionError("recovery must not re-link a proven target")

        del repo._insert_commit
        publication_module.os.link = failing_link
        try:
            record = repo.recover(intent.publication_id)
        finally:
            publication_module.os.link = original_link
        assert record.state is AgentPublicationState.COMMITTED
        assert record.commit is not None
        assert _tmp_names(root) == []


def test_target_exact_but_temporary_pair_absent_is_a_conflict(tmp_path):
    # Window: target visible and exact, but the owned marker/snapshot
    # are gone (or were never proven): hash equality is never adoption.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w6.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name
        marker = root / ".publication-tmp" / Path(intent.marker_path).name
        os.unlink(snapshot)
        os.unlink(marker)
        del repo._insert_commit
        with pytest.raises(AgentPublicationConflict) as excinfo:
            repo.recover(intent.publication_id)
        assert excinfo.value.reason is AgentPublicationReason.TARGET
        assert len(_commits(store)) == 0


def test_verify_failure_then_recovery_proves_everything_again(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w7.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original = repo._verify_target_and_build_commit

        def failing(intent, target, temporary):
            raise _InjectedError(f"verify {SECRET}")

        repo._verify_target_and_build_commit = failing
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value.stage is AgentPublicationStage.COMMIT
        assert len(_commits(store)) == 0
        assert (root / "published" / "run-42" / "out-2.json").exists()

        repo._verify_target_and_build_commit = original
        record = repo.publish(_request(receipt.receipt_id))
        assert record.state is AgentPublicationState.COMMITTED


class _CommitThenRaiseConnection:
    """Proxy executing the publication COMMIT, then failing above it.

    The prepare transaction's COMMIT passes through untouched; the
    second COMMIT — the publication transaction's — executes on the
    underlying connection and then raises, standing in for a process
    death exactly at the commit boundary.
    """

    def __init__(self, conn) -> None:
        self._conn = conn
        self._commits = 0

    def execute(self, statement: str, *args):
        if statement.strip().upper() == "COMMIT":
            self._commits += 1
            self._conn.execute(statement, *args)
            if self._commits >= 2:
                raise RuntimeError(f"after commit {SECRET}")
            return None
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_commit_uncertainty_after_commit_leaves_durable_exact_replay(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w8.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_conn = repo._conn
        repo._conn = _CommitThenRaiseConnection(original_conn)
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert SECRET not in str(excinfo.value)
        repo._conn = original_conn
        assert len(_commits(store)) == 1
        replayed = repo.publish(_request(receipt.receipt_id))
        assert replayed.state is AgentPublicationState.COMMITTED
        assert len(_commits(store)) == 1

    with CandidateStore.open(path) as store:
        assert (
            store.publication_repository(root).get(replayed.publication_id) == replayed
        )


def test_cleanup_failure_keeps_the_committed_result_truthful(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w9.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_unlink = os.unlink

        def failing_unlink(name, *args, **kwargs):
            if str(name).endswith((".marker", ".snapshot")):
                raise OSError(f"cleanup {SECRET}")
            return original_unlink(name, *args, **kwargs)

        publication_module.os.unlink = failing_unlink
        try:
            record = repo.publish(_request(receipt.receipt_id))
        finally:
            publication_module.os.unlink = original_unlink
        assert record.state is AgentPublicationState.COMMITTED
        # The owned residue stays while cleanup fails; an unrelated
        # file is untouched; the exact replay later cleans it.
        assert len(_tmp_names(root)) == 2
        assert repo.publish(_request(receipt.receipt_id)) == record
        assert _tmp_names(root) == []
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )


def test_cleanup_deletes_nothing_without_provable_ownership(tmp_path):
    # Cleanup carries the commit evidence and deletes only what it can
    # revalidate: a squatted snapshot (wrong bytes, or exact bytes on a
    # foreign inode) and a conflicting marker are all left in place.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="clean-ev.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    intent = record.intent
    marker = root / ".publication-tmp" / Path(intent.marker_path).name
    snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name
    assert record.commit is not None

    # Squat both names after COMMITTED: wrong-hash snapshot bytes and a
    # non-zero marker. The committed target itself still verifies, so
    # replay succeeds — but cleanup must delete nothing.
    marker.write_bytes(b"not-zero")
    snapshot.write_bytes(b"swapped")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert repo.recover(record.publication_id) == record
    assert marker.read_bytes() == b"not-zero"
    assert snapshot.read_bytes() == b"swapped"

    # An exact-hash snapshot on a foreign inode is still not the
    # committed target's filesystem identity: only the proven
    # zero-byte marker is cleaned, the foreign snapshot stays.
    marker.write_bytes(b"")
    snapshot.write_bytes(OUT_2_BYTES)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert repo.recover(record.publication_id) == record
    assert not marker.exists()
    assert snapshot.read_bytes() == OUT_2_BYTES
    assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (OUT_2_BYTES)


def test_cleanup_base_exception_never_replaces_success(tmp_path):
    # Even a BaseException injected into the cleanup unlink cannot turn
    # durable success into a failure: the committed record is returned.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="clean-be.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_unlink = os.unlink

        def base_raising_unlink(name, *args, **kwargs):
            if str(name).endswith((".marker", ".snapshot")):
                raise _Injected()
            return original_unlink(name, *args, **kwargs)

        publication_module.os.unlink = base_raising_unlink
        try:
            record = repo.publish(_request(receipt.receipt_id))
        finally:
            publication_module.os.unlink = original_unlink
        assert record.state is AgentPublicationState.COMMITTED
        assert len(_commits(store)) == 1
        # The owned residue survives the failed cleanup; an exact later
        # replay still succeeds and finally cleans it.
        assert len(_tmp_names(root)) == 2
        assert repo.publish(_request(receipt.receipt_id)) == record
        assert _tmp_names(root) == []


def test_cleanup_leaf_swap_at_the_snapshot_recheck_deletes_nothing(tmp_path):
    # Cleanup race: the snapshot leaf is swapped — after its hash and
    # identity proof, at the immediate pre-unlink recheck — for an
    # unowned file at the same name. Cleanup must delete nothing: the
    # unlink runs only while the path still names the proven committed
    # twin, so a swapped leaf can never make cleanup delete a file the
    # protocol does not own.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-clean-s.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        record = repo.publish(_request(receipt.receipt_id))
    intent = record.intent
    snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name
    assert snapshot.exists()

    original_lstat = publication_module.os.lstat
    stats: list[str] = []
    fired: list[str] = []

    def swapping_lstat(p, *args, **kwargs):
        text = str(p)
        if text == str(snapshot) or (
            kwargs.get("dir_fd") is not None and text == snapshot.name
        ):
            stats.append(text)
            # The hash proof lstats the path twice; the next lstat is
            # the immediate pre-unlink recheck.
            if len(stats) == 3 and not fired:
                fired.append("swapped")
                os.unlink(snapshot)
                snapshot.write_bytes(b"foreign-unowned")
        return original_lstat(p, *args, **kwargs)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.lstat = swapping_lstat
        try:
            # The committed success is returned unchanged; only the
            # cleanup behavior is at stake.
            assert repo.recover(record.publication_id) == record
        finally:
            publication_module.os.lstat = original_lstat
    assert fired == ["swapped"]
    # The swapped-in unowned file survived; the committed target is
    # untouched.
    assert snapshot.read_bytes() == b"foreign-unowned"
    assert (root / "published" / "run-42" / "out-2.json").read_bytes() == OUT_2_BYTES


def test_cleanup_leaf_swap_at_the_marker_recheck_deletes_nothing(tmp_path):
    # The equivalent marker recheck: a zero-byte marker proven at its
    # first stat, then swapped at the immediate pre-unlink recheck for
    # an unowned file at the same name — cleanup deletes nothing.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-clean-m.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        record = repo.publish(_request(receipt.receipt_id))
    intent = record.intent
    snapshot = root / ".publication-tmp" / Path(intent.snapshot_path).name
    marker = root / ".publication-tmp" / Path(intent.marker_path).name
    assert marker.exists() and snapshot.exists()

    original_lstat = publication_module.os.lstat
    stats: list[str] = []
    fired: list[str] = []

    def swapping_lstat(p, *args, **kwargs):
        text = str(p)
        if text == str(marker) or (
            kwargs.get("dir_fd") is not None and text == marker.name
        ):
            stats.append(text)
            # The marker check lstats the path once; the next lstat is
            # the immediate pre-unlink recheck.
            if len(stats) == 2 and not fired:
                fired.append("swapped")
                os.unlink(marker)
                marker.write_bytes(b"foreign-unowned")
        return original_lstat(p, *args, **kwargs)

    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.lstat = swapping_lstat
        try:
            assert repo.recover(record.publication_id) == record
        finally:
            publication_module.os.lstat = original_lstat
    assert fired == ["swapped"]
    # The swapped-in unowned marker survived; the owned snapshot was
    # cleaned normally and the committed target is untouched.
    assert marker.read_bytes() == b"foreign-unowned"
    assert not snapshot.exists()
    assert (root / "published" / "run-42" / "out-2.json").read_bytes() == OUT_2_BYTES


def test_temporary_parent_swap_during_cleanup_deletes_no_foreign_file(
    tmp_path, monkeypatch
):
    # The parent-level cleanup race: ``.publication-tmp`` is replaced —
    # between the cleanup's temporary binding and its snapshot unlink —
    # by a fresh directory whose snapshot-name entry is a hard link to
    # the very committed target (identity-perfect at the canonical
    # name) plus an exact zero-byte marker. The leaf rechecks alone
    # cannot expose that; the bound parent identity can, and cleanup
    # must delete nothing — neither the replacement's planted entries
    # nor the renamed-away genuine owned pair.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="swap-tmp-clean.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._cleanup_owned_temporary = lambda intent, commit: None
        record = repo.publish(_request(receipt.receipt_id))
    intent = record.intent
    target = root / "published" / "run-42" / "out-2.json"
    temporary = root / ".publication-tmp"
    replaced = root / ".publication-tmp-replaced"
    snapshot = temporary / Path(intent.snapshot_path).name
    marker = temporary / Path(intent.marker_path).name
    original_lstat = publication_module.os.lstat
    stats: list[str] = []
    fired: list[str] = []

    def swapping_lstat(p, *args, **kwargs):
        text = str(p)
        if text == str(snapshot) and kwargs.get("dir_fd") is None:
            stats.append(text)
            # The hash proof lstats the path twice; the next lstat is
            # the immediate pre-unlink recheck.
            if len(stats) == 3 and not fired:
                fired.append("swapped")
                temporary.rename(replaced)
                temporary.mkdir()
                os.link(target, snapshot)
                marker.write_bytes(b"")
        return original_lstat(p, *args, **kwargs)

    monkeypatch.setattr(publication_module, "_PARENT_DIRFD_OPERATIONS", False)
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        publication_module.os.lstat = swapping_lstat
        try:
            # The committed success is returned unchanged; only the
            # cleanup behavior is at stake.
            assert repo.recover(record.publication_id) == record
        finally:
            publication_module.os.lstat = original_lstat
    assert fired == ["swapped"]
    # The replacement's hard-link decoy and its marker were never
    # deleted; the genuine owned pair — renamed away with its parent —
    # is untouched, and the committed target keeps its exact bytes.
    assert snapshot.read_bytes() == OUT_2_BYTES
    assert marker.exists()
    assert (replaced / Path(intent.snapshot_path).name).read_bytes() == OUT_2_BYTES
    assert (replaced / Path(intent.marker_path).name).exists()
    assert target.read_bytes() == OUT_2_BYTES


def test_base_exception_propagates_after_rollback(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w10.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        injected = _Injected()
        repo._insert_intent = lambda intent: (_ for _ in ()).throw(injected)
        with pytest.raises(_Injected) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value is injected
        assert not store.conn.in_transaction
        assert _intents(store) == []


def test_rollback_failure_never_replaces_the_typed_primary(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w11.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_conn = repo._conn

        class _FailingRollback:
            def __init__(self, conn) -> None:
                self._conn = conn

            def execute(self, statement: str, *args):
                if statement.strip().upper() == "ROLLBACK":
                    raise RuntimeError(f"rollback {SECRET}")
                return self._conn.execute(statement, *args)

            @property
            def in_transaction(self) -> bool:
                return self._conn.in_transaction

        repo._conn = _FailingRollback(original_conn)

        def failing_insert(intent):
            raise RuntimeError(f"insert {SECRET}")

        repo._insert_intent = failing_insert
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        rendered = "\n".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert SECRET not in str(excinfo.value)
        assert SECRET not in rendered
        assert excinfo.value.__cause__ is None
        repo._conn = original_conn
        del repo._insert_intent
        if original_conn.in_transaction:
            original_conn.execute("ROLLBACK")
        assert _intents(store) == []


class _BaseFailingRollbackConnection:
    """Proxy whose ROLLBACK fails with a ``BaseException``, not an
    ``Exception``: everything else passes through to the real store
    connection."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, statement: str, *args):
        if statement.strip().upper() == "ROLLBACK":
            raise _Injected(f"rollback {SECRET}")
        return self._conn.execute(statement, *args)

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction


def test_rollback_base_exception_never_replaces_the_typed_primary(tmp_path):
    # A rollback failing with a BaseException — not merely an
    # Exception — is fully swallowed: the primary typed failure the
    # caller established still surfaces, with the injected value
    # nowhere in the rendering.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w11b.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_conn = repo._conn
        repo._conn = _BaseFailingRollbackConnection(original_conn)

        def failing_insert(intent):
            raise RuntimeError(f"insert {SECRET}")

        repo._insert_intent = failing_insert
        with pytest.raises(AgentPublicationStoreError) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        rendered = "\n".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert SECRET not in str(excinfo.value)
        assert SECRET not in rendered
        assert excinfo.value.__cause__ is None
        repo._conn = original_conn
        del repo._insert_intent
        if original_conn.in_transaction:
            original_conn.execute("ROLLBACK")
        assert _intents(store) == []


def test_rollback_base_exception_never_replaces_a_primary_base_exception(tmp_path):
    # The stronger pairing: the primary failure is itself a
    # BaseException and the rollback fails with another one — the
    # original injected value is still the exception that surfaces.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="w11c.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_conn = repo._conn
        repo._conn = _BaseFailingRollbackConnection(original_conn)
        injected = _Injected()
        repo._insert_intent = lambda intent: (_ for _ in ()).throw(injected)
        with pytest.raises(_Injected) as excinfo:
            repo.publish(_request(receipt.receipt_id))
        assert excinfo.value is injected
        repo._conn = original_conn
        del repo._insert_intent
        if original_conn.in_transaction:
            original_conn.execute("ROLLBACK")
        assert _intents(store) == []


def test_owner_marker_is_fsynced_before_becoming_proof(tmp_path):
    # The exclusively created owner marker is fsynced before it can
    # count as the ownership proof. An fsync failure is the typed
    # temporary filesystem failure, the PREPARED intent and its
    # half-created marker remain durable facts, and a later attempt
    # completes from them.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="marker-fsync.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_fsync = publication_module.os.fsync
        original_open = publication_module.os.open
        # The marker's fsync must happen while its own open is the
        # most recent one: arming at the marker open and disarming at
        # any later open keeps the injection independent of fd-number
        # reuse (the snapshot handle may recycle the marker's number).
        armed: list[int] = []

        def tracking_open(file, flags, *args, **kwargs):
            handle = original_open(file, flags, *args, **kwargs)
            if str(file).endswith(".marker"):
                armed.append(handle)
            else:
                armed.clear()
            return handle

        def failing_marker_fsync(fd):
            if armed and fd in armed:
                raise OSError(f"marker fsync {SECRET}")
            return original_fsync(fd)

        publication_module.os.open = tracking_open
        publication_module.os.fsync = failing_marker_fsync
        try:
            with pytest.raises(AgentPublicationFilesystemError) as excinfo:
                repo.publish(_request(receipt.receipt_id))
            assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
            assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
            assert SECRET not in str(excinfo.value)
        finally:
            publication_module.os.fsync = original_fsync
            publication_module.os.open = original_open
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        assert not (root / "published" / "run-42" / "out-2.json").exists()

        # Recovery from the durable facts — the fsynced-proof marker
        # now present as the zero-byte protocol file — completes the
        # publication.
        record = repo.publish(_request(receipt.receipt_id))
        assert record.state is AgentPublicationState.COMMITTED
        assert _tmp_names(root) == []


def test_zero_length_write_cannot_hang_snapshot_creation(tmp_path):
    # ``os.write`` returning zero must fail typed instead of spinning
    # forever on an unchanged view: the attempt is the typed temporary
    # filesystem failure, no commit appears, and a later attempt with
    # real writes completes.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="zero-write.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_write = publication_module.os.write

        def zero_write(fd, data):
            return 0

        publication_module.os.write = zero_write
        try:
            with pytest.raises(AgentPublicationFilesystemError) as excinfo:
                repo.publish(_request(receipt.receipt_id))
            assert excinfo.value.reason is AgentPublicationReason.TEMPORARY
            assert excinfo.value.stage is AgentPublicationStage.TEMPORARY
        finally:
            publication_module.os.write = original_write
        assert len(_intents(store)) == 1
        assert len(_commits(store)) == 0
        assert not (root / "published" / "run-42" / "out-2.json").exists()

        record = repo.publish(_request(receipt.receipt_id))
        assert record.state is AgentPublicationState.COMMITTED
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )


def test_handle_close_failures_never_replace_typed_outcomes(tmp_path):
    # Every close on the protocol's handle paths is failure-contained:
    # an OSError raised by every os.close during a full publication can
    # neither fail the attempt nor replace the committed success — the
    # record returns exactly as with clean closes.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="close-fail.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        original_close = publication_module.os.close

        def failing_close(fd, *args, **kwargs):
            raise OSError(f"close {SECRET}")

        publication_module.os.close = failing_close
        try:
            record = repo.publish(_request(receipt.receipt_id))
        finally:
            publication_module.os.close = original_close
        assert record.state is AgentPublicationState.COMMITTED
        assert SECRET not in str(record)
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
        # Handles were never closed by the protocol, so the exact
        # replay through a fresh connection still proves the target.
        with CandidateStore.open(path) as fresh:
            assert (
                fresh.publication_repository(root).get(record.publication_id) == record
            )


def test_recovery_never_invokes_backend_or_gateway(tmp_path, monkeypatch):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="recover.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._insert_commit = lambda commit: (_ for _ in ()).throw(_Injected())
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        intent_id = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        ).publication_id

    import trader.agents.gateway as gateway_module

    def poisoned_run(self, task):
        raise AssertionError("recovery must never invoke the gateway")

    monkeypatch.setattr(gateway_module.AgentGateway, "run", poisoned_run)
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).recover(intent_id)
        assert record.state is AgentPublicationState.COMMITTED


def test_error_surface_is_closed_enums_and_fixed_text(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="errors.db")
    reasons = {reason.value for reason in AgentPublicationReason}
    stages = {stage.value for stage in AgentPublicationStage}
    assert reasons == {
        "request",
        "root",
        "receipt",
        "source",
        "target",
        "temporary",
        "replay",
        "claim",
        "corruption",
        "unknown",
    }
    assert stages == {
        "request",
        "receipt",
        "prepare",
        "sources",
        "temporary",
        "publish",
        "verify",
        "commit",
        "replay",
        "lookup",
        "cleanup",
    }
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        target = root / "published" / "run-42" / "out-2.json"
        target.write_bytes(OUT_2_BYTES)  # pre-existing unowned twin
        try:
            repo.publish(_request(receipt.receipt_id))
            raise AssertionError("expected conflict")
        except AgentPublicationError as error:
            assert error.reason in AgentPublicationReason
            assert error.stage in AgentPublicationStage
            assert SECRET not in str(error)
            assert error.__cause__ is None


# ---------------------------------------------------------------------- --
# Matrix 9: strict decoding fails closed on every corruption.
# ---------------------------------------------------------------------- --


def _stored_rows(path: Path):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        intent = dict(
            conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        commit = dict(
            conn.execute("SELECT * FROM agent_publication_commits").fetchone()
        )
        return intent, commit
    finally:
        conn.close()


def _corrupt(path: Path, statement: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def test_decode_re_encodes_byte_identically(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="roundtrip.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        record = repo.publish(_request(receipt.receipt_id))
        intent_row = store.conn.execute(
            "SELECT * FROM agent_publication_intents"
        ).fetchone()
        commit_row = store.conn.execute(
            "SELECT * FROM agent_publication_commits"
        ).fetchone()
    assert decode_publication_intent(intent_row) == record.intent
    assert decode_publication_intent(dict(intent_row)) == record.intent
    assert decode_publication_commit(commit_row) == record.commit
    assert decode_publication_commit(dict(commit_row)) == record.commit


def _payload_mutations(payload: str) -> dict[str, str]:
    decoded = json.loads(payload)

    def replace(value) -> str:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

    def set_path(*path, value) -> str:
        mutated = json.loads(payload)
        target = mutated
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value
        return replace(mutated)

    def drop_key(removed: str) -> str:
        mutated = dict(decoded)
        del mutated[removed]
        return replace(mutated)

    return {
        "unknown-key": replace({**decoded, "extra": 1}),
        "missing-key": drop_key("nonce"),
        "wrong-schema": set_path("$schema", value="v3.other.v9"),
        "wrong-version": set_path("intent_schema_version", value=2),
        "bool-version": set_path("intent_schema_version", value=True),
        "bad-nonce": set_path("nonce", value="ZZ" * 16),
        "short-nonce": set_path("nonce", value="a" * 31),
        "empty-resolved-root": set_path("resolved_root", value=""),
        "backslash-resolved-root": set_path("resolved_root", value="C:\\other\\root"),
        "uppercase-root-device": set_path("root_device", value="AB"),
        "non-hex-root-inode": set_path("root_inode", value="zz"),
        "empty-root-device": set_path("root_device", value=""),
        "huge-root-inode": set_path("root_inode", value="1" * 17),
        "bool-root-device": set_path("root_device", value=True),
        "int-root-inode": set_path("root_inode", value=17),
        "uppercase-digest": set_path("receipt_fingerprint", value="F" * 64),
        "bad-source-path": set_path(
            "sources",
            value=[dict(item, path="../escape") for item in decoded["sources"]],
        ),
        "reordered-sources": set_path(
            "sources", value=list(reversed(decoded["sources"]))
        ),
        "selected-mismatch": set_path(
            "selected", value={**decoded["selected"], "index": 0}
        ),
        "target-alias": set_path("target_path", value="staging/out-2.json"),
        "unsorted-keys": json.dumps(
            dict(reversed(list(decoded.items()))),
            sort_keys=False,
            separators=(",", ":"),
            ensure_ascii=False,
        ),
        "trailing-whitespace": replace(decoded) + " ",
        "duplicate-json-key": (
            '{"$schema":"'
            + decoded["$schema"]
            + '","$schema":"'
            + decoded["$schema"]
            + '",'
            + replace(decoded)[len('{"$schema":"' + decoded["$schema"] + '"') :]
        ),
        "temp-name-escape": set_path("publication_id", value=decoded["publication_id"]),
    }


def test_every_intent_payload_corruption_fails_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="corrupt-i.db")
    with CandidateStore.open(path) as store:
        store.publication_repository(root).publish(_request(receipt.receipt_id))
    intent, _ = _stored_rows(path)
    for label, mutated in _payload_mutations(intent["payload_json"]).items():
        if label == "temp-name-escape":
            continue
        _corrupt(
            path,
            "UPDATE agent_publication_intents SET payload_json = '"
            + mutated.replace("'", "''")
            + "'",
        )
        with CandidateStore.open(path) as store:
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                store.publication_repository(root).get(intent["publication_id"])
            assert excinfo.value.reason is AgentPublicationReason.CORRUPTION
            # Nothing is repaired: the corrupt text stands.
        _, fresh = _stored_rows(path)
        assert fresh is not None


def test_every_duplicated_intent_column_corruption_fails_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="corrupt-c.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    intent = record.intent
    columns = {
        "publication_id": "'agpub_" + "0" * 64 + "'",
        "semantic_fingerprint": "'" + "0" * 64 + "'",
        "receipt_id": "'agrec_" + "0" * 64 + "'",
        "receipt_fingerprint": "'" + "9" * 64 + "'",
        "intent_schema_version": "2",
        "selected_output_ref": "'other-ref'",
        "selected_output_sha256": "'" + "9" * 64 + "'",
        "root_identity": "'zzz'",
        "resolved_root": "'zzz'",
        "root_device": "'" + "9" * 16 + "'",
        "root_inode": "'" + "9" * 16 + "'",
        "target_identity": "'zzz'",
        "nonce": "'" + "9" * 32 + "'",
        "prepared_at": "'"
        + format_utc(intent.prepared_at).replace("Z", "+00:00")
        + "'",
    }
    for column, value in columns.items():
        if column == "intent_schema_version":
            # The exact-version CHECK fences this column at write time
            # (the raw UPDATE itself raises IntegrityError); the
            # write-path fencing evidence is the schema-check test.
            continue
        fresh_root = _root(tmp_path, name=f"c-{column}-root")
        fresh = tmp_path / f"c-{column}.db"
        with CandidateStore.open(fresh) as store:
            store.acceptance_repository().accept("key-1", _accepted(scene))
            fresh_record = store.publication_repository(fresh_root).publish(
                _request(receipt.receipt_id)
            )
        _corrupt(fresh, f"UPDATE agent_publication_intents SET {column} = {value}")
        # A corrupted publication_id column hides the row from its
        # original id; the corrupted spelling still locates it and the
        # decode then fails closed on the column/payload mismatch.
        lookup = (
            "agpub_" + "0" * 64
            if column == "publication_id"
            else fresh_record.publication_id
        )
        with CandidateStore.open(fresh) as store:
            with pytest.raises(AgentPublicationCorruption):
                store.publication_repository(fresh_root).get(lookup)
            # The original id itself resolves to no record without
            # ever repairing the corrupted row.
            if column == "publication_id":
                assert (
                    store.publication_repository(fresh_root).get(
                        fresh_record.publication_id
                    )
                    is None
                )


def test_commit_payload_and_column_corruptions_fail_closed(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="corrupt-m.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    _, commit = _stored_rows(path)
    payload = json.loads(commit["payload_json"])

    def replace(value) -> str:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

    payload_mutations = {
        "unknown-key": replace({**payload, "extra": 1}),
        "wrong-version": replace({**payload, "commit_schema_version": 2}),
        "bool-version": replace({**payload, "commit_schema_version": True}),
        "negative-bytes": replace({**payload, "target_bytes": -1}),
        "bad-device": replace({**payload, "target_device": "NOTHEX"}),
        "huge-device": replace({**payload, "target_device": "1" * 17}),
        "uppercase-inode": replace({**payload, "target_inode": "ABC"}),
        "device-bool": replace({**payload, "target_device": True}),
    }
    for label, mutated in payload_mutations.items():
        _corrupt(
            path,
            "UPDATE agent_publication_commits SET payload_json = '"
            + mutated.replace("'", "''")
            + "'",
        )
        with CandidateStore.open(path) as store:
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                store.publication_repository(root).get(record.publication_id)
            assert excinfo.value.reason is AgentPublicationReason.CORRUPTION, label

    columns = {
        "intent_fingerprint": "'" + "0" * 64 + "'",
        "receipt_id": "'agrec_" + "0" * 64 + "'",
        "receipt_fingerprint": "'" + "0" * 64 + "'",
        "selected_output_ref": "'other'",
        "selected_output_sha256": "'" + "0" * 64 + "'",
        "root_identity": "'zz'",
        "target_identity": "'zz'",
        "target_bytes": "5",
        "target_device": "'" + "0" * 16 + "'",
        "target_inode": "'" + "0" * 16 + "'",
        "committed_at": "'2026-09-14T00:00:00+00:00'",
    }
    for column, value in columns.items():
        # Restore the canonical payload before each column mutation.
        _corrupt(
            path,
            "UPDATE agent_publication_commits SET payload_json = '"
            + commit["payload_json"].replace("'", "''")
            + "'",
        )
        _corrupt(path, f"UPDATE agent_publication_commits SET {column} = {value}")
        with CandidateStore.open(path) as store:
            with pytest.raises(AgentPublicationCorruption):
                store.publication_repository(root).get(record.publication_id)


def test_corruption_failures_are_secret_safe_including_tracebacks(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="secret.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    _corrupt(path, "UPDATE agent_publication_intents SET root_identity = 'zzz'")
    try:
        raise RuntimeError(f"outer {SECRET}")
    except RuntimeError:
        with CandidateStore.open(path) as store:
            with pytest.raises(AgentPublicationCorruption) as excinfo:
                store.publication_repository(root).get(record.publication_id)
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
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="nest.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    nested = "[" * 200_000 + "]" * 200_000
    _corrupt(
        path,
        "UPDATE agent_publication_intents SET payload_json = '"
        + nested.replace("'", "''")
        + "'",
    )
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption):
            repo.get(record.publication_id)
        with pytest.raises(AgentPublicationCorruption):
            repo.recover(record.publication_id)
        with pytest.raises((AgentPublicationCorruption, AgentPublicationStoreError)):
            repo.publish(_request(receipt.receipt_id))


def test_schema_check_constraints_reject_invalid_publication_writes(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="check.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    conn = sqlite3.connect(str(path))
    try:
        intent_row = dict(
            zip(
                [
                    item[0]
                    for item in conn.execute(
                        "SELECT * FROM agent_publication_intents LIMIT 0"
                    ).description
                ],
                conn.execute("SELECT * FROM agent_publication_intents").fetchone(),
                strict=True,
            )
        )
    finally:
        conn.close()
    assert intent_row is not None
    conn = sqlite3.connect(str(path))
    try:

        def insert_intent(**overrides):
            row = dict(intent_row)
            row.update(overrides)
            row.pop("payload_json", None)
            columns = ", ".join(row)
            placeholders = ", ".join("?" for _ in row)
            conn.execute(
                f"INSERT INTO agent_publication_intents ({columns}, payload_json)"
                f" VALUES ({placeholders}, ?)",
                (*row.values(), "{}"),
            )
            conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
                idempotency_key="pub-2",
                semantic_fingerprint="F" * 64,
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
                idempotency_key="pub-2",
                intent_schema_version=2,
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
                idempotency_key="pub-2",
                nonce="G" * 32,
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
                idempotency_key="pub-2",
                root_device="NOTHEX",
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
                idempotency_key="pub-2",
                root_inode="1" * 17,
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
                idempotency_key="pub-2",
                target_identity=record.intent.root_identity + "/published/x.json",
            )
        with pytest.raises(sqlite3.IntegrityError):
            insert_intent(
                publication_id="agpub_" + "1" * 64,
            )
    finally:
        conn.rollback()
        conn.close()


def test_intent_decode_rejects_duplicate_non_selected_output_refs(tmp_path):
    # A fully self-consistent crafted row — duplicate non-selected ref
    # with matching hash, recomputed fingerprint, rederived publication
    # id, and agreeing columns — is still corruption: duplicate refs
    # are rejected canonically, not only when their hashes conflict.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="dup-refs.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        repo._ensure_owner_marker = lambda intent, temporary: (_ for _ in ()).throw(
            _Injected()
        )
        with pytest.raises(_Injected):
            repo.publish(_request(receipt.receipt_id))
        original = decode_publication_intent(
            store.conn.execute("SELECT * FROM agent_publication_intents").fetchone()
        )
        duplicated = original.sources[:1] + original.sources
        fingerprint = publication_intent_semantic_fingerprint(
            receipt_id=original.receipt_id,
            receipt_fingerprint=original.receipt_fingerprint,
            sources=duplicated,
            selected_index=2,
            selected_output_ref=original.selected_output_ref,
            selected_output_sha256=original.selected_output_sha256,
            root_identity=original.root_identity,
            root_device=original.root_device,
            root_inode=original.root_inode,
            target_path=original.target_path,
        )
        publication_id = derive_agent_publication_id(
            original.idempotency_key, fingerprint
        )
        # The intent value itself refuses duplicate refs, so the fully
        # canonical crafted payload is assembled at the serialization
        # level exactly as the encoder would spell it.
        intent_schema = agent_publication_module.AGENT_PUBLICATION_INTENT_PAYLOAD_SCHEMA
        payload = json.dumps(
            {
                "$schema": intent_schema,
                "idempotency_key": original.idempotency_key,
                "intent_schema_version": original.intent_schema_version,
                "nonce": original.nonce,
                "prepared_at": format_utc(original.prepared_at),
                "publication_id": publication_id,
                "receipt_fingerprint": original.receipt_fingerprint,
                "receipt_id": original.receipt_id,
                "resolved_root": original.resolved_root,
                "root_device": format(original.root_device, "x"),
                "root_identity": original.root_identity,
                "root_inode": format(original.root_inode, "x"),
                "selected": {
                    "index": 2,
                    "ref": original.selected_output_ref,
                    "sha256": original.selected_output_sha256,
                },
                "semantic_fingerprint": fingerprint,
                "sources": [
                    {
                        "path": source.source_path,
                        "ref": source.output_ref,
                        "sha256": source.sha256,
                    }
                    for source in duplicated
                ],
                "target_path": original.target_path,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "UPDATE agent_publication_intents SET publication_id = ?, "
            "semantic_fingerprint = ?, payload_json = ?",
            (publication_id, fingerprint, payload),
        )
        conn.commit()
    finally:
        conn.close()
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        with pytest.raises(AgentPublicationCorruption):
            repo.get(publication_id)
        # The crafted spelling is not silently normalized to the
        # original: the row stands exactly as written.
        assert (
            store.conn.execute(
                "SELECT publication_id FROM agent_publication_intents"
            ).fetchone()[0]
            == publication_id
        )


def test_commit_identity_check_constraints_reject_empty_words(tmp_path):
    # The write-path CHECK must fence the identity words exactly as the
    # codec does: an empty target_device/target_inode text is not a
    # canonical bounded lowercase hex identity, while the bounded hex
    # grammar (1..16 lowercase digits) is writable.
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="check-c.db")
    with CandidateStore.open(path) as store:
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id)
        )
    assert record.commit is not None
    conn = sqlite3.connect(str(path))
    try:
        commit_row = dict(
            zip(
                [
                    item[0]
                    for item in conn.execute(
                        "SELECT * FROM agent_publication_commits LIMIT 0"
                    ).description
                ],
                conn.execute("SELECT * FROM agent_publication_commits").fetchone(),
                strict=True,
            )
        )
        assert commit_row["target_device"] != ""

        def insert_commit(**overrides):
            row = dict(commit_row)
            row.update(overrides)
            row.pop("payload_json", None)
            # A fresh publication id keeps the primary-key edge out of
            # the way so only the CHECK constraints can speak.
            row["publication_id"] = "agpub_" + "2" * 64
            columns = ", ".join(row)
            placeholders = ", ".join("?" for _ in row)
            conn.execute(
                f"INSERT INTO agent_publication_commits ({columns}, payload_json)"
                f" VALUES ({placeholders}, ?)",
                (*row.values(), "{}"),
            )
            conn.commit()

        for column in ("target_device", "target_inode"):
            with pytest.raises(sqlite3.IntegrityError):
                insert_commit(**{column: ""})
        with pytest.raises(sqlite3.IntegrityError):
            insert_commit(target_device="NOTHEX")
        with pytest.raises(sqlite3.IntegrityError):
            insert_commit(target_inode="1" * 17)
        # The bounded canonical grammar itself stays writable: the
        # observed canonical hex words re-insert cleanly under a fresh
        # publication id.
        insert_commit()
    finally:
        conn.rollback()
        conn.close()


# ---------------------------------------------------------------------- --
# Matrix 10: repository fencing, exact API surface, boundary imports.
# ---------------------------------------------------------------------- --


def test_repository_direct_construction_refused_and_not_public():
    import trader.persistence

    conn = sqlite3.connect(":memory:")
    try:
        with pytest.raises(TypeError, match="constructed only through"):
            AgentPublicationRepository(conn, Path("."))
        with pytest.raises(V3StoreIdentityError):
            AgentPublicationRepository(
                conn, Path("."), _PUBLICATION_REPOSITORY_CAPABILITY
            )
    finally:
        conn.close()
    assert not hasattr(trader.persistence, "AgentPublicationRepository")
    assert "AgentPublicationRepository" not in trader.persistence.__all__
    assert trader.persistence.AgentPublicationRecord is AgentPublicationRecord
    assert "AgentPublicationRecord" in trader.persistence.__all__
    assert "AgentPublicationState" in trader.persistence.__all__


def test_repository_token_rejects_unvalidated_and_fk_off_connections(tmp_path):
    path = tmp_path / "v3-fk.db"
    with CandidateStore.open(path):
        pass
    conn = sqlite3.connect(str(path))
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            AgentPublicationRepository(
                conn,
                _root(tmp_path, name="fk-root"),
                _PUBLICATION_REPOSITORY_CAPABILITY,
            )
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
    foreign = sqlite3.connect(":memory:")
    try:
        with pytest.raises(V3StoreIdentityError):
            AgentPublicationRepository(
                foreign,
                _root(tmp_path, name="fk2-root"),
                _PUBLICATION_REPOSITORY_CAPABILITY,
            )
    finally:
        foreign.close()


def test_store_exposes_the_publication_repository_factory(tmp_path):
    root = _root(tmp_path)
    path, receipt, scene = _committed_store(tmp_path, name="factory.db")
    with CandidateStore.open(path) as store:
        repo = store.publication_repository(root)
        assert isinstance(repo, AgentPublicationRepository)
        # The factory is deterministic and stateless per call.
        assert store.publication_repository(root)._root_identity == (
            repo._root_identity
        )


def test_repository_public_api_is_exactly_publish_recover_get_pair_lookup():
    # The f1a slice added exactly one read — the receipt/output-keyed
    # exact-pair record lookup — and the f1b2 slice added exactly one
    # bool-only current-target observation beside it. No update,
    # replace, adopt, repair, quarantine, delete, or enumeration
    # surface joins them.
    public = {
        name for name in vars(AgentPublicationRepository) if not name.startswith("_")
    }
    assert public == {
        "publish",
        "recover",
        "get",
        "get_by_receipt_output",
        "inspect_current_target_by_receipt_output",
    }


PUBLICATION_FORBIDDEN_FRAGMENTS = (
    "subprocess",
    "socket",
    "urllib",
    "httpx",
    "requests",
    "urlopen",
    "os.system",
    "shutil",
    "Popen",
    "os.replace",
    "os.rename",
    "tempfile",
    "trader.agents.gateway",
    "trader.agents.backends",
    "trader.k3_dispatch",
    "trader.delegation",
    "trader.storage",
    "trader.jobs",
    "trader.domain",
    "prefect",
)


def test_publication_modules_do_no_network_or_process_io():
    for module in (agent_publication_module, publication_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for fragment in PUBLICATION_FORBIDDEN_FRAGMENTS:
            assert fragment not in source, (module.__name__, fragment)


def test_publication_modules_import_only_stdlib_and_v3_contracts():
    allowed_stdlib = {
        "__future__",
        "json",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "hashlib",
        "os",
        "secrets",
        "sqlite3",
        "stat",
        "pathlib",
    }
    for module in (agent_publication_module, publication_module):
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
            assert name in allowed_stdlib or name.startswith("trader.persistence"), (
                module.__name__,
                name,
            )
    # The codec module owns no connection, transaction, or I/O.
    codec_source = Path(agent_publication_module.__file__).read_text("utf-8")
    for forbidden in ("sqlite3", "os.open", "os.link", "secrets"):
        assert forbidden not in codec_source


def test_no_production_module_imports_the_publication_authority():
    v3_packages = {"application", "compat", "domain", "jobs", "persistence", "agents"}
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    forbidden = (
        "agent_publication",
        "publication_repository",
        "AgentPublicationRepository",
        "AgentPublicationRecord",
        "publication_repository(",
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
        "k3_dispatch.py",
        "delegation.py",
    } <= scanned
    assert violations == []


def test_committed_grants_no_downstream_authority_surface():
    # The public record exposes durable evidence fields only: no
    # candidate, job, retry, schedule, approval, or execution surface.
    for holder in (AgentPublicationRecord, AgentPublicationIntent):
        for name in set(vars(holder)):
            lowered = name.lower()
            assert "candidate" not in lowered, name
            assert "job" not in lowered, name
            assert "retry" not in lowered, name
            assert "approv" not in lowered, name
            assert "execut" not in lowered, name
            assert "schedul" not in lowered, name
            assert "authorit" not in lowered, name


# ---------------------------------------------------------------------- --
# Matrix 11: schema generation 8 — the exact v7 -> v8 migration evidence.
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
V7_LEDGER = FULL_LEDGER[:7]
V7_RECORDED_AT = NOW_JOBS + timedelta(minutes=2)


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


#: The frozen v7 schema fixture: test-owned immutable SQL holding the
#: exact 14 DDL statements rendered from ``trader/persistence/schema.py``
#: at the baseline v7 commit f97b83ef3a966b99aac949152227482fbd222062
#: (``V3_SCHEMA_VERSION = 7``, the last v7 binary). The fixture is
#: copied, never derived: it is not regenerated from current code and
#: the builder below never consults the current cumulative initializer,
#: ``_ddl_statements``, the per-generation DDL helpers, or any v8
#: statement set, and never initializes v8 and deletes/drops v8 state.
_V7_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v7.sql"
_V7_APPLICATION_ID = 0x56334331


def _frozen_v7_ddl_statements() -> tuple[str, ...]:
    text = _V7_SCHEMA_FIXTURE.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _build_v7_store(path: Path) -> Path:
    """Create a genuine synthetic schema-v7 store directly.

    The file is built the way a v7-era binary left it: the frozen
    baseline v7 schema statements and the exact v1..v7 ledger rows are
    applied over one raw connection — never through the current v8
    cumulative initializer or DDL helpers, and never by deleting or
    dropping v8 state — with representative committed candidate,
    candidate-event, legacy-import, job, job-event, due-selection and
    C2a receipt rows written through the codecs that predate schema
    v8 exactly as the v7-era writers produced them.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"PRAGMA application_id = {_V7_APPLICATION_ID}")
        for statement in _frozen_v7_ddl_statements():
            conn.execute(statement)
        for version, name in V7_LEDGER:
            conn.execute(
                "INSERT INTO v3_schema_migrations(version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (version, name, format_utc(NOW_JOBS)),
            )
        _insert_representative_v7_rows(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return path


def _insert_representative_v7_rows(conn) -> None:
    """Fill every pre-v8 surface with representative committed rows."""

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
            format_utc(V7_RECORDED_AT),
        ),
    )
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
            format_utc(V7_RECORDED_AT),
        ),
    )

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
            lease_owner="worker-v7",
            claim_token=token,
            lease_until=LEASE_UNTIL,
        )

    selection = JobDueSelectionRequest(
        idempotency_key="sel-v7",
        occurred_at=SCAN_AT,
        lease_owner="worker-v7",
        claim_token="token-v7b",
        lease_until=LEASE_UNTIL,
        error_classification=ErrorClassification(
            error_class=ErrorClass.DEADLINE_EXPIRED,
            error_scope=ErrorScope.OCCURRENCE,
        ),
    )
    claims = (
        ("job-a", NOW_JOBS + timedelta(hours=1), claim("claim-1", "token-v7"), None),
        (
            "job-b",
            NOW_JOBS + timedelta(hours=2),
            claim("sel-v7", "token-v7b"),
            selection,
        ),
    )
    selection_event_id: int | None = None
    for job_id, deadline, job_command, request in claims:
        prior = scheduled_job(job_id, deadline)
        result = apply_job_transition(prior, job_command)
        _insert_v7_job_row(conn, result.job)
        event_id = _insert_v7_transition_event(conn, prior, job_command, result)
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
            format_utc(V7_RECORDED_AT),
        ),
    )

    # One committed C2a receipt written through the receipt codecs
    # exactly as the v7-era writer produced them.
    scene = _scene()
    receipt_fingerprint = agent_acceptance_semantic_fingerprint(
        scene.task, scene.result, scene.checked_at
    )
    conn.execute(
        """
        INSERT INTO agent_acceptance_receipts (
          receipt_id, idempotency_key, semantic_fingerprint, task_id,
          invocation_id, schema_name, schema_version, schema_sha256,
          checked_at, recorded_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            derive_agent_acceptance_receipt_id("key-v7", receipt_fingerprint),
            "key-v7",
            receipt_fingerprint,
            scene.task.identity.task_id,
            scene.task.expected_provenance.invocation_id,
            scene.task.output_schema.name,
            scene.task.output_schema.version,
            scene.task.output_schema.sha256,
            format_utc(scene.checked_at),
            format_utc(V7_RECORDED_AT),
            encode_agent_acceptance_payload(scene.task, scene.result, scene.checked_at),
        ),
    )


def _insert_v7_job_row(conn, job: DomainJob) -> None:
    classification = job.error_classification
    conn.execute(
        """
        INSERT INTO jobs (
          job_id, job_type, subject_type, subject_id, idempotency_key,
          status, scheduled_at, deadline_at, attempt_count, max_attempts,
          lease_owner, claim_token, lease_until, input_ref, input_hash,
          output_ref, output_hash, error_class, error_scope, runtime_ref,
          created_at, started_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            None if classification is None else classification.error_class.value,
            None if classification is None else classification.error_scope.value,
            job.runtime_ref,
            format_utc(job.created_at),
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
        ),
    )


def _insert_v7_transition_event(conn, prior, command, result) -> int:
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
            format_utc(V7_RECORDED_AT),
        ),
    )
    return int(cursor.lastrowid)


REPRESENTATIVE_TABLES = (
    "candidates",
    "candidate_events",
    "legacy_imports",
    "jobs",
    "job_transition_events",
    "job_due_selections",
    "agent_acceptance_receipts",
)


def test_v7_builder_is_frozen_independently_of_current_ddl_helpers(
    tmp_path, monkeypatch
):
    def poisoned(*args, **kwargs):
        raise AssertionError(
            "the frozen v7 fixture must not call the current DDL helpers"
        )

    class _PoisonedDDL:
        def __iter__(self):
            raise AssertionError("the frozen v7 fixture must not read the current _DDL")

    monkeypatch.setattr(schema_module, "_ddl_statements", poisoned)
    monkeypatch.setattr(schema_module, "_DDL", _PoisonedDDL())
    monkeypatch.setattr(schema_module, "_agent_publications_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_agent_acceptance_receipts_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_job_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_job_transition_events_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_job_due_selections_ddl_statements", poisoned)
    monkeypatch.setattr(schema_module, "initialize_store", poisoned)
    monkeypatch.setattr(schema_module, "upgrade_store", poisoned)

    path = _build_v7_store(tmp_path / "frozen-v7.db")
    assert "agent_publication_intents" not in _table_names(path)
    assert "agent_publication_commits" not in _table_names(path)
    assert _ledger(path) == V7_LEDGER
    conn = sqlite3.connect(str(path))
    try:
        stamped = conn.execute("PRAGMA application_id").fetchone()[0]
    finally:
        conn.close()
    assert stamped == 0x56334331

    # The poison lifts only for the current binary's own open path: the
    # frozen v7 store upgrades through the registered v8 step.
    monkeypatch.undo()
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "agent_publication_intents" in _table_names(path)
        assert store.job_repository().get("job-a") is not None


def test_exact_v7_store_upgrades_to_v8_preserving_every_row(tmp_path):
    path = _build_v7_store(tmp_path / "migrate-v7.db")
    assert "agent_publication_intents" not in _table_names(path)
    assert _ledger(path) == V7_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)
    assert len(before["candidates"]) == 1
    assert len(before["candidate_events"]) == 1
    assert len(before["legacy_imports"]) == 1
    assert len(before["jobs"]) == 2
    assert len(before["job_transition_events"]) == 2
    assert len(before["job_due_selections"]) == 1
    assert len(before["agent_acceptance_receipts"]) == 1

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "agent_publication_intents" in _table_names(path)
        assert "agent_publication_commits" in _table_names(path)
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        assert store.job_repository().get("job-a") is not None
        # The migrated v8 store reads the preserved receipt strictly.
        receipt_row = store.conn.execute(
            "SELECT * FROM agent_acceptance_receipts"
        ).fetchone()
        receipt = decode_agent_acceptance_receipt(receipt_row)
        assert receipt.idempotency_key == "key-v7"

    # An exact v8 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_v7_to_v8_migration_rolls_back_ddl_and_ledger_together(tmp_path):
    path = _build_v7_store(tmp_path / "rollback-v7.db")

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

    assert "agent_publication_intents" not in _table_names(path)
    assert "agent_publication_commits" not in _table_names(path)
    assert _ledger(path) == V7_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_fresh_v8_initialization_and_exact_reopen(tmp_path):
    path = tmp_path / "fresh-v8.db"
    with CandidateStore.open(path) as store:
        assert V3_SCHEMA_VERSION == 15
        intent_columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(agent_publication_intents)"
            )
        }
        assert intent_columns == frozenset(
            {
                "publication_id",
                "idempotency_key",
                "semantic_fingerprint",
                "receipt_id",
                "receipt_fingerprint",
                "intent_schema_version",
                "selected_output_ref",
                "selected_output_sha256",
                "root_identity",
                "resolved_root",
                "root_device",
                "root_inode",
                "target_identity",
                "nonce",
                "prepared_at",
                "payload_json",
            }
        )
        commit_columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(agent_publication_commits)"
            )
        }
        assert commit_columns == frozenset(
            {
                "publication_id",
                "commit_schema_version",
                "intent_fingerprint",
                "receipt_id",
                "receipt_fingerprint",
                "selected_output_ref",
                "selected_output_sha256",
                "root_identity",
                "target_identity",
                "target_bytes",
                "target_device",
                "target_inode",
                "committed_at",
                "payload_json",
            }
        )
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
        store.publication_repository(_root(tmp_path, name="fresh-root"))
    assert ledger_with_timestamps() == first


def test_partial_v8_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v7 ledger already carrying a v8-owned table is an ambiguous
    # partial future generation: rejected before any write.
    path = _build_v7_store(tmp_path / "partial-v7.db")
    _mutate(
        path,
        "CREATE TABLE agent_publication_intents ("
        "publication_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, "
        "semantic_fingerprint TEXT NOT NULL, receipt_id TEXT NOT NULL, "
        "receipt_fingerprint TEXT NOT NULL, intent_schema_version INTEGER NOT NULL, "
        "selected_output_ref TEXT NOT NULL, selected_output_sha256 TEXT NOT NULL, "
        "root_identity TEXT NOT NULL, target_identity TEXT NOT NULL, "
        "nonce TEXT NOT NULL, prepared_at TEXT NOT NULL, payload_json TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == V7_LEDGER

    far = _build_v7_store(tmp_path / "partial-v2.db")
    _mutate(
        far,
        "DELETE FROM v3_schema_migrations WHERE version >= 3",
        "DROP TABLE agent_acceptance_receipts",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
        "CREATE TABLE agent_publication_commits (publication_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(far)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(far) == FULL_LEDGER[:2]


def test_v8_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 8",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'agent-artifact-publications-v1' WHERE version = 7",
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
        with CandidateStore.open(path):
            pass
        _mutate(path, statement)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == reason, label
        assert _ledger(path) != FULL_LEDGER, label


def test_older_binary_v7_view_fences_a_v8_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v8.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 7)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:7]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER


def test_concurrent_exact_v7_opens_leave_one_exact_v8_generation(tmp_path, monkeypatch):
    path = _build_v7_store(tmp_path / "race-v7.db")

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-a") is not None
        finally:
            state["injecting"] = False
        return list(schema_module.V3_LEDGER_HISTORY[:7])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 8"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0] == 15
        )
    finally:
        conn.close()

    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_publication_over_the_migrated_v7_store(tmp_path):
    # End-to-end over a genuinely migrated v7 store: the preserved
    # receipt publishes through the full v8 protocol.
    root = _root(tmp_path, name="migrated-root")
    (root / "staging" / "run-42").mkdir(exist_ok=True)
    (root / "published" / "run-42").mkdir(exist_ok=True)
    path = _build_v7_store(tmp_path / "publish-v7.db")
    with CandidateStore.open(path) as store:
        receipt = decode_agent_acceptance_receipt(
            store.conn.execute("SELECT * FROM agent_acceptance_receipts").fetchone()
        )
        record = store.publication_repository(root).publish(
            _request(receipt.receipt_id, idempotency_key="pub-v7")
        )
        assert record.state is AgentPublicationState.COMMITTED
        assert record.intent.receipt_id == receipt.receipt_id
        assert (root / "published" / "run-42" / "out-2.json").read_bytes() == (
            OUT_2_BYTES
        )
