"""V3-04B: Product Control store snapshot adapter
(trader/application/product_control_store.py).

Hermetic tmp_path coverage for the Codex-approved V3-04B contract in
``docs/architecture/v3-04b-product-control-store-snapshot-plan.md``,
following its acceptance matrix:

1. constructor strictness — the exact ``CandidateStore`` type only
   (never a subclass, a path, a default, an environment location, or a
   live V2 source), a supplied closed store, a rebound or non-file
   path, special raw store paths (relative, ``:memory:``, URI-shaped,
   empty/current-directory, directory) rejected with the exact fixed
   bound-file text before any resolution or probing, retention bounds
   (1, 257, bool, non-int rejected; 2, 256, and the default 16
   accepted), and the injected callable clock;
2. read-only proof — the private connection is a ``mode=ro`` URI with
   ``PRAGMA query_only = ON`` (statically fenced, no DML/DDL text
   anywhere), proven at runtime (``query_only`` reads 1 and one
   harmless in-transaction DML attempt is rejected by
   ``sqlite3.OperationalError``, rolled back, with authoritative rows
   unchanged), and captures over a quiescent temp store cause no
   adapter-attributable logical mutation: identical rows, table
   shapes, ledger rows, schema version, and file set before and after;
3. deterministic snapshot identity — empty-store snapshot, the
   ``pcv1-`` id shape, unchanged truth returning the exact same object
   with the clock uncalled, changed truth minting fresh snapshots with
   exactly one clock call, truth returning to a previous value still
   minting fresh, and a fixed clock reproducing ids across fresh
   adapters over the identical complete envelope;
4. the bounded retained-snapshot FIFO — exact-object pinned replay,
   capacity-bound eviction returning ``None``, pinned reads never
   refreshing, a fresh adapter answering an old pinned id ``None``
   without touching SQLite, and only a later current load minting the
   equal envelope id again;
5. lifecycle — idempotent ``close()`` closing only the private
   connection (the supplied store stays usable), clearing the cache,
   failing every later load closed, and the context-manager form;
6. representative all-four-resource reconstruction through the real
   public persistence APIs — native and imported-origin candidates
   with legacy links and unresolved audit rows, jobs with transition
   chains and claimed/none due selections, accepted receipts, and both
   PREPARED and COMMITTED publications — with exact ids, ordering,
   linkage, and 04A facade ``required_action`` parity for every
   candidate state;
7. strict all-row corruption with no SQL filtering — malformed or
   nonmatching candidate, event, legacy-import, job, job-event,
   due-selection, receipt, intent, and commit rows, candidate
   lineage/head drift, job chain/head drift, due outcome/event link
   breakage, publication receipt id/fingerprint mismatch, a missing
   receipt, and orphan commits all fail the capture closed as source
   corruption, never as absence;
8. identity/ledger/foreign-key fencing versus unavailability mapping —
   wrong application id, gapped and newer ledgers, dirty foreign keys,
   and tampered bound-file content failing the V3 proof are corruption,
   while a closed adapter, a closed supplied store, and a missing or
   replaced bound file are unavailability; a pinned miss maps through
   the facade to ``SNAPSHOT_UNAVAILABLE``; invalid and raising clocks
   are corruption;
9. secret-safe fixed-text failures — every public failure carries the
   exact 04A text with both ``__cause__`` and ``__context__`` None,
   and an injected stored secret sentinel never reaches ``str``,
   ``repr``, or any traceback rendering;
10. deterministic concurrency — under WAL, a writer committing
    cross-resource rows after the reader transaction is pinned but
    before its resource reads returns a snapshot wholly before and a
    next snapshot wholly after, never mixed (the monkeypatched
    identity proof is a barrier hook only; no decoder or snapshot is
    ever mocked); multiple threads run current and pinned loads on one
    adapter with no cross-thread use of the supplied store connection
    after construction;
11. production isolation — the 04A module allowlist is unchanged, the
    package imports exactly the two application modules, no production
    module imports ``trader.application``, a clean interpreter loads
    no forbidden runtime layer, and no snapshot table, file, or
    durable authority exists while the V3 schema version and ledger
    stay unchanged.

Every store is an ordinary temp file opened through
``CandidateStore.open``; the live V2 ``data/trader.db`` is never
opened, moved, or written.
"""

import ast
import dataclasses
import json
import sqlite3
import subprocess
import sys
import threading
import traceback
from datetime import UTC, datetime, timedelta, timezone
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
from trader.application import (
    PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA,
    GetAgentActivityRequest,
    GetCandidateRequest,
    GetJobRequest,
    ListCandidatesRequest,
    ProductControlFailureCode,
    ProductControlReadFacade,
    ProductControlSnapshot,
    ProductControlSourceCorrupt,
    ProductControlSourceUnavailable,
    ProductControlStoreSnapshotAdapter,
)
from trader.application import product_control_store as store_module
from trader.domain import CandidateTransition, EvidenceRef, TerminalReason
from trader.domain.candidate import CandidateIdentity, CandidateState
from trader.domain.candidate_actions import (
    CANDIDATE_REQUIRED_ACTIONS,
    project_candidate_required_action,
)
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
)
from trader.persistence import (
    V3_SCHEMA_VERSION,
    AgentPublicationSourceFailure,
    AgentPublicationState,
    CandidateStore,
    LegacyCandidateExport,
    derive_candidate_id,
    legacy_semantic_fingerprint,
)
from trader.persistence.agent_publication import (
    AgentPublicationRequestV1,
    AgentPublicationSourceBinding,
)
from trader.persistence.job_due_selection import JobDueSelectionRequest

REPO_ROOT = Path(__file__).resolve().parents[1]

NOW = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=10)
SCAN_AT = NOW + timedelta(minutes=30)
DEADLINE_A = NOW + timedelta(hours=1)
DEADLINE_B = NOW + timedelta(hours=2)
LEASE_UNTIL = NOW + timedelta(minutes=45)

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
AGENT_DEADLINE = datetime(2026, 9, 12, 10, 0, tzinfo=UTC)
STARTED = datetime(2026, 9, 12, 8, 20, tzinfo=UTC)
FINISHED = datetime(2026, 9, 12, 8, 40, tzinfo=UTC)
T1 = datetime(2026, 9, 12, 8, 10, tzinfo=UTC)
T2 = datetime(2026, 9, 12, 8, 50, tzinfo=UTC)
T3 = datetime(2026, 9, 12, 8, 51, tzinfo=UTC)
T4 = datetime(2026, 9, 12, 8, 52, tzinfo=UTC)
T5 = datetime(2026, 9, 12, 8, 53, tzinfo=UTC)
T6 = datetime(2026, 9, 12, 8, 54, tzinfo=UTC)
T7 = datetime(2026, 9, 12, 8, 55, tzinfo=UTC)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64
WRONG_HEX = "9" * 64
JOB_INPUT_REF = "runs/run-1/research/candidate-1.json"

PRIMARY = ModelIdentity(provider="openclaw", model="research-pro")
FALLBACK_MODEL = ModelIdentity(provider="openclaw", model="research-lite")
SCHEMA_BYTES = json.dumps(
    {"name": "football_1x2_research", "version": 3, "required": ["ranking"]},
    sort_keys=True,
).encode("utf-8")
PROMPT = ArtifactRef(ref="run-42-brief", sha256=SHA_A)
AGENT_INPUT = ArtifactRef(ref="run-42-input", sha256=SHA_D)
EXEC_BYTES = b'{"invocation":"inv-7f3a"}'
OUT_1_BYTES = b'{"subject_id":"cand-9","ranking":{"home":5}}'
OUT_2_BYTES = b'{"subject_id":"cand-9","ranking":{"home":4}}'
OUT_1_REF = "run-42-output-1"
OUT_2_REF = "run-42-output-2"
SOURCE_1_PATH = "staging/run-42/out-1.json"
SOURCE_2_PATH = "staging/run-42/out-2.json"
TARGET_COMMITTED = "published/run-42/out-2.json"
TARGET_PREPARED = "published/run-42/out-1.json"

UNAVAILABLE_TEXT = "the product control source is unavailable"
CORRUPT_TEXT = "the product control source is corrupt"
BOUND_FILE_TEXT = (
    "the supplied store must bind one ordinary filesystem database file"
)
SECRET = "s3cr3t-SENTINEL-zzz"

LEASE_OWNER = "worker-pcs-1"
CLAIM_TOKEN = "claim-pcs-4f2a"
SECOND_TOKEN = "claim-pcs-9e31"
DEADLINE_OCCURRENCE = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)

_BARRIER_TIMEOUT = 30.0

#: The fixed authoritative table plan (table, exact primary key), in the
#: exact capture and digest order the 04B contract fixes.
AUTHORITATIVE_TABLES = (
    ("v3_schema_migrations", "version"),
    ("candidates", "candidate_id"),
    ("candidate_events", "id"),
    ("legacy_imports", "id"),
    ("jobs", "job_id"),
    ("job_transition_events", "id"),
    ("job_due_selections", "id"),
    ("agent_acceptance_receipts", "receipt_id"),
    ("agent_publication_intents", "publication_id"),
    ("agent_publication_commits", "publication_id"),
)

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


