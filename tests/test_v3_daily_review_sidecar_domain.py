"""Focused V3-04V1 pure daily-review sidecar domain/codec contracts.

Covers the frozen value shapes of ``trader/jobs/daily_review_sidecar.py``
and the canonical serialization of
``trader/persistence/sidecar_checkpoint.py``: the exact constants and
wire values, the fixed 1..8 phase/kind chain, strict non-coercing
construction with fixed secret-safe rejections, the claim-token
capability hygiene (excluded from ``repr``, fingerprints, and derived
ids), the immutable parent-job fingerprint coverage, the checkpoint
semantic fingerprint exclusions, the deterministic checkpoint id, the
strict row decoders over hand-shaped rows (the SQL CHECK fences cannot
be bypassed through SQLite, so enum/version corruption is proven at the
codec boundary), and the pure chain validator. Everything runs against
in-memory values and ``tmp_path``-isolated stores only; no V2 data, no
Agent backend, no network, no subprocess, no production path.
"""

import ast
import json
import traceback
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_CHECKPOINT_SEQUENCE,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarOccurrence,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    require_sidecar_parent_contract,
    sidecar_boundary_for_sequence,
)
from trader.persistence.errors import (
    SidecarCheckpointCorruption,
    SidecarOccurrenceCorruption,
)
from trader.persistence.serialization import format_utc
from trader.persistence.sidecar_checkpoint import (
    SIDECAR_CHECKPOINT_ID_PREFIX,
    SIDECAR_CHECKPOINT_SEMANTIC_SCHEMA,
    SIDECAR_PARENT_FINGERPRINT_SCHEMA,
    daily_review_sidecar_parent_fingerprint,
    decode_sidecar_checkpoint_row,
    decode_sidecar_occurrence_row,
    derive_sidecar_checkpoint_id,
    encode_sidecar_evidence,
    require_sidecar_checkpoint_id,
    sidecar_checkpoint_semantic_fingerprint,
    sidecar_command_semantic_fingerprint,
    validate_sidecar_checkpoint_chain,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)
FURTHER = NOW + timedelta(minutes=10)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SECRET = "s3cr3t-SENTINEL-zzz"
MICROSECOND = timedelta(microseconds=1)


def _evidence(*names: str) -> tuple[SidecarEvidenceRef, ...]:
    return tuple(
        SidecarEvidenceRef(ref=f"evidence://{name}", sha256=SHA_B)
        for name in names
    )


def _sidecar_job(
    *,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
    status: JobStatus = JobStatus.SCHEDULED,
) -> DomainJob:
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=occurrence_id,
            idempotency_key=f"idem-{job_id}",
        ),
        status=status,
        scheduled_at=NOW,
        deadline_at=NOW + timedelta(hours=4),
        attempt_count=0,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW - timedelta(minutes=5),
    )


def _prepare_intent_command(
    *, key: str = "pi-1", operation: str = "op-prepare"
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id="occ-dr-1",
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key=key,
        operation_key=operation,
        expected_attempt_count=1,
        occurred_at=LATER,
        claim_token=SECRET,
        predecessor_checkpoint_id=None,
        evidence=_evidence("prepare-intent"),
    )


def _record(
    *,
    sequence: int = 1,
    fingerprint: str = SHA_C,
    predecessor_checkpoint_id: str | None = None,
    predecessor_fingerprint: str | None = None,
    idempotency_key: str = "pi-1",
    operation_key: str = "op-prepare",
    authorized_attempt_count: int = 1,
) -> SidecarCheckpointRecord:
    phase, kind = sidecar_boundary_for_sequence(sequence)
    return SidecarCheckpointRecord(
        checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
        schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
        occurrence_id="occ-dr-1",
        parent_job_id="job-dr-1",
        sequence=sequence,
        phase=phase,
        kind=kind,
        idempotency_key=idempotency_key,
        operation_key=operation_key,
        semantic_fingerprint=fingerprint,
        authorized_attempt_count=authorized_attempt_count,
        occurred_at=LATER,
        recorded_at=FURTHER,
        predecessor_checkpoint_id=predecessor_checkpoint_id,
        predecessor_fingerprint=predecessor_fingerprint,
        evidence=_evidence(f"step-{sequence}"),
    )


def _occurrence(
    checkpoints: tuple[SidecarCheckpointRecord, ...] = (),
) -> DailyReviewSidecarOccurrence:
    return DailyReviewSidecarOccurrence(
        occurrence_id="occ-dr-1",
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=_sidecar_job(),
        parent_job_fingerprint=SHA_C,
        registered_at=NOW,
        checkpoints=checkpoints,
    )


# -- frozen constants and the fixed chain ------------------------------------


