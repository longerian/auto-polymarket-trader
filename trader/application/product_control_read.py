"""V3-04A application Product Control read boundary (transport-neutral).

This module owns exactly one new authority boundary: the read-only,
in-process, transport-neutral Product Control read contract. It defines
the public contract version 1 request/response/read models, the one
explicitly injected ``ProductControlReadPort`` Protocol that returns a
single cross-resource immutable source snapshot, and the one
deterministic ``ProductControlReadFacade`` implementing candidate, job,
and accepted-agent-activity list/get reads over that snapshot.

The boundary is read-only and grants no authority: it opens no store,
no repository, no SQLite connection, and no filesystem fact, it
mutates nothing, and it decides nothing. It never derives overdue,
lease-active, retry, required-action policy beyond the authoritative
candidate projection, or eligibility; it never fabricates rejected
gateway history (accepted receipts are the only agent evidence); and
it never exposes the job idempotency capability, the job claim token,
the acceptance/publication idempotency keys, the publication nonce,
resolved-root/filesystem identity, or the protocol's temporary marker,
snapshot, and source paths. The future northbound transports (Web
Console, OpenClaw Console) render these values; they do not
reconstruct any of them.

The port loads either the current snapshot (``snapshot_id is None``)
or the exact requested snapshot id; a continuation or detail read is
pinned to that id and is never silently rebound to newer truth. A
``None`` return means exactly "the requested snapshot is unavailable";
a returned snapshot carrying a different id than the one requested is
corruption. Source unavailability, authoritative corruption, an
unsupported contract version, an invalid cursor binding, and absence
within a snapshot are distinct typed, fixed-text, secret-safe
fail-closed outcomes; corruption is never treated as absence and
never falls back (L-012). Unexpected ordinary port exceptions map to
the fixed safe source-unavailable result; ``BaseException`` values
are never caught.

Pagination is deterministic facade-side slicing over the pinned full
snapshot with a bounded page size. The typed continuation cursor —
deliberately not an HTTP/string encoding — binds the contract
version, the resource, the exact snapshot id, the nonnegative next
offset, and a SHA-256 canonical query fingerprint, so reuse with a
different resource, version, or filter fails closed. Ordering is
fixed: candidates by ``(updated_at DESC, candidate_id ASC)``, jobs by
``(deadline_at ASC, scheduled_at ASC, job_id ASC)``, accepted agent
activity by ``(recorded_at DESC, receipt_id ASC)``, and publications
inside one activity by ``(prepared_at ASC, publication_id ASC)``.

V3-04C adds the candidate explanation query over the same contract:
``explain_candidate`` serves one candidate's exact current read
model, typed origin, exact lineage anchor, total complete event
count, and one bounded page of its ordered safe event reads, carried
on the snapshot as typed timeline evidence the store adapter derives
inside its existing one-transaction strict capture. Event identity is
the typed ``(candidate_id, result_version)`` pair — never a
delimiter string and never the SQLite row id — and the safe event
projection structurally omits the command idempotency key, the
actor, the raw evidence refs, and the row id from fields, ``repr``,
and ``asdict``. The query decides no policy: the current action is
only the authoritative projection of the exact current candidate,
and the legal-chain proof remains the store capture's shared
reconstruction and kernel replay, never re-implemented here.

Every public value is a frozen/slots dataclass that accepts only its
exact declared types: bool is never an int, naive or non-UTC
datetimes are rejected, tuples (never lists) are required, duplicate
filter members and duplicate entity ids are rejected, mismatched
publication/activity and commit/state linkages are rejected, and
malformed fixed digests are rejected — always with fixed
expectation-only messages that never echo a rejected value. Every
public response and read model carries the exact V1 contract version
— a response is V1 even when it reports an unsupported request
version; a candidate read model proves its own action equals the
authoritative projection of its exact candidate; a snapshot binds
each publication to the exact receipt id and semantic fingerprint;
and a list response's continuation cursor must bind the response
contract version, resource, snapshot id, and a genuinely advancing
positive offset. This adds
no second validation or policy truth for the underlying authoritative
objects: the exact ``Candidate``, ``DomainJob``,
``AgentAcceptanceReceipt``, and ``AgentPublicationRecord`` values are
reused as-is, and ``required_action`` is computed only through
``project_candidate_required_action``. The module imports only the
standard library, the pure V3 domain/agent contracts, and the public
read-handoff values exported by ``trader.persistence``; it performs
no I/O and owns no transport, serialization, or composition.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.agents.contracts import AgentResult
from trader.domain.candidate import Candidate, CandidateState, TerminalReason
from trader.domain.candidate_actions import (
    CandidateRequiredAction,
    project_candidate_required_action,
)
from trader.jobs.errors import ErrorClassification
from trader.jobs.job import DomainJob, JobStatus, JobSubjectType
from trader.persistence import (
    ORIGIN_LEGACY_IMPORT,
    ORIGIN_NATIVE,
    AgentAcceptanceReceipt,
    AgentPublicationRecord,
    AgentPublicationState,
)

#: The one Product Control read contract version this module defines.
PRODUCT_CONTROL_READ_CONTRACT_VERSION = 1

#: Default and maximum bounded page size of every list read.
PRODUCT_CONTROL_DEFAULT_PAGE_SIZE = 50
PRODUCT_CONTROL_MAX_PAGE_SIZE = 200

#: Bounded length of one canonical snapshot id.
PRODUCT_CONTROL_SNAPSHOT_ID_MAX_LENGTH = 128

#: Bounded length of every request-side text field.
PRODUCT_CONTROL_QUERY_TEXT_MAX_LENGTH = 256

#: Domain-separation tag of the canonical continuation query payload.
PRODUCT_CONTROL_QUERY_SCHEMA = "v3.product-control.query.v1"

_HEX_DIGITS = frozenset("0123456789abcdef")


class ProductControlResource(StrEnum):
    """Typed read resource one list query or cursor binds."""

    CANDIDATES = "candidates"
    JOBS = "jobs"
    AGENT_ACTIVITY = "agent_activity"
    CANDIDATE_EXPLANATION = "candidate_explanation"


class CandidateOrigin(StrEnum):
    """Typed candidate lineage origin vocabulary.

    Exactly the two recorded origins, anchored to the existing
    persistence origin constants — the same strings the strict
    projection decoder admits — so this vocabulary invents no second
    storage meaning. A native lineage anchors at the discovered
    snapshot; a ``legacy_import`` lineage anchors at the exact
    snapshot its proven linked legacy exports establish, which may
    legitimately start at a later state and version.
    """

    NATIVE = ORIGIN_NATIVE
    LEGACY_IMPORT = ORIGIN_LEGACY_IMPORT


class ProductControlFailureCode(StrEnum):
    """Typed secret-safe failure vocabulary of every read outcome."""

    UNSUPPORTED_CONTRACT_VERSION = "unsupported_contract_version"
    INVALID_CURSOR = "invalid_cursor"
    SNAPSHOT_UNAVAILABLE = "snapshot_unavailable"
    SOURCE_UNAVAILABLE = "source_unavailable"
    SOURCE_CORRUPT = "source_corrupt"
    NOT_FOUND = "not_found"


class ProductControlSourceError(Exception):
    """Base of the typed port exceptions; never raised directly."""


class ProductControlSourceUnavailable(ProductControlSourceError):
    """The port could not read its authoritative source at all."""

    def __init__(self) -> None:
        super().__init__("the product control source is unavailable")


class ProductControlSourceCorrupt(ProductControlSourceError):
    """The authoritative source is present but provably corrupt."""

    def __init__(self) -> None:
        super().__init__("the product control source is corrupt")


@dataclass(frozen=True, slots=True)
class CandidateTimelineEventRead:
    """One safe candidate transition event read (V3-04C).

    The safe projection of one already validated
    ``CandidateTransitionEvent`` plus its stored semantic fingerprint
    and ``recorded_at`` recording time. Typed event identity is the
    pair ``candidate_id``/``result_version`` — never a
    delimiter-joined string and never the SQLite row id. Exposes
    exactly the event schema version, the prior/result state and
    version pair, the occurrence and recording times, the input
    fingerprint, the ordered evidence SHA-256 digests (never the raw
    refs), the semantic fingerprint, the typed terminal reason, the
    strategy id, the approval fingerprint, the originating job id and
    attempt, and the occurrence id. It structurally omits the command
    idempotency key, the actor, the raw evidence refs, and the row id
    from its fields, ``repr``, and ``asdict``, and it adds no prose,
    summary, inferred reason, retry/action/eligibility field, or
    per-event required action. Construction checks only exact field
    shapes — never a second domain truth: chain adjacency is proven
    by :class:`CandidateTimeline` and, authoritatively, by the store
    capture's shared reconstruction and kernel replay.
    """

    contract_version: int
    candidate_id: str
    result_version: int
    schema_version: int
    prior_state: CandidateState
    result_state: CandidateState
    prior_version: int
    occurred_at: datetime
    recorded_at: datetime
    input_fingerprint: str
    evidence_sha256: tuple[str, ...]
    semantic_fingerprint: str
    terminal_reason: TerminalReason | None
    strategy_id: str | None
    approval_fingerprint: str | None
    originating_job_id: str | None
    originating_attempt: int | None
    occurrence_id: str | None

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        _require_projected_text("candidate_id", self.candidate_id)
        _require_nonnegative_int("result_version", self.result_version)
        _require_nonnegative_int("schema_version", self.schema_version)
        if type(self.prior_state) is not CandidateState:
            _reject("prior_state must be a CandidateState member")
        if type(self.result_state) is not CandidateState:
            _reject("result_state must be a CandidateState member")
        _require_nonnegative_int("prior_version", self.prior_version)
        _require_utc("occurred_at", self.occurred_at)
        _require_utc("recorded_at", self.recorded_at)
        _require_hex64("input_fingerprint", self.input_fingerprint)
        _require_digest_tuple(
            "evidence_sha256", self.evidence_sha256
        )
        _require_hex64("semantic_fingerprint", self.semantic_fingerprint)
        if self.terminal_reason is not None and type(
            self.terminal_reason
        ) is not TerminalReason:
            _reject("terminal_reason must be a TerminalReason")
        _require_optional_projected_text("strategy_id", self.strategy_id)
        _require_optional_hex64(
            "approval_fingerprint", self.approval_fingerprint
        )
        _require_optional_projected_text(
            "originating_job_id", self.originating_job_id
        )
        if self.originating_attempt is not None:
            if (
                type(self.originating_attempt) is not int
                or self.originating_attempt < 1
            ):
                _reject("originating_attempt must be a positive integer")
        _require_optional_projected_text(
            "occurrence_id", self.occurrence_id
        )


@dataclass(frozen=True, slots=True)
class CandidateTimeline:
    """One candidate's complete strictly validated event history.

    The typed timeline evidence the V3-04B store capture derives in
    the same transaction that proves the lineage: the typed origin,
    the exact lineage anchor ``Candidate`` (native at the discovered
    version-0 snapshot; imported at the proven legacy snapshot, which
    may start later), and the ordered safe event reads ascending by
    ``result_version``. Construction proves the timeline-internal
    chain from its anchor — every event binds the timeline's
    candidate id, each step advances exactly one version, and every
    prior state/version equals the preceding snapshot's — while
    candidate linkage (no orphans, no duplicates, exact head
    agreement with the current candidate) is proven by
    :class:`ProductControlSnapshot`. Zero-event timelines are valid:
    an anchored candidate that has not transitioned carries its
    anchor and an empty event tuple.
    """

    contract_version: int
    candidate_id: str
    origin: CandidateOrigin
    anchor: Candidate
    events: tuple[CandidateTimelineEventRead, ...]

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        _require_projected_text("candidate_id", self.candidate_id)
        if type(self.origin) is not CandidateOrigin:
            _reject("origin must be a CandidateOrigin member")
        if type(self.anchor) is not Candidate:
            _reject("anchor must be a Candidate")
        if self.anchor.identity.candidate_id != self.candidate_id:
            _reject("anchor must bind the timeline candidate id")
        if self.origin is CandidateOrigin.NATIVE:
            # The exact native anchor is the discovered snapshot of the
            # same identity at the anchor's created_at — therefore
            # DISCOVERED, version 0, created_at == updated_at, and no
            # attachments — proven through the domain value contract,
            # never a copied legality or action table. The imported
            # origin gets no second proof here: the store capture's
            # linked-export anchor proof remains authoritative.
            anchor_failed = False
            try:
                discovered = Candidate.discovered(
                    self.anchor.identity, occurred_at=self.anchor.created_at
                )
            except (ValueError, TypeError):
                anchor_failed = True
            if anchor_failed or discovered != self.anchor:
                _reject(
                    "a native timeline must anchor at the exact"
                    " discovered snapshot"
                )
        _require_tuple_of(
            "events",
            self.events,
            CandidateTimelineEventRead,
            "CandidateTimelineEventRead",
        )
        current_version = self.anchor.version
        current_state = self.anchor.state
        for event in self.events:
            if event.candidate_id != self.candidate_id:
                _reject("events must bind the timeline candidate id")
            if event.prior_version != current_version:
                _reject("events must chain with no version gap")
            if event.prior_state is not current_state:
                _reject("events must chain with exact prior states")
            if event.result_version != event.prior_version + 1:
                _reject("events must advance exactly one version")
            current_version = event.result_version
            current_state = event.result_state


def _timeline_head(timeline: CandidateTimeline) -> Candidate:
    """The mechanically projected head ``Candidate`` of one timeline.

    Pure value projection — no transition legality, no action policy:
    a zero-event head is the exact anchor; a nonzero head preserves the
    anchor's identity and ``created_at`` and takes its state, version,
    terminal reason, strategy id, approval fingerprint, and
    ``updated_at`` (the final event's ``occurred_at``) from the final
    safe event, exactly as the authoritative kernel folds its result.
    A head that cannot even construct as a valid ``Candidate`` is
    disagreement: it can never equal the exact current candidate.
    """

    if not timeline.events:
        return timeline.anchor
    final = timeline.events[-1]
    anchor = timeline.anchor
    head_failed = False
    head: Candidate | None = None
    try:
        head = Candidate(
            identity=anchor.identity,
            state=final.result_state,
            version=final.result_version,
            created_at=anchor.created_at,
            updated_at=final.occurred_at,
            terminal_reason=final.terminal_reason,
            strategy_id=final.strategy_id,
            approval_fingerprint=final.approval_fingerprint,
        )
    except (ValueError, TypeError):
        head_failed = True
    if head_failed or head is None:
        _reject(
            "candidate_timelines must agree with the exact current"
            " candidate"
        )
    return head


@dataclass(frozen=True, slots=True)
class ProductControlSnapshot:
    """One immutable cross-resource Product Control source snapshot.

    The single value the injected port returns: the exact authoritative
    ``Candidate``, ``DomainJob``, ``AgentAcceptanceReceipt``, and
    ``AgentPublicationRecord`` values of one point in time, under one
    bounded nonblank snapshot id and one UTC ``captured_at``.
    Construction is fail-closed: exact tuples of exact authoritative
    types only, unique candidate/job/receipt/publication ids, and no
    orphan or misbound publication — every publication must bind, by
    both receipt id and semantic fingerprint, a receipt present in the
    same snapshot. A mismatch between a requested snapshot id
    and the returned one is corruption, never a rebinding.

    V3-04C adds the trailing ``candidate_timelines`` tuple, defaulting
    empty for backward-compatible V1 callers and constructors. The
    existing list/get operations ignore it. Whenever timelines are
    present they are proven: no orphan timeline (its candidate must be
    present), no duplicate timeline for one candidate, and no timeline
    whose mechanically projected head ``Candidate`` — the exact anchor
    for zero events, else the anchor's identity/``created_at`` with
    the final event's state, version, attachments, and
    ``occurred_at`` — disagrees with the exact current candidate. An
    empty tuple is constructible — a port or fake that supplies no
    timeline evidence simply makes every ``explain_candidate`` of a
    present candidate fail closed as source corruption, never
    silently succeed.
    """

    snapshot_id: str
    captured_at: datetime
    candidates: tuple[Candidate, ...]
    jobs: tuple[DomainJob, ...]
    receipts: tuple[AgentAcceptanceReceipt, ...]
    publications: tuple[AgentPublicationRecord, ...]
    candidate_timelines: tuple[CandidateTimeline, ...] = ()

    def __post_init__(self) -> None:
        _require_snapshot_id("snapshot_id", self.snapshot_id)
        _require_minted_utc("captured_at", self.captured_at)
        _require_tuple_of(
            "candidates", self.candidates, Candidate, "Candidate"
        )
        _require_tuple_of("jobs", self.jobs, DomainJob, "DomainJob")
        _require_tuple_of(
            "receipts", self.receipts, AgentAcceptanceReceipt,
            "AgentAcceptanceReceipt",
        )
        _require_tuple_of(
            "publications", self.publications, AgentPublicationRecord,
            "AgentPublicationRecord",
        )
        _require_unique(
            "candidates", [item.identity.candidate_id for item in self.candidates]
        )
        _require_unique(
            "jobs", [item.identity.job_id for item in self.jobs]
        )
        _require_unique(
            "receipts", [item.receipt_id for item in self.receipts]
        )
        _require_unique(
            "publications",
            [item.publication_id for item in self.publications],
        )
        _require_tuple_of(
            "candidate_timelines",
            self.candidate_timelines,
            CandidateTimeline,
            "CandidateTimeline",
        )
        _require_unique(
            "candidate_timelines",
            [timeline.candidate_id for timeline in self.candidate_timelines],
        )
        candidates_by_id = {
            candidate.identity.candidate_id: candidate
            for candidate in self.candidates
        }
        for timeline in self.candidate_timelines:
            candidate = candidates_by_id.get(timeline.candidate_id)
            if candidate is None:
                _reject(
                    "candidate_timelines must bind a candidate present"
                    " in the snapshot"
                )
            head = _timeline_head(timeline)
            if head != candidate:
                _reject(
                    "candidate_timelines must agree with the exact"
                    " current candidate"
                )
        receipt_fingerprints = {
            receipt.receipt_id: receipt.semantic_fingerprint
            for receipt in self.receipts
        }
        for record in self.publications:
            intent = record.intent
            if intent.receipt_id not in receipt_fingerprints:
                _reject(
                    "publications must bind a receipt present in the"
                    " snapshot"
                )
            if (
                intent.receipt_fingerprint
                != receipt_fingerprints[intent.receipt_id]
            ):
                _reject(
                    "publications must bind the exact semantic"
                    " fingerprint of the receipt they name"
                )


@dataclass(frozen=True, slots=True)
class ProductControlFailure:
    """One typed secret-safe failure; never carries values or causes."""

    code: ProductControlFailureCode

    def __post_init__(self) -> None:
        if type(self.code) is not ProductControlFailureCode:
            _reject("code must be a ProductControlFailureCode member")

    @property
    def message(self) -> str:
        """Fixed public text of the code; never a rendered value."""

        if self.code is ProductControlFailureCode.UNSUPPORTED_CONTRACT_VERSION:
            return (
                "the request names an unsupported product control"
                " contract version"
            )
        if self.code is ProductControlFailureCode.INVALID_CURSOR:
            return "the continuation cursor does not bind this query"
        if self.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE:
            return "the requested snapshot is unavailable"
        if self.code is ProductControlFailureCode.SOURCE_UNAVAILABLE:
            return "the product control source is unavailable"
        if self.code is ProductControlFailureCode.SOURCE_CORRUPT:
            return "the product control source is corrupt"
        return "the requested entity is not present in the snapshot"


@dataclass(frozen=True, slots=True)
class CandidateRead:
    """One candidate read model: the exact aggregate plus its action.

    Self-verifying: ``required_action`` must equal the authoritative
    projection of the exact carried ``Candidate`` — computed only
    through ``project_candidate_required_action``, never a copied
    mapping — so a constructed read model can never carry a second
    policy truth.
    """

    contract_version: int
    candidate: Candidate
    required_action: CandidateRequiredAction

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        if type(self.candidate) is not Candidate:
            _reject("candidate must be a Candidate")
        if type(self.required_action) is not CandidateRequiredAction:
            _reject("required_action must be a CandidateRequiredAction member")
        if self.required_action != project_candidate_required_action(
            self.candidate
        ):
            _reject(
                "required_action must equal the projected action of"
                " the exact candidate"
            )


@dataclass(frozen=True, slots=True)
class CandidateExplanationRead:
    """One candidate explanation read model (V3-04C).

    Binds the exact current :class:`CandidateRead` (the same
    self-verifying model the candidate detail read serves, so the
    action is only the authoritative projection), the typed lineage
    origin, the exact lineage anchor ``Candidate``, the total count
    of the complete validated event history, and exactly one bounded
    page of the ordered safe event reads. The page is a slice of the
    complete history — never a partial validation of it — and the
    anchor and every event bind the same candidate id.
    """

    contract_version: int
    candidate: CandidateRead
    origin: CandidateOrigin
    anchor: Candidate
    total_event_count: int
    events: tuple[CandidateTimelineEventRead, ...]

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        if type(self.candidate) is not CandidateRead:
            _reject("candidate must be a CandidateRead")
        if type(self.origin) is not CandidateOrigin:
            _reject("origin must be a CandidateOrigin member")
        if type(self.anchor) is not Candidate:
            _reject("anchor must be a Candidate")
        _require_nonnegative_int("total_event_count", self.total_event_count)
        _require_tuple_of(
            "events",
            self.events,
            CandidateTimelineEventRead,
            "CandidateTimelineEventRead",
        )
        candidate_id = self.candidate.candidate.identity.candidate_id
        if self.anchor.identity.candidate_id != candidate_id:
            _reject("anchor must bind the explained candidate")
        if len(self.events) > self.total_event_count:
            _reject("events must be one page of the complete history")
        for event in self.events:
            if event.candidate_id != candidate_id:
                _reject("events must bind the explained candidate")


@dataclass(frozen=True, slots=True)
class JobRead:
    """One job read model: the safe lossless projection of a DomainJob.

    Carries identity (job id/type/subject), status, schedule and
    deadline, attempts, input/output evidence, lease owner and expiry,
    error classification, runtime provenance, and lifecycle
    timestamps — exactly as the authoritative snapshot holds them. It
    never carries the job idempotency key or the claim token, derives
    no overdue/lease-active/retry/action policy, and adds no second
    validation truth for the authoritative object.
    """

    contract_version: int
    job_id: str
    job_type: str
    subject_type: JobSubjectType
    subject_id: str
    status: JobStatus
    scheduled_at: datetime
    deadline_at: datetime
    attempt_count: int
    max_attempts: int
    input_ref: str
    input_hash: str
    output_ref: str | None
    output_hash: str | None
    lease_owner: str | None
    lease_until: datetime | None
    error_classification: ErrorClassification | None
    runtime_ref: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        _require_projected_text("job_id", self.job_id)
        _require_projected_text("job_type", self.job_type)
        if type(self.subject_type) is not JobSubjectType:
            _reject("subject_type must be a JobSubjectType member")
        _require_projected_text("subject_id", self.subject_id)
        if type(self.status) is not JobStatus:
            _reject("status must be a JobStatus member")
        _require_utc("scheduled_at", self.scheduled_at)
        _require_utc("deadline_at", self.deadline_at)
        _require_nonnegative_int("attempt_count", self.attempt_count)
        _require_nonnegative_int("max_attempts", self.max_attempts)
        _require_projected_text("input_ref", self.input_ref)
        _require_hex64("input_hash", self.input_hash)
        _require_optional_projected_text("output_ref", self.output_ref)
        _require_optional_hex64("output_hash", self.output_hash)
        _require_optional_projected_text("lease_owner", self.lease_owner)
        _require_optional_utc("lease_until", self.lease_until)
        if self.error_classification is not None and type(
            self.error_classification
        ) is not ErrorClassification:
            _reject("error_classification must be an ErrorClassification")
        _require_optional_projected_text("runtime_ref", self.runtime_ref)
        _require_utc("created_at", self.created_at)
        _require_optional_utc("started_at", self.started_at)
        _require_optional_utc("completed_at", self.completed_at)

    @classmethod
    def from_job(cls, job: DomainJob) -> JobRead:
        """Project one authoritative ``DomainJob`` into its read model."""

        if type(job) is not DomainJob:
            _reject("job must be a DomainJob")
        identity = job.identity
        return cls(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            job_id=identity.job_id,
            job_type=identity.job_type,
            subject_type=identity.subject_type,
            subject_id=identity.subject_id,
            status=job.status,
            scheduled_at=job.scheduled_at,
            deadline_at=job.deadline_at,
            attempt_count=job.attempt_count,
            max_attempts=job.max_attempts,
            input_ref=job.input_ref,
            input_hash=job.input_hash,
            output_ref=job.output_ref,
            output_hash=job.output_hash,
            lease_owner=job.lease_owner,
            lease_until=job.lease_until,
            error_classification=job.error_classification,
            runtime_ref=job.runtime_ref,
            created_at=job.created_at,
            started_at=job.started_at,
            completed_at=job.completed_at,
        )


@dataclass(frozen=True, slots=True)
class AgentPublicationRead:
    """One publication read model joined to its accepted activity.

    Preserves the derived publication id/state, the receipt binding and
    fingerprint, the selected output ref/digest, the canonical target
    path, and the prepared/committed times exactly as the authoritative
    record holds them. It omits the publication idempotency key, the
    nonce, the resolved root, the root/device/inode identity, the
    protocol-owned marker/snapshot/source paths, and every internal
    filesystem capability.
    """

    contract_version: int
    publication_id: str
    state: AgentPublicationState
    receipt_id: str
    receipt_fingerprint: str
    selected_output_ref: str
    selected_output_sha256: str
    target_path: str
    prepared_at: datetime
    committed_at: datetime | None

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        _require_projected_text("publication_id", self.publication_id)
        if type(self.state) is not AgentPublicationState:
            _reject("state must be an AgentPublicationState member")
        _require_projected_text("receipt_id", self.receipt_id)
        _require_hex64("receipt_fingerprint", self.receipt_fingerprint)
        _require_projected_text("selected_output_ref", self.selected_output_ref)
        _require_hex64("selected_output_sha256", self.selected_output_sha256)
        _require_projected_text("target_path", self.target_path)
        _require_utc("prepared_at", self.prepared_at)
        _require_optional_utc("committed_at", self.committed_at)
        if (self.state is AgentPublicationState.COMMITTED) != (
            self.committed_at is not None
        ):
            _reject("the commit time must agree with the derived state")

    @classmethod
    def from_record(cls, record: AgentPublicationRecord) -> AgentPublicationRead:
        """Project one authoritative publication record."""

        if type(record) is not AgentPublicationRecord:
            _reject("record must be an AgentPublicationRecord")
        intent = record.intent
        commit = record.commit
        return cls(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            publication_id=record.publication_id,
            state=record.state,
            receipt_id=intent.receipt_id,
            receipt_fingerprint=intent.receipt_fingerprint,
            selected_output_ref=intent.selected_output_ref,
            selected_output_sha256=intent.selected_output_sha256,
            target_path=intent.target_path,
            prepared_at=intent.prepared_at,
            committed_at=None if commit is None else commit.committed_at,
        )


@dataclass(frozen=True, slots=True)
class AcceptedAgentActivityRead:
    """One accepted-agent-activity read model (receipt evidence only).

    Carries the exact accepted ``AgentResult`` — the complete frozen
    task snapshot, provenance, fallback evidence, safe error codes,
    outputs, and usage — plus the receipt id, semantic fingerprint,
    gateway check time, and store-recorded time, and the publication
    records bound to this receipt by both receipt id and semantic
    fingerprint and ordered by
    ``(prepared_at ASC, publication_id ASC)``. This is acceptance
    evidence only: it is never a fabricated history of rejected
    gateway attempts, and it omits the acceptance idempotency key and
    every publication-internal capability.
    """

    contract_version: int
    receipt_id: str
    semantic_fingerprint: str
    checked_at: datetime
    recorded_at: datetime
    result: AgentResult
    publications: tuple[AgentPublicationRead, ...]

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        _require_projected_text("receipt_id", self.receipt_id)
        _require_hex64("semantic_fingerprint", self.semantic_fingerprint)
        _require_utc("checked_at", self.checked_at)
        _require_utc("recorded_at", self.recorded_at)
        if type(self.result) is not AgentResult:
            _reject("result must be an AgentResult")
        _require_tuple_of(
            "publications", self.publications, AgentPublicationRead,
            "AgentPublicationRead",
        )
        for publication in self.publications:
            if publication.receipt_id != self.receipt_id:
                _reject(
                    "publications must bind the activity receipt id"
                )
            if publication.receipt_fingerprint != self.semantic_fingerprint:
                _reject(
                    "publications must bind the activity semantic"
                    " fingerprint"
                )


@dataclass(frozen=True, slots=True)
class ProductControlCursor:
    """One typed continuation cursor; never an HTTP/string encoding.

    Binds the contract version, the resource, the exact pinned
    snapshot id, the nonnegative next offset, and the SHA-256
    canonical query fingerprint of the query it continues. Reuse with
    a different resource, contract version, or filter is invalid and
    fails closed in the facade.
    """

    contract_version: int
    resource: ProductControlResource
    snapshot_id: str
    next_offset: int
    query_fingerprint: str

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        if type(self.resource) is not ProductControlResource:
            _reject("resource must be a ProductControlResource member")
        _require_snapshot_id("snapshot_id", self.snapshot_id)
        _require_nonnegative_int("next_offset", self.next_offset)
        _require_hex64("query_fingerprint", self.query_fingerprint)


# -- requests ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ListCandidatesRequest:
    """One immutable candidate list request (contract version 1)."""

    contract_version: int
    states: tuple[CandidateState, ...] | None = None
    workflow_id: str | None = None
    market_id: str | None = None
    page_size: int = PRODUCT_CONTROL_DEFAULT_PAGE_SIZE
    cursor: ProductControlCursor | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        if self.states is not None:
            _require_enum_tuple("states", self.states, CandidateState)
        _require_optional_query_text("workflow_id", self.workflow_id)
        _require_optional_query_text("market_id", self.market_id)
        _require_page_size("page_size", self.page_size)
        _require_optional_cursor("cursor", self.cursor)


@dataclass(frozen=True, slots=True)
class GetCandidateRequest:
    """One immutable candidate detail request; pins a snapshot or current."""

    contract_version: int
    candidate_id: str
    snapshot_id: str | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        _require_query_text("candidate_id", self.candidate_id)
        _require_optional_snapshot_id("snapshot_id", self.snapshot_id)


@dataclass(frozen=True, slots=True)
class ListJobsRequest:
    """One immutable job list request (contract version 1)."""

    contract_version: int
    statuses: tuple[JobStatus, ...] | None = None
    job_type: str | None = None
    subject_type: JobSubjectType | None = None
    subject_id: str | None = None
    page_size: int = PRODUCT_CONTROL_DEFAULT_PAGE_SIZE
    cursor: ProductControlCursor | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        if self.statuses is not None:
            _require_enum_tuple("statuses", self.statuses, JobStatus)
        _require_optional_query_text("job_type", self.job_type)
        if self.subject_type is not None and type(
            self.subject_type
        ) is not JobSubjectType:
            _reject("subject_type must be a JobSubjectType member")
        _require_optional_query_text("subject_id", self.subject_id)
        _require_page_size("page_size", self.page_size)
        _require_optional_cursor("cursor", self.cursor)


@dataclass(frozen=True, slots=True)
class GetJobRequest:
    """One immutable job detail request; pins a snapshot or current."""

    contract_version: int
    job_id: str
    snapshot_id: str | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        _require_query_text("job_id", self.job_id)
        _require_optional_snapshot_id("snapshot_id", self.snapshot_id)


@dataclass(frozen=True, slots=True)
class ListAgentActivityRequest:
    """One immutable accepted-agent-activity list request (version 1)."""

    contract_version: int
    task_type: str | None = None
    subject_id: str | None = None
    page_size: int = PRODUCT_CONTROL_DEFAULT_PAGE_SIZE
    cursor: ProductControlCursor | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        _require_optional_query_text("task_type", self.task_type)
        _require_optional_query_text("subject_id", self.subject_id)
        _require_page_size("page_size", self.page_size)
        _require_optional_cursor("cursor", self.cursor)


@dataclass(frozen=True, slots=True)
class GetAgentActivityRequest:
    """One immutable activity detail request; pins a snapshot or current."""

    contract_version: int
    receipt_id: str
    snapshot_id: str | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        _require_query_text("receipt_id", self.receipt_id)
        _require_optional_snapshot_id("snapshot_id", self.snapshot_id)


@dataclass(frozen=True, slots=True)
class ExplainCandidateRequest:
    """One immutable candidate explanation request (V3-04C).

    ``candidate_id`` follows the existing bounded query-text rules;
    ``page_size`` remains the bounded 1..200 integer. ``snapshot_id``
    and ``cursor`` are mutually exclusive pins: construction validates
    each field's exact shape only, and the facade enforces the
    exclusion — after the version check and before any port call —
    as the typed ``INVALID_CURSOR`` failure, so an invalid combination
    never reaches the port and the precedence of an unsupported
    version over it stays observable.
    """

    contract_version: int
    candidate_id: str
    page_size: int = PRODUCT_CONTROL_DEFAULT_PAGE_SIZE
    snapshot_id: str | None = None
    cursor: ProductControlCursor | None = None

    def __post_init__(self) -> None:
        _require_exact_int("contract_version", self.contract_version)
        _require_query_text("candidate_id", self.candidate_id)
        _require_page_size("page_size", self.page_size)
        _require_optional_snapshot_id("snapshot_id", self.snapshot_id)
        _require_optional_cursor("cursor", self.cursor)


# -- responses ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ListCandidatesResponse:
    """Candidate page or typed failure; success/failure are exclusive."""

    contract_version: int
    snapshot_id: str | None = None
    captured_at: datetime | None = None
    items: tuple[CandidateRead, ...] = ()
    next_cursor: ProductControlCursor | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        _require_list_response_shape(
            kind="candidate list",
            resource=ProductControlResource.CANDIDATES,
            contract_version=self.contract_version,
            snapshot_id=self.snapshot_id,
            captured_at=self.captured_at,
            items=self.items,
            item_type=CandidateRead,
            item_name="CandidateRead",
            next_cursor=self.next_cursor,
            failure=self.failure,
        )


@dataclass(frozen=True, slots=True)
class GetCandidateResponse:
    """Candidate detail or typed failure; success/failure are exclusive."""

    contract_version: int
    candidate: CandidateRead | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        _require_get_response_shape(
            kind="candidate detail",
            contract_version=self.contract_version,
            value=self.candidate,
            value_type=CandidateRead,
            failure=self.failure,
        )


@dataclass(frozen=True, slots=True)
class ListJobsResponse:
    """Job page or typed failure; success/failure are exclusive."""

    contract_version: int
    snapshot_id: str | None = None
    captured_at: datetime | None = None
    items: tuple[JobRead, ...] = ()
    next_cursor: ProductControlCursor | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        _require_list_response_shape(
            kind="job list",
            resource=ProductControlResource.JOBS,
            contract_version=self.contract_version,
            snapshot_id=self.snapshot_id,
            captured_at=self.captured_at,
            items=self.items,
            item_type=JobRead,
            item_name="JobRead",
            next_cursor=self.next_cursor,
            failure=self.failure,
        )


@dataclass(frozen=True, slots=True)
class GetJobResponse:
    """Job detail or typed failure; success/failure are exclusive."""

    contract_version: int
    job: JobRead | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        _require_get_response_shape(
            kind="job detail",
            contract_version=self.contract_version,
            value=self.job,
            value_type=JobRead,
            failure=self.failure,
        )


@dataclass(frozen=True, slots=True)
class ListAgentActivityResponse:
    """Activity page or typed failure; success/failure are exclusive."""

    contract_version: int
    snapshot_id: str | None = None
    captured_at: datetime | None = None
    items: tuple[AcceptedAgentActivityRead, ...] = ()
    next_cursor: ProductControlCursor | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        _require_list_response_shape(
            kind="agent activity list",
            resource=ProductControlResource.AGENT_ACTIVITY,
            contract_version=self.contract_version,
            snapshot_id=self.snapshot_id,
            captured_at=self.captured_at,
            items=self.items,
            item_type=AcceptedAgentActivityRead,
            item_name="AcceptedAgentActivityRead",
            next_cursor=self.next_cursor,
            failure=self.failure,
        )


@dataclass(frozen=True, slots=True)
class GetAgentActivityResponse:
    """Activity detail or typed failure; success/failure are exclusive."""

    contract_version: int
    activity: AcceptedAgentActivityRead | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        _require_get_response_shape(
            kind="agent activity detail",
            contract_version=self.contract_version,
            value=self.activity,
            value_type=AcceptedAgentActivityRead,
            failure=self.failure,
        )


@dataclass(frozen=True, slots=True)
class ExplainCandidateResponse:
    """Candidate explanation or typed failure; shapes are exclusive.

    Success carries exactly one ``CandidateExplanationRead`` — a
    nominal success with the snapshot fields but no explanation is the
    fixed secret-safe rejection, never an empty page — and a present
    ``next_cursor`` must bind this response's exact candidate query:
    the explanation's canonical candidate-id-only fingerprint, a
    nonempty returned page, and an advancing offset strictly below the
    total complete event count, in addition to the shared
    version/resource/snapshot/positive-offset checks.
    """

    contract_version: int
    snapshot_id: str | None = None
    captured_at: datetime | None = None
    explanation: CandidateExplanationRead | None = None
    next_cursor: ProductControlCursor | None = None
    failure: ProductControlFailure | None = None

    def __post_init__(self) -> None:
        if self.failure is None and self.explanation is None:
            _reject(
                "candidate explanation success requires exactly one"
                " CandidateExplanationRead"
            )
        _require_list_response_shape(
            kind="candidate explanation",
            resource=ProductControlResource.CANDIDATE_EXPLANATION,
            contract_version=self.contract_version,
            snapshot_id=self.snapshot_id,
            captured_at=self.captured_at,
            items=() if self.explanation is None else (self.explanation,),
            item_type=CandidateExplanationRead,
            item_name="CandidateExplanationRead",
            next_cursor=self.next_cursor,
            failure=self.failure,
        )
        if self.failure is not None or self.next_cursor is None:
            return
        if (
            not self.explanation.events
            or self.next_cursor.next_offset
            >= self.explanation.total_event_count
            or self.next_cursor.query_fingerprint
            != _candidate_explanation_fingerprint(
                self.explanation.candidate.candidate.identity.candidate_id
            )
        ):
            _reject(
                "candidate explanation next_cursor must bind this"
                " response's next page"
            )


# -- port and facade ---------------------------------------------------------


class ProductControlReadPort(Protocol):
    """The one injected source port this boundary reads through.

    ``load`` receives ``None`` for the current snapshot or an exact
    snapshot id for continuation/detail pinning, and returns one
    immutable :class:`ProductControlSnapshot` carrying that exact id,
    or ``None`` when the exact requested snapshot is unavailable. A
    ``None`` return for a current load is a broken port and fails
    closed as source unavailability, never as snapshot absence and
    never as corruption. Source unavailability and authoritative
    corruption are raised as the typed
    :class:`ProductControlSourceUnavailable` /
    :class:`ProductControlSourceCorrupt` exceptions. The port opens no
    store on this module's behalf and this module opens none at all.
    """

    def load(
        self, snapshot_id: str | None
    ) -> ProductControlSnapshot | None:
        """Return the current or exactly requested source snapshot."""
        ...


class ProductControlReadFacade:
    """The one deterministic read facade over the injected port.

    Every public operation invokes the port exactly once, projects
    only the returned pinned snapshot, filters and orders exactly as
    the contract fixes, paginates by bounded deterministic slicing,
    and answers with the strict mutually exclusive success/failure
    response shapes. It never retries, never falls back, never
    consults any other source, and never renders an exception text or
    a rejected value into a public failure.
    """

    __slots__ = ("_port",)

    def __init__(self, port: ProductControlReadPort) -> None:
        if port is None or not callable(getattr(port, "load", None)):
            raise TypeError(
                "port must be an explicitly injected"
                " ProductControlReadPort"
            )
        self._port = port

    # -- candidates ---------------------------------------------------------

    def list_candidates(
        self, request: ListCandidatesRequest
    ) -> ListCandidatesResponse:
        """List candidates by ``(updated_at DESC, candidate_id ASC)``."""

        _require_request(request, ListCandidatesRequest, "list_candidates")
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return ListCandidatesResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        fingerprint = _candidate_query_fingerprint(request)
        pinned = _cursor_binding(
            request.cursor, ProductControlResource.CANDIDATES, fingerprint
        )
        if isinstance(pinned, ProductControlFailure):
            return ListCandidatesResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=pinned,
            )
        snapshot, source_failure = self._load_snapshot(pinned)
        if source_failure is not None:
            return ListCandidatesResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        selected = [
            candidate
            for candidate in snapshot.candidates
            if _candidate_matches(request, candidate)
        ]
        selected.sort(key=lambda candidate: candidate.identity.candidate_id)
        selected.sort(key=lambda candidate: candidate.updated_at, reverse=True)
        page, next_offset = _page(selected, request.cursor, request.page_size)
        return ListCandidatesResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            snapshot_id=snapshot.snapshot_id,
            captured_at=snapshot.captured_at,
            items=tuple(
                CandidateRead(
                    contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                    candidate=candidate,
                    required_action=project_candidate_required_action(
                        candidate
                    ),
                )
                for candidate in page
            ),
            next_cursor=_next_cursor(
                ProductControlResource.CANDIDATES,
                snapshot.snapshot_id,
                next_offset,
                fingerprint,
                selected,
            ),
        )

    def get_candidate(
        self, request: GetCandidateRequest
    ) -> GetCandidateResponse:
        """Return one exact candidate read model from one snapshot."""

        _require_request(request, GetCandidateRequest, "get_candidate")
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return GetCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        snapshot, source_failure = self._load_snapshot(request.snapshot_id)
        if source_failure is not None:
            return GetCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        for candidate in snapshot.candidates:
            if candidate.identity.candidate_id == request.candidate_id:
                return GetCandidateResponse(
                    contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                    candidate=CandidateRead(
                        contract_version=(
                            PRODUCT_CONTROL_READ_CONTRACT_VERSION
                        ),
                        candidate=candidate,
                        required_action=project_candidate_required_action(
                            candidate
                        ),
                    )
                )
        return GetCandidateResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            failure=_failure_not_found(),
        )

    # -- jobs ---------------------------------------------------------------

    def list_jobs(self, request: ListJobsRequest) -> ListJobsResponse:
        """List jobs by ``(deadline_at, scheduled_at, job_id)`` ascending."""

        _require_request(request, ListJobsRequest, "list_jobs")
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return ListJobsResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        fingerprint = _job_query_fingerprint(request)
        pinned = _cursor_binding(
            request.cursor, ProductControlResource.JOBS, fingerprint
        )
        if isinstance(pinned, ProductControlFailure):
            return ListJobsResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=pinned,
            )
        snapshot, source_failure = self._load_snapshot(pinned)
        if source_failure is not None:
            return ListJobsResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        selected = [
            job
            for job in snapshot.jobs
            if _job_matches(request, job)
        ]
        selected.sort(
            key=lambda job: (
                job.deadline_at,
                job.scheduled_at,
                job.identity.job_id,
            )
        )
        page, next_offset = _page(selected, request.cursor, request.page_size)
        return ListJobsResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            snapshot_id=snapshot.snapshot_id,
            captured_at=snapshot.captured_at,
            items=tuple(JobRead.from_job(job) for job in page),
            next_cursor=_next_cursor(
                ProductControlResource.JOBS,
                snapshot.snapshot_id,
                next_offset,
                fingerprint,
                selected,
            ),
        )

    def get_job(self, request: GetJobRequest) -> GetJobResponse:
        """Return one exact job read model from one snapshot."""

        _require_request(request, GetJobRequest, "get_job")
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return GetJobResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        snapshot, source_failure = self._load_snapshot(request.snapshot_id)
        if source_failure is not None:
            return GetJobResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        for job in snapshot.jobs:
            if job.identity.job_id == request.job_id:
                return GetJobResponse(
                    contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                    job=JobRead.from_job(job),
                )
        return GetJobResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            failure=_failure_not_found(),
        )

    # -- accepted agent activity ---------------------------------------------

    def list_agent_activity(
        self, request: ListAgentActivityRequest
    ) -> ListAgentActivityResponse:
        """List accepted activity by ``(recorded_at DESC, receipt_id ASC)``."""

        _require_request(
            request, ListAgentActivityRequest, "list_agent_activity"
        )
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return ListAgentActivityResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        fingerprint = _activity_query_fingerprint(request)
        pinned = _cursor_binding(
            request.cursor, ProductControlResource.AGENT_ACTIVITY, fingerprint
        )
        if isinstance(pinned, ProductControlFailure):
            return ListAgentActivityResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=pinned,
            )
        snapshot, source_failure = self._load_snapshot(pinned)
        if source_failure is not None:
            return ListAgentActivityResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        selected = [
            receipt
            for receipt in snapshot.receipts
            if _activity_matches(request, receipt)
        ]
        selected.sort(key=lambda receipt: receipt.receipt_id)
        selected.sort(key=lambda receipt: receipt.recorded_at, reverse=True)
        publications = _publications_by_receipt(snapshot)
        page, next_offset = _page(selected, request.cursor, request.page_size)
        return ListAgentActivityResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            snapshot_id=snapshot.snapshot_id,
            captured_at=snapshot.captured_at,
            items=tuple(
                _activity_read(receipt, publications)
                for receipt in page
            ),
            next_cursor=_next_cursor(
                ProductControlResource.AGENT_ACTIVITY,
                snapshot.snapshot_id,
                next_offset,
                fingerprint,
                selected,
            ),
        )

    def get_agent_activity(
        self, request: GetAgentActivityRequest
    ) -> GetAgentActivityResponse:
        """Return one exact accepted activity read model."""

        _require_request(
            request, GetAgentActivityRequest, "get_agent_activity"
        )
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return GetAgentActivityResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        snapshot, source_failure = self._load_snapshot(request.snapshot_id)
        if source_failure is not None:
            return GetAgentActivityResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        for receipt in snapshot.receipts:
            if receipt.receipt_id == request.receipt_id:
                return GetAgentActivityResponse(
                    contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                    activity=_activity_read(
                        receipt, _publications_by_receipt(snapshot)
                    )
                )
        return GetAgentActivityResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            failure=_failure_not_found(),
        )

    # -- candidate explanation (V3-04C) ---------------------------------------

    def explain_candidate(
        self, request: ExplainCandidateRequest
    ) -> ExplainCandidateResponse:
        """Explain one candidate: current truth plus bounded event page.

        One deterministic query over the same pinned snapshot the
        list/get reads serve: the exact current candidate read model,
        the typed origin, the exact lineage anchor, the total complete
        event count, and one bounded page of the ordered safe event
        reads sliced from the timeline the snapshot already carries.
        The complete history is validated before any page is sliced —
        by the snapshot's own construction and the store capture
        behind it — and a present candidate without exactly one
        complete matching timeline fails closed as source corruption,
        never as absence (L-012) and never as a partial explanation.
        """

        _require_request(request, ExplainCandidateRequest, "explain_candidate")
        failure = _unsupported_version_failure(request)
        if failure is not None:
            return ExplainCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=failure,
            )
        if request.cursor is not None and request.snapshot_id is not None:
            return ExplainCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=_failure_invalid_cursor(),
            )
        fingerprint = _explain_query_fingerprint(request)
        pinned = _cursor_binding(
            request.cursor,
            ProductControlResource.CANDIDATE_EXPLANATION,
            fingerprint,
        )
        if isinstance(pinned, ProductControlFailure):
            return ExplainCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=pinned,
            )
        pinned_id = request.snapshot_id if pinned is None else pinned
        snapshot, source_failure = self._load_snapshot(pinned_id)
        if source_failure is not None:
            return ExplainCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=source_failure,
            )
        candidate = None
        for item in snapshot.candidates:
            if item.identity.candidate_id == request.candidate_id:
                candidate = item
                break
        if candidate is None:
            return ExplainCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=_failure_not_found(),
            )
        timeline = None
        for item in snapshot.candidate_timelines:
            if item.candidate_id == request.candidate_id:
                timeline = item
                break
        if timeline is None:
            return ExplainCandidateResponse(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                failure=ProductControlFailure(
                    ProductControlFailureCode.SOURCE_CORRUPT
                ),
            )
        events = list(timeline.events)
        page, next_offset = _page(events, request.cursor, request.page_size)
        return ExplainCandidateResponse(
            contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
            snapshot_id=snapshot.snapshot_id,
            captured_at=snapshot.captured_at,
            explanation=CandidateExplanationRead(
                contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                candidate=CandidateRead(
                    contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
                    candidate=candidate,
                    required_action=project_candidate_required_action(
                        candidate
                    ),
                ),
                origin=timeline.origin,
                anchor=timeline.anchor,
                total_event_count=len(events),
                events=tuple(page),
            ),
            next_cursor=_next_cursor(
                ProductControlResource.CANDIDATE_EXPLANATION,
                snapshot.snapshot_id,
                next_offset,
                fingerprint,
                events,
            ),
        )

    # -- shared loading ------------------------------------------------------

    def _load_snapshot(
        self, pinned_id: str | None
    ) -> tuple[ProductControlSnapshot | None, ProductControlFailure | None]:
        """Invoke the port exactly once and map every outcome safely.

        The typed unavailable/corrupt exceptions map to their codes; any
        other ordinary exception maps to the fixed safe
        source-unavailable result without rendering its text;
        ``BaseException`` values are never caught. ``None`` means the
        requested snapshot is unavailable (a ``None`` current return is
        a broken port and fails closed as unavailable), a non-snapshot
        value is corruption, and a returned snapshot id that differs
        from the requested one is corruption — never a rebinding.
        """

        try:
            snapshot = self._port.load(pinned_id)
        except ProductControlSourceUnavailable:
            return None, ProductControlFailure(
                ProductControlFailureCode.SOURCE_UNAVAILABLE
            )
        except ProductControlSourceCorrupt:
            return None, ProductControlFailure(
                ProductControlFailureCode.SOURCE_CORRUPT
            )
        except Exception:
            return None, ProductControlFailure(
                ProductControlFailureCode.SOURCE_UNAVAILABLE
            )
        if snapshot is None:
            return None, ProductControlFailure(
                ProductControlFailureCode.SOURCE_UNAVAILABLE
                if pinned_id is None
                else ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
            )
        if type(snapshot) is not ProductControlSnapshot:
            return None, ProductControlFailure(
                ProductControlFailureCode.SOURCE_CORRUPT
            )
        if pinned_id is not None and snapshot.snapshot_id != pinned_id:
            return None, ProductControlFailure(
                ProductControlFailureCode.SOURCE_CORRUPT
            )
        return snapshot, None


# -- private query, ordering, and pagination helpers -------------------------


def _require_request(
    request: object, request_type: type, operation: str
) -> None:
    if type(request) is not request_type:
        raise TypeError(f"{operation} requires an exact {request_type.__name__}")


def _unsupported_version_failure(
    request: ListCandidatesRequest
    | GetCandidateRequest
    | ListJobsRequest
    | GetJobRequest
    | ListAgentActivityRequest
    | GetAgentActivityRequest
    | ExplainCandidateRequest,
) -> ProductControlFailure | None:
    if (
        request.contract_version
        != PRODUCT_CONTROL_READ_CONTRACT_VERSION
    ):
        return ProductControlFailure(
            ProductControlFailureCode.UNSUPPORTED_CONTRACT_VERSION
        )
    return None


def _cursor_binding(
    cursor: ProductControlCursor | None,
    resource: ProductControlResource,
    fingerprint: str,
) -> str | None | ProductControlFailure:
    """Validate one cursor against its query; return the pinned id."""

    if cursor is None:
        return None
    if (
        cursor.contract_version != PRODUCT_CONTROL_READ_CONTRACT_VERSION
        or cursor.resource is not resource
        or cursor.query_fingerprint != fingerprint
    ):
        return ProductControlFailure(ProductControlFailureCode.INVALID_CURSOR)
    return cursor.snapshot_id


def _candidate_matches(
    request: ListCandidatesRequest, candidate: Candidate
) -> bool:
    if request.states is not None and candidate.state not in request.states:
        return False
    if (
        request.workflow_id is not None
        and candidate.identity.workflow_id != request.workflow_id
    ):
        return False
    if (
        request.market_id is not None
        and candidate.identity.market_id != request.market_id
    ):
        return False
    return True


def _job_matches(request: ListJobsRequest, job: DomainJob) -> bool:
    if request.statuses is not None and job.status not in request.statuses:
        return False
    if request.job_type is not None and job.identity.job_type != (
        request.job_type
    ):
        return False
    if (
        request.subject_type is not None
        and job.identity.subject_type is not request.subject_type
    ):
        return False
    if (
        request.subject_id is not None
        and job.identity.subject_id != request.subject_id
    ):
        return False
    return True


def _activity_matches(
    request: ListAgentActivityRequest, receipt: AgentAcceptanceReceipt
) -> bool:
    identity = receipt.task.identity
    if (
        request.task_type is not None
        and identity.task_type != request.task_type
    ):
        return False
    if (
        request.subject_id is not None
        and identity.subject_id != request.subject_id
    ):
        return False
    return True


def _page(
    ordered: list, cursor: ProductControlCursor | None, page_size: int
) -> tuple[list, int]:
    """Deterministically slice one page; the caller decides the cursor."""

    offset = 0 if cursor is None else cursor.next_offset
    end = offset + page_size
    return ordered[offset:end], end


def _next_cursor(
    resource: ProductControlResource,
    snapshot_id: str,
    next_offset: int,
    fingerprint: str,
    selected: list,
) -> ProductControlCursor | None:
    if next_offset is None or next_offset >= len(selected):
        return None
    return ProductControlCursor(
        contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
        resource=resource,
        snapshot_id=snapshot_id,
        next_offset=next_offset,
        query_fingerprint=fingerprint,
    )


def _publications_by_receipt(
    snapshot: ProductControlSnapshot,
) -> dict[str, list[AgentPublicationRead]]:
    joined: dict[str, list[AgentPublicationRead]] = {}
    for record in snapshot.publications:
        joined.setdefault(record.intent.receipt_id, []).append(
            AgentPublicationRead.from_record(record)
        )
    for reads in joined.values():
        reads.sort(
            key=lambda read: (read.prepared_at, read.publication_id)
        )
    return joined


def _activity_read(
    receipt: AgentAcceptanceReceipt,
    publications: dict[str, list[AgentPublicationRead]],
) -> AcceptedAgentActivityRead:
    return AcceptedAgentActivityRead(
        contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
        receipt_id=receipt.receipt_id,
        semantic_fingerprint=receipt.semantic_fingerprint,
        checked_at=receipt.checked_at,
        recorded_at=receipt.recorded_at,
        result=receipt.result,
        publications=tuple(publications.get(receipt.receipt_id, ())),
    )


def _failure_not_found() -> ProductControlFailure:
    return ProductControlFailure(ProductControlFailureCode.NOT_FOUND)


def _failure_invalid_cursor() -> ProductControlFailure:
    return ProductControlFailure(ProductControlFailureCode.INVALID_CURSOR)


def _candidate_explanation_fingerprint(candidate_id: str) -> str:
    # The explanation query identity is exactly the candidate id; page
    # size is not query identity, consistent with every existing page.
    return _query_fingerprint(
        ProductControlResource.CANDIDATE_EXPLANATION,
        {"candidate_id": candidate_id},
    )


def _explain_query_fingerprint(request: ExplainCandidateRequest) -> str:
    return _candidate_explanation_fingerprint(request.candidate_id)


def _candidate_query_fingerprint(request: ListCandidatesRequest) -> str:
    return _query_fingerprint(
        ProductControlResource.CANDIDATES,
        {
            "states": _sorted_enum_values(request.states),
            "workflow_id": request.workflow_id,
            "market_id": request.market_id,
        },
    )


def _job_query_fingerprint(request: ListJobsRequest) -> str:
    return _query_fingerprint(
        ProductControlResource.JOBS,
        {
            "statuses": _sorted_enum_values(request.statuses),
            "job_type": request.job_type,
            "subject_type": (
                None
                if request.subject_type is None
                else request.subject_type.value
            ),
            "subject_id": request.subject_id,
        },
    )


def _activity_query_fingerprint(request: ListAgentActivityRequest) -> str:
    return _query_fingerprint(
        ProductControlResource.AGENT_ACTIVITY,
        {
            "task_type": request.task_type,
            "subject_id": request.subject_id,
        },
    )


def _sorted_enum_values(
    members: tuple | None,
) -> list[str] | None:
    if members is None:
        return None
    return sorted(member.value for member in members)


def _query_fingerprint(
    resource: ProductControlResource, filters: dict[str, object]
) -> str:
    """SHA-256 over the canonical domain-separated query payload."""

    payload = {
        "$schema": PRODUCT_CONTROL_QUERY_SCHEMA,
        "contract_version": PRODUCT_CONTROL_READ_CONTRACT_VERSION,
        "resource": resource.value,
        "filters": filters,
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# -- private strict field checks ----------------------------------------------


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None


def _require_exact_int(name: str, value: int) -> None:
    if type(value) is not int:
        _reject(f"{name} must be an exact integer")


def _require_contract_version(name: str, value: int) -> None:
    """Require the exact V1 contract version every public response and
    read model carries; bool, non-int, and unsupported values fail."""

    if type(value) is not int or value != PRODUCT_CONTROL_READ_CONTRACT_VERSION:
        _reject(
            f"{name} must be exactly"
            f" {PRODUCT_CONTROL_READ_CONTRACT_VERSION}"
        )


def _require_nonnegative_int(name: str, value: int) -> None:
    if type(value) is not int or value < 0:
        _reject(f"{name} must be a non-negative integer")


def _require_page_size(name: str, value: int) -> None:
    if (
        type(value) is not int
        or not 1 <= value <= PRODUCT_CONTROL_MAX_PAGE_SIZE
    ):
        _reject(
            f"{name} must be an integer between 1 and"
            f" {PRODUCT_CONTROL_MAX_PAGE_SIZE}"
        )


def _require_snapshot_id(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > PRODUCT_CONTROL_SNAPSHOT_ID_MAX_LENGTH
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be a bounded canonical snapshot id")


def _require_optional_snapshot_id(name: str, value: str | None) -> None:
    if value is not None:
        _require_snapshot_id(name, value)


def _require_query_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > PRODUCT_CONTROL_QUERY_TEXT_MAX_LENGTH
        or any(not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be bounded nonblank text")


def _require_optional_query_text(name: str, value: str | None) -> None:
    if value is not None:
        _require_query_text(name, value)


def _require_projected_text(name: str, value: str) -> None:
    """Mirror the authoritative nonblank-text rule; add no second truth."""

    if not isinstance(value, str) or not value.strip():
        _reject(f"{name} must be non-empty text")


def _require_optional_projected_text(name: str, value: str | None) -> None:
    if value is not None:
        _require_projected_text(name, value)


def _require_minted_utc(name: str, value: datetime) -> None:
    """Require the exact UTC ``datetime`` this contract itself mints."""

    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_utc(name: str, value: datetime) -> None:
    """Require an aware zero-offset ``datetime`` for projected values."""

    offset = value.utcoffset() if isinstance(value, datetime) else None
    if offset != timedelta(0):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_optional_utc(name: str, value: datetime | None) -> None:
    if value is not None:
        _require_utc(name, value)


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_digest_tuple(name: str, value: tuple[str, ...]) -> None:
    """Ordered evidence digests: an exact non-empty tuple of hex64."""

    if type(value) is not tuple or not value:
        _reject(f"{name} must be a non-empty tuple")
    for digest in value:
        if (
            type(digest) is not str
            or len(digest) != 64
            or any(char not in _HEX_DIGITS for char in digest)
        ):
            _reject(f"{name} must contain lowercase SHA-256 hex digests")


def _require_optional_hex64(name: str, value: str | None) -> None:
    if value is not None:
        _require_hex64(name, value)


def _require_tuple_of(
    name: str, value: tuple, item_type: type, item_name: str
) -> None:
    if type(value) is not tuple:
        _reject(f"{name} must be a tuple")
    for item in value:
        if type(item) is not item_type:
            _reject(f"{name} items must be {item_name} values")


def _require_enum_tuple(name: str, value: tuple, enum_type: type) -> None:
    if type(value) is not tuple:
        _reject(f"{name} must be a tuple")
    if not value:
        _reject(f"{name} must not be empty when provided")
    seen: set = set()
    for member in value:
        if type(member) is not enum_type:
            _reject(f"{name} members must be exact {enum_type.__name__} values")
        if member in seen:
            _reject(f"{name} must not repeat a member")
        seen.add(member)


def _require_unique(name: str, ids: list[str]) -> None:
    if len(set(ids)) != len(ids):
        _reject(f"{name} must not repeat an entity id")


def _require_optional_cursor(name: str, value: ProductControlCursor | None) -> None:
    if value is not None and type(value) is not ProductControlCursor:
        _reject(f"{name} must be a ProductControlCursor")


def _require_list_response_shape(
    *,
    kind: str,
    resource: ProductControlResource,
    contract_version: int,
    snapshot_id: str | None,
    captured_at: datetime | None,
    items: tuple,
    item_type: type,
    item_name: str,
    next_cursor: ProductControlCursor | None,
    failure: ProductControlFailure | None,
) -> None:
    _require_contract_version("contract_version", contract_version)
    if failure is None:
        _require_snapshot_id("snapshot_id", snapshot_id)
        _require_minted_utc("captured_at", captured_at)
        _require_tuple_of("items", items, item_type, item_name)
        if next_cursor is not None:
            # Exact-type validation must precede every dereference, so
            # a mistyped cursor is the fixed secret-safe rejection and
            # never an attribute error.
            _require_optional_cursor("next_cursor", next_cursor)
            if (
                next_cursor.contract_version
                != PRODUCT_CONTROL_READ_CONTRACT_VERSION
                or next_cursor.resource is not resource
                or next_cursor.snapshot_id != snapshot_id
                or next_cursor.next_offset < 1
            ):
                _reject(f"{kind} next_cursor must bind this response")
    else:
        if type(failure) is not ProductControlFailure:
            _reject(f"{kind} failure must be a ProductControlFailure")
        if (
            snapshot_id is not None
            or captured_at is not None
            or items != ()
            or next_cursor is not None
        ):
            _reject(f"{kind} failure responses carry no success fields")


def _require_get_response_shape(
    *,
    kind: str,
    contract_version: int,
    value: object,
    value_type: type,
    failure: ProductControlFailure | None,
) -> None:
    _require_contract_version("contract_version", contract_version)
    if failure is None:
        if type(value) is not value_type:
            _reject(
                f"{kind} success requires exactly one"
                f" {value_type.__name__}"
            )
    else:
        if type(failure) is not ProductControlFailure:
            _reject(f"{kind} failure must be a ProductControlFailure")
        if value is not None:
            _reject(f"{kind} failure responses carry no success value")