# -- shared hermetic helpers -----------------------------------------------------


class _FixedClock:
    """Deterministic injected UTC clock counting every call."""

    def __init__(self, moment: datetime) -> None:
        self._moment = moment
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return self._moment


class _Tripwire:
    """Any attribute use fails the test with one fixed message."""

    def __getattr__(self, name: str):
        raise AssertionError(
            "the supplied store connection was used after construction"
        )


def _open(tmp_path: Path, name: str = "v3-pcs.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _adapter(
    store: CandidateStore,
    *,
    retention: int = 16,
    clock: _FixedClock | None = None,
) -> ProductControlStoreSnapshotAdapter:
    return ProductControlStoreSnapshotAdapter(
        store, retention, clock=clock or _FixedClock(NOW)
    )


def _sql(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _scalar(path: Path, query: str) -> object:
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(query).fetchone()
        return None if row is None else row[0]
    finally:
        conn.close()


def _assert_public_failure(exc: BaseException, *, corrupt: bool) -> None:
    """Every raised public failure: exact type, fixed text, no chaining."""

    expected_type = (
        ProductControlSourceCorrupt if corrupt else ProductControlSourceUnavailable
    )
    expected_text = CORRUPT_TEXT if corrupt else UNAVAILABLE_TEXT
    assert type(exc) is expected_type
    assert str(exc) == expected_text
    assert exc.__cause__ is None
    assert exc.__context__ is None
    assert repr(exc) == f"{type(exc).__name__}({expected_text!r})"


def _candidate_identity(key: str, *, workflow_id: str = "workflow-1"):
    return CandidateIdentity(
        candidate_id=f"cand-{key}",
        workflow_id=workflow_id,
        candidate_key=key,
        market_id=f"market-{key}",
        event_id="event-1",
    )


def _candidate_command(
    target: CandidateState,
    *,
    step: int,
    key: str,
    terminal_reason: TerminalReason | None = None,
    strategy_id: str | None = None,
    approval_fingerprint: str | None = None,
) -> CandidateTransition:
    return CandidateTransition(
        target_state=target,
        expected_version=step - 1,
        idempotency_key=key,
        input_fingerprint=SHA_A,
        evidence=(EvidenceRef(ref=f"artifact://step-{step}", sha256=SHA_B),),
        occurred_at=NOW + timedelta(minutes=step),
        actor="test-kernel",
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        originating_job_id="job-1",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )


def _scheduled_job(
    job_id: str,
    *,
    scheduled_at: datetime = SCHEDULED_AT,
    deadline_at: datetime,
) -> DomainJob:
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type="t2.research",
            subject_type=JobSubjectType.CANDIDATE,
            subject_id=f"candidate-{job_id}",
            idempotency_key=f"idem-{job_id}",
        ),
        status=JobStatus.SCHEDULED,
        scheduled_at=scheduled_at,
        deadline_at=deadline_at,
        attempt_count=0,
        max_attempts=3,
        input_ref=JOB_INPUT_REF,
        input_hash=SHA_A,
        created_at=NOW - timedelta(minutes=5),
    )


def _selection_request(
    key: str,
    *,
    occurred_at: datetime = SCAN_AT,
    claim_token: str = CLAIM_TOKEN,
) -> JobDueSelectionRequest:
    return JobDueSelectionRequest(
        idempotency_key=key,
        occurred_at=occurred_at,
        lease_owner=LEASE_OWNER,
        claim_token=claim_token,
        lease_until=LEASE_UNTIL,
        error_classification=DEADLINE_OCCURRENCE,
    )


def _legacy_export(
    *,
    source_ref: str,
    candidate_key: str,
    workflow_id: str,
    snapshot_hash: str | None = None,
    state: CandidateState = CandidateState.NO_TRADE,
) -> LegacyCandidateExport:
    """One typed legacy export; ``snapshot_hash=None`` proves it linked."""

    record = LegacyCandidateExport(
        source_ref=source_ref,
        source_hash=SHA_C,
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id="event-1",
        state=state,
        version=7,
        terminal_reason=TerminalReason("legacy_no_trade"),
        strategy_id=None,
        approval_fingerprint=None,
        created_at=NOW,
        updated_at=NOW,
        snapshot_hash=snapshot_hash or SHA_C,
    )
    if snapshot_hash is None:
        record = dataclasses.replace(
            record, snapshot_hash=legacy_semantic_fingerprint(record)
        )
    return record


def _agent_scene(*, task_id: str) -> SimpleNamespace:
    """One internally consistent accepted gateway invocation."""

    schema = SchemaIdentity(
        name="football_1x2_research",
        version=3,
        sha256=sha256(SCHEMA_BYTES).hexdigest(),
    )
    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity(task_id, "t24_research", "cand-9"),
        model_request=ModelRequest(
            primary=PRIMARY, capability="deep-research", fallbacks=(FALLBACK_MODEL,)
        ),
        input_refs=(AGENT_INPUT,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=AGENT_DEADLINE,
        tool_policy=ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
        output_schema=schema,
        expected_provenance=ExpectedProvenance(
            invocation_id="inv-7f3a", prompt=PROMPT, code_revision="b" * 40
        ),
    )
    contents: dict[str, bytes] = {}
    output_artifacts = []
    for index, content in enumerate((OUT_1_BYTES, OUT_2_BYTES), start=1):
        ref_id = f"run-42-output-{index}"
        contents[ref_id] = content
        output_artifacts.append(
            OutputArtifact(
                schema=schema,
                artifact=ArtifactRef(ref_id, sha256(content).hexdigest()),
            )
        )
    execution = ArtifactRef("run-42-execution", sha256(EXEC_BYTES).hexdigest())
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
        task=task, result=result, schema=schema, artifacts=contents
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


def _accepted(scene: SimpleNamespace) -> GatewayOutcome:
    """Run the trusted fake-port gateway once and prove acceptance."""

    outcome = AgentGateway(
        backend=_StaticBackend(scene.result),
        artifacts=_RefSource(scene.artifacts),
        schemas=_SchemaRegistry(
            {(scene.schema.name, scene.schema.version): SCHEMA_BYTES}
        ),
        evidence=_TrustedPort(),
        validator=_TrustedPort(),
        clock=_SequencedClock([T1, T2, T3, T4, T5, T6, T7]),
    ).run(scene.task)
    assert outcome.reason is GatewayReason.ACCEPTED
    return outcome


def _publication_root(tmp_path: Path, *, name: str = "pubroot") -> Path:
    """One controlled publication root with staged source bytes."""

    root = tmp_path / name
    for sub in ("staging", "published", ".publication-tmp"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    staging = root / "staging" / "run-42"
    staging.mkdir(exist_ok=True)
    (root / "published" / "run-42").mkdir(exist_ok=True)
    (staging / "out-1.json").write_bytes(OUT_1_BYTES)
    (staging / "out-2.json").write_bytes(OUT_2_BYTES)
    return root


def _publication_request(
    receipt_id: str, *, key: str, selected: str, target: str
) -> AgentPublicationRequestV1:
    return AgentPublicationRequestV1(
        idempotency_key=key,
        receipt_id=receipt_id,
        selected_output_ref=selected,
        sources=(
            AgentPublicationSourceBinding(OUT_1_REF, SOURCE_1_PATH),
            AgentPublicationSourceBinding(OUT_2_REF, SOURCE_2_PATH),
        ),
        target_path=target,
    )


def _rich_scene(tmp_path: Path) -> SimpleNamespace:
    """One representative all-four-resource store through public APIs.

    Native two-event candidate, linked imported candidate plus one
    unresolved legacy audit row, two jobs advanced through claimed and
    running chains with claimed and none due selections, two accepted
    receipts, and one COMMITTED plus one PREPARED publication.
    """

    root = _publication_root(tmp_path)
    path = tmp_path / "v3-pcs-scene.db"
    store = CandidateStore.open(path)
    candidates = store.repository()
    jobs = store.job_repository()

    native_id = candidates.create(
        _candidate_identity("native"), occurred_at=NOW
    ).identity.candidate_id
    candidates.apply_transition(
        native_id,
        _candidate_command(
            CandidateState.T24_RESEARCH_PENDING, step=1, key="native-1"
        ),
    )
    candidates.apply_transition(
        native_id,
        _candidate_command(
            CandidateState.NO_TRADE,
            step=2,
            key="native-2",
            terminal_reason=TerminalReason("representative_terminal"),
        ),
    )

    imported = candidates.import_legacy(
        _legacy_export(
            source_ref="export://20260916/m001",
            candidate_key="m001",
            workflow_id="workflow-legacy",
        )
    )
    assert imported.linked
    imported_id = derive_candidate_id("workflow-legacy", "m001")
    unresolved = candidates.import_legacy(
        _legacy_export(
            source_ref="export://20260916/m002",
            candidate_key="m002",
            workflow_id="workflow-legacy-2",
            snapshot_hash=SHA_A,
        )
    )
    assert not unresolved.linked

    jobs.create(_scheduled_job("job-a", deadline_at=DEADLINE_A))
    jobs.create(_scheduled_job("job-b", deadline_at=DEADLINE_B))
    claimed_a = jobs.select_due(_selection_request("sel-claim-a"))
    assert claimed_a is not None
    jobs.apply_transition(
        "job-a",
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-job-a",
            expected_attempt_count=1,
            occurred_at=SCAN_AT + timedelta(minutes=1),
            claim_token=CLAIM_TOKEN,
            runtime_ref="prefect:run-9",
        ),
    )
    claimed_b = jobs.select_due(
        _selection_request("sel-claim-b", claim_token=SECOND_TOKEN)
    )
    assert claimed_b is not None
    assert jobs.select_due(_selection_request("sel-none", occurred_at=NOW)) is None

    receipt_one = store.acceptance_repository().accept(
        "key-1", _accepted(_agent_scene(task_id="task-1"))
    )
    receipt_two = store.acceptance_repository().accept(
        "key-2", _accepted(_agent_scene(task_id="task-2"))
    )

    publications = store.publication_repository(root)
    committed = publications.publish(
        _publication_request(
            receipt_one.receipt_id,
            key="pub-1",
            selected=OUT_2_REF,
            target=TARGET_COMMITTED,
        )
    )
    assert committed.state is AgentPublicationState.COMMITTED
    (root / "staging" / "run-42" / "out-1.json").unlink()
    with pytest.raises(AgentPublicationSourceFailure):
        publications.publish(
            _publication_request(
                receipt_one.receipt_id,
                key="pub-2",
                selected=OUT_1_REF,
                target=TARGET_PREPARED,
            )
        )
    prepared_id = str(
        _scalar(
            path,
            "SELECT publication_id FROM agent_publication_intents "
            "WHERE idempotency_key = 'pub-2'",
        )
    )

    return SimpleNamespace(
        store=store,
        path=path,
        root=root,
        native_id=native_id,
        imported_id=imported_id,
        receipt_one=receipt_one,
        receipt_two=receipt_two,
        committed=committed,
        prepared_id=prepared_id,
    )


