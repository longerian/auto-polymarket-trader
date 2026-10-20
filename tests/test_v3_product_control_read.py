"""V3-04A: Product Control read boundary
(trader/application/product_control_read.py).

Hermetic fake-only coverage for the Codex-approved V3-04A contract in
``docs/architecture/v3-04a-product-control-read-plan.md``, following its
acceptance matrix:

1. constructor strictness/immutability/UTC/uniqueness/linkage of the
   snapshot, requests, cursor, read models, and responses — exact types
   only (bool is never an int), tuples never lists, bounded nonblank
   ids, strict UTC captured_at, unique entity ids, the exact V1 contract
   version on every public response and read model (including every
   facade-emitted failure), no orphan publications and exact
   publication/receipt id-plus-fingerprint binding, the self-verifying
   candidate required action, the list-response next-cursor binding
   (version, resource, snapshot id, positive offset), commit/state and
   publication/activity linkages, the Optional-returning port Protocol
   annotation, and mutually exclusive success/failure response shapes;
2. deterministic filters and exact orderings — candidates
   ``(updated_at DESC, candidate_id ASC)``, jobs
   ``(deadline_at, scheduled_at, job_id)`` ascending, accepted activity
   ``(recorded_at DESC, receipt_id ASC)``, publications
   ``(prepared_at, publication_id)`` ascending;
3. bounded page size, page boundaries, final page, and empty page;
4. snapshot semantics — current load then continuation pinned to the
   exact same snapshot id even while the fake current truth advances,
   exact requested-id return, and None as requested-snapshot
   unavailability only;
5. typed fail-closed outcomes — unsupported contract version, invalid
   cursor (resource/version/filter/fingerprint mismatch), snapshot
   unavailable, source unavailable (typed, unexpected-exception, and
   None-current), source corrupt (typed exception, wrong return type,
   and requested/returned id mismatch — corrupt-present is never
   treated as absence, L-012 no fallback, no second port call), and
   not-found; public failures carry fixed text and never leak
   exception text or rejected values; ``BaseException`` propagates;
6. exactly one port invocation per facade operation;
7. exhaustive CandidateState required-action parity through the
   authoritative ``project_candidate_required_action`` projector;
8. job field fidelity across every status shape plus explicit absence
   of ``claim_token``/``idempotency_key`` from fields, ``repr``, and
   ``asdict``;
9. accepted AgentResult provenance/output/fallback/safe-error
   fidelity, publication join/order/state fidelity, and explicit
   omission of idempotency keys, nonce, resolved-root/device/inode
   identity, and marker/snapshot/source paths;
10. dependency/import guards — only the allowed pure contract imports
    (no sqlite3/store/repository/CLI/dashboard/operations/HTTP/
    Prefect/strategy/risk/execution), no production module importing
    the new package, and no live-database contact.

All port doubles are in-memory fakes; no real store, SQLite file,
``data/trader.db`` path, or filesystem authority is ever opened.
"""

import ast
import dataclasses
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import get_type_hints

import pytest

from trader.agents.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    Usage,
    ValidationState,
)
from trader.application import (
    PRODUCT_CONTROL_DEFAULT_PAGE_SIZE,
    PRODUCT_CONTROL_MAX_PAGE_SIZE,
    PRODUCT_CONTROL_READ_CONTRACT_VERSION,
    AcceptedAgentActivityRead,
    AgentPublicationRead,
    CandidateRead,
    GetAgentActivityRequest,
    GetAgentActivityResponse,
    GetCandidateRequest,
    GetCandidateResponse,
    GetJobRequest,
    GetJobResponse,
    JobRead,
    ListAgentActivityRequest,
    ListAgentActivityResponse,
    ListCandidatesRequest,
    ListCandidatesResponse,
    ListJobsRequest,
    ListJobsResponse,
    ProductControlCursor,
    ProductControlFailure,
    ProductControlFailureCode,
    ProductControlReadFacade,
    ProductControlReadPort,
    ProductControlResource,
    ProductControlSnapshot,
    ProductControlSourceCorrupt,
    ProductControlSourceUnavailable,
)
from trader.domain.candidate import (
    Candidate,
    CandidateIdentity,
    CandidateState,
    TerminalReason,
)
from trader.domain.candidate_actions import (
    CANDIDATE_REQUIRED_ACTIONS,
    CandidateRequiredAction,
    project_candidate_required_action,
)
from trader.jobs.errors import (
    ErrorClass,
    ErrorClassification,
    ErrorScope,
)
from trader.jobs.job import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.persistence import (
    AgentAcceptanceReceipt,
    AgentPublicationRecord,
    AgentPublicationState,
)
from trader.persistence.agent_publication import (
    AgentPublicationBoundSource,
    AgentPublicationCommit,
    AgentPublicationIntent,
    AgentPublicationSourceBinding,
    build_publication_intent,
    derive_agent_publication_id,
    derive_publication_target_identity,
    derive_publication_temp_paths,
    publication_intent_semantic_fingerprint,
)
from trader.persistence.agent_receipt import (
    agent_acceptance_semantic_fingerprint,
    derive_agent_acceptance_receipt_id,
)

NOW = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)
TASK_CREATED = datetime(2026, 9, 16, 10, 0, tzinfo=UTC)
JOB_SHA = "7" * 64
SHA_A = "a" * 64

REPO_ROOT = Path(__file__).resolve().parents[1]


# -- fixture builders ---------------------------------------------------------


def _candidate(
    *,
    candidate_id: str,
    state: CandidateState,
    updated_at: datetime,
    workflow_id: str = "workflow-1",
    market_id: str = "market-1",
) -> Candidate:
    terminal_reason = None
    if state in {
        CandidateState.NO_TRADE,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
    }:
        terminal_reason = TerminalReason("representative_terminal")
    strategy_id = None
    if state in {
        CandidateState.TRADE_ELIGIBLE,
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
        CandidateState.SETTLED,
    }:
        strategy_id = "strategy-1"
    approval_fingerprint = None
    if state in {
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
        CandidateState.SETTLED,
    }:
        approval_fingerprint = SHA_A
    return Candidate(
        identity=CandidateIdentity(
            candidate_id=candidate_id,
            workflow_id=workflow_id,
            candidate_key=f"key-{candidate_id}",
            market_id=market_id,
            event_id="event-1",
        ),
        state=state,
        version=3,
        created_at=NOW - timedelta(hours=1),
        updated_at=updated_at,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
    )


def _ordered_candidates() -> tuple[Candidate, ...]:
    """Candidates exercising ``updated_at`` desc with an id-asc tie."""

    return (
        _candidate(
            candidate_id="cand-old",
            state=CandidateState.DISCOVERED,
            updated_at=NOW,
        ),
        _candidate(
            candidate_id="cand-b",
            state=CandidateState.T24_FINALIZED,
            updated_at=NOW + timedelta(minutes=10),
        ),
        _candidate(
            candidate_id="cand-a",
            state=CandidateState.TRADE_ELIGIBLE,
            updated_at=NOW + timedelta(minutes=10),
        ),
        _candidate(
            candidate_id="cand-mid",
            state=CandidateState.NO_TRADE,
            updated_at=NOW + timedelta(minutes=5),
        ),
    )


def _job(
    *,
    job_id: str,
    status: JobStatus,
    scheduled_at: datetime,
    deadline_at: datetime,
    job_type: str = "t2_research",
    subject_type: JobSubjectType = JobSubjectType.CANDIDATE,
    subject_id: str | None = None,
    created_at: datetime | None = None,
    attempt_count: int = 0,
    lease_owner: str | None = None,
    claim_token: str | None = None,
    lease_until: datetime | None = None,
    output: bool = False,
    error: ErrorClassification | None = None,
    runtime_ref: str | None = None,
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
) -> DomainJob:
    created = created_at or (scheduled_at - timedelta(minutes=30))
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=job_type,
            subject_type=subject_type,
            subject_id=subject_id or f"candidate-{job_id}",
            idempotency_key=f"job-idem-secret-{job_id}",
        ),
        status=status,
        scheduled_at=scheduled_at,
        deadline_at=deadline_at,
        attempt_count=attempt_count,
        max_attempts=3,
        input_ref=f"runs/run-1/jobs/{job_id}.json",
        input_hash=JOB_SHA,
        created_at=created,
        lease_owner=lease_owner,
        claim_token=claim_token,
        lease_until=lease_until,
        output_ref="runs/run-1/out.json" if output else None,
        output_hash=JOB_SHA if output else None,
        error_classification=error,
        runtime_ref=runtime_ref,
        started_at=started_at,
        completed_at=completed_at,
    )


def _ordered_jobs() -> tuple[DomainJob, ...]:
    """Jobs exercising deadline, then scheduled, then id ordering."""

    d1 = NOW + timedelta(hours=1)
    d2 = NOW + timedelta(hours=2)
    return (
        _job(
            job_id="job-a",
            status=JobStatus.SCHEDULED,
            scheduled_at=d1,
            deadline_at=d2,
        ),
        _job(
            job_id="job-b",
            status=JobStatus.SCHEDULED,
            scheduled_at=NOW + timedelta(minutes=20),
            deadline_at=d1,
        ),
        _job(
            job_id="job-d",
            status=JobStatus.SCHEDULED,
            scheduled_at=NOW + timedelta(minutes=10),
            deadline_at=d1,
        ),
        _job(
            job_id="job-c",
            status=JobStatus.SCHEDULED,
            scheduled_at=NOW + timedelta(minutes=10),
            deadline_at=d1,
        ),
    )