def test_wire_values_and_constants_are_frozen() -> None:
    assert DAILY_REVIEW_SIDECAR_JOB_TYPE == "daily_review.sidecar"
    assert SIDECAR_OCCURRENCE_SCHEMA_VERSION == 1
    assert SIDECAR_CHECKPOINT_SCHEMA_VERSION == 1
    assert [phase.value for phase in SidecarPhase] == [
        "prepare",
        "spawn",
        "collect",
        "finalize",
    ]
    assert [kind.value for kind in SidecarCheckpointKind] == [
        "intent",
        "completed",
    ]
    assert SIDECAR_CHECKPOINT_SEQUENCE == (
        (SidecarPhase.PREPARE, SidecarCheckpointKind.INTENT),
        (SidecarPhase.PREPARE, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.SPAWN, SidecarCheckpointKind.INTENT),
        (SidecarPhase.SPAWN, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.COLLECT, SidecarCheckpointKind.INTENT),
        (SidecarPhase.COLLECT, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.FINALIZE, SidecarCheckpointKind.INTENT),
        (SidecarPhase.FINALIZE, SidecarCheckpointKind.COMPLETED),
    )
    assert sidecar_boundary_for_sequence(1) == (
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.INTENT,
    )
    assert sidecar_boundary_for_sequence(8) == (
        SidecarPhase.FINALIZE,
        SidecarCheckpointKind.COMPLETED,
    )
    for bad in (0, 9, -1, True, 1.0, "1", None):
        with pytest.raises(ValueError):
            sidecar_boundary_for_sequence(bad)


def test_sidecar_evidence_ref_is_strict_and_non_coercing() -> None:
    assert SidecarEvidenceRef(ref="evidence://x", sha256=SHA_B).ref == (
        "evidence://x"
    )
    for ref in ("", "  ", 5, None, b"evidence://x"):
        with pytest.raises(ValueError, match="ref must be bounded non-empty"):
            SidecarEvidenceRef(ref=ref, sha256=SHA_B)
    for digest in ("", "A" * 64, SHA_B[:-1], 7, None, SHA_A.upper()):
        with pytest.raises(ValueError, match="sha256 must be a lowercase"):
            SidecarEvidenceRef(ref="evidence://x", sha256=digest)


def test_command_rejects_non_members_and_coercions() -> None:
    def build(**overrides):
        payload = dict(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key="pi-1",
            operation_key="op-prepare",
            expected_attempt_count=1,
            occurred_at=LATER,
            claim_token="token",
            predecessor_checkpoint_id=None,
            evidence=_evidence("one"),
        )
        payload.update(overrides)
        return SidecarCheckpointCommand(**payload)

    with pytest.raises(ValueError, match="occurrence_id"):
        build(occurrence_id="  ")
    with pytest.raises(ValueError, match="phase must be a SidecarPhase"):
        build(phase="prepare")
    with pytest.raises(ValueError, match="kind must be a SidecarCheckpointKind"):
        build(kind="intent")
    with pytest.raises(ValueError, match="idempotency_key"):
        build(idempotency_key="  ")
    with pytest.raises(ValueError, match="operation_key"):
        build(operation_key="")
    with pytest.raises(ValueError, match="expected_attempt_count must be"):
        build(expected_attempt_count=True)
    with pytest.raises(ValueError, match="cannot be negative"):
        build(expected_attempt_count=-1)
    with pytest.raises(ValueError, match="occurred_at must be a UTC-aware"):
        build(occurred_at=NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="occurred_at must be a UTC-aware"):
        build(occurred_at=NOW.astimezone(timezone(timedelta(hours=1))))
    with pytest.raises(ValueError, match="claim_token"):
        build(claim_token="")
    with pytest.raises(ValueError, match="evidence must be a non-empty tuple"):
        build(evidence=())
    with pytest.raises(ValueError, match="evidence must be a non-empty tuple"):
        build(evidence=["evidence://one"])
    with pytest.raises(ValueError, match="evidence items must be"):
        build(evidence=(("evidence://one", SHA_B),))
    with pytest.raises(ValueError, match="evidence refs must not repeat"):
        build(evidence=_evidence("one", "one"))


class _StrSub(str):
    pass


class _IntSub(int):
    pass


class _DateTimeSub(datetime):
    pass