#: The main happy-path state chain every post-discovery state walks.
_MAIN_CHAIN = (
    CandidateState.T24_RESEARCH_PENDING,
    CandidateState.T24_RESEARCH_VALID,
    CandidateState.T24_FINALIZED,
    CandidateState.T2_SCHEDULED,
    CandidateState.T2_RESEARCH_PENDING,
    CandidateState.T2_FINALIZED,
    CandidateState.TRADE_ELIGIBLE,
    CandidateState.EXECUTION_PENDING,
    CandidateState.EXECUTED,
    CandidateState.SETTLED,
    CandidateState.REVIEWED,
)

#: (final state, terminal reason) branches off the main chain.
_BRANCH_CHAINS = (
    (CandidateState.NO_TRADE, TerminalReason("representative_no_trade")),
    (CandidateState.REJECTED, TerminalReason("representative_rejected")),
    (CandidateState.REMOTE_UNKNOWN, TerminalReason("representative_remote")),
)


def _walk(
    repository,
    candidate_id: str,
    steps: tuple[CandidateTransition, ...],
) -> None:
    for command in steps:
        repository.apply_transition(candidate_id, command)


def _main_steps(key: str, depth: int) -> tuple[CandidateTransition, ...]:
    """The first ``depth`` commands of the main chain, evidence attached."""

    steps = []
    for index, target in enumerate(_MAIN_CHAIN[:depth], start=1):
        strategy_id = "strategy-1" if (
            target is CandidateState.TRADE_ELIGIBLE
            or target
            in {
                CandidateState.EXECUTION_PENDING,
                CandidateState.EXECUTED,
                CandidateState.SETTLED,
                CandidateState.REVIEWED,
            }
        ) else None
        approval = (
            SHA_A
            if target
            in {
                CandidateState.EXECUTION_PENDING,
                CandidateState.EXECUTED,
                CandidateState.SETTLED,
                CandidateState.REVIEWED,
            }
            else None
        )
        steps.append(
            _candidate_command(
                target,
                step=index,
                key=f"{key}-{index}",
                strategy_id=strategy_id,
                approval_fingerprint=approval,
            )
        )
    return tuple(steps)


def _all_states_scene(tmp_path: Path) -> CandidateStore:
    """One store holding exactly one candidate per ``CandidateState``."""

    store = _open(tmp_path, "v3-pcs-states.db")
    repository = store.repository()

    def spawn(key: str, steps: tuple[CandidateTransition, ...]) -> None:
        candidate_id = repository.create(
            _candidate_identity(key, workflow_id=f"workflow-{key}"),
            occurred_at=NOW,
        ).identity.candidate_id
        _walk(repository, candidate_id, steps)

    spawn("s00-discovered", ())
    for depth in range(1, len(_MAIN_CHAIN) + 1):
        state = _MAIN_CHAIN[depth - 1]
        spawn(f"s{depth:02d}-{state.value}", _main_steps(f"c{depth:02d}", depth))
    for state, reason in _BRANCH_CHAINS:
        if state is CandidateState.NO_TRADE:
            steps = (
                _candidate_command(
                    CandidateState.NO_TRADE,
                    step=1,
                    key=f"{state.value}-1",
                    terminal_reason=reason,
                ),
            )
        else:
            depth = _MAIN_CHAIN.index(CandidateState.EXECUTION_PENDING) + 1
            steps = (
                *_main_steps(state.value, depth),
                _candidate_command(
                    state,
                    step=depth + 1,
                    key=f"{state.value}-term",
                    strategy_id="strategy-1",
                    approval_fingerprint=SHA_A,
                    terminal_reason=reason,
                ),
            )
        spawn(f"b-{state.value}", steps)

    assert {state for state in CandidateState} == {
        CandidateState.DISCOVERED,
        *_MAIN_CHAIN,
        *(state for state, _ in _BRANCH_CHAINS),
    }
    return store


# -- 1. constructor strictness ---------------------------------------------------


def test_constructor_requires_the_exact_candidate_store_type(tmp_path):
    store = _open(tmp_path)
    derived = type("DerivedStore", (CandidateStore,), {})
    impostor = derived.__new__(derived)
    impostor.path = store.path
    impostor.conn = store.conn
    for bad in (
        None,
        object(),
        str(store.path),
        store.path,
        SimpleNamespace(path=store.path, conn=store.conn),
        impostor,
    ):
        with pytest.raises(TypeError, match="exact CandidateStore"):
            ProductControlStoreSnapshotAdapter(bad, clock=_FixedClock(NOW))
    assert _adapter(store).load(None) is not None
    store.close()


def test_constructor_rejects_bad_store_paths_with_fixed_text(tmp_path):
    store = _open(tmp_path)
    real_path = store.path
    for bad_path in (str(real_path), None, 5):
        store.path = bad_path
        with pytest.raises(ValueError, match="ordinary filesystem database") as (
            excinfo
        ):
            _adapter(store)
        assert str(excinfo.value) == BOUND_FILE_TEXT
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__context__ is None

    # A path that names a different existing file is a lost binding, so
    # it fails closed as unavailability — never a rebinding.
    other = tmp_path / "other-file.db"
    other.write_bytes(b"not a database")
    store.path = other
    with pytest.raises(ProductControlSourceUnavailable) as excinfo:
        _adapter(store)
    _assert_public_failure(excinfo.value, corrupt=False)

    store.path = real_path
    assert _adapter(store).load(None) is not None
    store.close()


_SPECIAL_RAW_STORE_PATHS = {
    "relative": lambda tmp_path: Path("relative.db"),
    "memory": lambda tmp_path: Path(":memory:"),
    "uri-shaped": lambda tmp_path: Path("file:fake?mode=ro"),
    "empty": lambda tmp_path: Path(""),
    "directory": lambda tmp_path: tmp_path,
}


@pytest.mark.parametrize(
    "kind",
    sorted(_SPECIAL_RAW_STORE_PATHS),
)
def test_constructor_rejects_special_raw_paths_before_resolution_or_probe(
    tmp_path, kind
):
    """A special raw store path is fixed-text rejected before anything else.

    The raw ``Path`` shape is rejected immediately with the exact
    bound-file text and no exception chaining — never resolved,
    canonicalized, or probed into a lost-binding unavailability — and
    the supplied store's connection is never touched on that path (the
    tripwire proves the probe never ran), while the same store with its
    real ordinary path still binds.
    """

    store = _open(tmp_path)
    real_path = store.path
    real_conn = store.conn
    store.path = _SPECIAL_RAW_STORE_PATHS[kind](tmp_path)
    store.conn = _Tripwire()
    with pytest.raises(ValueError, match="ordinary filesystem database") as (
        excinfo
    ):
        _adapter(store)
    assert str(excinfo.value) == BOUND_FILE_TEXT
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__context__ is None

    store.conn = real_conn
    store.path = real_path
    assert _adapter(store).load(None) is not None
    store.close()


def test_constructor_supplied_closed_store_fails_unavailable(tmp_path):
    store = _open(tmp_path)
    store.close()
    with pytest.raises(ProductControlSourceUnavailable) as excinfo:
        _adapter(store)
    _assert_public_failure(excinfo.value, corrupt=False)