def _job_status_shapes() -> tuple[DomainJob, ...]:
    scheduled_at = NOW - timedelta(minutes=10)
    deadline = NOW + timedelta(hours=1)
    lease_until = NOW + timedelta(minutes=5)
    return (
        _job(
            job_id="job-scheduled",
            status=JobStatus.SCHEDULED,
            scheduled_at=scheduled_at,
            deadline_at=deadline,
        ),
        _job(
            job_id="job-claimed",
            status=JobStatus.CLAIMED,
            scheduled_at=scheduled_at,
            deadline_at=deadline,
            attempt_count=1,
            lease_owner="worker-1",
            claim_token="claim-secret-token-xyz",
            lease_until=lease_until,
        ),
        _job(
            job_id="job-running",
            status=JobStatus.RUNNING,
            scheduled_at=scheduled_at,
            deadline_at=deadline,
            attempt_count=1,
            lease_owner="worker-1",
            claim_token="claim-secret-token-xyz",
            lease_until=lease_until,
            runtime_ref="prefect:run-42",
            started_at=NOW - timedelta(minutes=2),
        ),
        _job(
            job_id="job-completed",
            status=JobStatus.COMPLETED,
            scheduled_at=scheduled_at,
            deadline_at=deadline,
            attempt_count=2,
            output=True,
            runtime_ref="prefect:run-43",
            started_at=NOW - timedelta(minutes=30),
            completed_at=NOW - timedelta(minutes=3),
        ),
        _job(
            job_id="job-failed",
            status=JobStatus.FAILED,
            scheduled_at=scheduled_at,
            deadline_at=deadline,
            attempt_count=3,
            error=ErrorClassification(
                error_class=ErrorClass.DETERMINISTIC,
                error_scope=ErrorScope.TASK,
            ),
            started_at=NOW - timedelta(minutes=30),
            completed_at=NOW - timedelta(minutes=3),
        ),
        _job(
            job_id="job-expired",
            status=JobStatus.EXPIRED,
            scheduled_at=scheduled_at,
            deadline_at=deadline,
            attempt_count=1,
            error=ErrorClassification(
                error_class=ErrorClass.DEADLINE_EXPIRED,
                error_scope=ErrorScope.OCCURRENCE,
            ),
            started_at=NOW - timedelta(minutes=30),
            completed_at=NOW - timedelta(minutes=3),
        ),
    )


def _task(
    *,
    task_id: str = "task-1",
    task_type: str = "research_t24",
    subject_id: str = "cand-a",
) -> AgentTask:
    return AgentTask(
        contract_version=AGENT_CONTRACT_VERSION,
        identity=TaskIdentity(
            task_id=task_id, task_type=task_type, subject_id=subject_id
        ),
        model_request=ModelRequest(
            primary=ModelIdentity(provider="openclaw", model="glm-4.7"),
            fallbacks=(
                ModelIdentity(provider="openclaw", model="glm-4.7-flash"),
            ),
        ),
        input_refs=(ArtifactRef(ref="urn:agent:input-1", sha256="1" * 64),),
        created_at=TASK_CREATED,
        decision_cutoff=TASK_CREATED + timedelta(minutes=30),
        deadline=TASK_CREATED + timedelta(hours=2),
        tool_policy=ToolPolicy(
            capabilities=(ToolCapability.WEB_SEARCH, ToolCapability.READ_INPUT)
        ),
        output_schema=SchemaIdentity(
            name="research-brief", version=1, sha256="2" * 64
        ),
        expected_provenance=ExpectedProvenance(
            invocation_id=f"inv-{task_id}",
            prompt=ArtifactRef(ref="urn:agent:prompt", sha256="3" * 64),
            code_revision="4" * 40,
        ),
    )


def _completed_result(
    task,
    *,
    fallback: bool = False,
):
    started = task.created_at + timedelta(minutes=5)
    finished = started + timedelta(minutes=10)
    if fallback:
        fallback_evidence = FallbackEvidence(
            layer=FallbackLayer.NATIVE_PROVIDER,
            reason=FallbackReason.TIMEOUT,
            proof=ArtifactRef(ref="urn:agent:fallback-proof", sha256="8" * 64),
        )
        effective = task.model_request.fallbacks[0]
    else:
        fallback_evidence = FallbackEvidence(layer=FallbackLayer.NONE)
        effective = task.model_request.primary
    return AgentResult(
        contract_version=AGENT_CONTRACT_VERSION,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=started,
        finished_at=finished,
        validation_state=ValidationState.UNVALIDATED,
        errors=(),
        fallback_evidence=fallback_evidence,
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=task.model_request.primary,
            effective=effective,
            execution=ArtifactRef(ref="urn:agent:execution", sha256="5" * 64),
        ),
        outputs=(
            OutputArtifact(
                schema=task.output_schema,
                artifact=ArtifactRef(
                    ref="urn:agent:output-1", sha256="6" * 64
                ),
            ),
        ),
        usage=Usage(input_tokens=100, output_tokens=200),
    )


def _receipt(
    *,
    task_id: str = "task-1",
    task_type: str = "research_t24",
    subject_id: str = "cand-a",
    key: str = "acceptance-secret-key-xyz",
    recorded_at: datetime,
    fallback: bool = False,
) -> AgentAcceptanceReceipt:
    task = _task(task_id=task_id, task_type=task_type, subject_id=subject_id)
    result = _completed_result(task, fallback=fallback)
    checked_at = result.finished_at + timedelta(seconds=1)
    fingerprint = agent_acceptance_semantic_fingerprint(
        task, result, checked_at
    )
    return AgentAcceptanceReceipt(
        receipt_schema_version=1,
        receipt_id=derive_agent_acceptance_receipt_id(key, fingerprint),
        idempotency_key=key,
        semantic_fingerprint=fingerprint,
        task=task,
        result=result,
        output_schema=task.output_schema,
        outputs=tuple(output.artifact for output in result.outputs),
        checked_at=checked_at,
        recorded_at=recorded_at,
    )


def _publication(
    receipt: AgentAcceptanceReceipt,
    *,
    key: str,
    target: str,
    prepared_at: datetime,
    committed_at: datetime | None = None,
) -> AgentPublicationRecord:
    intent = build_publication_intent(
        idempotency_key=key,
        receipt=receipt,
        sources=tuple(
            AgentPublicationSourceBinding(
                output_ref=output.ref,
                source_path=f"staging/secret-source-{key}.json",
            )
            for output in receipt.outputs
        ),
        selected_output_ref=receipt.outputs[0].ref,
        root_identity="c:/isolated/secret-root-xyz",
        resolved_root="C:/isolated/secret-root-xyz",
        root_device=1001,
        root_inode=2002,
        target_path=target,
        nonce="abcdef0123456789abcdef0123456789",
        prepared_at=prepared_at,
    )
    commit = None
    state = AgentPublicationState.PREPARED
    if committed_at is not None:
        state = AgentPublicationState.COMMITTED
        commit = AgentPublicationCommit(
            commit_schema_version=1,
            publication_id=intent.publication_id,
            intent_fingerprint=intent.semantic_fingerprint,
            receipt_id=intent.receipt_id,
            receipt_fingerprint=intent.receipt_fingerprint,
            selected_output_ref=intent.selected_output_ref,
            selected_output_sha256=intent.selected_output_sha256,
            root_identity=intent.root_identity,
            target_identity=derive_publication_target_identity(
                intent.root_identity, intent.target_path
            ),
            target_bytes=2048,
            target_device=3003,
            target_inode=4004,
            committed_at=committed_at,
        )
    return AgentPublicationRecord(
        publication_id=intent.publication_id,
        state=state,
        intent=intent,
        commit=commit,
    )


def _snapshot(
    *,
    snapshot_id: str = "snap-1",
    captured_at: datetime = NOW,
    candidates=(),
    jobs=(),
    receipts=(),
    publications=(),
) -> ProductControlSnapshot:
    return ProductControlSnapshot(
        snapshot_id=snapshot_id,
        captured_at=captured_at,
        candidates=candidates,
        jobs=jobs,
        receipts=receipts,
        publications=publications,
    )


class FakePort:
    """In-memory port double recording every requested snapshot id."""

    def __init__(self, *snapshots: ProductControlSnapshot):
        self._snapshots = {
            snapshot.snapshot_id: snapshot for snapshot in snapshots
        }
        self._current = snapshots[0].snapshot_id if snapshots else None
        self.calls: list[str | None] = []

    def add(self, snapshot: ProductControlSnapshot) -> None:
        self._snapshots[snapshot.snapshot_id] = snapshot

    def set_current(self, snapshot_id: str) -> None:
        self._current = snapshot_id

    def load(self, snapshot_id: str | None) -> ProductControlSnapshot | None:
        self.calls.append(snapshot_id)
        if snapshot_id is None:
            if self._current is None:
                raise ProductControlSourceUnavailable()
            return self._snapshots[self._current]
        return self._snapshots.get(snapshot_id)


class RaisingPort:
    """Port double raising one fixed error on every load."""

    def __init__(self, error: BaseException):
        self._error = error
        self.calls: list[str | None] = []

    def load(self, snapshot_id: str | None) -> ProductControlSnapshot:
        self.calls.append(snapshot_id)
        raise self._error


class FixedValuePort:
    """Port double returning one fixed value on every load."""

    def __init__(self, value: object):
        self._value = value
        self.calls: list[str | None] = []

    def load(self, snapshot_id: str | None) -> object:
        self.calls.append(snapshot_id)
        return self._value


# -- snapshot contract --------------------------------------------------------