def test_exact_builtin_types_are_required_not_subclasses() -> None:
    # A str subclass is not a valid ref or digest carrier.
    with pytest.raises(ValueError, match="ref must be bounded non-empty"):
        SidecarEvidenceRef(ref=_StrSub("evidence://x"), sha256=SHA_B)
    with pytest.raises(ValueError, match="sha256 must be a lowercase"):
        SidecarEvidenceRef(ref="evidence://x", sha256=_StrSub(SHA_B))
    # A datetime subclass with a perfect UTC zone is still not the
    # exact built-in datetime.
    with pytest.raises(ValueError, match="occurred_at must be a UTC-aware"):
        _prepare_intent_command().__class__(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key="pi-1",
            operation_key="op-prepare",
            expected_attempt_count=1,
            occurred_at=_DateTimeSub(2026, 9, 24, 12, 5, tzinfo=UTC),
            claim_token="token",
            predecessor_checkpoint_id=None,
            evidence=_evidence("one"),
        )
    with pytest.raises(ValueError, match="UTC-aware"):
        _record_with(
            recorded_at=_DateTimeSub(2026, 9, 24, 12, 10, tzinfo=UTC)
        )
    # An int subclass (including bool) is not an exact counter.
    with pytest.raises(ValueError, match="expected_attempt_count must be"):
        _prepare_intent_command().__class__(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key="pi-1",
            operation_key="op-prepare",
            expected_attempt_count=_IntSub(1),
            occurred_at=LATER,
            claim_token="token",
            predecessor_checkpoint_id=None,
            evidence=_evidence("one"),
        )
    with pytest.raises(ValueError, match="authorized_attempt_count must be"):
        _record_with(authorized_attempt_count=_IntSub(1))
    # Subclass identifier text is not the exact str.
    with pytest.raises(ValueError, match="occurrence_id"):
        _record_with(occurrence_id=_StrSub("occ-dr-1"))


def test_exact_value_classes_are_required_not_subclasses() -> None:
    class _EvidenceSub(SidecarEvidenceRef):
        pass

    subclassed = _EvidenceSub(ref="evidence://one", sha256=SHA_B)
    assert isinstance(subclassed, SidecarEvidenceRef)
    with pytest.raises(ValueError, match="evidence items must be"):
        _prepare_intent_command().__class__(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key="pi-1",
            operation_key="op-prepare",
            expected_attempt_count=1,
            occurred_at=LATER,
            claim_token="token",
            predecessor_checkpoint_id=None,
            evidence=(subclassed,),
        )
    with pytest.raises(ValueError, match="evidence items must be"):
        _record_with(evidence=(subclassed,))

    import dataclasses as dc

    class _RecordSub(SidecarCheckpointRecord):
        pass

    record = _record()
    subclassed_record = _RecordSub(
        **{f.name: getattr(record, f.name) for f in dc.fields(record)}
    )
    assert isinstance(subclassed_record, SidecarCheckpointRecord)
    with pytest.raises(ValueError, match="checkpoints items must be"):
        _occurrence((subclassed_record,))

    from dataclasses import replace

    class _JobSub(DomainJob):
        pass

    base_job = _sidecar_job()
    subclassed_job = _JobSub(
        **{f.name: getattr(base_job, f.name) for f in dc.fields(base_job)}
    )
    assert isinstance(subclassed_job, DomainJob)
    with pytest.raises(ValueError, match="parent_job must be a DomainJob"):
        _occurrence().__class__(
            occurrence_id="occ-dr-1",
            occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
            parent_job=subclassed_job,
            parent_job_fingerprint=SHA_C,
            registered_at=NOW,
            checkpoints=(),
        )
    with pytest.raises(ValueError, match="must be DomainJob"):
        require_sidecar_parent_contract(subclassed_job)
    # The exact-class checks do not disturb the honest equality-based
    # parent-contract proof.
    require_sidecar_parent_contract(_sidecar_job())
    assert replace(_sidecar_job(), attempt_count=1) is not None


def test_command_predecessor_is_null_exactly_for_prepare_intent() -> None:
    with pytest.raises(ValueError, match="null exactly for the prepare intent"):
        SidecarCheckpointCommand(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.SPAWN,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key="si-1",
            operation_key="op-spawn",
            expected_attempt_count=1,
            occurred_at=LATER,
            claim_token="token",
            predecessor_checkpoint_id=None,
            evidence=_evidence("spawn"),
        )
    with pytest.raises(ValueError, match="null exactly for the prepare intent"):
        SidecarCheckpointCommand(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key="pi-1",
            operation_key="op-prepare",
            expected_attempt_count=1,
            occurred_at=LATER,
            claim_token="token",
            predecessor_checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
            evidence=_evidence("prepare"),
        )


def test_claim_token_is_excluded_from_repr() -> None:
    command = _prepare_intent_command()
    rendered = repr(command)
    assert SECRET not in rendered
    assert "claim_token" not in rendered
    assert "s3cr3t" not in rendered
    # Every other field remains inspectable for auditability.
    assert "op-prepare" in rendered


def test_record_enforces_fixed_sequence_phase_kind_binding() -> None:
    record = _record()
    assert record.sequence == 1
    assert record.predecessor_checkpoint_id is None
    for sequence in range(1, 9):
        record = _record(
            sequence=sequence,
            predecessor_checkpoint_id=(
                None if sequence == 1 else SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A
            ),
            predecessor_fingerprint=None if sequence == 1 else SHA_C,
        )
        assert record.phase is SIDECAR_CHECKPOINT_SEQUENCE[sequence - 1][0]
    for sequence in (0, 9, True, 1.0, "1"):
        with pytest.raises(ValueError):
            _record(sequence=sequence)