def test_constructor_retention_bounds_and_default(tmp_path):
    store = _open(tmp_path)
    for bad in (1, 257, 0, -1, True, False, 2.0, "16", None):
        with pytest.raises(ValueError, match="exact integer between 2 and 256"):
            ProductControlStoreSnapshotAdapter(store, bad, clock=_FixedClock(NOW))
    assert store_module.PRODUCT_CONTROL_STORE_RETENTION_DEFAULT == 16
    assert store_module.PRODUCT_CONTROL_STORE_RETENTION_MIN == 2
    assert store_module.PRODUCT_CONTROL_STORE_RETENTION_MAX == 256
    for good in (2, 16, 256):
        assert _adapter(store, retention=good).load(None) is not None
    assert (
        ProductControlStoreSnapshotAdapter(store, clock=_FixedClock(NOW)).load(
            None
        )
        is not None
    )
    store.close()


def test_constructor_requires_callable_injected_clock(tmp_path):
    store = _open(tmp_path)
    for bad in (None, 5, "clock"):
        with pytest.raises(TypeError, match="injected callable"):
            ProductControlStoreSnapshotAdapter(store, clock=bad)
    with pytest.raises(TypeError):
        ProductControlStoreSnapshotAdapter(store)
    # A callable returning an invalid value passes construction and is
    # rejected per capture instead (covered by the clock tests below).
    assert _adapter(store, clock=datetime) is not None
    store.close()


def test_constructor_has_no_path_default_or_environment_fallback(
    tmp_path, monkeypatch
):
    store = _open(tmp_path)
    env_path = tmp_path / "env.db"
    monkeypatch.setenv("AUTO_POLYMARKET_DB_PATH", str(env_path))
    snapshot = _adapter(store).load(None)
    assert snapshot is not None
    assert not env_path.exists()
    assert store.path == tmp_path / "v3-pcs.db"
    with pytest.raises(TypeError, match="exact CandidateStore"):
        ProductControlStoreSnapshotAdapter(
            tmp_path / "impostor.db", clock=_FixedClock(NOW)
        )
    store.close()


# -- 2. read-only proof and no migration ------------------------------------------


def test_capture_causes_no_logical_mutation_schema_or_ledger_change(tmp_path):
    path = tmp_path / "v3-pcs-quiet.db"
    store = CandidateStore.open(path)
    store.repository().create(_candidate_identity("quiet"), occurred_at=NOW)
    store.job_repository().create(
        _scheduled_job("job-quiet", deadline_at=DEADLINE_A)
    )

    def dump():
        conn = sqlite3.connect(str(path))
        try:
            state = {
                table: [
                    tuple(row)
                    for row in conn.execute(
                        f"SELECT * FROM {table} ORDER BY {primary_key}"
                    )
                ]
                for table, primary_key in AUTHORITATIVE_TABLES
            }
            state["__master__"] = [
                tuple(row)
                for row in conn.execute(
                    "SELECT type, name, tbl_name, sql FROM sqlite_master"
                    " ORDER BY name"
                )
            ]
            state["__application_id__"] = conn.execute(
                "PRAGMA application_id"
            ).fetchone()[0]
            return state
        finally:
            conn.close()

    before = dump()
    files_before = sorted(item.name for item in tmp_path.iterdir())
    adapter = _adapter(store)
    first = adapter.load(None)
    assert adapter.load(None) is first
    assert adapter.load(first.snapshot_id) is first

    assert dump() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == files_before
    assert V3_SCHEMA_VERSION == 15
    ledger = [
        (row[0], row[1])
        for row in store.conn.execute(
            "SELECT version, name FROM v3_schema_migrations ORDER BY version"
        )
    ]
    assert ledger == FULL_LEDGER
    store.close()


def test_private_connection_is_query_only_and_rejects_runtime_dml(tmp_path):
    """The read-only proof holds at runtime, not just statically.

    ``PRAGMA query_only`` reads exactly 1 on the adapter's private
    connection, one harmless self-assigning DML inside an explicit
    transaction is rejected by ``sqlite3.OperationalError`` itself and
    rolled back, and every authoritative row is unchanged — the
    mutation attempt lives only in this test, never in the adapter
    module the static AST guard fences.
    """

    path = tmp_path / "v3-pcs-query-only.db"
    store = CandidateStore.open(path)
    store.repository().create(_candidate_identity("query-only"), occurred_at=NOW)
    store.job_repository().create(
        _scheduled_job("job-query-only", deadline_at=DEADLINE_A)
    )
    adapter = _adapter(store)
    snapshot = adapter.load(None)
    assert snapshot is not None

    def authoritative_rows():
        conn = sqlite3.connect(str(path))
        try:
            return {
                table: [
                    tuple(row)
                    for row in conn.execute(
                        f"SELECT * FROM {table} ORDER BY {primary_key}"
                    )
                ]
                for table, primary_key in AUTHORITATIVE_TABLES
            }
        finally:
            conn.close()

    before = authoritative_rows()
    private = adapter._connection
    assert private is not None
    assert private.execute("PRAGMA query_only").fetchone()[0] == 1

    private.execute("BEGIN")
    with pytest.raises(sqlite3.OperationalError):
        private.execute("UPDATE candidates SET version = version")
    private.rollback()

    assert authoritative_rows() == before
    # The adapter and its private connection keep working afterwards.
    assert adapter.load(None) is snapshot
    store.close()


# -- 3. deterministic snapshot identity and the retained cache ---------------------


def test_empty_store_snapshot_and_pcv1_id_shape(tmp_path):
    store = _open(tmp_path, "v3-pcs-empty.db")
    clock = _FixedClock(NOW)
    adapter = _adapter(store, clock=clock)
    snapshot = adapter.load(None)
    assert type(snapshot) is ProductControlSnapshot
    assert snapshot.candidates == ()
    assert snapshot.jobs == ()
    assert snapshot.receipts == ()
    assert snapshot.publications == ()
    assert snapshot.captured_at == NOW
    assert clock.calls == 1
    snapshot_id = snapshot.snapshot_id
    assert snapshot_id.startswith("pcv1-")
    assert len(snapshot_id) == 69
    suffix = snapshot_id[len("pcv1-") :]
    assert all(char in "0123456789abcdef" for char in suffix)
    assert PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA == (
        "v3.product-control.store-snapshot.v1"
    )
    store.close()


def test_unchanged_truth_returns_exact_object_without_clock_call(tmp_path):
    store = _open(tmp_path)
    store.repository().create(_candidate_identity("stable"), occurred_at=NOW)
    clock = _FixedClock(NOW)
    adapter = _adapter(store, clock=clock)
    first = adapter.load(None)
    assert clock.calls == 1
    assert adapter.load(None) is first
    assert adapter.load(None) is first
    assert adapter.load(first.snapshot_id) is first
    assert clock.calls == 1
    store.close()


def test_changed_truth_calls_clock_once_and_mints_fresh_snapshots(tmp_path):
    path = tmp_path / "v3-pcs-truth.db"
    store = CandidateStore.open(path)
    repository = store.repository()
    repository.create(_candidate_identity("truth"), occurred_at=NOW)
    clock = _FixedClock(NOW)
    adapter = _adapter(store, clock=clock)
    first = adapter.load(None)
    assert clock.calls == 1

    repository.create(_candidate_identity("truth-2"), occurred_at=NOW)
    second = adapter.load(None)
    assert second is not first
    assert second.snapshot_id != first.snapshot_id
    assert clock.calls == 2
    assert len(second.candidates) == 2

    # Truth returning to a previous value still mints fresh: the new
    # id can never collide with the retained first one.
    _sql(path, "DELETE FROM candidates WHERE candidate_id = 'cand-truth-2'")
    third = adapter.load(None)
    assert third is not second
    assert third.snapshot_id not in {first.snapshot_id, second.snapshot_id}
    assert clock.calls == 3
    assert len(third.candidates) == 1
    assert adapter.load(first.snapshot_id) is first
    store.close()


def test_identical_envelope_reproduces_ids_across_fresh_adapters(tmp_path):
    store = _open(tmp_path)
    repository = store.repository()
    repository.create(_candidate_identity("envelope"), occurred_at=NOW)
    one = _adapter(store, clock=_FixedClock(NOW))
    two = _adapter(store, clock=_FixedClock(NOW))
    first = one.load(None)
    second = two.load(None)
    assert first is not second
    assert first.snapshot_id == second.snapshot_id
    assert first == second
    assert one.load(None) is first
    assert two.load(None) is second
    store.close()