def test_snapshot_accepts_exact_values_and_is_immutable():
    candidates = _ordered_candidates()
    jobs = _job_status_shapes()
    snapshot = _snapshot(candidates=candidates, jobs=jobs)

    assert snapshot.snapshot_id == "snap-1"
    assert snapshot.captured_at == NOW
    assert snapshot.candidates == candidates
    assert snapshot.jobs == jobs
    assert snapshot.receipts == ()
    assert snapshot.publications == ()

    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.snapshot_id = "snap-2"
    with pytest.raises((AttributeError, TypeError)):
        snapshot.extra = "forbidden"


def test_snapshot_rejects_inexact_collections_and_items():
    candidates = _ordered_candidates()
    with pytest.raises(ValueError, match="candidates must be a tuple"):
        _snapshot(candidates=list(candidates))
    with pytest.raises(ValueError, match="candidates items must be"):
        _snapshot(candidates=(candidates[0], "not-a-candidate"))
    with pytest.raises(ValueError, match="jobs items must be"):
        _snapshot(jobs=(object(),))
    with pytest.raises(ValueError, match="receipts items must be"):
        _snapshot(receipts=(object(),))
    with pytest.raises(ValueError, match="publications items must be"):
        _snapshot(publications=(object(),))


def test_snapshot_requires_unique_entity_ids():
    first = _ordered_candidates()[0]
    duplicate = _candidate(
        candidate_id=first.identity.candidate_id,
        state=CandidateState.DISCOVERED,
        updated_at=NOW,
    )
    with pytest.raises(ValueError, match="candidates must not repeat"):
        _snapshot(candidates=(first, duplicate))
    assert duplicate.identity == first.identity

    job = _job_status_shapes()[0]
    same_id_job = _job(
        job_id=job.identity.job_id,
        status=JobStatus.SCHEDULED,
        scheduled_at=job.scheduled_at,
        deadline_at=job.deadline_at,
    )
    with pytest.raises(ValueError, match="jobs must not repeat"):
        _snapshot(jobs=(job, same_id_job))

    receipt = _receipt(recorded_at=NOW)
    with pytest.raises(ValueError, match="receipts must not repeat"):
        _snapshot(receipts=(receipt, receipt))

    publication = _publication(
        receipt, key="pub-secret-key-xyz-1", target="published/a.json",
        prepared_at=NOW,
    )
    with pytest.raises(ValueError, match="publications must not repeat"):
        _snapshot(
            receipts=(receipt,), publications=(publication, publication)
        )


def test_snapshot_rejects_orphan_publications():
    bound = _receipt(task_id="task-bound", recorded_at=NOW)
    other = _receipt(task_id="task-other", recorded_at=NOW)
    publication = _publication(
        bound, key="pub-secret-key-xyz-1", target="published/a.json",
        prepared_at=NOW,
    )
    with pytest.raises(ValueError, match="publications must bind a receipt"):
        _snapshot(receipts=(other,), publications=(publication,))
    joined = _snapshot(receipts=(bound,), publications=(publication,))
    assert joined.publications == (publication,)


def test_snapshot_requires_bounded_nonblank_id_and_strict_utc_capture():
    for bad_id in ("", "   ", "snap 1", "x" * 129, 7, None):
        with pytest.raises(ValueError, match="snapshot_id"):
            _snapshot(snapshot_id=bad_id)
    assert len(_snapshot(snapshot_id="x" * 128).snapshot_id) == 128

    for bad_time in (
        datetime(2026, 9, 16, 12, 0),
        datetime(2026, 9, 16, 12, 0, tzinfo=timezone(timedelta(hours=2))),
        "2026-09-16T12:00:00Z",
    ):
        with pytest.raises(ValueError, match="captured_at"):
            _snapshot(captured_at=bad_time)
    assert _snapshot(
        captured_at=datetime(2026, 9, 16, 12, 0, tzinfo=UTC)
    ).captured_at.utcoffset() == timedelta(0)


# -- request and cursor contracts ----------------------------------------------


def test_page_size_is_bounded_and_exact():
    for bad in (0, -1, 201, True, 1.5, "50", None):
        with pytest.raises(ValueError, match="page_size"):
            ListCandidatesRequest(contract_version=1, page_size=bad)
    assert (
        ListCandidatesRequest(contract_version=1).page_size
        == PRODUCT_CONTROL_DEFAULT_PAGE_SIZE
    )
    assert PRODUCT_CONTROL_DEFAULT_PAGE_SIZE == 50
    assert PRODUCT_CONTROL_MAX_PAGE_SIZE == 200
    assert ListCandidatesRequest(contract_version=1, page_size=200).page_size == 200
    assert ListCandidatesRequest(contract_version=1, page_size=1).page_size == 1


def test_request_filters_are_strict():
    with pytest.raises(ValueError, match="states"):
        ListCandidatesRequest(
            contract_version=1, states=("discovered",)
        )
    with pytest.raises(ValueError, match="states"):
        ListCandidatesRequest(
            contract_version=1,
            states=(CandidateState.DISCOVERED, CandidateState.DISCOVERED),
        )
    with pytest.raises(ValueError, match="states"):
        ListCandidatesRequest(contract_version=1, states=())
    for bad_text in ("", "   ", 5, "x" * 257):
        with pytest.raises(ValueError, match="workflow_id"):
            ListCandidatesRequest(contract_version=1, workflow_id=bad_text)
        with pytest.raises(ValueError, match="market_id"):
            ListCandidatesRequest(contract_version=1, market_id=bad_text)
    with pytest.raises(ValueError, match="statuses"):
        ListJobsRequest(contract_version=1, statuses=("scheduled",))
    with pytest.raises(ValueError, match="statuses"):
        ListJobsRequest(
            contract_version=1,
            statuses=(JobStatus.SCHEDULED, JobStatus.SCHEDULED),
        )
    with pytest.raises(ValueError, match="subject_type"):
        ListJobsRequest(contract_version=1, subject_type="candidate")
    for bad_text in ("", "   ", 5, "y" * 257):
        with pytest.raises(ValueError, match="job_type"):
            ListJobsRequest(contract_version=1, job_type=bad_text)
        with pytest.raises(ValueError, match="subject_id"):
            ListJobsRequest(contract_version=1, subject_id=bad_text)
        with pytest.raises(ValueError, match="task_type"):
            ListAgentActivityRequest(contract_version=1, task_type=bad_text)
    with pytest.raises(ValueError, match="cursor"):
        ListCandidatesRequest(contract_version=1, cursor="opaque")
    for bad_version in (True, "1", 1.0, None):
        with pytest.raises(ValueError, match="contract_version"):
            ListCandidatesRequest(contract_version=bad_version)
    assert ListCandidatesRequest(contract_version=2).contract_version == 2


def test_get_requests_validate_ids_and_pins():
    for request_type, field in (
        (GetCandidateRequest, "candidate_id"),
        (GetJobRequest, "job_id"),
        (GetAgentActivityRequest, "receipt_id"),
    ):
        for bad in ("", "   ", 9, "z" * 257):
            with pytest.raises(ValueError, match=field):
                request_type(contract_version=1, **{field: bad})
        for bad_pin in ("", "snap 1", "w" * 129):
            with pytest.raises(ValueError, match="snapshot_id"):
                request_type(
                    contract_version=1,
                    **{field: "cand-a"},
                    snapshot_id=bad_pin,
                )
        pinned = request_type(
            contract_version=1, **{field: "cand-a"}, snapshot_id="snap-1"
        )
        assert pinned.snapshot_id == "snap-1"


def test_cursor_contract_is_strict():
    valid = dict(
        contract_version=1,
        resource=ProductControlResource.CANDIDATES,
        snapshot_id="snap-1",
        next_offset=0,
        query_fingerprint="0" * 64,
    )
    assert ProductControlCursor(**valid).next_offset == 0
    for field, bad in (
        ("contract_version", True),
        ("contract_version", "1"),
        ("resource", "candidates"),
        ("snapshot_id", ""),
        ("snapshot_id", "snap 1"),
        ("snapshot_id", "z" * 129),
        ("next_offset", -1),
        ("next_offset", True),
        ("next_offset", 1.0),
        ("query_fingerprint", "X" * 64),
        ("query_fingerprint", "0" * 63),
    ):
        with pytest.raises(ValueError, match=field):
            ProductControlCursor(**{**valid, field: bad})


def test_response_shapes_are_mutually_exclusive():
    failure = ProductControlFailure(ProductControlFailureCode.SOURCE_CORRUPT)
    ok = dict(
        contract_version=1,
        snapshot_id="snap-1",
        captured_at=NOW,
        items=(),
        next_cursor=None,
    )
    assert (
        ListCandidatesResponse(contract_version=1, failure=failure).failure
        is failure
    )
    assert ListCandidatesResponse(**ok).failure is None
    with pytest.raises(ValueError, match="snapshot_id"):
        ListCandidatesResponse(contract_version=1, items=())
    with pytest.raises(ValueError, match="captured_at"):
        ListCandidatesResponse(
            contract_version=1, snapshot_id="snap-1", items=()
        )
    with pytest.raises(ValueError, match="failure responses carry"):
        ListCandidatesResponse(
            contract_version=1, failure=failure, snapshot_id="snap-1"
        )
    with pytest.raises(ValueError, match="failure must be"):
        ListCandidatesResponse(contract_version=1, failure="corrupt")
    with pytest.raises(ValueError, match="requires exactly one"):
        GetCandidateResponse(contract_version=1)
    assert (
        GetCandidateResponse(contract_version=1, failure=failure).candidate
        is None
    )
    with pytest.raises(ValueError, match="failure responses carry"):
        GetCandidateResponse(
            contract_version=1,
            failure=failure,
            candidate=CandidateRead(
                contract_version=1,
                candidate=_candidate(
                    candidate_id="cand-a",
                    state=CandidateState.DISCOVERED,
                    updated_at=NOW,
                ),
                required_action=CANDIDATE_REQUIRED_ACTIONS[
                    CandidateState.DISCOVERED
                ],
            ),
        )
    with pytest.raises(ValueError, match="code must be"):
        ProductControlFailure("corrupt")