def _record_with(**overrides) -> SidecarCheckpointRecord:
    baseline = {
        "checkpoint_id": SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
        "schema_version": SIDECAR_CHECKPOINT_SCHEMA_VERSION,
        "occurrence_id": "occ-dr-1",
        "parent_job_id": "job-dr-1",
        "sequence": 1,
        "phase": SidecarPhase.PREPARE,
        "kind": SidecarCheckpointKind.INTENT,
        "idempotency_key": "pi-1",
        "operation_key": "op-prepare",
        "semantic_fingerprint": SHA_C,
        "authorized_attempt_count": 1,
        "occurred_at": LATER,
        "recorded_at": FURTHER,
        "predecessor_checkpoint_id": None,
        "predecessor_fingerprint": None,
        "evidence": _evidence("step-1"),
    }
    baseline.update(overrides)
    return SidecarCheckpointRecord(**baseline)


def test_record_strict_field_rejections() -> None:
    with pytest.raises(ValueError, match="schema_version"):
        _record_with(schema_version=2)
    with pytest.raises(ValueError, match="schema_version"):
        _record_with(schema_version=True)
    with pytest.raises(ValueError, match="phase must be a SidecarPhase"):
        _record_with(phase="prepare")
    with pytest.raises(ValueError, match="kind must be"):
        _record_with(kind="intent")
    with pytest.raises(ValueError, match="fixed checkpoint sequence"):
        _record_with(phase=SidecarPhase.SPAWN, kind=SidecarCheckpointKind.INTENT)
    with pytest.raises(ValueError, match="bounded non-empty"):
        _record_with(checkpoint_id="")
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        _record_with(semantic_fingerprint="X" * 64)
    with pytest.raises(
        ValueError, match="both present or both absent"
    ):
        _record_with(
            predecessor_checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
            predecessor_fingerprint=None,
        )
    with pytest.raises(
        ValueError, match="both present or both absent"
    ):
        _record_with(
            predecessor_checkpoint_id=None,
            predecessor_fingerprint=SHA_C,
        )
    with pytest.raises(ValueError, match="positive"):
        _record_with(authorized_attempt_count=0)
    with pytest.raises(ValueError, match="authorized_attempt_count must be"):
        _record_with(authorized_attempt_count=True)
    with pytest.raises(ValueError, match="only the prepare intent"):
        _record_with(
            sequence=2,
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.COMPLETED,
            predecessor_checkpoint_id=None,
            predecessor_fingerprint=None,
        )
    with pytest.raises(ValueError, match="UTC-aware"):
        _record_with(occurred_at=NOW.replace(tzinfo=None))


def test_occurrence_binds_parent_contract_and_prefix() -> None:
    occurrence = _occurrence()
    assert occurrence.parent_job.identity.subject_id == occurrence.occurrence_id
    with pytest.raises(ValueError, match="daily_review.sidecar type"):
        _occurrence().__class__(
            occurrence_id="occ-dr-1",
            occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
            parent_job=DomainJob(
                identity=JobIdentity(
                    job_id="job-x",
                    job_type="t2.research",
                    subject_type=JobSubjectType.OCCURRENCE,
                    subject_id="occ-dr-1",
                    idempotency_key="idem-x",
                ),
                status=JobStatus.SCHEDULED,
                scheduled_at=NOW,
                deadline_at=NOW + timedelta(hours=1),
                attempt_count=0,
                max_attempts=1,
                input_ref="x",
                input_hash=SHA_A,
                created_at=NOW,
            ),
            parent_job_fingerprint=SHA_C,
            registered_at=NOW,
            checkpoints=(),
        )
    with pytest.raises(ValueError, match="subject must equal"):
        _occurrence().__class__(
            occurrence_id="occ-OTHER",
            occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
            parent_job=_sidecar_job(),
            parent_job_fingerprint=SHA_C,
            registered_at=NOW,
            checkpoints=(),
        )
    with pytest.raises(ValueError, match="occurrence_schema_version"):
        _occurrence().__class__(
            occurrence_id="occ-dr-1",
            occurrence_schema_version=2,
            parent_job=_sidecar_job(),
            parent_job_fingerprint=SHA_C,
            registered_at=NOW,
            checkpoints=(),
        )
    # The checkpoint prefix must be exactly 1..n and bound to this
    # occurrence and parent job.
    first = _record()
    second = _record(
        sequence=2,
        predecessor_checkpoint_id=first.checkpoint_id,
        predecessor_fingerprint=first.semantic_fingerprint,
    )
    assert len(_occurrence((first, second)).checkpoints) == 2
    with pytest.raises(ValueError, match="exact prefix"):
        _occurrence((second,))
    with pytest.raises(ValueError, match="checkpoints must be a tuple"):
        _occurrence([first])  # type: ignore[arg-type]