def test_snapshot_id_is_exact_envelope_hash_over_raw_sqlite_rows(tmp_path):
    scene = _rich_scene(tmp_path)
    adapter = _adapter(scene.store, clock=_FixedClock(NOW))
    snapshot = adapter.load(None)
    assert snapshot.captured_at == NOW

    def canonical_json(payload: object) -> bytes:
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")

    # The authoritative raw-row source digest, reconstructed straight
    # from SQLite in the fixed table/column/row order — never through
    # the adapter's private digest or id helpers.
    conn = sqlite3.connect(str(scene.path))
    try:
        tables = []
        for table, primary_key in AUTHORITATIVE_TABLES:
            cursor = conn.execute(f"SELECT * FROM {table} ORDER BY {primary_key}")
            tables.append(
                {
                    "table": table,
                    "columns": [str(column[0]) for column in cursor.description],
                    "rows": [list(row) for row in cursor.fetchall()],
                }
            )
    finally:
        conn.close()
    source_digest = sha256(
        canonical_json(
            {"schema": PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA, "tables": tables}
        )
    ).hexdigest()

    envelope = {
        "schema": PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA,
        "source_digest": source_digest,
        "captured_at": NOW.isoformat(),
        "generation": 1,
    }
    expected_id = "pcv1-" + sha256(canonical_json(envelope)).hexdigest()
    assert snapshot.snapshot_id == expected_id
    assert len(expected_id) == 69
    scene.store.close()


def test_capture_bundle_internals_are_frozen():
    capture = store_module._TableCapture("t", ("a",), ())
    bundle = store_module._AuthoritativeRows((capture,))
    assert bundle.captures == (capture,)
    with pytest.raises((AttributeError, TypeError)):
        capture.table = "other"
    with pytest.raises((AttributeError, TypeError)):
        capture.columns = ()
    with pytest.raises((AttributeError, TypeError)):
        capture.rows = ()
    with pytest.raises((AttributeError, TypeError)):
        bundle.captures = ()


def test_retained_fifo_evicts_oldest_and_pinned_reads_never_refresh(tmp_path):
    path = tmp_path / "v3-pcs-fifo.db"
    store = CandidateStore.open(path)
    repository = store.repository()
    adapter = _adapter(store, retention=2, clock=_FixedClock(NOW))

    ids = []
    for index in range(4):
        repository.create(
            _candidate_identity(f"fifo-{index}"), occurred_at=NOW
        )
        snapshot = adapter.load(None)
        assert len(snapshot.candidates) == index + 1
        ids.append(snapshot.snapshot_id)

    assert adapter.load(ids[0]) is None
    assert adapter.load(ids[1]) is None
    third = adapter.load(ids[2])
    assert third is not None and third.snapshot_id == ids[2]
    fourth = adapter.load(ids[3])
    assert fourth is not None and fourth.snapshot_id == ids[3]

    # The pinned hit above must not have refreshed entry three: the
    # next changed truth evicts it exactly as the FIFO order fixes.
    repository.create(_candidate_identity("fifo-4"), occurred_at=NOW)
    fifth = adapter.load(None)
    assert fifth.snapshot_id not in ids
    assert adapter.load(ids[2]) is None
    still_retained = adapter.load(ids[3])
    assert still_retained is fourth
    store.close()


def test_default_retention_holds_sixteen_snapshots(tmp_path):
    path = tmp_path / "v3-pcs-default.db"
    store = CandidateStore.open(path)
    repository = store.repository()
    adapter = ProductControlStoreSnapshotAdapter(store, clock=_FixedClock(NOW))
    ids = []
    for index in range(17):
        repository.create(
            _candidate_identity(f"default-{index}"), occurred_at=NOW
        )
        ids.append(adapter.load(None).snapshot_id)
    assert adapter.load(ids[0]) is None
    for retained in ids[1:]:
        snapshot = adapter.load(retained)
        assert snapshot is not None and snapshot.snapshot_id == retained
    store.close()


def test_fresh_adapter_old_pinned_miss_never_touches_sqlite(tmp_path):
    store = _open(tmp_path)
    first_adapter = _adapter(store, clock=_FixedClock(NOW))
    first = first_adapter.load(None)

    fresh = _adapter(store, clock=_FixedClock(NOW))
    real_connection = fresh._connection
    fresh._connection = _Tripwire()
    assert fresh.load(first.snapshot_id) is None

    # Only a later current load mints again, and it independently
    # reproduces the identical complete envelope id.
    fresh._connection = real_connection
    minted = fresh.load(None)
    assert minted.snapshot_id == first.snapshot_id
    assert minted is not first
    store.close()


def test_close_is_idempotent_and_closes_only_the_private_connection(tmp_path):
    path = tmp_path / "v3-pcs-close.db"
    store = CandidateStore.open(path)
    native_id = store.repository().create(
        _candidate_identity("close"), occurred_at=NOW
    ).identity.candidate_id
    adapter = _adapter(store)
    snapshot = adapter.load(None)

    adapter.close()
    adapter.close()
    for pinned in (None, snapshot.snapshot_id):
        with pytest.raises(ProductControlSourceUnavailable) as excinfo:
            adapter.load(pinned)
        _assert_public_failure(excinfo.value, corrupt=False)

    # The supplied store stays fully usable after the adapter closed.
    assert store.repository().get(native_id) is not None
    store.repository().create(_candidate_identity("after-close"), occurred_at=NOW)
    assert store.conn.execute("SELECT 1").fetchone() is not None
    store.close()


def test_adapter_is_a_context_manager(tmp_path):
    store = _open(tmp_path)
    with _adapter(store) as adapter:
        snapshot = adapter.load(None)
        assert snapshot is not None
    with pytest.raises(ProductControlSourceUnavailable) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=False)
    store.close()


# -- 4. representative all-four-resource reconstruction ---------------------------


def test_all_four_resources_reconstruct_through_real_persistence(tmp_path):
    scene = _rich_scene(tmp_path)
    adapter = _adapter(scene.store)
    snapshot = adapter.load(None)

    candidate_ids = [
        candidate.identity.candidate_id for candidate in snapshot.candidates
    ]
    assert candidate_ids == sorted({scene.native_id, scene.imported_id})
    by_id = {
        candidate.identity.candidate_id: candidate
        for candidate in snapshot.candidates
    }
    assert by_id[scene.native_id] == scene.store.repository().get(
        scene.native_id
    )
    assert by_id[scene.native_id].state is CandidateState.NO_TRADE
    assert by_id[scene.native_id].version == 2
    assert by_id[scene.imported_id] == scene.store.repository().get(
        scene.imported_id
    )
    assert scene.store.repository().origin_kind(scene.imported_id) == (
        "legacy_import"
    )
    legacy_statuses = {
        row["status"]
        for row in scene.store.repository().legacy_imports(scene.imported_id)
    }
    assert legacy_statuses == {"linked"}

    job_ids = [job.identity.job_id for job in snapshot.jobs]
    assert job_ids == sorted(job_ids)
    jobs_by_id = {job.identity.job_id: job for job in snapshot.jobs}
    assert jobs_by_id["job-a"].status is JobStatus.RUNNING
    assert jobs_by_id["job-a"].attempt_count == 1
    assert jobs_by_id["job-b"].status is JobStatus.CLAIMED
    assert jobs_by_id["job-a"] == scene.store.job_repository().get("job-a")
    assert jobs_by_id["job-b"] == scene.store.job_repository().get("job-b")

    receipt_ids = [receipt.receipt_id for receipt in snapshot.receipts]
    assert receipt_ids == sorted(receipt_ids)
    assert set(snapshot.receipts) == {scene.receipt_one, scene.receipt_two}

    publication_ids = [
        record.publication_id for record in snapshot.publications
    ]
    assert publication_ids == sorted(
        [scene.committed.publication_id, scene.prepared_id]
    )
    publications = {
        record.publication_id: record for record in snapshot.publications
    }
    committed = publications[scene.committed.publication_id]
    assert committed.state is AgentPublicationState.COMMITTED
    assert committed.commit is not None
    assert committed.commit == scene.committed.commit
    prepared = publications[scene.prepared_id]
    assert prepared.state is AgentPublicationState.PREPARED
    assert prepared.commit is None
    for record in (committed, prepared):
        assert record.intent.receipt_id == scene.receipt_one.receipt_id
        assert (
            record.intent.receipt_fingerprint
            == scene.receipt_one.semantic_fingerprint
        )
    scene.store.close()


def test_facade_over_real_adapter_projects_required_action_parity(tmp_path):
    store = _all_states_scene(tmp_path)
    adapter = _adapter(store)
    facade = ProductControlReadFacade(adapter)

    response = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=200)
    )
    assert response.failure is None
    assert response.snapshot_id.startswith("pcv1-")
    assert len(response.items) == len(CandidateState)
    seen = set()
    for item in response.items:
        state = item.candidate.state
        seen.add(state)
        assert item.required_action is project_candidate_required_action(
            item.candidate
        )
        assert item.required_action is CANDIDATE_REQUIRED_ACTIONS[state]
    assert seen == set(CandidateState)
    approving = [
        item
        for item in response.items
        if item.required_action.value == "approve_trade"
    ]
    assert [item.candidate.state for item in approving] == [
        CandidateState.TRADE_ELIGIBLE
    ]
    store.close()