def test_failure_message_is_fixed_text_per_code():
    messages = {
        code: ProductControlFailure(code).message
        for code in ProductControlFailureCode
    }
    assert len(set(messages.values())) == len(messages)
    assert all(message for message in messages.values())


def test_facade_requires_explicit_port():
    with pytest.raises(TypeError, match="port"):
        ProductControlReadFacade(None)
    with pytest.raises(TypeError, match="port"):
        ProductControlReadFacade(object())
    assert ProductControlReadFacade(FakePort()) is not None


# -- candidate list ordering, filters, pagination ------------------------------


def test_candidate_list_order_and_filters():
    port = FakePort(_snapshot(candidates=_ordered_candidates()))
    facade = ProductControlReadFacade(port)

    response = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=10)
    )
    assert response.failure is None
    assert [item.candidate.identity.candidate_id for item in response.items] == [
        "cand-a",
        "cand-b",
        "cand-mid",
        "cand-old",
    ]

    state_filter = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            states=(CandidateState.DISCOVERED, CandidateState.NO_TRADE),
        )
    )
    assert [item.candidate.identity.candidate_id for item in state_filter.items] == [
        "cand-mid",
        "cand-old",
    ]

    workflow = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, workflow_id="workflow-9")
    )
    assert workflow.items == ()
    assert workflow.failure is None

    market = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, market_id="market-1")
    )
    assert len(market.items) == 4

    combined = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            states=(CandidateState.TRADE_ELIGIBLE,),
            workflow_id="workflow-1",
            market_id="market-1",
        )
    )
    assert [
        item.candidate.identity.candidate_id for item in combined.items
    ] == ["cand-a"]


def test_candidate_pagination_boundaries_and_empty_page():
    paged = tuple(
        _candidate(
            candidate_id=f"cand-page-{index}",
            state=CandidateState.DISCOVERED,
            updated_at=NOW + timedelta(minutes=index),
        )
        for index in range(5)
    )
    port = FakePort(_snapshot(candidates=paged))
    facade = ProductControlReadFacade(port)

    first = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=2)
    )
    assert first.snapshot_id == "snap-1"
    assert first.captured_at == NOW
    assert [item.candidate.identity.candidate_id for item in first.items] == [
        "cand-page-4",
        "cand-page-3",
    ]
    assert first.next_cursor is not None
    assert first.next_cursor.next_offset == 2
    assert first.next_cursor.snapshot_id == "snap-1"
    assert first.next_cursor.resource is ProductControlResource.CANDIDATES

    second = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=2, cursor=first.next_cursor)
    )
    assert [item.candidate.identity.candidate_id for item in second.items] == [
        "cand-page-2",
        "cand-page-1",
    ]
    assert second.next_cursor is not None
    assert second.next_cursor.next_offset == 4

    final = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1, page_size=2, cursor=second.next_cursor
        )
    )
    assert [item.candidate.identity.candidate_id for item in final.items] == [
        "cand-page-0"
    ]
    assert final.next_cursor is None

    empty = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            page_size=2,
            cursor=ProductControlCursor(
                contract_version=1,
                resource=ProductControlResource.CANDIDATES,
                snapshot_id="snap-1",
                next_offset=100,
                query_fingerprint=first.next_cursor.query_fingerprint,
            ),
        )
    )
    assert empty.failure is None
    assert empty.items == ()
    assert empty.next_cursor is None
    assert empty.snapshot_id == "snap-1"

    resized = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            page_size=3,
            cursor=ProductControlCursor(
                contract_version=1,
                resource=ProductControlResource.CANDIDATES,
                snapshot_id="snap-1",
                next_offset=2,
                query_fingerprint=first.next_cursor.query_fingerprint,
            ),
        )
    )
    assert [item.candidate.identity.candidate_id for item in resized.items] == [
        "cand-page-2",
        "cand-page-1",
        "cand-page-0",
    ]


def test_current_then_continuation_pins_same_snapshot_while_truth_advances():
    old = _snapshot(
        snapshot_id="snap-1",
        captured_at=NOW,
        candidates=_ordered_candidates(),
    )
    advanced = _snapshot(
        snapshot_id="snap-2",
        captured_at=NOW + timedelta(minutes=5),
        candidates=(
            _candidate(
                candidate_id="cand-new",
                state=CandidateState.DISCOVERED,
                updated_at=NOW + timedelta(minutes=30),
            ),
        ),
    )
    port = FakePort(old)
    facade = ProductControlReadFacade(port)

    first = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=2)
    )
    assert first.snapshot_id == "snap-1"

    port.add(advanced)
    port.set_current("snap-2")

    continuation = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1, page_size=2, cursor=first.next_cursor
        )
    )
    assert port.calls[-1] == "snap-1"
    assert continuation.snapshot_id == "snap-1"
    assert [item.candidate.identity.candidate_id for item in continuation.items] == [
        "cand-mid",
        "cand-old",
    ]

    fresh = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=10)
    )
    assert fresh.snapshot_id == "snap-2"
    assert [
        item.candidate.identity.candidate_id for item in fresh.items
    ] == ["cand-new"]


def test_get_candidate_pins_requested_snapshot():
    receipt_snapshot = _snapshot(
        snapshot_id="snap-1",
        candidates=(
            _candidate(
                candidate_id="cand-a",
                state=CandidateState.DISCOVERED,
                updated_at=NOW,
            ),
        ),
    )
    port = FakePort(receipt_snapshot)
    facade = ProductControlReadFacade(port)

    pinned = facade.get_candidate(
        GetCandidateRequest(
            contract_version=1, candidate_id="cand-a", snapshot_id="snap-1"
        )
    )
    assert port.calls == ["snap-1"]
    assert pinned.candidate is not None
    assert pinned.candidate.candidate.identity.candidate_id == "cand-a"

    missing_snapshot = facade.get_candidate(
        GetCandidateRequest(
            contract_version=1, candidate_id="cand-a", snapshot_id="snap-gone"
        )
    )
    assert port.calls[-1] == "snap-gone"
    assert (
        missing_snapshot.failure.code
        is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
    )
    assert missing_snapshot.candidate is None


# -- candidate required-action parity ------------------------------------------


def test_candidate_action_parity_across_every_state():
    candidates = tuple(
        _candidate(
            candidate_id=f"cand-{state.value}",
            state=state,
            updated_at=NOW + timedelta(minutes=len(state.value)),
        )
        for state in CandidateState
    )
    port = FakePort(_snapshot(candidates=candidates))
    facade = ProductControlReadFacade(port)

    response = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=200)
    )
    assert response.failure is None
    assert len(response.items) == len(CandidateState)
    for item in response.items:
        assert item.required_action is project_candidate_required_action(
            item.candidate
        )
        assert item.required_action is CANDIDATE_REQUIRED_ACTIONS[
            item.candidate.state
        ]
    by_state = {
        item.candidate.state: item.required_action for item in response.items
    }
    assert set(by_state) == set(CandidateState)
    approving = [
        state
        for state, action in by_state.items()
        if action.value == "approve_trade"
    ]
    assert approving == [CandidateState.TRADE_ELIGIBLE]
    assert by_state[CandidateState.NO_TRADE].value == "none"
    assert by_state[CandidateState.REMOTE_UNKNOWN].value == "investigate"


# -- job ordering, filters, fidelity, redaction --------------------------------


def test_job_list_order_and_filters():
    port = FakePort(_snapshot(jobs=_ordered_jobs()))
    facade = ProductControlReadFacade(port)

    response = facade.list_jobs(
        ListJobsRequest(contract_version=1, page_size=10)
    )
    assert response.failure is None
    assert [item.job_id for item in response.items] == [
        "job-c",
        "job-d",
        "job-b",
        "job-a",
    ]

    status_filter = facade.list_jobs(
        ListJobsRequest(
            contract_version=1,
            statuses=(JobStatus.SCHEDULED, JobStatus.RUNNING),
            job_type="t2_research",
        )
    )
    assert [item.job_id for item in status_filter.items] == [
        "job-c",
        "job-d",
        "job-b",
        "job-a",
    ]

    mismatched = facade.list_jobs(
        ListJobsRequest(contract_version=1, job_type="base_scan")
    )
    assert mismatched.items == ()
    assert mismatched.failure is None

    occurrence = facade.list_jobs(
        ListJobsRequest(
            contract_version=1, subject_type=JobSubjectType.OCCURRENCE
        )
    )
    assert occurrence.items == ()

    subject = facade.list_jobs(
        ListJobsRequest(contract_version=1, subject_id="candidate-job-a")
    )
    assert [item.job_id for item in subject.items] == ["job-a"]