def test_require_sidecar_parent_contract() -> None:
    require_sidecar_parent_contract(_sidecar_job())
    with pytest.raises(ValueError, match="must be DomainJob"):
        require_sidecar_parent_contract("job")
    with pytest.raises(ValueError, match="daily_review.sidecar job type"):
        require_sidecar_parent_contract(
            DomainJob(
                identity=JobIdentity(
                    job_id="j",
                    job_type="other",
                    subject_type=JobSubjectType.OCCURRENCE,
                    subject_id="o",
                    idempotency_key="k",
                ),
                status=JobStatus.SCHEDULED,
                scheduled_at=NOW,
                deadline_at=NOW + timedelta(hours=1),
                attempt_count=0,
                max_attempts=1,
                input_ref="r",
                input_hash=SHA_A,
                created_at=NOW,
            )
        )
    with pytest.raises(ValueError, match="occurrence subject type"):
        require_sidecar_parent_contract(
            DomainJob(
                identity=JobIdentity(
                    job_id="j",
                    job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                    subject_type=JobSubjectType.CANDIDATE,
                    subject_id="c",
                    idempotency_key="k",
                ),
                status=JobStatus.SCHEDULED,
                scheduled_at=NOW,
                deadline_at=NOW + timedelta(hours=1),
                attempt_count=0,
                max_attempts=1,
                input_ref="r",
                input_hash=SHA_A,
                created_at=NOW,
            )
        )


# -- parent fingerprint and checkpoint identity ------------------------------


def test_parent_fingerprint_covers_immutables_and_excludes_lifecycle() -> None:
    job = _sidecar_job()
    base = daily_review_sidecar_parent_fingerprint(job)
    assert len(base) == 64
    # Lifecycle-only mutations never change the registration truth.
    from dataclasses import replace

    running = replace(
        job,
        status=JobStatus.RUNNING,
        attempt_count=1,
        lease_owner="w",
        claim_token="t",
        lease_until=NOW + timedelta(hours=1),
        started_at=NOW,
    )
    assert daily_review_sidecar_parent_fingerprint(running) == base
    completed = replace(
        running,
        status=JobStatus.COMPLETED,
        lease_owner=None,
        claim_token=None,
        lease_until=None,
        completed_at=FURTHER,
        output_ref="runs/out.json",
        output_hash=SHA_B,
    )
    assert daily_review_sidecar_parent_fingerprint(completed) == base
    # Every immutable field participates.
    for mutated in (
        replace(job, deadline_at=job.deadline_at + MICROSECOND),
        replace(job, scheduled_at=job.scheduled_at + MICROSECOND),
        replace(job, created_at=job.created_at + MICROSECOND),
        replace(job, max_attempts=job.max_attempts + 1),
        replace(job, input_hash=SHA_B),
        replace(job, input_ref="runs/other.json"),
        replace(
            job,
            identity=JobIdentity(
                job_id="job-dr-2",
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-dr-1",
                idempotency_key="idem-job-dr-1",
            ),
        ),
    ):
        assert daily_review_sidecar_parent_fingerprint(mutated) != base


def test_semantic_fingerprint_excludes_id_key_and_recorded_at() -> None:
    common = dict(
        occurrence_id="occ-dr-1",
        parent_job_id="job-dr-1",
        sequence=1,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        operation_key="op-prepare",
        authorized_attempt_count=1,
        occurred_at=LATER,
        predecessor_checkpoint_id=None,
        predecessor_fingerprint=None,
        evidence=_evidence("one"),
    )
    base = sidecar_checkpoint_semantic_fingerprint(**common)
    # recorded_at and the derived identity are not semantic inputs at
    # all; the command key changes the id, never the fingerprint.
    command = SidecarCheckpointCommand(
        occurrence_id="occ-dr-1",
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="any-key",
        operation_key="op-prepare",
        expected_attempt_count=1,
        occurred_at=LATER,
        claim_token=SECRET,
        predecessor_checkpoint_id=None,
        evidence=_evidence("one"),
    )
    assert (
        sidecar_command_semantic_fingerprint(
            command,
            parent_job_id="job-dr-1",
            sequence=1,
            predecessor_fingerprint=None,
        )
        == base
    )
    # The claim token never participates.
    other_token = SidecarCheckpointCommand(
        occurrence_id="occ-dr-1",
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="any-key",
        operation_key="op-prepare",
        expected_attempt_count=1,
        occurred_at=LATER,
        claim_token="different-capability",
        predecessor_checkpoint_id=None,
        evidence=_evidence("one"),
    )
    assert (
        sidecar_command_semantic_fingerprint(
            other_token,
            parent_job_id="job-dr-1",
            sequence=1,
            predecessor_fingerprint=None,
        )
        == base
    )
    # Every included semantic does.
    from trader.jobs import SidecarCheckpointCommand as _Command

    other_occurrence = _Command(
        occurrence_id="occ-dr-2",
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="any-key",
        operation_key="op-prepare",
        expected_attempt_count=1,
        occurred_at=LATER,
        claim_token="capability",
        predecessor_checkpoint_id=None,
        evidence=_evidence("one"),
    )
    assert (
        sidecar_command_semantic_fingerprint(
            other_occurrence,
            parent_job_id="job-dr-1",
            sequence=1,
            predecessor_fingerprint=None,
        )
        != base
    )
    for mutate in (
        dict(sequence=2, kind=SidecarCheckpointKind.COMPLETED),
        dict(phase=SidecarPhase.SPAWN, sequence=3),
        dict(operation_key="op-other"),
        dict(authorized_attempt_count=2),
        dict(occurred_at=LATER + MICROSECOND),
        dict(
            predecessor_checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
            predecessor_fingerprint=SHA_C,
        ),
        dict(evidence=_evidence("two")),
        dict(occurrence_id="occ-dr-2"),
        dict(parent_job_id="job-dr-2"),
    ):
        payload = dict(common)
        payload.update(mutate)
        assert sidecar_checkpoint_semantic_fingerprint(**payload) != base
    # The payload is domain-separated and versioned.
    assert SIDECAR_CHECKPOINT_SEMANTIC_SCHEMA == (
        "v3.daily-review-sidecar.checkpoint.semantic.v1"
    )
    assert SIDECAR_PARENT_FINGERPRINT_SCHEMA == (
        "v3.daily-review-sidecar.parent-job.v1"
    )