def test_facade_joins_publications_and_redacts_job_secrets(tmp_path):
    scene = _rich_scene(tmp_path)
    adapter = _adapter(scene.store)
    facade = ProductControlReadFacade(adapter)

    activity = facade.get_agent_activity(
        GetAgentActivityRequest(
            contract_version=1, receipt_id=scene.receipt_one.receipt_id
        )
    )
    assert activity.failure is None
    read = activity.activity
    assert read.receipt_id == scene.receipt_one.receipt_id
    assert read.semantic_fingerprint == scene.receipt_one.semantic_fingerprint
    assert {item.publication_id for item in read.publications} == {
        scene.committed.publication_id,
        scene.prepared_id,
    }
    for publication in read.publications:
        assert publication.receipt_fingerprint == (
            scene.receipt_one.semantic_fingerprint
        )
        if publication.state is AgentPublicationState.COMMITTED:
            assert publication.committed_at is not None
        else:
            assert publication.committed_at is None

    detail = facade.get_job(
        GetJobRequest(contract_version=1, job_id="job-a")
    )
    assert detail.failure is None
    assert detail.job.status is JobStatus.RUNNING
    assert detail.job.lease_owner == LEASE_OWNER
    assert not hasattr(detail.job, "claim_token")
    assert not hasattr(detail.job, "idempotency_key")
    rendered = repr(detail) + repr(read)
    for secret in (CLAIM_TOKEN, SECOND_TOKEN, "idem-job-a"):
        assert secret not in rendered
    scene.store.close()


# -- 5. strict all-row corruption, never filtered absence -------------------------


def _corrupt_candidate_row(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        f"UPDATE candidates SET updated_at = 'not-a-timestamp' "
        f"WHERE candidate_id = '{scene.native_id}'",
    )


def _corrupt_candidate_head(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        f"UPDATE candidates SET version = version + 1 "
        f"WHERE candidate_id = '{scene.native_id}'",
    )


def _corrupt_candidate_event_payload(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE candidate_events SET evidence_json = 'not-json' "
        f"WHERE candidate_id = '{scene.native_id}' AND result_version = 2",
    )


def _corrupt_candidate_lineage_gap(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "DELETE FROM candidate_events "
        f"WHERE candidate_id = '{scene.native_id}' AND result_version = 1",
    )


def _corrupt_candidate_event_fingerprint(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE candidate_events SET semantic_fingerprint = "
        f"'{WRONG_HEX}' "
        f"WHERE candidate_id = '{scene.native_id}' AND result_version = 1",
    )


def _corrupt_legacy_linked_row(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE legacy_imports SET record_json = 'not-json' "
        "WHERE status = 'linked'",
    )


def _corrupt_legacy_unresolved_reason(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE legacy_imports SET reason = 'bogus_reason' "
        "WHERE status = 'legacy_unresolved'",
    )


def _corrupt_legacy_forbidden_snapshot_hash_reason(
    scene: SimpleNamespace,
) -> None:
    """One impossible unresolved reason, built through the public path.

    Imports one trade-forbidden ``TRADE_ELIGIBLE`` legacy export whose
    snapshot hash also mismatches: the repository's classification
    refuses trade authority first and unconditionally, so the import
    must be recorded unresolved as ``imported_trade_authority_forbidden``
    — never ``invalid_snapshot_hash``, even though the mismatch is
    real. Raw-tampering only that row's reason to the lossless
    ``invalid_snapshot_hash`` therefore leaves a row no writer path can
    record, and the capture must fail closed.
    """

    outcome = scene.store.repository().import_legacy(
        _legacy_export(
            source_ref="export://20260916/m003",
            candidate_key="m003",
            workflow_id="workflow-legacy-3",
            snapshot_hash=SHA_A,
            state=CandidateState.TRADE_ELIGIBLE,
        )
    )
    assert not outcome.linked
    assert outcome.reason == "imported_trade_authority_forbidden"
    assert _scalar(
        scene.path,
        "SELECT reason FROM legacy_imports "
        "WHERE source_ref = 'export://20260916/m003'",
    ) == "imported_trade_authority_forbidden"
    _sql(
        scene.path,
        "UPDATE legacy_imports SET reason = 'invalid_snapshot_hash' "
        "WHERE source_ref = 'export://20260916/m003'",
    )


def _corrupt_job_row(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE jobs SET scheduled_at = 'not-a-timestamp' "
        "WHERE job_id = 'job-a'",
    )


def _corrupt_job_head(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE jobs SET attempt_count = attempt_count + 1 "
        "WHERE job_id = 'job-a'",
    )


def _corrupt_job_event_payload(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE job_transition_events SET command_json = 'not-json' "
        "WHERE job_id = 'job-a' AND sequence = 1",
    )


def _corrupt_due_selection_payload(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE job_due_selections SET request_json = 'not-json' "
        "WHERE idempotency_key = 'sel-claim-a'",
    )


def _corrupt_due_selection_dangling_event(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE job_due_selections SET event_id = 999999 "
        "WHERE idempotency_key = 'sel-claim-a'",
    )


def _corrupt_due_selection_link(scene: SimpleNamespace) -> None:
    later_event = int(
        _scalar(
            scene.path,
            "SELECT id FROM job_transition_events "
            "WHERE job_id = 'job-a' AND sequence = 2",
        )
    )
    _sql(
        scene.path,
        "UPDATE job_due_selections SET event_id = "
        f"{later_event} WHERE idempotency_key = 'sel-claim-a'",
    )


def _corrupt_receipt_payload(scene: SimpleNamespace) -> None:
    _sql(scene.path, "UPDATE agent_acceptance_receipts SET payload_json = 'no' ")


def _corrupt_receipt_fingerprint(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE agent_acceptance_receipts SET semantic_fingerprint = "
        f"'{WRONG_HEX}'",
    )


def _corrupt_publication_intent_payload(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE agent_publication_intents SET payload_json = 'no' "
        "WHERE idempotency_key = 'pub-2'",
    )


def _corrupt_publication_receipt_binding(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "UPDATE agent_publication_intents SET receipt_fingerprint = "
        f"'{WRONG_HEX}' WHERE idempotency_key = 'pub-2'",
    )


def _corrupt_missing_receipt(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "DELETE FROM agent_acceptance_receipts WHERE receipt_id = "
        f"'{scene.receipt_one.receipt_id}'",
    )


def _corrupt_publication_commit_payload(scene: SimpleNamespace) -> None:
    _sql(scene.path, "UPDATE agent_publication_commits SET payload_json = 'no' ")


def _corrupt_orphan_commit(scene: SimpleNamespace) -> None:
    _sql(scene.path, "DELETE FROM agent_publication_intents")


_ROW_CORRUPTION_CASES = (
    ("candidate-row", _corrupt_candidate_row),
    ("candidate-head-drift", _corrupt_candidate_head),
    ("candidate-event-payload", _corrupt_candidate_event_payload),
    ("candidate-lineage-gap", _corrupt_candidate_lineage_gap),
    ("candidate-event-fingerprint", _corrupt_candidate_event_fingerprint),
    ("legacy-linked-row", _corrupt_legacy_linked_row),
    ("legacy-unresolved-reason", _corrupt_legacy_unresolved_reason),
    (
        "legacy-forbidden-snapshot-hash-reason",
        _corrupt_legacy_forbidden_snapshot_hash_reason,
    ),
    ("job-row", _corrupt_job_row),
    ("job-head-drift", _corrupt_job_head),
    ("job-event-payload", _corrupt_job_event_payload),
    ("due-selection-payload", _corrupt_due_selection_payload),
    ("due-selection-dangling-event", _corrupt_due_selection_dangling_event),
    ("due-selection-link", _corrupt_due_selection_link),
    ("receipt-payload", _corrupt_receipt_payload),
    ("receipt-fingerprint", _corrupt_receipt_fingerprint),
    ("publication-intent-payload", _corrupt_publication_intent_payload),
    ("publication-receipt-binding", _corrupt_publication_receipt_binding),
    ("publication-missing-receipt", _corrupt_missing_receipt),
    ("publication-commit-payload", _corrupt_publication_commit_payload),
    ("publication-orphan-commit", _corrupt_orphan_commit),
)


@pytest.mark.parametrize(
    ("case", "corrupt"),
    _ROW_CORRUPTION_CASES,
    ids=[case for case, _ in _ROW_CORRUPTION_CASES],
)
def test_corrupt_authoritative_row_fails_the_capture_closed(
    tmp_path, case, corrupt
):
    scene = _rich_scene(tmp_path)
    corrupt(scene)
    adapter = _adapter(scene.store)
    with pytest.raises(ProductControlSourceCorrupt) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=True)

    failure = ProductControlReadFacade(adapter).list_candidates(
        ListCandidatesRequest(contract_version=1)
    )
    assert failure.failure is not None
    assert failure.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
    assert failure.items == ()
    scene.store.close()


def test_unknown_extra_tables_are_never_product_control_inputs(tmp_path):
    scene = _rich_scene(tmp_path)
    adapter = _adapter(scene.store)
    before = adapter.load(None)
    _sql(scene.path, "CREATE TABLE future_extra (value TEXT)")
    after = adapter.load(None)
    assert after is before
    assert adapter.load(None) is before
    scene.store.close()


# -- 6. identity, ledger, and foreign-key fencing versus unavailability ------------