def test_job_read_field_fidelity_across_status_shapes():
    for job in _job_status_shapes():
        read = JobRead.from_job(job)
        assert read.job_id == job.identity.job_id
        assert read.job_type == job.identity.job_type
        assert read.subject_type is job.identity.subject_type
        assert read.subject_id == job.identity.subject_id
        assert read.status is job.status
        assert read.scheduled_at == job.scheduled_at
        assert read.deadline_at == job.deadline_at
        assert read.attempt_count == job.attempt_count
        assert read.max_attempts == job.max_attempts
        assert read.input_ref == job.input_ref
        assert read.input_hash == job.input_hash
        assert read.output_ref == job.output_ref
        assert read.output_hash == job.output_hash
        assert read.lease_owner == job.lease_owner
        assert read.lease_until == job.lease_until
        assert read.error_classification == job.error_classification
        assert read.runtime_ref == job.runtime_ref
        assert read.created_at == job.created_at
        assert read.started_at == job.started_at
        assert read.completed_at == job.completed_at
        assert read == JobRead.from_job(job)

    port = FakePort(_snapshot(jobs=_job_status_shapes()))
    response = ProductControlReadFacade(port).list_jobs(
        ListJobsRequest(contract_version=1, page_size=10)
    )
    assert [item.status for item in response.items] == [
        JobStatus.CLAIMED,
        JobStatus.COMPLETED,
        JobStatus.EXPIRED,
        JobStatus.FAILED,
        JobStatus.RUNNING,
        JobStatus.SCHEDULED,
    ]


def test_job_read_never_exposes_claim_token_or_idempotency_key():
    field_names = {
        field.name for field in dataclasses.fields(JobRead)
    }
    assert "claim_token" not in field_names
    assert "idempotency_key" not in field_names

    jobs = _job_status_shapes()
    claimed = next(job for job in jobs if job.status is JobStatus.CLAIMED)
    read = JobRead.from_job(claimed)
    assert not hasattr(read, "claim_token")
    assert not hasattr(read, "idempotency_key")
    rendered = repr(read) + repr(dataclasses.asdict(read))
    assert "claim-secret-token-xyz" not in rendered
    assert "job-idem-secret-job-claimed" not in rendered

    port = FakePort(_snapshot(jobs=(claimed,)))
    response = ProductControlReadFacade(port).list_jobs(
        ListJobsRequest(contract_version=1)
    )
    assert "claim-secret-token-xyz" not in repr(response)
    detail = ProductControlReadFacade(port).get_job(
        GetJobRequest(contract_version=1, job_id="job-claimed")
    )
    assert detail.failure is None
    assert "claim-secret-token-xyz" not in repr(detail)
    missing = ProductControlReadFacade(port).get_job(
        GetJobRequest(contract_version=1, job_id="job-missing")
    )
    assert missing.failure.code is ProductControlFailureCode.NOT_FOUND
    assert missing.job is None
    assert "claim-secret-token-xyz" not in repr(missing)


# -- accepted agent activity ----------------------------------------------------


def _activity_scene() -> tuple[
    ProductControlSnapshot, dict[str, AgentAcceptanceReceipt]
]:
    latest = _receipt(
        task_id="task-late",
        key="acceptance-secret-key-late",
        recorded_at=NOW + timedelta(minutes=20),
    )
    tie_a = _receipt(
        task_id="task-tie-a",
        key="acceptance-secret-key-tie-a",
        recorded_at=NOW + timedelta(minutes=10),
    )
    tie_b = _receipt(
        task_id="task-tie-b",
        key="acceptance-secret-key-tie-b",
        recorded_at=NOW + timedelta(minutes=10),
    )
    early = _receipt(
        task_id="task-early",
        key="acceptance-secret-key-early",
        recorded_at=NOW,
    )
    fallback = _receipt(
        task_id="task-fallback",
        task_type="research_t2",
        subject_id="cand-b",
        key="acceptance-secret-key-fallback",
        recorded_at=NOW - timedelta(minutes=5),
        fallback=True,
    )
    snapshot = _snapshot(
        receipts=(latest, tie_a, tie_b, early, fallback)
    )
    return snapshot, {
        "latest": latest,
        "tie_a": tie_a,
        "tie_b": tie_b,
        "early": early,
        "fallback": fallback,
    }


def test_activity_order_and_filters():
    snapshot, receipts = _activity_scene()
    port = FakePort(snapshot)
    facade = ProductControlReadFacade(port)

    response = facade.list_agent_activity(
        ListAgentActivityRequest(contract_version=1, page_size=10)
    )
    assert response.failure is None
    expected = [
        receipts["latest"].receipt_id,
        *sorted(
            (receipts["tie_a"].receipt_id, receipts["tie_b"].receipt_id)
        ),
        receipts["early"].receipt_id,
        receipts["fallback"].receipt_id,
    ]
    assert [item.receipt_id for item in response.items] == expected

    task_filter = facade.list_agent_activity(
        ListAgentActivityRequest(contract_version=1, task_type="research_t2")
    )
    assert [
        item.receipt_id for item in task_filter.items
    ] == [receipts["fallback"].receipt_id]

    subject_filter = facade.list_agent_activity(
        ListAgentActivityRequest(contract_version=1, subject_id="cand-b")
    )
    assert [
        item.receipt_id for item in subject_filter.items
    ] == [receipts["fallback"].receipt_id]

    none_filter = facade.list_agent_activity(
        ListAgentActivityRequest(contract_version=1, task_type="unknown_type")
    )
    assert none_filter.items == ()
    assert none_filter.failure is None


def test_activity_preserves_exact_result_provenance_and_safe_errors():
    snapshot, receipts = _activity_scene()
    port = FakePort(snapshot)
    facade = ProductControlReadFacade(port)

    plain = facade.get_agent_activity(
        GetAgentActivityRequest(
            contract_version=1, receipt_id=receipts["latest"].receipt_id
        )
    )
    assert plain.failure is None
    read = plain.activity
    source = receipts["latest"]
    assert read.result is source.result
    assert read.semantic_fingerprint == source.semantic_fingerprint
    assert read.checked_at == source.checked_at
    assert read.recorded_at == source.recorded_at
    assert read.publications == ()

    fell_back = facade.get_agent_activity(
        GetAgentActivityRequest(
            contract_version=1, receipt_id=receipts["fallback"].receipt_id
        )
    )
    result = fell_back.activity.result
    assert result.fallback_evidence.layer is FallbackLayer.NATIVE_PROVIDER
    assert result.fallback_evidence.reason is FallbackReason.TIMEOUT
    assert result.provenance.effective == result.task.model_request.fallbacks[0]
    assert result.provenance.requested == result.task.model_request.primary
    assert result.validation_state is ValidationState.UNVALIDATED
    assert result.errors == ()

    missing = facade.get_agent_activity(
        GetAgentActivityRequest(contract_version=1, receipt_id="agrec_missing")
    )
    assert missing.failure.code is ProductControlFailureCode.NOT_FOUND
    assert missing.activity is None


def test_activity_publication_join_order_and_state_fidelity():
    receipt = _receipt(recorded_at=NOW)
    first = _publication(
        receipt,
        key="pub-secret-key-xyz-1",
        target="published/research-1.json",
        prepared_at=NOW + timedelta(minutes=1),
        committed_at=NOW + timedelta(minutes=2),
    )
    tie_late_id = _publication(
        receipt,
        key="pub-secret-key-xyz-2",
        target="published/research-2.json",
        prepared_at=NOW,
    )
    tie_early_id = _publication(
        receipt,
        key="pub-secret-key-xyz-3",
        target="published/research-3.json",
        prepared_at=NOW,
        committed_at=NOW + timedelta(minutes=3),
    )
    snapshot = _snapshot(
        receipts=(receipt,),
        publications=(first, tie_late_id, tie_early_id),
    )
    port = FakePort(snapshot)
    facade = ProductControlReadFacade(port)

    response = facade.get_agent_activity(
        GetAgentActivityRequest(
            contract_version=1, receipt_id=receipt.receipt_id
        )
    )
    assert response.failure is None
    publications = response.activity.publications
    prepared_tie = sorted(
        (tie_late_id, tie_early_id), key=lambda record: record.publication_id
    )
    assert [
        publication.publication_id for publication in publications
    ] == [
        prepared_tie[0].publication_id,
        prepared_tie[1].publication_id,
        first.publication_id,
    ]
    by_id = {
        record.publication_id: record
        for record in (first, tie_late_id, tie_early_id)
    }
    for publication in publications:
        record = by_id[publication.publication_id]
        intent = record.intent
        assert publication.state is record.state
        assert publication.receipt_id == intent.receipt_id == receipt.receipt_id
        assert publication.receipt_fingerprint == intent.receipt_fingerprint
        assert publication.selected_output_ref == intent.selected_output_ref
        assert (
            publication.selected_output_sha256
            == intent.selected_output_sha256
        )
        assert publication.target_path == intent.target_path
        assert publication.prepared_at == intent.prepared_at
        if record.state is AgentPublicationState.COMMITTED:
            assert publication.committed_at == record.commit.committed_at
        else:
            assert publication.committed_at is None


def test_activity_and_publication_omit_internal_capabilities():
    receipt = _receipt(recorded_at=NOW)
    publication = _publication(
        receipt,
        key="pub-secret-key-xyz-1",
        target="published/research-1.json",
        prepared_at=NOW,
        committed_at=NOW + timedelta(minutes=1),
    )
    port = FakePort(_snapshot(receipts=(receipt,), publications=(publication,)))
    facade = ProductControlReadFacade(port)

    response = facade.get_agent_activity(
        GetAgentActivityRequest(
            contract_version=1, receipt_id=receipt.receipt_id
        )
    )
    activity = response.activity
    publication_read = activity.publications[0]

    forbidden_attributes = (
        "idempotency_key",
        "nonce",
        "resolved_root",
        "root_identity",
        "root_device",
        "root_inode",
        "marker_path",
        "snapshot_path",
        "sources",
        "intent",
        "commit",
        "target_identity",
        "target_device",
        "target_inode",
        "target_bytes",
    )
    for attribute in forbidden_attributes:
        assert not hasattr(publication_read, attribute), attribute
    assert not hasattr(activity, "idempotency_key")

    field_names = {
        field.name for field in dataclasses.fields(AgentPublicationRead)
    }
    assert field_names == {
        "contract_version",
        "publication_id",
        "state",
        "receipt_id",
        "receipt_fingerprint",
        "selected_output_ref",
        "selected_output_sha256",
        "target_path",
        "prepared_at",
        "committed_at",
    }

    rendered = (
        repr(activity)
        + repr(publication_read)
        + repr(dataclasses.asdict(activity))
    )
    for secret in (
        "acceptance-secret-key-xyz",
        "pub-secret-key-xyz-1",
        "abcdef0123456789abcdef0123456789",
        "C:/isolated/secret-root-xyz",
        "c:/isolated/secret-root-xyz",
        "staging/secret-source-pub-secret-key-xyz-1.json",
        ".publication-tmp",
    ):
        assert secret not in rendered, secret


