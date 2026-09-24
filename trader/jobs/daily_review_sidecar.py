"""Pure V3-04V1 daily-review sidecar occurrence/checkpoint contracts.

This module freezes the domain half of exactly one authority boundary:
an occurrence-scoped ``daily_review.sidecar`` parent ``DomainJob`` may
be registered once as a durable sidecar occurrence, and that occurrence
may append a strict, hash-bound checkpoint chain across the four
deterministic phase boundaries ``prepare``/``spawn``/``collect``/
``finalize``, each as one ``intent`` row followed by one ``completed``
row. The parent job remains the sole owner of operational scheduling,
deadline, attempts, lease, reclaim, and terminal status; this module
owns only the frozen value shapes of the sidecar facts. It executes no
phase, calls no Agent backend, reconciles no completeness, authorizes
no delivery, selects no routing, schedules no runtime, and exposes no
Product Control surface — those are later V3-04V sub-slices.

The exact fixed chain is the only valid sequence (no skip, reorder,
duplicate phase/kind, alternate edge, update, delete, replace, or
repair exists):

.. code-block:: text

    1 prepare  intent     (no predecessor)
    2 prepare  completed  <- 1
    3 spawn    intent     <- 2
    4 spawn    completed  <- 3
    5 collect  intent     <- 4
    6 collect  completed  <- 5
    7 finalize intent     <- 6
    8 finalize completed  <- 7

``SidecarEvidenceRef`` is the opaque ref/sha256 evidence pair,
``SidecarCheckpointCommand`` is the append request — it carries the
``occurrence_id`` identity/binding of the registered occurrence it
targets, and the claim token is an ownership capability input excluded
from ``repr`` and from every persisted payload, fingerprint, and record
— ``SidecarCheckpointRecord`` is the immutable typed read of one
committed checkpoint, and ``DailyReviewSidecarOccurrence`` is the
immutable typed read of one registration plus its ordered checkpoint
prefix. Direct construction is strict and non-coercing: exact built-in
``str``/``int``/``datetime`` types only (never subclasses or ``bool``),
datetimes carry the exact ``timezone`` UTC zone, enums require their
exact member classes, digests are lowercase SHA-256, identifiers are
bounded nonblank strings, evidence is an exact non-empty tuple of exact
``SidecarEvidenceRef`` values with no duplicate or conflicting ref,
nested objects require their exact class (``DomainJob``,
``SidecarEvidenceRef``, ``SidecarCheckpointRecord``), and every record
binds the fixed sequence/phase/kind row and the paired predecessor
fields. Rejections are fixed text that never echoes the rejected value,
so a mistyped secret-bearing payload cannot leak into logs. The module
imports only the standard library and its own ``trader.jobs``
contracts; the canonical fingerprints, derived checkpoint ids, and
strict row codecs live in
:mod:`trader.persistence.sidecar_checkpoint`.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from trader.jobs.job import DomainJob, JobSubjectType

#: Exact job type of the one occurrence-scoped parent DomainJob.
DAILY_REVIEW_SIDECAR_JOB_TYPE = "daily_review.sidecar"

#: Exact schema version of one occurrence registration row.
SIDECAR_OCCURRENCE_SCHEMA_VERSION = 1

#: Exact schema version of one checkpoint row.
SIDECAR_CHECKPOINT_SCHEMA_VERSION = 1

#: Bound for every sidecar identifier/ref text field.
SIDECAR_IDENTIFIER_MAX_LENGTH = 256


class SidecarPhase(StrEnum):
    """Typed phase of one deterministic sidecar boundary."""

    PREPARE = "prepare"
    SPAWN = "spawn"
    COLLECT = "collect"
    FINALIZE = "finalize"


class SidecarCheckpointKind(StrEnum):
    """Typed kind of one deterministic sidecar boundary."""

    INTENT = "intent"
    COMPLETED = "completed"


#: The one fixed checkpoint order: index + 1 is the sequence. Any other
#: phase/kind/sequence/predecessor combination is invalid by contract.
SIDECAR_CHECKPOINT_SEQUENCE: tuple[tuple[SidecarPhase, SidecarCheckpointKind], ...] = (
    (SidecarPhase.PREPARE, SidecarCheckpointKind.INTENT),
    (SidecarPhase.PREPARE, SidecarCheckpointKind.COMPLETED),
    (SidecarPhase.SPAWN, SidecarCheckpointKind.INTENT),
    (SidecarPhase.SPAWN, SidecarCheckpointKind.COMPLETED),
    (SidecarPhase.COLLECT, SidecarCheckpointKind.INTENT),
    (SidecarPhase.COLLECT, SidecarCheckpointKind.COMPLETED),
    (SidecarPhase.FINALIZE, SidecarCheckpointKind.INTENT),
    (SidecarPhase.FINALIZE, SidecarCheckpointKind.COMPLETED),
)


def sidecar_boundary_for_sequence(
    sequence: int,
) -> tuple[SidecarPhase, SidecarCheckpointKind]:
    """Return the one fixed ``(phase, kind)`` boundary of ``sequence``."""

    if type(sequence) is not int or not 1 <= sequence <= len(
        SIDECAR_CHECKPOINT_SEQUENCE
    ):
        raise ValueError("sequence must be an integer in the fixed chain 1..8")
    return SIDECAR_CHECKPOINT_SEQUENCE[sequence - 1]


@dataclass(frozen=True, slots=True)
class SidecarEvidenceRef:
    """One opaque evidence binding: a ref plus its lowercase SHA-256."""

    ref: str
    sha256: str

    def __post_init__(self) -> None:
        _require_text("ref", self.ref)
        _require_hex64("sha256", self.sha256)


@dataclass(frozen=True, slots=True)
class SidecarCheckpointCommand:
    """One immutable checkpoint append request; fail-closed on construction.

    ``occurrence_id`` is the identity/binding of the registered
    occurrence the append targets: every replay and write decision is
    resolved inside exactly that occurrence, it participates in the
    checkpoint semantic fingerprint, and it must agree with the stored
    registration. The claim token is an ownership capability input
    only: it is never rendered (excluded from ``repr``) and never
    persisted, fingerprinted, or exposed by any read value.
    ``predecessor_checkpoint_id`` is null exactly for the prepare
    intent, the only chain anchor.
    """

    occurrence_id: str
    phase: SidecarPhase
    kind: SidecarCheckpointKind
    idempotency_key: str
    operation_key: str
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)
    predecessor_checkpoint_id: str | None
    evidence: tuple[SidecarEvidenceRef, ...]

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.phase) is not SidecarPhase:
            raise ValueError("phase must be a SidecarPhase member")
        if type(self.kind) is not SidecarCheckpointKind:
            raise ValueError("kind must be a SidecarCheckpointKind member")
        _require_text("idempotency_key", self.idempotency_key)
        _require_text("operation_key", self.operation_key)
        _require_counter("expected_attempt_count", self.expected_attempt_count)
        if self.expected_attempt_count < 0:
            raise ValueError("expected_attempt_count cannot be negative")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)
        _require_optional_text(
            "predecessor_checkpoint_id", self.predecessor_checkpoint_id
        )
        _require_evidence(self.evidence)
        anchor = (self.phase, self.kind) == (
            SidecarPhase.PREPARE,
            SidecarCheckpointKind.INTENT,
        )
        if anchor != (self.predecessor_checkpoint_id is None):
            raise ValueError(
                "predecessor_checkpoint_id is null exactly for the "
                "prepare intent boundary"
            )


@dataclass(frozen=True, slots=True)
class SidecarCheckpointRecord:
    """One immutable typed read of a committed checkpoint row.

    Construction validates the frozen value shape and the fixed
    sequence/phase/kind/predecessor binding; the canonical semantic
    fingerprint, the derived checkpoint id, and the canonical evidence
    payload are proven by the persistence codec on every read.
    ``recorded_at`` is store-observed time and never carries semantics.
    """

    checkpoint_id: str
    schema_version: int
    occurrence_id: str
    parent_job_id: str
    sequence: int
    phase: SidecarPhase
    kind: SidecarCheckpointKind
    idempotency_key: str
    operation_key: str
    semantic_fingerprint: str
    authorized_attempt_count: int
    occurred_at: datetime
    recorded_at: datetime
    predecessor_checkpoint_id: str | None
    predecessor_fingerprint: str | None
    evidence: tuple[SidecarEvidenceRef, ...]

    def __post_init__(self) -> None:
        _require_text("checkpoint_id", self.checkpoint_id)
        if (
            type(self.schema_version) is not int
            or self.schema_version != SIDECAR_CHECKPOINT_SCHEMA_VERSION
        ):
            raise ValueError(
                "schema_version must be the exact sidecar checkpoint "
                "schema version"
            )
        _require_text("occurrence_id", self.occurrence_id)
        _require_text("parent_job_id", self.parent_job_id)
        if type(self.sequence) is not int or not 1 <= self.sequence <= len(
            SIDECAR_CHECKPOINT_SEQUENCE
        ):
            raise ValueError("sequence must be an integer in the fixed chain 1..8")
        if type(self.phase) is not SidecarPhase:
            raise ValueError("phase must be a SidecarPhase member")
        if type(self.kind) is not SidecarCheckpointKind:
            raise ValueError("kind must be a SidecarCheckpointKind member")
        if sidecar_boundary_for_sequence(self.sequence) != (self.phase, self.kind):
            raise ValueError(
                "the phase/kind pair does not match the fixed checkpoint "
                "sequence"
            )
        _require_text("idempotency_key", self.idempotency_key)
        _require_text("operation_key", self.operation_key)
        _require_hex64("semantic_fingerprint", self.semantic_fingerprint)
        _require_counter("authorized_attempt_count", self.authorized_attempt_count)
        if self.authorized_attempt_count < 1:
            raise ValueError("authorized_attempt_count must be positive")
        _require_utc("occurred_at", self.occurred_at)
        _require_utc("recorded_at", self.recorded_at)
        _require_optional_text(
            "predecessor_checkpoint_id", self.predecessor_checkpoint_id
        )
        _require_optional_hex64(
            "predecessor_fingerprint", self.predecessor_fingerprint
        )
        _require_evidence(self.evidence)
        if (self.predecessor_checkpoint_id is None) != (
            self.predecessor_fingerprint is None
        ):
            raise ValueError(
                "predecessor fields must be either both present or both absent"
            )
        if (self.sequence == 1) != (self.predecessor_checkpoint_id is None):
            raise ValueError(
                "only the prepare intent boundary carries no predecessor"
            )


@dataclass(frozen=True, slots=True)
class DailyReviewSidecarOccurrence:
    """One immutable typed read of a registration and its checkpoint prefix.

    Binds the exact parent-job contract (the sidecar job type, the
    occurrence subject, and the subject/occurrence identity agreement),
    the immutable parent fingerprint, the registration time, and the
    ordered checkpoint prefix with sequences exactly ``1..n`` and every
    record bound to this occurrence and parent job. The parent snapshot
    is the current projection at read time; registration itself is
    anchored on the initially reachable scheduled snapshot.
    """

    occurrence_id: str
    occurrence_schema_version: int
    parent_job: DomainJob
    parent_job_fingerprint: str
    registered_at: datetime
    checkpoints: tuple[SidecarCheckpointRecord, ...]

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        if (
            type(self.occurrence_schema_version) is not int
            or self.occurrence_schema_version != SIDECAR_OCCURRENCE_SCHEMA_VERSION
        ):
            raise ValueError(
                "occurrence_schema_version must be the exact sidecar "
                "occurrence schema version"
            )
        if type(self.parent_job) is not DomainJob:
            raise ValueError("parent_job must be a DomainJob")
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_utc("registered_at", self.registered_at)
        identity = self.parent_job.identity
        if identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE:
            raise ValueError("parent_job must carry the daily_review.sidecar type")
        if identity.subject_type is not JobSubjectType.OCCURRENCE:
            raise ValueError("parent_job must be scoped to the occurrence subject")
        if identity.subject_id != self.occurrence_id:
            raise ValueError("parent_job subject must equal the occurrence id")
        if type(self.checkpoints) is not tuple:
            raise ValueError("checkpoints must be a tuple")
        for position, record in enumerate(self.checkpoints, start=1):
            if type(record) is not SidecarCheckpointRecord:
                raise ValueError("checkpoints items must be checkpoint records")
            if record.occurrence_id != self.occurrence_id:
                raise ValueError(
                    "a checkpoint record is bound to a different occurrence"
                )
            if record.parent_job_id != identity.job_id:
                raise ValueError(
                    "a checkpoint record is bound to a different parent job"
                )
            if record.sequence != position:
                raise ValueError(
                    "checkpoints must be the exact prefix 1..n of the fixed "
                    "chain"
                )


def require_sidecar_parent_contract(job: DomainJob) -> None:
    """Require the exact sidecar parent-job identity contract.

    The one parent of a sidecar occurrence carries the exact
    ``daily_review.sidecar`` job type and the occurrence subject type;
    its ``subject_id`` is the sidecar occurrence id. Every other shape
    is rejected with fixed text before any registration write.
    """

    if type(job) is not DomainJob:
        raise ValueError("a sidecar occurrence parent must be DomainJob")
    identity = job.identity
    if identity.job_type != DAILY_REVIEW_SIDECAR_JOB_TYPE:
        raise ValueError(
            "a sidecar occurrence parent must carry the exact "
            "daily_review.sidecar job type"
        )
    if identity.subject_type is not JobSubjectType.OCCURRENCE:
        raise ValueError(
            "a sidecar occurrence parent must use the occurrence subject type"
        )


def _require_evidence(evidence: tuple[SidecarEvidenceRef, ...]) -> None:
    if type(evidence) is not tuple or not evidence:
        raise ValueError("evidence must be a non-empty tuple of evidence refs")
    seen: set[str] = set()
    for item in evidence:
        if type(item) is not SidecarEvidenceRef:
            raise ValueError("evidence items must be SidecarEvidenceRef values")
        if item.ref in seen:
            raise ValueError("evidence refs must not repeat")
        seen.add(item.ref)


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        raise ValueError(f"{name} must be bounded non-empty text")


def _require_optional_text(name: str, value: str | None) -> None:
    if value is not None:
        _require_text(name, value)


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        raise ValueError(f"{name} must be a UTC-aware datetime")


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")


def _require_optional_hex64(name: str, value: str | None) -> None:
    if value is not None:
        _require_hex64(name, value)


def _require_counter(name: str, value: int) -> None:
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