def _corrupt_ledger_gap(scene: SimpleNamespace) -> None:
    _sql(scene.path, "DELETE FROM v3_schema_migrations WHERE version = 5")


def _corrupt_ledger_newer(scene: SimpleNamespace) -> None:
    _sql(
        scene.path,
        "INSERT INTO v3_schema_migrations (version, name, applied_at) "
        "VALUES (16, 'future-v16', '2026-09-17T00:00:00Z')",
    )


def _corrupt_application_id(scene: SimpleNamespace) -> None:
    _sql(scene.path, "PRAGMA application_id = 12345")


_IDENTITY_CORRUPTION_CASES = (
    ("ledger-gap", _corrupt_ledger_gap),
    ("ledger-newer", _corrupt_ledger_newer),
    ("application-id", _corrupt_application_id),
)


@pytest.mark.parametrize(
    ("case", "corrupt"),
    _IDENTITY_CORRUPTION_CASES,
    ids=[case for case, _ in _IDENTITY_CORRUPTION_CASES],
)
def test_identity_and_ledger_corruption_fail_construction_closed(
    tmp_path, case, corrupt
):
    scene = _rich_scene(tmp_path)
    corrupt(scene)
    with pytest.raises(ProductControlSourceCorrupt) as excinfo:
        _adapter(scene.store)
    _assert_public_failure(excinfo.value, corrupt=True)
    scene.store.close()


def test_tampered_bound_file_content_fails_the_v3_proof_as_corrupt(tmp_path):
    path = tmp_path / "v3-pcs-tampered.db"
    store = CandidateStore.open(path)
    store.repository().create(_candidate_identity("tampered"), occurred_at=NOW)
    adapter = _adapter(store)
    store.close()
    # Truncating through a plain file handle keeps the same filesystem
    # identity — the binding is not lost — but an empty file is no
    # longer the bound V3 store, so the per-capture identity proof
    # fails closed as authoritative corruption, never as unavailability.
    path.write_bytes(b"")
    with pytest.raises(ProductControlSourceCorrupt) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=True)


def test_missing_and_replaced_bound_file_are_unavailable(tmp_path):
    path = tmp_path / "v3-pcs-replaced.db"
    store = CandidateStore.open(path)
    adapter = _adapter(store)
    store.close()
    try:
        path.unlink()
    except PermissionError:
        pytest.skip("platform refuses to unlink a bound database file")
    with pytest.raises(ProductControlSourceUnavailable) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=False)

    CandidateStore.open(path).close()
    with pytest.raises(ProductControlSourceUnavailable) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=False)


def test_invalid_or_raising_clock_is_corruption(tmp_path):
    store = _open(tmp_path)
    store.repository().create(_candidate_identity("clock"), occurred_at=NOW)
    bad_clocks = (
        lambda: datetime(2026, 9, 16, 12, 0),
        lambda: datetime(2026, 9, 16, 12, 0, tzinfo=timezone(timedelta(hours=2))),
        lambda: "2026-09-16T12:00:00Z",
    )
    for bad in bad_clocks:
        adapter = _adapter(store, clock=bad)
        with pytest.raises(ProductControlSourceCorrupt) as excinfo:
            adapter.load(None)
        _assert_public_failure(excinfo.value, corrupt=True)

    def raising_clock():
        raise RuntimeError(f"clock failure {SECRET}")

    adapter = _adapter(store, clock=raising_clock)
    with pytest.raises(ProductControlSourceCorrupt) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=True)
    assert SECRET not in str(excinfo.value)
    store.close()


def test_pinned_miss_maps_through_the_facade_to_snapshot_unavailable(tmp_path):
    path = tmp_path / "v3-pcs-miss.db"
    store = CandidateStore.open(path)
    repository = store.repository()
    adapter = _adapter(store, retention=2, clock=_FixedClock(NOW))
    facade = ProductControlReadFacade(adapter)
    ids = []
    for index in range(3):
        repository.create(
            _candidate_identity(f"miss-{index}"), occurred_at=NOW
        )
        ids.append(adapter.load(None).snapshot_id)

    response = facade.get_candidate(
        GetCandidateRequest(
            contract_version=1,
            candidate_id="cand-miss-2",
            snapshot_id=ids[0],
        )
    )
    assert response.failure is not None
    assert response.failure.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
    assert response.candidate is None

    pinned = facade.get_candidate(
        GetCandidateRequest(
            contract_version=1,
            candidate_id="cand-miss-2",
            snapshot_id=ids[2],
        )
    )
    assert pinned.failure is None
    assert pinned.candidate is not None
    store.close()


# -- 7. secret-safe fixed-text failures ---------------------------------------------


def test_public_failures_never_leak_stored_secret_values(tmp_path):
    scene = _rich_scene(tmp_path)
    receipt = scene.store.acceptance_repository().accept(
        SECRET, _accepted(_agent_scene(task_id="task-secret"))
    )
    assert receipt.idempotency_key == SECRET

    def rendered(excinfo):
        return (
            str(excinfo.value)
            + repr(excinfo.value)
            + "".join(traceback.format_exception(excinfo.value))
        )

    _sql(
        scene.path,
        f"UPDATE agent_acceptance_receipts SET payload_json = '{SECRET}-x' "
        f"WHERE idempotency_key = '{SECRET}'",
    )
    adapter = _adapter(scene.store)
    with pytest.raises(ProductControlSourceCorrupt) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=True)
    assert SECRET not in rendered(excinfo)

    _sql(
        scene.path,
        f"UPDATE candidates SET updated_at = '{SECRET}-timestamp' "
        f"WHERE candidate_id = '{scene.native_id}'",
    )
    with pytest.raises(ProductControlSourceCorrupt) as excinfo:
        adapter.load(None)
    _assert_public_failure(excinfo.value, corrupt=True)
    assert SECRET not in rendered(excinfo)
    scene.store.close()


# -- 8. deterministic concurrency ---------------------------------------------------


def test_concurrent_writer_commit_never_mixes_into_one_capture(
    tmp_path, monkeypatch
):
    path = tmp_path / "v3-pcs-wal.db"
    store = CandidateStore.open(path)
    store.conn.execute("PRAGMA journal_mode = WAL").fetchone()
    repository = store.repository()
    native_id = repository.create(
        _candidate_identity("atomic"), occurred_at=NOW
    ).identity.candidate_id
    store.job_repository().create(
        _scheduled_job("job-atomic", deadline_at=DEADLINE_A)
    )

    adapter = _adapter(store, clock=_FixedClock(NOW))
    original_proof = store_module._prove_current_identity
    pinned = threading.Event()
    release = threading.Event()

    def hooked_proof(connection, bound_file, bound_identity):
        # Timing hook only: the real identity proof runs first — its
        # reads pin this transaction's SQLite snapshot — then the
        # writer commits its cross-resource rows before any
        # authoritative table read continues.
        original_proof(connection, bound_file, bound_identity)
        pinned.set()
        assert release.wait(timeout=_BARRIER_TIMEOUT), (
            "the concurrent writer never committed"
        )

    monkeypatch.setattr(
        store_module, "_prove_current_identity", hooked_proof
    )

    outcome: dict[str, object] = {}

    def read_current():
        try:
            outcome["snapshot"] = adapter.load(None)
        except BaseException as exc:  # noqa: BLE001 - collected below
            outcome["error"] = exc

    reader = threading.Thread(target=read_current)
    reader.start()
    assert pinned.wait(timeout=_BARRIER_TIMEOUT), "reader never pinned"
    repository.create(_candidate_identity("late"), occurred_at=NOW)
    store.job_repository().create(
        _scheduled_job("job-late", deadline_at=DEADLINE_B)
    )
    release.set()
    reader.join(timeout=_BARRIER_TIMEOUT)
    assert not reader.is_alive()
    assert "error" not in outcome

    before = outcome["snapshot"]
    assert {c.identity.candidate_id for c in before.candidates} == {native_id}
    assert {job.identity.job_id for job in before.jobs} == {"job-atomic"}
    assert before.receipts == ()

    after = adapter.load(None)
    assert after is not before
    assert {c.identity.candidate_id for c in after.candidates} == {
        native_id,
        "cand-late",
    }
    assert {job.identity.job_id for job in after.jobs} == {
        "job-atomic",
        "job-late",
    }
    assert after.receipts == ()
    store.close()


def test_threads_share_one_adapter_and_never_touch_the_supplied_connection(
    tmp_path,
):
    store = _open(tmp_path)
    store.repository().create(_candidate_identity("threads"), occurred_at=NOW)
    adapter = _adapter(store, clock=_FixedClock(NOW))
    first = adapter.load(None)
    assert first is not None

    store.conn = _Tripwire()
    errors: list[BaseException] = []
    start = threading.Barrier(4)

    def worker():
        try:
            start.wait(timeout=_BARRIER_TIMEOUT)
            for _ in range(25):
                current = adapter.load(None)
                assert current is not None
                assert current.snapshot_id == first.snapshot_id
                assert adapter.load(first.snapshot_id) is first
        except BaseException as exc:  # noqa: BLE001 - collected below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=_BARRIER_TIMEOUT)
        assert not thread.is_alive()
    assert errors == []