# -- typed failures and fail-closed semantics -----------------------------------


def test_unsupported_contract_version_fails_before_any_port_call():
    port = FakePort(_snapshot())
    facade = ProductControlReadFacade(port)
    for version in (0, 2, -1):
        responses = (
            facade.list_candidates(
                ListCandidatesRequest(contract_version=version)
            ),
            facade.get_candidate(
                GetCandidateRequest(contract_version=version, candidate_id="c")
            ),
            facade.list_jobs(ListJobsRequest(contract_version=version)),
            facade.get_job(
                GetJobRequest(contract_version=version, job_id="j")
            ),
            facade.list_agent_activity(
                ListAgentActivityRequest(contract_version=version)
            ),
            facade.get_agent_activity(
                GetAgentActivityRequest(
                    contract_version=version, receipt_id="r"
                )
            ),
        )
        assert len(responses) == 6
        for response in responses:
            assert (
                response.failure.code
                is ProductControlFailureCode.UNSUPPORTED_CONTRACT_VERSION
            )
    assert port.calls == []


def test_invalid_cursor_reuse_fails_closed_before_any_port_call():
    port = FakePort(_snapshot(candidates=_ordered_candidates()))
    facade = ProductControlReadFacade(port)
    first = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=2)
    )
    assert first.next_cursor is not None
    port.calls.clear()

    wrong_resource = facade.list_jobs(
        ListJobsRequest(contract_version=1, cursor=first.next_cursor)
    )
    assert (
        wrong_resource.failure.code is ProductControlFailureCode.INVALID_CURSOR
    )

    changed_filter = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            states=(CandidateState.DISCOVERED,),
            cursor=first.next_cursor,
        )
    )
    assert (
        changed_filter.failure.code
        is ProductControlFailureCode.INVALID_CURSOR
    )

    version_two_cursor = ProductControlCursor(
        contract_version=2,
        resource=ProductControlResource.CANDIDATES,
        snapshot_id="snap-1",
        next_offset=2,
        query_fingerprint=first.next_cursor.query_fingerprint,
    )
    version_two = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, cursor=version_two_cursor)
    )
    assert (
        version_two.failure.code is ProductControlFailureCode.INVALID_CURSOR
    )

    tampered = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            cursor=ProductControlCursor(
                contract_version=1,
                resource=ProductControlResource.CANDIDATES,
                snapshot_id="snap-1",
                next_offset=2,
                query_fingerprint="0" * 64,
            ),
        )
    )
    assert (
        tampered.failure.code is ProductControlFailureCode.INVALID_CURSOR
    )
    assert port.calls == []


def test_source_outcomes_are_typed_and_distinguish_corruption():
    snapshot = _snapshot(candidates=_ordered_candidates())

    unavailable = ProductControlReadFacade(
        RaisingPort(ProductControlSourceUnavailable())
    ).list_candidates(ListCandidatesRequest(contract_version=1))
    assert (
        unavailable.failure.code
        is ProductControlFailureCode.SOURCE_UNAVAILABLE
    )
    assert unavailable.items == ()
    assert unavailable.snapshot_id is None

    corrupt = ProductControlReadFacade(
        RaisingPort(ProductControlSourceCorrupt())
    ).list_candidates(ListCandidatesRequest(contract_version=1))
    assert corrupt.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
    assert corrupt.items == ()

    assert (
        corrupt.failure.code is not unavailable.failure.code
    ), "corrupt-present must never be treated as absence"

    unexpected_port = RaisingPort(
        RuntimeError("password=hunter2 token=abc")
    )
    unexpected = ProductControlReadFacade(unexpected_port).list_candidates(
        ListCandidatesRequest(contract_version=1)
    )
    assert (
        unexpected.failure.code
        is ProductControlFailureCode.SOURCE_UNAVAILABLE
    )
    rendered = repr(unexpected) + unexpected.failure.message
    assert "hunter2" not in rendered
    assert "token=abc" not in rendered

    none_current = ProductControlReadFacade(
        FixedValuePort(None)
    ).list_candidates(ListCandidatesRequest(contract_version=1))
    assert (
        none_current.failure.code
        is ProductControlFailureCode.SOURCE_UNAVAILABLE
    )

    wrong_type = ProductControlReadFacade(
        FixedValuePort(object())
    ).list_candidates(ListCandidatesRequest(contract_version=1))
    assert wrong_type.failure.code is ProductControlFailureCode.SOURCE_CORRUPT

    mismatch_port = FixedValuePort(snapshot)
    mismatch_facade = ProductControlReadFacade(mismatch_port)
    anchored = mismatch_facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=2)
    )
    assert anchored.snapshot_id == "snap-1"
    mismatched = mismatch_facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            page_size=2,
            cursor=ProductControlCursor(
                contract_version=1,
                resource=ProductControlResource.CANDIDATES,
                snapshot_id="snap-other",
                next_offset=2,
                query_fingerprint=anchored.next_cursor.query_fingerprint,
            ),
        )
    )
    assert mismatched.failure.code is ProductControlFailureCode.SOURCE_CORRUPT

    activity_seed = _snapshot(
        receipts=(
            _receipt(task_id="task-gone-a", recorded_at=NOW),
            _receipt(
                task_id="task-gone-b", recorded_at=NOW - timedelta(minutes=1)
            ),
        )
    )
    gone = FakePort(activity_seed)
    gone_facade = ProductControlReadFacade(gone)
    seeded = gone_facade.list_agent_activity(
        ListAgentActivityRequest(contract_version=1, page_size=1)
    )
    assert seeded.next_cursor is not None
    absent = gone_facade.list_agent_activity(
        ListAgentActivityRequest(
            contract_version=1,
            cursor=ProductControlCursor(
                contract_version=1,
                resource=ProductControlResource.AGENT_ACTIVITY,
                snapshot_id="snap-gone",
                next_offset=1,
                query_fingerprint=seeded.next_cursor.query_fingerprint,
            ),
        )
    )
    assert absent.failure.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE


def test_corrupt_source_never_falls_back_or_retries():
    class FlakyThenGoodPort:
        def __init__(self):
            self.calls: list[str | None] = []
            self.snapshot = _snapshot(candidates=_ordered_candidates())

        def load(self, snapshot_id):
            self.calls.append(snapshot_id)
            raise ProductControlSourceCorrupt()

    port = FlakyThenGoodPort()
    facade = ProductControlReadFacade(port)
    response = facade.list_candidates(ListCandidatesRequest(contract_version=1))
    assert response.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
    assert response.items == ()
    assert response.snapshot_id is None
    assert len(port.calls) == 1

    again = facade.get_candidate(
        GetCandidateRequest(contract_version=1, candidate_id="cand-a")
    )
    assert again.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
    assert len(port.calls) == 2


def test_base_exception_propagates():
    for error in (KeyboardInterrupt(), SystemExit(1)):
        port = RaisingPort(error)
        facade = ProductControlReadFacade(port)
        with pytest.raises(type(error)):
            facade.list_candidates(ListCandidatesRequest(contract_version=1))
        assert len(port.calls) == 1


def test_every_facade_operation_invokes_the_port_exactly_once():
    snapshot = _snapshot(
        candidates=_ordered_candidates(),
        jobs=_ordered_jobs(),
        receipts=(_receipt(recorded_at=NOW),),
    )
    port = FakePort(snapshot)
    facade = ProductControlReadFacade(port)

    port.calls.clear()
    facade.list_candidates(ListCandidatesRequest(contract_version=1))
    assert port.calls == [None]
    port.calls.clear()
    facade.list_jobs(ListJobsRequest(contract_version=1))
    assert port.calls == [None]
    port.calls.clear()
    facade.list_agent_activity(
        ListAgentActivityRequest(contract_version=1)
    )
    assert port.calls == [None]
    port.calls.clear()
    facade.get_candidate(
        GetCandidateRequest(contract_version=1, candidate_id="cand-a")
    )
    assert port.calls == [None]
    port.calls.clear()
    facade.get_job(GetJobRequest(contract_version=1, job_id="job-a"))
    assert port.calls == [None]
    port.calls.clear()
    receipt_id = snapshot.receipts[0].receipt_id
    facade.get_agent_activity(
        GetAgentActivityRequest(contract_version=1, receipt_id=receipt_id)
    )
    assert port.calls == [None]

    port.calls.clear()
    first = facade.list_jobs(ListJobsRequest(contract_version=1, page_size=2))
    continuation = facade.list_jobs(
        ListJobsRequest(contract_version=1, page_size=2, cursor=first.next_cursor)
    )
    assert port.calls == [None, snapshot.snapshot_id]
    assert continuation.snapshot_id == snapshot.snapshot_id