def test_derived_checkpoint_id_is_domain_separated() -> None:
    first = derive_sidecar_checkpoint_id("occ-1", "k1", SHA_C)
    second = derive_sidecar_checkpoint_id("occ-2", "k1", SHA_C)
    third = derive_sidecar_checkpoint_id("occ-1", "k2", SHA_C)
    fourth = derive_sidecar_checkpoint_id("occ-1", "k1", SHA_B)
    assert len({first, second, third, fourth}) == 4
    # Delimiter concatenation can never alias: the ref-annotated pair
    # ("occ-1","k2") is distinct from ("occ-1k","2") etc.
    assert derive_sidecar_checkpoint_id("occ-1", "k2", SHA_C) != (
        derive_sidecar_checkpoint_id("occ-1k", "2", SHA_C)
    )
    require_sidecar_checkpoint_id("checkpoint_id", first)
    with pytest.raises(ValueError):
        require_sidecar_checkpoint_id("checkpoint_id", "drscp_" + "A" * 64)
    with pytest.raises(ValueError):
        require_sidecar_checkpoint_id("checkpoint_id", SHA_A)


# -- evidence codec -----------------------------------------------------------


def test_evidence_codec_is_canonical_and_strict() -> None:
    evidence = _evidence("one", "two")
    text = encode_sidecar_evidence(evidence)
    assert text == (
        '[{"ref":"evidence://one","sha256":"' + SHA_B + '"},'
        '{"ref":"evidence://two","sha256":"' + SHA_B + '"}]'
    )
    assert json.loads(text) == [
        {"ref": "evidence://one", "sha256": SHA_B},
        {"ref": "evidence://two", "sha256": SHA_B},
    ]


# -- strict row decoders over hand-shaped rows --------------------------------


def _checkpoint_row(**overrides) -> dict:
    fingerprint = sidecar_checkpoint_semantic_fingerprint(
        occurrence_id="occ-dr-1",
        parent_job_id="job-dr-1",
        sequence=1,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        operation_key="op-prepare",
        authorized_attempt_count=1,
        occurred_at=LATER,
        predecessor_checkpoint_id=None,
        predecessor_fingerprint=None,
        evidence=_evidence("step-1"),
    )
    row = {
        "checkpoint_id": derive_sidecar_checkpoint_id(
            "occ-dr-1", "pi-1", fingerprint
        ),
        "occurrence_id": "occ-dr-1",
        "checkpoint_schema_version": 1,
        "sequence": 1,
        "phase": "prepare",
        "kind": "intent",
        "idempotency_key": "pi-1",
        "operation_key": "op-prepare",
        "semantic_fingerprint": fingerprint,
        "authorized_attempt_count": 1,
        "occurred_at": format_utc(LATER),
        "recorded_at": format_utc(FURTHER),
        "predecessor_checkpoint_id": None,
        "predecessor_fingerprint": None,
        "evidence_json": encode_sidecar_evidence(_evidence("step-1")),
    }
    row.update(overrides)
    return row