# -- 9. AST and runtime production isolation ---------------------------------------


_ALLOWED_READ_MODULE_IMPORTS = {
    "__future__",
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "json",
    "typing",
    "trader.agents.contracts",
    "trader.domain.candidate",
    "trader.domain.candidate_actions",
    "trader.jobs.errors",
    "trader.jobs.job",
    "trader.persistence",
}

_ALLOWED_STORE_MODULE_IMPORTS = {
    "__future__",
    "hashlib",
    "json",
    "os",
    "sqlite3",
    "threading",
    "collections",
    "collections.abc",
    "dataclasses",
    "datetime",
    "pathlib",
    "types",
    "typing",
    "trader.application.product_control_read",
    "trader.domain.candidate",
    "trader.domain.candidate_events",
    "trader.domain.transitions",
    "trader.jobs.job",
    "trader.persistence",
    "trader.persistence.agent_publication",
    "trader.persistence.agent_receipt",
    "trader.persistence.job_due_selection",
    "trader.persistence.job_events",
    "trader.persistence.job_repository",
    "trader.persistence.legacy_import",
    "trader.persistence.repository",
    "trader.persistence.schema",
}

_FORBIDDEN_IMPORT_ROOTS = (
    "prefect",
    "http",
    "httpx",
    "urllib",
    "socket",
    "subprocess",
    "trader.storage",
    "trader.cli",
    "trader.operations",
    "trader.operations_models",
    "trader.operations_storage",
    "trader.dashboard_server",
    "trader.dashboard_read",
    "trader.dashboard_models",
    "trader.strategy",
    "trader.risk",
    "trader.risk_v2",
    "trader.execution",
    "trader.auto_execution",
    "trader.automation",
    "trader.dbpaths",
)

#: The runtime half of the import prohibition, derived from the AST
#: roots above: the clean-interpreter probe asserts importing
#: ``trader.application`` loads none of these. The stdlib roots and
#: ``trader.dbpaths`` are excluded — an indirect dependency may
#: legitimately load the stdlib ones, and the reviewed 04A baseline
#: already loads ``trader.dbpaths`` transitively through
#: ``trader.persistence``, so its prohibition stays AST-direct against
#: this module only.
_FORBIDDEN_RUNTIME_MODULES = tuple(
    root
    for root in _FORBIDDEN_IMPORT_ROOTS
    if root
    not in ("http", "httpx", "urllib", "socket", "subprocess", "trader.dbpaths")
)


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_product_control_read_allowlist_is_unchanged():
    module_path = REPO_ROOT / "trader" / "application" / "product_control_read.py"
    imported = _imported_modules(module_path)
    assert imported <= _ALLOWED_READ_MODULE_IMPORTS, imported - (
        _ALLOWED_READ_MODULE_IMPORTS
    )
    source = module_path.read_text(encoding="utf-8")
    for banned_text in (
        "sqlite3",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "trader.db",
        "data/trader.db",
        "prefect",
    ):
        assert banned_text not in source, banned_text


def test_package_imports_exactly_the_declared_application_modules():
    package_imports = _imported_modules(
        REPO_ROOT / "trader" / "application" / "__init__.py"
    )
    # V3-04V3b1 added the additive sidecar-intent issuance module,
    # V3-04V3b2a the additive collect phase-effect proof module,
    # V3-04V3b2b the additive proof-gated collect completion module,
    # V3-04V3c2a the additive pure deterministic prepare assembler
    # module, V3-04V3c2b the additive prepare persistence application
    # module, V3-04V3c3a the additive validated prepare fact
    # producer module, V3-04V3c3b the additive read-only prepare
    # effect-proof module, V3-04V3c3c the additive proof-gated
    # prepare completion module, V3-04V3c4a the additive
    # spawn-intent issuance module, V3-04V3c4b1 the additive
    # one-unit spawn-attempt request module (plus its two additive
    # c4b1 persistence-contract imports), V3-04V3c4b3b the
    # additive terminal spawn-effect proof module over the existing
    # c4b2/c4b3a persistence contracts, V3-04V3c4c1 the additive
    # descriptor-scoped terminal-proof inventory module over the same
    # existing contracts, V3-04V3c4c2 the additive
    # inventory-gated spawn completion module over the same existing
    # contracts, V3-04V3d1 the additive prospective child-job
    # specification projection module over the same existing
    # contracts, V3-04V3d3b the additive pure child-binding
    # evidence codec module over the same existing contracts,
    # V3-04V3d3c1 the additive persisted child-binding structural
    # read composition module over the same existing contracts,
    # V3-04V3d3c2 the additive durable parent sequence-4 read-only
    # chain proof composition module over the same existing
    # contracts, and V3-04V3d3c4a the additive unified structural
    # read proof composition module over the same existing contracts,
    # and V3-04V3e1a the additive occurrence-scoped PREPARE/SPAWN
    # evidence audit composition module over the same existing
    # contracts,
    # and V3-04V3d4b1 the additive canonical child-input content
    # namespace and read-only resolver composition module, and
    # V3-04V3d4b2b1 the additive private child-input content root
    # initializer/verifier composition module over the one new
    # private root-store persistence seam, to the two
    # V3-04A/04B package modules.
    assert package_imports == {
        "trader.application.product_control_read",
        "trader.application.product_control_store",
        "trader.application.sidecar_collect_completion",
        "trader.application.sidecar_collect_effect_proof",
        "trader.application.sidecar_intent_issuance",
        "trader.application.sidecar_prepare_assembler",
        "trader.application.sidecar_prepare_completion",
        "trader.application.sidecar_prepare_effect_proof",
        "trader.application.sidecar_prepare_fact_producer",
        "trader.application.sidecar_prepare_persistence",
        "trader.application.sidecar_prepare_spawn_audit",
        "trader.application.sidecar_spawn_attempt_request",
        "trader.application.sidecar_spawn_completion",
        "trader.application.sidecar_spawn_effect_proof",
        "trader.application.sidecar_spawn_intent",
        "trader.application.sidecar_spawn_provider_outcome",
        "trader.application.sidecar_spawn_provider_reconciliation",
        "trader.application.sidecar_spawn_terminal_inventory",
        "trader.application.sidecar_child_job_spec",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_binding_structural_read",
        "trader.application.sidecar_child_chain_proof",
        "trader.application.sidecar_child_input_content",
        "trader.application.sidecar_child_input_content_root",
        "trader.application.sidecar_parent_sequence4_proof",
        "trader.application.sidecar_unified_structural_proof",
        "trader.persistence.sidecar_spawn_attempt_request",
        "trader.persistence.sidecar_spawn_provider_outcome",
        "trader.persistence.sidecar_spawn_provider_reconciliation",
    }
    source = (REPO_ROOT / "trader" / "application" / "__init__.py").read_text(
        encoding="utf-8"
    )
    assert "ProductControlStoreSnapshotAdapter" in source
    assert "PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA" in source


def test_store_module_imports_only_allowed_dependencies():
    module_path = (
        REPO_ROOT / "trader" / "application" / "product_control_store.py"
    )
    imported = _imported_modules(module_path)
    assert imported <= _ALLOWED_STORE_MODULE_IMPORTS, imported - (
        _ALLOWED_STORE_MODULE_IMPORTS
    )
    for name in imported:
        for forbidden in _FORBIDDEN_IMPORT_ROOTS:
            assert name != forbidden and not name.startswith(
                forbidden + "."
            ), name


def test_store_module_is_read_only_and_never_migrates():
    source = (
        REPO_ROOT / "trader" / "application" / "product_control_store.py"
    ).read_text(encoding="utf-8")
    for required in ("mode=ro", "PRAGMA query_only = ON"):
        assert required in source, required
    for banned in (
        "INSERT INTO",
        "UPDATE ",
        "DELETE FROM",
        "CREATE TABLE",
        "CREATE INDEX",
        "ALTER TABLE",
        "DROP TABLE",
        "BEGIN IMMEDIATE",
        "VACUUM",
        "journal_mode",
        "AUTO_POLYMARKET_DB_PATH",
        "live_db_path",
        "data/trader.db",
    ):
        assert banned not in source, banned


def test_no_production_module_imports_the_application_package():
    application_dir = REPO_ROOT / "trader" / "application"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        if application_dir in path.parents:
            continue
        source = path.read_text(encoding="utf-8")
        assert "trader.application" not in source, path


def test_importing_application_loads_no_forbidden_runtime_layer():
    probe = (
        "import json, sys\n"
        "import trader.application\n"
        "loaded = [m for m in "
        + repr(_FORBIDDEN_RUNTIME_MODULES)
        + " if m in sys.modules]\n"
        "present = [\n"
        "    m for m in (\n"
        "        'trader.application.product_control_read',\n"
        "        'trader.application.product_control_store',\n"
        "    ) if m in sys.modules\n"
        "]\n"
        "print(json.dumps({'loaded': loaded, 'present': present}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["loaded"] == []
    assert payload["present"] == [
        "trader.application.product_control_read",
        "trader.application.product_control_store",
    ]