# -- dependency and production-isolation guards ---------------------------------

_ALLOWED_IMPORTS = {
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


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_module_imports_only_allowed_dependencies():
    module_path = (
        REPO_ROOT / "trader" / "application" / "product_control_read.py"
    )
    imported = _imported_modules(module_path)
    assert imported <= _ALLOWED_IMPORTS, imported - _ALLOWED_IMPORTS

    forbidden = {
        "sqlite3",
        "prefect",
        "http",
        "httpx",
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
        "trader.persistence.store",
        "trader.persistence.repository",
        "trader.persistence.job_repository",
        "trader.persistence.publication_repository",
    }
    for name in imported:
        assert name not in forbidden, name
        assert not any(
            name == module or name.startswith(module + ".")
            for module in forbidden
            if "." in module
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

    package_imports = _imported_modules(
        REPO_ROOT / "trader" / "application" / "__init__.py"
    )
    # V3-04B added exactly one more package module import, V3-04V3b1
    # added the additive sidecar-intent issuance module, V3-04V3b2a
    # added the additive collect phase-effect proof module, V3-04V3b2b
    # added the additive proof-gated collect completion module,
    # V3-04V3c2a added the additive deterministic prepare assembler
    # module, V3-04V3c2b added the additive prepare persistence
    # application module, V3-04V3c3a added the additive validated
    # prepare fact producer module, V3-04V3c3b added the additive
    # read-only prepare effect-proof module, V3-04V3c3c added the
    # additive proof-gated prepare completion module, V3-04V3c4a
    # added the additive spawn-intent issuance module, V3-04V3c4b3a
    # added the additive provider-neutral reconciliation module (plus
    # its additive c4b3a persistence-contract import), V3-04V3c4b3b
    # added the additive terminal spawn-effect proof module over the
    # same two persistence contracts, V3-04V3c4c1 added the
    # additive descriptor-scoped terminal-proof inventory module over
    # the same existing contracts, V3-04V3c4c2 added the additive
    # inventory-gated spawn completion module over the same existing
    # contracts, V3-04V3d1 added the additive prospective
    # child-job specification projection module over the same existing
    # contracts, V3-04V3d3b added the additive pure child-binding
    # evidence codec module over the same existing contracts,
    # V3-04V3d3c1 added the additive persisted child-binding
    # structural read composition module over the same existing
    # contracts, and V3-04V3d3c2 added the additive durable parent
    # sequence-4 read-only chain proof composition module over the
    # same existing contracts, and V3-04V3d3c4a added the additive
    # unified structural read proof composition module over the same
    # existing contracts, and V3-04V3d4b1 added the additive canonical
    # child-input content namespace and read-only resolver composition
    # module over the same existing contracts, and V3-04V3d4b2b1 added
    # the additive private child-input content root initializer/verifier
    # composition module over the one new private root-store persistence
    # seam, and V3-04V3d4b2b2a added the additive source-bound
    # child-input owned staging composition module over the one new
    # private staging persistence seam; the 04A
    # module's own dependency
    # fence above is unchanged.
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
        "trader.application.sidecar_child_input_staging",
        "trader.application.sidecar_parent_sequence4_proof",
        "trader.application.sidecar_unified_structural_proof",
        "trader.persistence.sidecar_spawn_attempt_request",
        "trader.persistence.sidecar_spawn_provider_outcome",
        "trader.persistence.sidecar_spawn_provider_reconciliation",
    }


def test_importing_application_does_not_load_forbidden_layers():
    forbidden_runtime = [
        "prefect",
        "trader.storage",
        "trader.cli",
        "trader.dashboard_server",
        "trader.dashboard_read",
        "trader.dashboard_models",
        "trader.operations",
        "trader.operations_models",
        "trader.operations_storage",
        "trader.strategy",
        "trader.risk",
        "trader.risk_v2",
        "trader.execution",
        "trader.auto_execution",
        "trader.automation",
    ]
    probe = (
        "import json, sys\n"
        "import trader.application\n"
        "loaded = [m for m in " + repr(forbidden_runtime) + " if m in sys.modules]\n"
        "print(json.dumps(loaded))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []


def test_no_production_module_imports_the_application_package():
    application_dir = REPO_ROOT / "trader" / "application"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        if application_dir in path.parents:
            continue
        source = path.read_text(encoding="utf-8")
        assert "trader.application" not in source, path


def test_public_surface_constants():
    assert PRODUCT_CONTROL_READ_CONTRACT_VERSION == 1
    assert (
        ProductControlResource.CANDIDATES.value == "candidates"
        and ProductControlResource.JOBS.value == "jobs"
        and ProductControlResource.AGENT_ACTIVITY.value == "agent_activity"
    )
    assert len(ProductControlFailureCode) == 6


# -- review round 1: versioned public contracts and stricter linkages -------------


def test_public_contracts_carry_exact_v1_version_on_direct_construction():
    receipt = _receipt(recorded_at=NOW)
    publication_read = AgentPublicationRead.from_record(
        _publication(
            receipt,
            key="pub-version-key",
            target="published/version.json",
            prepared_at=NOW,
        )
    )
    models = (
        CandidateRead(
            contract_version=1,
            candidate=_candidate(
                candidate_id="cand-version",
                state=CandidateState.DISCOVERED,
                updated_at=NOW,
            ),
            required_action=CANDIDATE_REQUIRED_ACTIONS[
                CandidateState.DISCOVERED
            ],
        ),
        JobRead.from_job(_job_status_shapes()[0]),
        publication_read,
        AcceptedAgentActivityRead(
            contract_version=1,
            receipt_id=receipt.receipt_id,
            semantic_fingerprint=receipt.semantic_fingerprint,
            checked_at=receipt.checked_at,
            recorded_at=receipt.recorded_at,
            result=receipt.result,
            publications=(),
        ),
    )
    failure = ProductControlFailure(ProductControlFailureCode.SOURCE_CORRUPT)
    for model in models:
        assert model.contract_version == 1
        for bad in (True, "1", 2, None, 1.0):
            with pytest.raises(ValueError, match="contract_version"):
                dataclasses.replace(model, contract_version=bad)
    for bad in (True, "1", 2, None, 1.0):
        with pytest.raises(ValueError, match="contract_version"):
            ListCandidatesResponse(contract_version=bad, failure=failure)
        with pytest.raises(ValueError, match="contract_version"):
            GetCandidateResponse(contract_version=bad, failure=failure)
        with pytest.raises(ValueError, match="contract_version"):
            ListJobsResponse(contract_version=bad, failure=failure)
        with pytest.raises(ValueError, match="contract_version"):
            GetJobResponse(contract_version=bad, failure=failure)
        with pytest.raises(ValueError, match="contract_version"):
            ListAgentActivityResponse(contract_version=bad, failure=failure)
        with pytest.raises(ValueError, match="contract_version"):
            GetAgentActivityResponse(contract_version=bad, failure=failure)


def test_facade_responses_always_carry_v1_including_failures():
    snapshot = _snapshot(
        candidates=_ordered_candidates(),
        jobs=_ordered_jobs(),
        receipts=(_receipt(recorded_at=NOW),),
    )
    port = FakePort(snapshot)
    facade = ProductControlReadFacade(port)
    receipt_id = snapshot.receipts[0].receipt_id

    successes = (
        facade.list_candidates(ListCandidatesRequest(contract_version=1)),
        facade.get_candidate(
            GetCandidateRequest(
                contract_version=1, candidate_id="cand-a"
            )
        ),
        facade.list_jobs(ListJobsRequest(contract_version=1)),
        facade.get_job(GetJobRequest(contract_version=1, job_id="job-c")),
        facade.list_agent_activity(
            ListAgentActivityRequest(contract_version=1)
        ),
        facade.get_agent_activity(
            GetAgentActivityRequest(
                contract_version=1, receipt_id=receipt_id
            )
        ),
    )
    for response in successes:
        assert response.failure is None
        assert response.contract_version == 1
    assert successes[0].items[0].contract_version == 1
    assert successes[1].candidate.contract_version == 1
    assert successes[2].items[0].contract_version == 1
    assert successes[3].job.contract_version == 1
    assert successes[4].items[0].contract_version == 1
    assert successes[5].activity.contract_version == 1
    for publication in successes[5].activity.publications:
        assert publication.contract_version == 1

    unsupported = (
        facade.list_candidates(ListCandidatesRequest(contract_version=2)),
        facade.get_candidate(
            GetCandidateRequest(contract_version=0, candidate_id="cand-a")
        ),
        facade.list_jobs(ListJobsRequest(contract_version=2)),
        facade.get_job(GetJobRequest(contract_version=2, job_id="job-c")),
        facade.list_agent_activity(
            ListAgentActivityRequest(contract_version=2)
        ),
        facade.get_agent_activity(
            GetAgentActivityRequest(
                contract_version=2, receipt_id=receipt_id
            )
        ),
    )
    for response in unsupported:
        assert (
            response.failure.code
            is ProductControlFailureCode.UNSUPPORTED_CONTRACT_VERSION
        )
        assert response.contract_version == 1

    first = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=1)
    )
    rebound = facade.list_candidates(
        ListCandidatesRequest(
            contract_version=1,
            states=(CandidateState.DISCOVERED,),
            cursor=first.next_cursor,
        )
    )
    assert (
        rebound.failure.code is ProductControlFailureCode.INVALID_CURSOR
    )
    assert rebound.contract_version == 1

    corrupt = ProductControlReadFacade(
        RaisingPort(ProductControlSourceCorrupt())
    )
    for response in (
        corrupt.list_candidates(ListCandidatesRequest(contract_version=1)),
        corrupt.get_candidate(
            GetCandidateRequest(contract_version=1, candidate_id="cand-a")
        ),
    ):
        assert response.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
        assert response.contract_version == 1

    gone = facade.get_candidate(
        GetCandidateRequest(
            contract_version=1, candidate_id="cand-a", snapshot_id="snap-gone"
        )
    )
    assert (
        gone.failure.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
    )
    assert gone.contract_version == 1

    not_found = facade.get_candidate(
        GetCandidateRequest(contract_version=1, candidate_id="cand-missing")
    )
    assert not_found.failure.code is ProductControlFailureCode.NOT_FOUND
    assert not_found.contract_version == 1