def test_decode_checkpoint_row_proves_fingerprint_and_id() -> None:
    record = decode_sidecar_checkpoint_row(
        _checkpoint_row(),
        occurrence_id="occ-dr-1",
        parent_job_id="job-dr-1",
    )
    assert record.checkpoint_id == derive_sidecar_checkpoint_id(
        "occ-dr-1", "pi-1", record.semantic_fingerprint
    )

    def corrupted(**overrides):
        with pytest.raises(SidecarCheckpointCorruption):
            decode_sidecar_checkpoint_row(
                _checkpoint_row(**overrides),
                occurrence_id="occ-dr-1",
                parent_job_id="job-dr-1",
            )

    corrupted(checkpoint_schema_version=2)
    corrupted(checkpoint_schema_version=True)
    corrupted(phase="execute")
    corrupted(kind="started")
    corrupted(sequence=2)
    corrupted(sequence=True)
    corrupted(occurrence_id="occ-OTHER")
    corrupted(semantic_fingerprint=SHA_B)  # valid hex, wrong semantics
    corrupted(checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_B)
    corrupted(idempotency_key="pi-2")  # breaks the derived id
    corrupted(operation_key="op-other")  # changes recomputed fingerprint
    corrupted(authorized_attempt_count=2)  # changes recomputed fingerprint
    corrupted(authorized_attempt_count=0)
    corrupted(authorized_attempt_count=True)
    corrupted(occurred_at=format_utc(LATER + MICROSECOND))
    corrupted(occurred_at="2026-09-24T13:00:00+01:00")
    corrupted(recorded_at="2026-09-24T12:10:00Z ")
    corrupted(evidence_json="not json at all")
    corrupted(evidence_json="[]")
    corrupted(
        evidence_json=(
            '[{"sha256":"' + SHA_B + '","ref":"evidence://step-1"}]'
        )  # noncanonical key order
    )
    corrupted(evidence_json=encode_sidecar_evidence(_evidence("other")))
    corrupted(
        evidence_json=(
            '[{"ref":"evidence://step-1","sha256":"' + SHA_B + '"},'
            '{"ref":"evidence://step-1","sha256":"' + SHA_C + '"}]'
        )  # conflicting duplicate ref
    )
    corrupted(
        evidence_json=(
            '[{"ref":"evidence://step-1","sha256":"' + SHA_B + '"},'
            '{"ref":"evidence://step-1","sha256":"' + SHA_B + '"}]'
        )  # repeated ref
    )
    corrupted(
        evidence_json='[{"ref":"evidence://step-2","sha256":"' + SHA_B + '"}]'
    )  # a different single-ref payload no longer matches the fingerprint
    corrupted(
        predecessor_checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
        predecessor_fingerprint=None,
    )
    corrupted(
        predecessor_checkpoint_id=None,
        predecessor_fingerprint=SHA_C,
    )


def test_decode_occurrence_row_is_strict() -> None:
    def row(**overrides) -> dict:
        payload = {
            "occurrence_id": "occ-dr-1",
            "occurrence_schema_version": 1,
            "parent_job_id": "job-dr-1",
            "parent_job_fingerprint": SHA_C,
            "registered_at": format_utc(NOW),
        }
        payload.update(overrides)
        return payload

    decoded = decode_sidecar_occurrence_row(row())
    assert decoded[0] == "occ-dr-1"
    assert decoded[1] == 1
    assert decoded[2] == "job-dr-1"
    assert decoded[3] == SHA_C
    assert decoded[4] == NOW

    def corrupted(**overrides):
        with pytest.raises(SidecarOccurrenceCorruption):
            decode_sidecar_occurrence_row(row(**overrides))

    corrupted(occurrence_schema_version=2)
    corrupted(occurrence_schema_version=True)
    corrupted(parent_job_fingerprint=SHA_B + "x")
    corrupted(parent_job_fingerprint="not-a-digest")
    corrupted(registered_at="2026-09-24T12:00:00+01:00")
    corrupted(registered_at=format_utc(NOW) + " ")
    corrupted(occurrence_id=5)
    corrupted(parent_job_id=None)


# -- pure chain validator -------------------------------------------------------


def _chain_of(count: int) -> tuple[SidecarCheckpointRecord, ...]:
    records: list[SidecarCheckpointRecord] = []
    for sequence in range(1, count + 1):
        phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[sequence - 1]
        operation_key = f"op-{phase.value}"
        predecessor_id = None if not records else records[-1].checkpoint_id
        predecessor_fingerprint = (
            None if not records else records[-1].semantic_fingerprint
        )
        fingerprint = sidecar_checkpoint_semantic_fingerprint(
            occurrence_id="occ-dr-1",
            parent_job_id="job-dr-1",
            sequence=sequence,
            phase=phase,
            kind=kind,
            operation_key=operation_key,
            authorized_attempt_count=1,
            occurred_at=LATER + timedelta(minutes=sequence),
            predecessor_checkpoint_id=predecessor_id,
            predecessor_fingerprint=predecessor_fingerprint,
            evidence=_evidence(f"step-{sequence}"),
        )
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=derive_sidecar_checkpoint_id(
                    "occ-dr-1", f"k-{sequence}", fingerprint
                ),
                schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
                occurrence_id="occ-dr-1",
                parent_job_id="job-dr-1",
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=f"k-{sequence}",
                operation_key=operation_key,
                semantic_fingerprint=fingerprint,
                authorized_attempt_count=1,
                occurred_at=LATER + timedelta(minutes=sequence),
                recorded_at=FURTHER,
                predecessor_checkpoint_id=predecessor_id,
                predecessor_fingerprint=predecessor_fingerprint,
                evidence=_evidence(f"step-{sequence}"),
            )
        )
    return tuple(records)