def test_candidate_read_requires_projected_action():
    discovered = _candidate(
        candidate_id="cand-mismatch",
        state=CandidateState.DISCOVERED,
        updated_at=NOW,
    )
    with pytest.raises(ValueError, match="required_action must equal"):
        CandidateRead(
            contract_version=1,
            candidate=discovered,
            required_action=CandidateRequiredAction.NONE,
        )
    eligible = _candidate(
        candidate_id="cand-eligible",
        state=CandidateState.TRADE_ELIGIBLE,
        updated_at=NOW,
    )
    with pytest.raises(ValueError, match="required_action must equal"):
        CandidateRead(
            contract_version=1,
            candidate=eligible,
            required_action=CandidateRequiredAction.WAIT_T2,
        )
    assert (
        CandidateRead(
            contract_version=1,
            candidate=discovered,
            required_action=project_candidate_required_action(discovered),
        ).required_action
        is CandidateRequiredAction.RESEARCH_T24
    )


def _mismatched_publication(
    receipt_present: AgentAcceptanceReceipt,
    receipt_other: AgentAcceptanceReceipt,
) -> AgentPublicationRecord:
    """A validly constructed record naming one receipt but binding the
    semantic fingerprint of a different one."""

    sources = tuple(
        AgentPublicationBoundSource(
            output_ref=output.ref,
            sha256=output.sha256,
            source_path=f"staging/bound-{index}.json",
        )
        for index, output in enumerate(receipt_present.outputs)
    )
    fingerprint = publication_intent_semantic_fingerprint(
        receipt_id=receipt_present.receipt_id,
        receipt_fingerprint=receipt_other.semantic_fingerprint,
        sources=sources,
        selected_index=0,
        selected_output_ref=sources[0].output_ref,
        selected_output_sha256=sources[0].sha256,
        root_identity="c:/isolated/secret-root-xyz",
        root_device=1001,
        root_inode=2002,
        target_path="published/mismatched.json",
    )
    publication_id = derive_agent_publication_id(
        "pub-mismatch-key-xyz", fingerprint
    )
    marker_path, snapshot_path = derive_publication_temp_paths(
        publication_id, "abcdef0123456789abcdef0123456789"
    )
    intent = AgentPublicationIntent(
        intent_schema_version=1,
        publication_id=publication_id,
        idempotency_key="pub-mismatch-key-xyz",
        semantic_fingerprint=fingerprint,
        receipt_id=receipt_present.receipt_id,
        receipt_fingerprint=receipt_other.semantic_fingerprint,
        sources=sources,
        selected_index=0,
        selected_output_ref=sources[0].output_ref,
        selected_output_sha256=sources[0].sha256,
        root_identity="c:/isolated/secret-root-xyz",
        resolved_root="C:/isolated/secret-root-xyz",
        root_device=1001,
        root_inode=2002,
        target_path="published/mismatched.json",
        marker_path=marker_path,
        snapshot_path=snapshot_path,
        nonce="abcdef0123456789abcdef0123456789",
        prepared_at=NOW,
    )
    return AgentPublicationRecord(
        publication_id=publication_id,
        state=AgentPublicationState.PREPARED,
        intent=intent,
        commit=None,
    )


def test_snapshot_rejects_publication_fingerprint_mismatch():
    present = _receipt(task_id="task-present", recorded_at=NOW)
    other = _receipt(task_id="task-other", recorded_at=NOW)
    assert present.receipt_id != other.receipt_id
    assert present.semantic_fingerprint != other.semantic_fingerprint

    record = _mismatched_publication(present, other)
    assert record.intent.receipt_id == present.receipt_id
    assert (
        record.intent.receipt_fingerprint == other.semantic_fingerprint
    )

    with pytest.raises(ValueError) as excinfo:
        _snapshot(receipts=(present,), publications=(record,))
    message = str(excinfo.value)
    assert "exact semantic fingerprint" in message
    assert present.semantic_fingerprint not in message
    assert other.semantic_fingerprint not in message
    assert record.publication_id not in message

    good = _publication(
        present,
        key="pub-secret-key-xyz-9",
        target="published/good.json",
        prepared_at=NOW,
    )
    joined = _snapshot(receipts=(present,), publications=(good,))
    assert joined.publications == (good,)


def test_activity_read_requires_publication_fingerprint_linkage():
    receipt = _receipt(recorded_at=NOW)
    record = _publication(
        receipt,
        key="pub-fingerprint-key",
        target="published/fingerprint.json",
        prepared_at=NOW,
    )
    publication = AgentPublicationRead.from_record(record)
    assert publication.receipt_fingerprint == receipt.semantic_fingerprint
    tampered = dataclasses.replace(
        publication, receipt_fingerprint="9" * 64
    )
    assert tampered.receipt_id == publication.receipt_id
    assert tampered.receipt_fingerprint != receipt.semantic_fingerprint

    def activity(publications):
        return AcceptedAgentActivityRead(
            contract_version=1,
            receipt_id=receipt.receipt_id,
            semantic_fingerprint=receipt.semantic_fingerprint,
            checked_at=receipt.checked_at,
            recorded_at=receipt.recorded_at,
            result=receipt.result,
            publications=publications,
        )

    with pytest.raises(ValueError) as excinfo:
        activity((tampered,))
    message = str(excinfo.value)
    assert "activity semantic fingerprint" in message
    assert receipt.semantic_fingerprint not in message
    assert "9" * 64 not in message

    valid = activity((publication,))
    assert valid.publications == (publication,)


def test_list_response_binds_next_cursor_to_response():
    port = FakePort(_snapshot(candidates=_ordered_candidates()))
    facade = ProductControlReadFacade(port)
    first = facade.list_candidates(
        ListCandidatesRequest(contract_version=1, page_size=2)
    )
    assert first.next_cursor is not None
    base = dict(
        contract_version=1,
        snapshot_id="snap-1",
        captured_at=NOW,
        items=(),
    )

    def response(**cursor_overrides):
        cursor = dataclasses.replace(
            first.next_cursor, **cursor_overrides
        )
        return ListCandidatesResponse(next_cursor=cursor, **base)

    assert response().failure is None
    for overrides in (
        {"resource": ProductControlResource.JOBS},
        {"snapshot_id": "snap-other"},
        {"contract_version": 2},
        {"next_offset": 0},
    ):
        with pytest.raises(ValueError, match="next_cursor must bind"):
            response(**overrides)

    for bad_cursor in ("opaque", 5, object(), {"resource": "candidates"}):
        with pytest.raises(
            ValueError, match="next_cursor must be a ProductControlCursor"
        ):
            ListCandidatesResponse(next_cursor=bad_cursor, **base)
        with pytest.raises(
            ValueError, match="next_cursor must be a ProductControlCursor"
        ):
            ListJobsResponse(
                contract_version=1,
                snapshot_id="snap-1",
                captured_at=NOW,
                items=(),
                next_cursor=bad_cursor,
            )
        with pytest.raises(
            ValueError, match="next_cursor must be a ProductControlCursor"
        ):
            ListAgentActivityResponse(
                contract_version=1,
                snapshot_id="snap-1",
                captured_at=NOW,
                items=(),
                next_cursor=bad_cursor,
            )
    with pytest.raises(ValueError, match="failure responses carry"):
        ListCandidatesResponse(
            contract_version=1,
            failure=ProductControlFailure(ProductControlFailureCode.NOT_FOUND),
            next_cursor="opaque",
        )

    jobs_port = FakePort(_snapshot(jobs=_ordered_jobs()))
    jobs_page = ProductControlReadFacade(jobs_port).list_jobs(
        ListJobsRequest(contract_version=1, page_size=2)
    )
    assert jobs_page.next_cursor is not None
    with pytest.raises(ValueError, match="next_cursor must bind"):
        ListJobsResponse(
            contract_version=1,
            snapshot_id=jobs_page.snapshot_id,
            captured_at=jobs_page.captured_at,
            items=(),
            next_cursor=dataclasses.replace(
                jobs_page.next_cursor,
                resource=ProductControlResource.CANDIDATES,
            ),
        )

    snapshot, receipts = _activity_scene()
    activity_page = ProductControlReadFacade(FakePort(snapshot)).list_agent_activity(
        ListAgentActivityRequest(contract_version=1, page_size=2)
    )
    assert activity_page.next_cursor is not None
    with pytest.raises(ValueError, match="next_cursor must bind"):
        ListAgentActivityResponse(
            contract_version=1,
            snapshot_id=activity_page.snapshot_id,
            captured_at=activity_page.captured_at,
            items=(),
            next_cursor=dataclasses.replace(
                activity_page.next_cursor, snapshot_id="snap-other"
            ),
        )


def test_port_protocol_return_annotation_allows_none():
    hints = get_type_hints(ProductControlReadPort.load)
    assert hints["return"] == ProductControlSnapshot | None
    assert hints["snapshot_id"] == str | None