def test_chain_validator_proves_order_lineage_keys_and_attempts() -> None:
    from dataclasses import replace

    job = _sidecar_job()
    running = replace(
        job,
        status=JobStatus.RUNNING,
        attempt_count=2,
        lease_owner="w",
        claim_token="t",
        lease_until=job.deadline_at,
        started_at=NOW,
    )
    records = _chain_of(4)
    validate_sidecar_checkpoint_chain(
        records,
        occurrence_id="occ-dr-1",
        parent_job_id="job-dr-1",
        parent_job=running,
    )
    validate_sidecar_checkpoint_chain(
        (),
        occurrence_id="occ-dr-1",
        parent_job_id="job-dr-1",
        parent_job=running,
    )

    def rejected(mutated, *, occurrence_id="occ-dr-1", parent=running):
        with pytest.raises(SidecarCheckpointCorruption):
            validate_sidecar_checkpoint_chain(
                mutated,
                occurrence_id=occurrence_id,
                parent_job_id="job-dr-1",
                parent_job=parent,
            )

    # A non-prefix sequence.
    rejected((records[1], records[2]))
    # A broken lineage binding.
    broken = list(records)
    broken[2] = replace(
        broken[2], predecessor_checkpoint_id=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A
    )
    rejected(tuple(broken))
    broken = list(records)
    broken[2] = replace(broken[2], predecessor_fingerprint=SHA_B)
    rejected(tuple(broken))
    # A completed row not carrying its phase intent's operation key.
    broken = list(records)
    broken[1] = replace(broken[1], operation_key="op-DIFFERENT")
    rejected(tuple(broken))
    # Two phases sharing one operation key.
    shared = list(_chain_of(6))
    shared[4] = replace(shared[4], operation_key="op-prepare")
    rejected(tuple(shared))
    # An authorized attempt beyond the parent's current count.
    high = list(records)
    high[0] = replace(high[0], authorized_attempt_count=2)
    high[1] = replace(high[1], authorized_attempt_count=3)
    high[2] = replace(high[2], authorized_attempt_count=3)
    high[3] = replace(high[3], authorized_attempt_count=3)
    rejected(tuple(high))
    # A decreasing authorized attempt.
    decreasing = list(_chain_of(4))
    for index in range(3):
        decreasing[index] = replace(
            decreasing[index], authorized_attempt_count=2
        )
    rejected(tuple(decreasing))
    # A record bound to another occurrence.
    rejected(records, occurrence_id="occ-OTHER")
    # A non-tuple chain.
    rejected(list(records))


def test_domain_rejections_never_echo_values_in_tracebacks() -> None:
    secret_evidence = SidecarEvidenceRef(ref=f"evidence://{SECRET}", sha256=SHA_B)
    try:
        SidecarEvidenceRef(ref=f"evidence://{SECRET}", sha256="nope")
    except ValueError as exc:
        assert SECRET not in str(exc)
        formatted = "".join(
            traceback.format_exception(type(exc), exc, exc.__traceback__)
        )
        assert SECRET not in formatted
    try:
        SidecarCheckpointCommand(
            occurrence_id="occ-dr-1",
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key=SECRET,
            operation_key="op",
            expected_attempt_count=1,
            occurred_at=LATER,
            claim_token="t",
            predecessor_checkpoint_id=None,
            evidence=(secret_evidence,),
        )
    except ValueError as exc:
        assert SECRET not in str(exc)


# -- module hygiene ------------------------------------------------------------


def test_sidecar_domain_and_codec_import_boundaries() -> None:
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    modules = [
        trader_root / "jobs" / "daily_review_sidecar.py",
        trader_root / "persistence" / "sidecar_checkpoint.py",
        trader_root / "persistence" / "sidecar_repository.py",
    ]
    allowed = {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "json",
        "sqlite3",
        "collections.abc",
    }
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        for name in sorted(imported):
            assert name in allowed or name.startswith(
                ("trader.jobs", "trader.persistence")
            ), (path.name, name)
        source = path.read_text(encoding="utf-8")
        # V3-04V3c4b1 added the append-only
        # daily_review_sidecar_spawn_attempt_requests table; its exact
        # ADR-fixed name contains the substring "requests", so the
        # HTTP-client ban is checked against the source with that one
        # table name masked. A real HTTP-client import still fails.
        masked = source.replace(
            "daily_review_sidecar_spawn_attempt_requests",
            "daily_review_sidecar_spawn_attempt_rows",
        )
        for forbidden in (
            "trader.agents",
            "trader.application",
            "trader.storage",
            "trader.cli",
            "trader.automation",
            "trader.execution",
            "trader.config",
            "prefect",
            "openclaw",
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
        ):
            assert forbidden not in masked, (path.name, forbidden)
