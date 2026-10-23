"""Focused V3-04V1 sidecar repository contracts over the isolated store.

Covers the frozen adversarial matrix of
``v3-04v1-daily-review-sidecar-foundation-plan.md``: registration
authority and conflicts, the one exact eight-boundary order with
close/reopen reconstruction and every valid prefix, exact replay versus
typed conflicts, genuine separate-connection races, failure injection
(before insert, after insert/before commit, commit uncertainty, SQLite
lock, rollback failure), exact claim-token/attempt/lease/deadline
fencing, reclaim-resume with stale-owner fencing, the SQL-level
corruption matrix, the historical incident fixture catalog (#142,
#226, #255, #322), and the no-expanded-authority AST boundary. Every
database lives under ``tmp_path``; no live data, credentials, Agent
backend, network, subprocess, or production path is touched, and #238
routing and #260 completeness/delivery remain unimplemented later
requirements recorded here as absence, not behavior.
"""

import ast
import contextlib
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarEvidenceRef,
    SidecarPhase,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    JobEventCorruption,
    SidecarCheckpointConflict,
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarOccurrenceConflict,
    SidecarOccurrenceCorruption,
    SidecarRegistrationRejection,
    SidecarStoreError,
)
from trader.persistence.sidecar_checkpoint import (
    SIDECAR_CHECKPOINT_ID_PREFIX,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
DEADLINE = NOW + timedelta(hours=4)
CLAIMED_AT = NOW + timedelta(minutes=6)
LEASE_UNTIL = NOW + timedelta(hours=1)
SHA_A = "a" * 64
SHA_B = "b" * 64
MICROSECOND = timedelta(microseconds=1)
OWNER_A = ("worker-a", "token-a")
OWNER_B = ("worker-b", "token-b")


def _open(tmp_path, name: str = "sidecar.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _sidecar_job(
    *,
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
    max_attempts: int = 3,
) -> DomainJob:
    return DomainJob(
        identity=JobIdentity(
            job_id=job_id,
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id=occurrence_id,
            idempotency_key=f"idem-{job_id}",
        ),
        status=JobStatus.SCHEDULED,
        scheduled_at=SCHEDULED_AT,
        deadline_at=DEADLINE,
        attempt_count=0,
        max_attempts=max_attempts,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW,
    )


def _claim(job_id: str, key: str, owner: tuple[str, str], attempt: int = 0):
    return JobTransition(
        kind=JobTransitionKind.CLAIM,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=CLAIMED_AT,
        lease_owner=owner[0],
        claim_token=owner[1],
        lease_until=LEASE_UNTIL,
    )


def _start(job_id: str, key: str, owner: tuple[str, str], attempt: int = 1):
    return JobTransition(
        kind=JobTransitionKind.START,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=CLAIMED_AT,
        claim_token=owner[1],
    )


def _running_owner(
    store: CandidateStore,
    job_id: str = "job-dr-1",
    owner: tuple[str, str] = OWNER_A,
    *,
    max_attempts: int = 3,
) -> None:
    repo = store.job_repository()
    repo.apply_transition(job_id, _claim(job_id, "claim-1", owner))
    repo.apply_transition(job_id, _start(job_id, "start-1", owner))


def _evidence(step: str) -> tuple[SidecarEvidenceRef, ...]:
    return (SidecarEvidenceRef(ref=f"evidence://{step}", sha256=SHA_B),)


_PHASE_OPERATIONS = {
    SidecarPhase.PREPARE: "op-prepare",
    SidecarPhase.SPAWN: "op-spawn",
    SidecarPhase.COLLECT: "op-collect",
    SidecarPhase.FINALIZE: "op-finalize",
}


def _command(
    phase: SidecarPhase,
    kind: SidecarCheckpointKind,
    *,
    key: str,
    occurrence_id: str = "occ-dr-1",
    attempt: int = 1,
    owner: tuple[str, str] = OWNER_A,
    occurred_at: datetime = CLAIMED_AT,
    predecessor: str | None = None,
    operation: str | None = None,
    evidence_step: str | None = None,
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=occurrence_id,
        phase=phase,
        kind=kind,
        idempotency_key=key,
        operation_key=operation or _PHASE_OPERATIONS[phase],
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=owner[1],
        predecessor_checkpoint_id=predecessor,
        evidence=_evidence(evidence_step or f"{phase.value}-{kind.value}"),
    )


def _append_chain(store: CandidateStore, count: int) -> list:
    """Append the first ``count`` boundaries in the exact fixed order."""

    sidecar = store.sidecar_repository()
    records = []
    order = [
        (SidecarPhase.PREPARE, SidecarCheckpointKind.INTENT),
        (SidecarPhase.PREPARE, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.SPAWN, SidecarCheckpointKind.INTENT),
        (SidecarPhase.SPAWN, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.COLLECT, SidecarCheckpointKind.INTENT),
        (SidecarPhase.COLLECT, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.FINALIZE, SidecarCheckpointKind.INTENT),
        (SidecarPhase.FINALIZE, SidecarCheckpointKind.COMPLETED),
    ]
    for index, (phase, kind) in enumerate(order[:count], start=1):
        predecessor = None if not records else records[-1].checkpoint_id
        records.append(
            sidecar.append_checkpoint(
                _command(
                    phase,
                    kind,
                    key=f"k-{index}",
                    predecessor=predecessor,
                    evidence_step=f"step-{index}",
                )
            )
        )
    return records


@contextlib.contextmanager
def _registered_running(tmp_path, name: str = "sidecar.db", **job_kwargs):
    store = _open(tmp_path, name)
    try:
        job = _sidecar_job(**job_kwargs)
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        _running_owner(store, job.identity.job_id)
        yield store, job
    finally:
        store.close()


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _checkpoint_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT sequence, phase, kind, idempotency_key, "
                "authorized_attempt_count FROM "
                "daily_review_sidecar_checkpoints ORDER BY sequence"
            )
        ]
    finally:
        conn.close()


def _occurrence_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT occurrence_id, parent_job_id FROM "
                "daily_review_sidecar_occurrences"
            )
        ]
    finally:
        conn.close()


# -- matrix 1: registration authority ------------------------------------------


def test_register_succeeds_once_and_replays_exactly(tmp_path):
    with _registered_running(tmp_path) as (store, job):
        first = store.sidecar_repository().get_by_job_id("job-dr-1")
        assert first.occurrence_id == "occ-dr-1"
        assert first.checkpoints == ()

    with _open(tmp_path) as reopened:
        replayed = reopened.sidecar_repository().register(job)
        assert replayed.registered_at == first.registered_at
        assert replayed.occurrence_id == first.occurrence_id
        assert _occurrence_rows(tmp_path / "sidecar.db") == [
            ("occ-dr-1", "job-dr-1")
        ]


def test_register_rejects_wrong_type_subject_and_unpersisted_parent(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        wrong_type = DomainJob(
            identity=JobIdentity(
                job_id="job-wrong-type",
                job_type="t2.research",
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-wrong",
                idempotency_key="idem-wrong-type",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=DEADLINE,
            attempt_count=0,
            max_attempts=1,
            input_ref="runs/x.json",
            input_hash=SHA_A,
            created_at=NOW,
        )
        wrong_subject = DomainJob(
            identity=JobIdentity(
                job_id="job-wrong-subject",
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.CANDIDATE,
                subject_id="cand-1",
                idempotency_key="idem-wrong-subject",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=DEADLINE,
            attempt_count=0,
            max_attempts=1,
            input_ref="runs/x.json",
            input_hash=SHA_A,
            created_at=NOW,
        )
        repo.create(wrong_type)
        repo.create(wrong_subject)
        sidecar = store.sidecar_repository()
        with pytest.raises(SidecarRegistrationRejection):
            sidecar.register(wrong_type)
        with pytest.raises(SidecarRegistrationRejection):
            sidecar.register(wrong_subject)
        with pytest.raises(SidecarRegistrationRejection):
            sidecar.register(_sidecar_job(job_id="job-absent"))
        with pytest.raises(TypeError):
            sidecar.register("not-a-job")
        assert _occurrence_rows(tmp_path / "sidecar.db") == []


def test_register_rejects_non_initial_parent_and_mutated_request(tmp_path):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        job = _sidecar_job()
        repo.create(job)
        sidecar = store.sidecar_repository()
        # A parent that already advanced before its first registration
        # is no longer the initially reachable scheduled snapshot.
        repo.apply_transition("job-dr-1", _claim("job-dr-1", "claim-1", OWNER_A))
        with pytest.raises(SidecarRegistrationRejection):
            sidecar.register(job)
        assert _occurrence_rows(tmp_path / "sidecar.db") == []


def test_register_conflicts_on_second_job_second_occurrence_and_semantics(
    tmp_path,
):
    with _open(tmp_path) as store:
        repo = store.job_repository()
        job = _sidecar_job()
        rival_job = _sidecar_job(job_id="job-dr-2")
        repo.create(job)
        repo.create(rival_job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)

        # The same occurrence bound to another parent job.
        with pytest.raises(SidecarOccurrenceConflict):
            sidecar.register(rival_job)
        # The same parent job bound to another occurrence id.
        reidentified = DomainJob(
            identity=JobIdentity(
                job_id="job-dr-1",
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-OTHER",
                idempotency_key="idem-job-dr-1",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=DEADLINE,
            attempt_count=0,
            max_attempts=3,
            input_ref="runs/run-1/inputs.json",
            input_hash=SHA_A,
            created_at=NOW,
        )
        with pytest.raises(SidecarOccurrenceConflict):
            sidecar.register(reidentified)
        # Changed immutable parent semantics under the same request.
        from dataclasses import replace

        mutated = replace(job, input_hash=SHA_B)
        with pytest.raises(SidecarOccurrenceConflict):
            sidecar.register(mutated)
        # A stored registration whose parent no longer matches.
        _mutate(
            tmp_path / "sidecar.db",
            "UPDATE daily_review_sidecar_occurrences "
            "SET parent_job_fingerprint = '" + "d" * 64 + "'",
        )
        with pytest.raises(SidecarOccurrenceConflict):
            sidecar.register(job)
        assert _occurrence_rows(tmp_path / "sidecar.db") == [
            ("occ-dr-1", "job-dr-1")
        ]


def test_private_construction_is_fenced(tmp_path):
    from trader.persistence.sidecar_repository import (
        DailyReviewSidecarRepository,
    )

    path = tmp_path / "sidecar.db"
    with _open(tmp_path) as store:
        with pytest.raises(TypeError):
            DailyReviewSidecarRepository(store.conn)
        conn = sqlite3.connect(str(path))
        try:
            with pytest.raises(TypeError):
                DailyReviewSidecarRepository(conn)
        finally:
            conn.close()


# -- matrix 2: the one exact order, prefixes, reopen ---------------------------


def test_all_eight_boundaries_append_in_order_and_reconstruct(tmp_path):
    with _registered_running(tmp_path) as (store, job):
        records = _append_chain(store, 8)
        assert [record.sequence for record in records] == list(range(1, 9))
        assert [record.phase for record in records] == [
            SidecarPhase.PREPARE,
            SidecarPhase.PREPARE,
            SidecarPhase.SPAWN,
            SidecarPhase.SPAWN,
            SidecarPhase.COLLECT,
            SidecarPhase.COLLECT,
            SidecarPhase.FINALIZE,
            SidecarPhase.FINALIZE,
        ]
        assert [record.kind for record in records] == [
            SidecarCheckpointKind.INTENT,
            SidecarCheckpointKind.COMPLETED,
        ] * 4
        assert records[0].predecessor_checkpoint_id is None
        for earlier, later in zip(records, records[1:]):
            assert later.predecessor_checkpoint_id == earlier.checkpoint_id
            assert later.predecessor_fingerprint == earlier.semantic_fingerprint
        # A completed chain has no further boundary: every phase/kind
        # is occupied, so any further append is a conflict.
        with pytest.raises(SidecarCheckpointConflict):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-9",
                )
            )
    with _open(tmp_path) as reopened:
        occurrence = reopened.sidecar_repository().get("occ-dr-1")
        assert [r.checkpoint_id for r in occurrence.checkpoints] == [
            r.checkpoint_id for r in records
        ]
        assert occurrence.parent_job.identity.job_id == "job-dr-1"


def test_every_prefix_from_zero_through_eight_is_valid(tmp_path):
    expected = [
        None,
        (SidecarPhase.PREPARE, SidecarCheckpointKind.INTENT),
        (SidecarPhase.PREPARE, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.SPAWN, SidecarCheckpointKind.INTENT),
        (SidecarPhase.SPAWN, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.COLLECT, SidecarCheckpointKind.INTENT),
        (SidecarPhase.COLLECT, SidecarCheckpointKind.COMPLETED),
        (SidecarPhase.FINALIZE, SidecarCheckpointKind.INTENT),
        (SidecarPhase.FINALIZE, SidecarCheckpointKind.COMPLETED),
    ]
    for count in range(0, 9):
        with _registered_running(tmp_path, f"prefix-{count}.db") as (store, _):
            _append_chain(store, count)
            occurrence = store.sidecar_repository().get("occ-dr-1")
            assert len(occurrence.checkpoints) == count
            if count:
                last = occurrence.checkpoints[-1]
                assert (last.phase, last.kind) == expected[count]
            else:
                assert occurrence.checkpoints == ()


def test_non_next_boundaries_are_rejected(tmp_path):
    with _registered_running(tmp_path) as (store, _):
        sidecar = store.sidecar_repository()
        first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        # Skip: spawn intent before prepare completion.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.SPAWN,
                    SidecarCheckpointKind.INTENT,
                    key="k-skip",
                    predecessor=first.checkpoint_id,
                )
            )
        # Reorder: finalize completed far out of order.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.FINALIZE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-reorder",
                    predecessor=first.checkpoint_id,
                )
            )
        # A predecessor that does not bind the current head.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-wrong-head",
                    predecessor=SIDECAR_CHECKPOINT_ID_PREFIX + SHA_A,
                )
            )
        # An unknown predecessor.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-unknown-head",
                    predecessor=SIDECAR_CHECKPOINT_ID_PREFIX + "e" * 64,
                )
            )
        assert len(_checkpoint_rows(tmp_path / "sidecar.db")) == 1


# -- matrix 3: replay and conflicts ----------------------------------------------


def test_replay_returns_original_record_without_second_insert(tmp_path):
    with _registered_running(tmp_path) as (store, _):
        sidecar = store.sidecar_repository()
        command = _command(
            SidecarPhase.PREPARE,
            SidecarCheckpointKind.INTENT,
            key="k-1",
            evidence_step="step-1",
        )
        record = sidecar.append_checkpoint(command)
        replayed = sidecar.append_checkpoint(command)
        assert replayed == record
        assert replayed.recorded_at == record.recorded_at
        assert len(_checkpoint_rows(tmp_path / "sidecar.db")) == 1


def test_same_key_different_semantics_conflicts(tmp_path):
    with _registered_running(tmp_path) as (store, _):
        sidecar = store.sidecar_repository()
        sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        for mutated in (
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                operation="op-DIFFERENT",
                evidence_step="step-1",
            ),
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                occurred_at=CLAIMED_AT + MICROSECOND,
                evidence_step="step-1",
            ),
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-OTHER",
            ),
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                attempt=2,
                evidence_step="step-1",
            ),
        ):
            with pytest.raises(SidecarCheckpointConflict):
                sidecar.append_checkpoint(mutated)
        assert len(_checkpoint_rows(tmp_path / "sidecar.db")) == 1


def test_different_key_cannot_alias_occupied_phase_kind(tmp_path):
    with _registered_running(tmp_path) as (store, _):
        sidecar = store.sidecar_repository()
        sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        with pytest.raises(SidecarCheckpointConflict):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-ALIAS",
                    evidence_step="step-1",
                )
            )
        assert len(_checkpoint_rows(tmp_path / "sidecar.db")) == 1


def test_two_occurrences_sharing_one_key_replay_independently(tmp_path):
    # The replay edge is the (occurrence_id, idempotency_key) pair, so
    # two independently registered/running occurrences may legitimately
    # record the same key: both exact replays work, and neither row can
    # be confused with the other.
    path = tmp_path / "shared-key.db"
    store = _open(tmp_path, "shared-key.db")
    with store:
        repo = store.job_repository()
        sidecar = store.sidecar_repository()
        for job_id, occurrence_id in (
            ("job-a", "occ-a"),
            ("job-b", "occ-b"),
        ):
            job = _sidecar_job(job_id=job_id, occurrence_id=occurrence_id)
            repo.create(job)
            sidecar.register(job)
            repo.apply_transition(job_id, _claim(job_id, "claim-1", OWNER_A))
            repo.apply_transition(job_id, _start(job_id, "start-1", OWNER_A))
        first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="shared-key",
                occurrence_id="occ-a",
                evidence_step="occ-a-step-1",
            )
        )
        second = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="shared-key",
                occurrence_id="occ-b",
                evidence_step="occ-b-step-1",
            )
        )
        assert first.occurrence_id == "occ-a"
        assert second.occurrence_id == "occ-b"
        assert first.checkpoint_id != second.checkpoint_id
        assert first.semantic_fingerprint != second.semantic_fingerprint
        # Both exact replays resolve through their own occurrence.
        replayed_first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="shared-key",
                occurrence_id="occ-a",
                evidence_step="occ-a-step-1",
            )
        )
        replayed_second = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="shared-key",
                occurrence_id="occ-b",
                evidence_step="occ-b-step-1",
            )
        )
        assert replayed_first == first
        assert replayed_second == second
        occurrence_a = sidecar.get("occ-a")
        occurrence_b = sidecar.get("occ-b")
        assert len(occurrence_a.checkpoints) == 1
        assert len(occurrence_b.checkpoints) == 1
        assert occurrence_a.checkpoints[0] == first
        assert occurrence_b.checkpoints[0] == second
    rows = _checkpoint_rows(path)
    assert [row[3] for row in rows] == ["shared-key", "shared-key"]

    # Cross-occurrence semantics cannot alias: occurrence A's key
    # re-issued with occurrence B's evidence under A's binding is a
    # different-semantics conflict on A, never a jump to B's row.
    with _open(tmp_path, "shared-key.db") as reopened:
        sidecar = reopened.sidecar_repository()
        with pytest.raises(SidecarCheckpointConflict):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="shared-key",
                    occurrence_id="occ-a",
                    evidence_step="occ-b-step-1",
                )
            )
        assert len(_checkpoint_rows(path)) == 2


def test_append_to_unregistered_occurrence_is_rejected(tmp_path):
    path = tmp_path / "unknown-occurrence.db"
    with _registered_running(tmp_path, "unknown-occurrence.db") as (store, _):
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-1",
                    occurrence_id="occ-NOT-REGISTERED",
                )
            )
        assert len(_checkpoint_rows(path)) == 0


def test_registration_fingerprint_corruption_blocks_new_appends(tmp_path):
    # A syntactically valid but wrong stored registration fingerprint
    # can never coexist with a newly committed checkpoint: the strict
    # occurrence reconstruction rejects the append as typed corruption
    # and inserts nothing.
    name = "wrong-registration-fingerprint.db"
    with _registered_running(tmp_path, name) as (store, _):
        first = store.sidecar_repository().append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
    _mutate(
        tmp_path / name,
        "UPDATE daily_review_sidecar_occurrences "
        "SET parent_job_fingerprint = '" + "e" * 64 + "'",
    )
    with _open(tmp_path, name) as store:
        with pytest.raises(SidecarOccurrenceCorruption):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-2",
                    predecessor=first.checkpoint_id,
                    evidence_step="step-2",
                )
            )
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_unrelated_occurrence_corruption_does_not_block_healthy_append(
    tmp_path,
):
    name = "isolated-corruption.db"
    store = _open(tmp_path, name)
    with store:
        repo = store.job_repository()
        sidecar = store.sidecar_repository()
        for job_id, occurrence_id in (
            ("job-a", "occ-a"),
            ("job-b", "occ-b"),
        ):
            job = _sidecar_job(job_id=job_id, occurrence_id=occurrence_id)
            repo.create(job)
            sidecar.register(job)
            repo.apply_transition(job_id, _claim(job_id, "claim-1", OWNER_A))
            repo.apply_transition(job_id, _start(job_id, "start-1", OWNER_A))
        first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                occurrence_id="occ-a",
                evidence_step="occ-a-step-1",
            )
        )
    _mutate(
        tmp_path / name,
        "UPDATE daily_review_sidecar_occurrences "
        "SET parent_job_fingerprint = '" + "e" * 64 + "' "
        "WHERE occurrence_id = 'occ-b'",
    )
    with _open(tmp_path, name) as store:
        sidecar = store.sidecar_repository()
        # The healthy occurrence appends and replays normally.
        second = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.COMPLETED,
                key="k-2",
                occurrence_id="occ-a",
                predecessor=first.checkpoint_id,
                evidence_step="occ-a-step-2",
            )
        )
        assert second.sequence == 2
        # The corrupted occurrence still fails closed on read.
        with pytest.raises(SidecarOccurrenceCorruption):
            sidecar.get("occ-b")


def test_exact_public_argument_classes_are_required(tmp_path):
    import dataclasses as dc

    class _CommandSub(SidecarCheckpointCommand):
        pass

    class _JobSub(DomainJob):
        pass

    with _registered_running(tmp_path, "exact-classes.db") as (store, job):
        base = _command(
            SidecarPhase.PREPARE,
            SidecarCheckpointKind.INTENT,
            key="k-1",
            evidence_step="step-1",
        )
        subclassed_command = _CommandSub(
            **{f.name: getattr(base, f.name) for f in dc.fields(base)}
        )
        with pytest.raises(TypeError):
            store.sidecar_repository().append_checkpoint(subclassed_command)
        subclassed_job = _JobSub(
            **{f.name: getattr(job, f.name) for f in dc.fields(job)}
        )
        with pytest.raises(TypeError):
            store.sidecar_repository().register(subclassed_job)
        assert len(_checkpoint_rows(tmp_path / "exact-classes.db")) == 0


def test_operation_key_rule_is_enforced(tmp_path):
    with _registered_running(tmp_path) as (store, _):
        sidecar = store.sidecar_repository()
        first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        # A completion carrying a different operation key than its
        # phase intent would commit a row the strict chain validator
        # rejects; the append refuses it up front.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-2",
                    operation="op-DIFFERENT",
                    predecessor=first.checkpoint_id,
                    evidence_step="step-2",
                )
            )
        second = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.COMPLETED,
                key="k-2",
                predecessor=first.checkpoint_id,
                evidence_step="step-2",
            )
        )
        assert second.operation_key == first.operation_key
        # A later phase reusing an earlier phase's operation key is
        # persisted only under a distinct key: the append itself is
        # allowed by the store contract (the chain validator is the
        # read-side authority) — but a corrupted reuse fails closed on
        # read, proven in the corruption matrix below.
        third = sidecar.append_checkpoint(
            _command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.INTENT,
                key="k-3",
                predecessor=second.checkpoint_id,
                evidence_step="step-3",
            )
        )
        assert third.operation_key != first.operation_key
        assert third.sequence == 3
        # A later phase reusing an earlier phase's operation key is
        # refused for the same reason.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.SPAWN,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-4",
                    operation="op-prepare",
                    predecessor=third.checkpoint_id,
                    evidence_step="step-4",
                )
            )


# -- matrix 4: genuine separate-connection races ---------------------------------


def test_concurrent_registration_races_leave_one_row(tmp_path):
    path = tmp_path / "race-register.db"
    jobs = []
    with _open(tmp_path, "race-register.db") as store:
        for job_id in ("job-r1", "job-r2"):
            job = _sidecar_job(job_id=job_id, occurrence_id="occ-race")
            store.job_repository().create(job)
            jobs.append(job)

    results: dict[str, object] = {}
    errors: dict[str, BaseException] = {}
    barrier = threading.Barrier(2)

    def worker(label: str, job: DomainJob) -> None:
        with _open(tmp_path, "race-register.db") as store:
            barrier.wait()
            try:
                results[label] = store.sidecar_repository().register(job)
            except BaseException as exc:  # noqa: BLE001 - recorded below
                errors[label] = exc

    threads = [
        threading.Thread(target=worker, args=("a", jobs[0])),
        threading.Thread(target=worker, args=("b", jobs[1])),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) + len(errors) == 2
    assert len(_occurrence_rows(path)) == 1
    (occurrence_id, parent_job_id), = _occurrence_rows(path)
    assert occurrence_id == "occ-race"
    winner = results.get("a") or results.get("b")
    assert winner.occurrence_id == "occ-race"
    if "a" in errors:
        assert isinstance(errors["a"], SidecarOccurrenceConflict)
    if "b" in errors:
        assert isinstance(errors["b"], SidecarOccurrenceConflict)


def test_concurrent_append_races_same_and_different_semantics(tmp_path):
    path = tmp_path / "race-append.db"
    with _registered_running(tmp_path, "race-append.db"):
        pass

    results: list = []
    errors: list[BaseException] = []

    def appender(command: SidecarCheckpointCommand, gate: threading.Barrier) -> None:
        with _open(tmp_path, "race-append.db") as store:
            gate.wait()
            try:
                results.append(store.sidecar_repository().append_checkpoint(command))
            except BaseException as exc:  # noqa: BLE001 - recorded below
                errors.append(exc)

    # Same semantics: one insert, both callers receive the same record.
    same = _command(
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.INTENT,
        key="k-same",
        evidence_step="step-1",
    )
    gate = threading.Barrier(2)
    threads = [
        threading.Thread(target=appender, args=(same, gate)),
        threading.Thread(target=appender, args=(same, gate)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert len(results) == 2
    assert results[0] == results[1]
    assert len(_checkpoint_rows(path)) == 1

    # Different keys colliding on the occupied phase/kind: one winner.
    loser = _command(
        SidecarPhase.PREPARE,
        SidecarCheckpointKind.INTENT,
        key="k-rival",
        evidence_step="step-1",
    )
    errors.clear()
    thread = threading.Thread(
        target=appender, args=(loser, threading.Barrier(1))
    )
    thread.start()
    thread.join()
    assert len(errors) == 1
    assert isinstance(errors[0], SidecarCheckpointConflict)
    rows = _checkpoint_rows(path)
    assert len(rows) == 1
    assert rows[0][3] == "k-same"

    # Two distinct next-boundary keys racing: exactly one row wins and
    # no sequence gap appears.
    errors.clear()
    results.clear()
    with _open(tmp_path, "race-append.db") as store:
        record = store.sidecar_repository().get("occ-dr-1").checkpoints[-1]
    completions = [
        _command(
            SidecarPhase.PREPARE,
            SidecarCheckpointKind.COMPLETED,
            key=key,
            predecessor=record.checkpoint_id,
            evidence_step="step-2",
        )
        for key in ("k-comp-1", "k-comp-2")
    ]
    gate = threading.Barrier(2)
    threads = [
        threading.Thread(target=appender, args=(completions[0], gate)),
        threading.Thread(target=appender, args=(completions[1], gate)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    rows = _checkpoint_rows(path)
    assert len(rows) == 2
    assert [row[0] for row in rows] == [1, 2]
    assert len(results) + len(errors) == 2
    assert sum(1 for exc in errors if isinstance(exc, SidecarCheckpointConflict)) == 1


# -- matrix 5: failure injection -------------------------------------------------


class _FailingConn:
    """Connection proxy that injects failures at chosen SQL boundaries."""

    def __init__(self, conn, fail_prefixes: tuple[str, ...]) -> None:
        self._conn = conn
        self._fail_prefixes = fail_prefixes

    def execute(self, sql, *args):
        for prefix in self._fail_prefixes:
            if sql.strip().upper().startswith(prefix):
                raise sqlite3.OperationalError("injected failure")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_failure_injection_returns_no_record_and_replay_resolves(tmp_path):
    import trader.persistence.sidecar_repository as module

    path = tmp_path / "inject.db"
    with _registered_running(tmp_path, "inject.db") as (store, _):
        sidecar = store.sidecar_repository()
        command = _command(
            SidecarPhase.PREPARE,
            SidecarCheckpointKind.INTENT,
            key="k-1",
            evidence_step="step-1",
        )

        # Before insert: the chain validator itself fails; no record is
        # returned and nothing commits.
        original = module.validate_sidecar_checkpoint_chain

        def poisoned(*args, **kwargs):
            raise RuntimeError("injected before insert")

        module.validate_sidecar_checkpoint_chain = poisoned
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.append_checkpoint(command)
        finally:
            module.validate_sidecar_checkpoint_chain = original
        assert len(_checkpoint_rows(path)) == 0

        # After insert / before commit and commit uncertainty: the
        # COMMIT boundary itself fails; nothing is returned and the
        # store observes no row; exact replay then commits it.
        real_conn = sidecar._conn
        sidecar._conn = _FailingConn(real_conn, ("COMMIT",))
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.append_checkpoint(command)
        finally:
            sidecar._conn = real_conn
        assert len(_checkpoint_rows(path)) == 0
        record = sidecar.append_checkpoint(command)
        assert record.sequence == 1
        assert len(_checkpoint_rows(path)) == 1

        # A write failure inside the insert returns nothing.
        sidecar._conn = _FailingConn(
            real_conn, ("INSERT INTO DAILY_REVIEW_SIDECAR_CHECKPOINTS",)
        )
        completion = _command(
            SidecarPhase.PREPARE,
            SidecarCheckpointKind.COMPLETED,
            key="k-2",
            predecessor=record.checkpoint_id,
            evidence_step="step-2",
        )
        try:
            with pytest.raises(SidecarStoreError):
                sidecar.append_checkpoint(completion)
        finally:
            sidecar._conn = real_conn
        assert len(_checkpoint_rows(path)) == 1


def test_sqlite_lock_failure_is_typed_and_never_returns_a_record(tmp_path):
    path = tmp_path / "locked.db"
    with _registered_running(tmp_path, "locked.db") as (store, _):
        sidecar = store.sidecar_repository()
        store.conn.execute("PRAGMA busy_timeout = 0")
        rival = sqlite3.connect(str(path), isolation_level=None)
        try:
            rival.execute("BEGIN IMMEDIATE")
            with pytest.raises(SidecarStoreError):
                sidecar.append_checkpoint(
                    _command(
                        SidecarPhase.PREPARE,
                        SidecarCheckpointKind.INTENT,
                        key="k-1",
                        evidence_step="step-1",
                    )
                )
        finally:
            rival.execute("ROLLBACK")
            rival.close()
            store.conn.execute("PRAGMA busy_timeout = 5000")
        assert len(_checkpoint_rows(path)) == 0
        record = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        assert record.sequence == 1


def test_rollback_failure_never_replaces_the_primary_failure(tmp_path):
    import trader.persistence.sidecar_repository as module

    path = tmp_path / "rollback.db"
    with _registered_running(tmp_path, "rollback.db") as (store, _):
        sidecar = store.sidecar_repository()
        real_conn = sidecar._conn
        original = module.validate_sidecar_checkpoint_chain

        def poisoned(*args, **kwargs):
            raise RuntimeError("injected primary failure")

        module.validate_sidecar_checkpoint_chain = poisoned
        sidecar._conn = _FailingConn(real_conn, ("ROLLBACK",))
        try:
            # The primary typed failure surfaces; the rollback error is
            # never raised in its place.
            with pytest.raises(SidecarStoreError):
                sidecar.append_checkpoint(
                    _command(
                        SidecarPhase.PREPARE,
                        SidecarCheckpointKind.INTENT,
                        key="k-1",
                        evidence_step="step-1",
                    )
                )
        finally:
            module.validate_sidecar_checkpoint_chain = original
            sidecar._conn = real_conn
        assert len(_checkpoint_rows(path)) == 0


# -- matrix 6: ownership, attempt, lease, and deadline boundaries ------------------


def _expired_reclaim(store: CandidateStore, owner: tuple[str, str]) -> None:
    repo = store.job_repository()
    repo.apply_transition(
        "job-dr-1",
        JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key="reclaim-1",
            expected_attempt_count=1,
            occurred_at=LEASE_UNTIL,
            lease_owner=owner[0],
            claim_token=owner[1],
            lease_until=DEADLINE - timedelta(minutes=1),
        ),
    )
    repo.apply_transition(
        "job-dr-1",
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-2",
            expected_attempt_count=2,
            occurred_at=LEASE_UNTIL,
            claim_token=owner[1],
        ),
    )


def test_ownership_and_window_boundaries_are_exact(tmp_path):
    path = tmp_path / "window.db"
    with _registered_running(tmp_path, "window.db") as (store, _):
        sidecar = store.sidecar_repository()

        # occurred_at equal to lease expiry cannot append.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-expiry",
                    occurred_at=LEASE_UNTIL,
                )
            )
        # occurred_at after the lease cannot append.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-late",
                    occurred_at=LEASE_UNTIL + MICROSECOND,
                )
            )
        # occurred_at before scheduled_at cannot append.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-early",
                    occurred_at=SCHEDULED_AT - MICROSECOND,
                )
            )
        # A stale attempt count cannot append.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-stale",
                    attempt=2,
                )
            )
        # A wrong claim token cannot append.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-wrong-token",
                    owner=OWNER_B,
                )
            )
        assert len(_checkpoint_rows(path)) == 0


def test_claimed_not_running_and_terminal_parents_fail_closed(tmp_path):
    # Claimed but not started.
    path = tmp_path / "claimed.db"
    with _open(tmp_path, "claimed.db") as store:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        store.job_repository().apply_transition(
            "job-dr-1", _claim("job-dr-1", "claim-1", OWNER_A)
        )
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-1",
                )
            )
        assert len(_checkpoint_rows(path)) == 0

    # Terminal parents: failed and expired.
    for name, kind, extra in (
        (
            "failed.db",
            JobTransitionKind.FAIL,
            {
                "error_classification": ErrorClassification(
                    error_class=ErrorClass.DETERMINISTIC,
                    error_scope=ErrorScope.OCCURRENCE,
                )
            },
        ),
        (
            "expired.db",
            JobTransitionKind.EXPIRE,
            {
                "error_classification": ErrorClassification(
                    error_class=ErrorClass.DEADLINE_EXPIRED,
                    error_scope=ErrorScope.OCCURRENCE,
                )
            },
        ),
    ):
        with _registered_running(tmp_path, name) as (store, _):
            occurred = (
                DEADLINE if kind is JobTransitionKind.EXPIRE else CLAIMED_AT
            )
            command = dict(
                kind=kind,
                idempotency_key=f"{kind.value}-1",
                expected_attempt_count=1,
                occurred_at=occurred,
                **extra,
            )
            if kind is not JobTransitionKind.EXPIRE:
                command["claim_token"] = OWNER_A[1]
            store.job_repository().apply_transition(
                "job-dr-1", JobTransition(**command)
            )
            with pytest.raises(SidecarCheckpointRejection):
                store.sidecar_repository().append_checkpoint(
                    _command(
                        SidecarPhase.PREPARE,
                        SidecarCheckpointKind.INTENT,
                        key="k-1",
                    )
                )
            assert len(_checkpoint_rows(tmp_path / name)) == 0

    # A running final authorized attempt (max_attempts == 1, running
    # attempt_count == 1) is legitimate work: both boundaries of the
    # phase append normally, while stale attempts stay fenced by the
    # exact attempt check.
    with _registered_running(
        tmp_path, "final-attempt.db", max_attempts=1
    ) as (store, _):
        sidecar = store.sidecar_repository()
        first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        assert first.authorized_attempt_count == 1
        second = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.COMPLETED,
                key="k-2",
                predecessor=first.checkpoint_id,
                evidence_step="step-2",
            )
        )
        assert second.sequence == 2
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.SPAWN,
                    SidecarCheckpointKind.INTENT,
                    key="k-3",
                    attempt=2,
                    predecessor=second.checkpoint_id,
                )
            )
        assert len(_checkpoint_rows(tmp_path / "final-attempt.db")) == 2

    # A lease exactly at the deadline: an occurrence at the deadline
    # boundary cannot append.
    path = tmp_path / "at-deadline.db"
    with _open(tmp_path, "at-deadline.db") as store:
        job = _sidecar_job()
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        repo = store.job_repository()
        repo.apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.CLAIM,
                idempotency_key="claim-1",
                expected_attempt_count=0,
                occurred_at=CLAIMED_AT,
                lease_owner=OWNER_A[0],
                claim_token=OWNER_A[1],
                lease_until=DEADLINE,
            ),
        )
        repo.apply_transition("job-dr-1", _start("job-dr-1", "start-1", OWNER_A))
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-1",
                    occurred_at=DEADLINE,
                )
            )
        assert len(_checkpoint_rows(path)) == 0


def test_at_deadline_boundary_cannot_append_under_old_owner(tmp_path):
    # Equality at deadline: occurred_at exactly at deadline_at with the
    # lease running to the deadline is still a rejected boundary.
    with _registered_running(tmp_path, "deadline.db") as (store, _):
        store.job_repository().apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.RENEW,
                idempotency_key="renew-1",
                expected_attempt_count=1,
                occurred_at=CLAIMED_AT,
                lease_owner=OWNER_A[0],
                claim_token=OWNER_A[1],
                lease_until=DEADLINE,
            ),
        )
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-deadline",
                    occurred_at=DEADLINE,
                )
            )


# -- matrix 7: reclaim resume and stale-owner fencing -----------------------------


def test_reclaim_preserves_intent_and_replacement_completes_it(tmp_path):
    path = tmp_path / "reclaim.db"
    with _registered_running(tmp_path, "reclaim.db") as (store, _):
        sidecar = store.sidecar_repository()
        intent = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )

        # The lease expires; owner B reclaims with a rotated token and
        # starts; the stored intent survives exactly.
        _expired_reclaim(store, OWNER_B)
        occurrence = sidecar.get("occ-dr-1")
        assert occurrence.checkpoints == (intent,)

        # The stale owner A cannot append any new row, including the
        # completion.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-2",
                    predecessor=intent.checkpoint_id,
                    evidence_step="step-2",
                )
            )
        # Stale attempt under the new owner is equally fenced.
        with pytest.raises(SidecarCheckpointRejection):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-2",
                    attempt=1,
                    owner=OWNER_B,
                    predecessor=intent.checkpoint_id,
                    evidence_step="step-2",
                )
            )

        # The replacement owner completes the earlier durable intent
        # under the newer attempt: the authorized attempt may increase.
        completion = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.COMPLETED,
                key="k-2",
                attempt=2,
                owner=OWNER_B,
                predecessor=intent.checkpoint_id,
                evidence_step="step-2",
            )
        )
        assert completion.authorized_attempt_count == 2
        assert intent.authorized_attempt_count == 1
        assert completion.operation_key == intent.operation_key

        # Exact replay of A's already committed intent remains readable
        # to either owner: it creates no new fact.
        replay = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        assert replay == intent
        assert len(_checkpoint_rows(path)) == 2

        # A conflicting operation/evidence under the committed intent
        # key cannot replace it.
        with pytest.raises(SidecarCheckpointConflict):
            sidecar.append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="k-1",
                    operation="op-HIJACK",
                    evidence_step="step-1",
                )
            )


def test_unprovable_post_effect_state_stays_incomplete(tmp_path):
    # The crash window between a committed spawn intent and its
    # unproven side effect: the occurrence carries the intent only,
    # never an inferred completion, and no replacement owner can prove
    # the effect by appending a different identity.
    with _registered_running(tmp_path, "ambiguous.db") as (store, _):
        sidecar = store.sidecar_repository()
        first = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.INTENT,
                key="k-1",
                evidence_step="step-1",
            )
        )
        second = sidecar.append_checkpoint(
            _command(
                SidecarPhase.PREPARE,
                SidecarCheckpointKind.COMPLETED,
                key="k-2",
                predecessor=first.checkpoint_id,
                evidence_step="step-2",
            )
        )
        sidecar.append_checkpoint(
            _command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.INTENT,
                key="k-3",
                predecessor=second.checkpoint_id,
                evidence_step="step-3",
            )
        )
        _expired_reclaim(store, OWNER_B)
        occurrence = sidecar.get("occ-dr-1")
        assert [r.sequence for r in occurrence.checkpoints] == [1, 2, 3]
        assert occurrence.checkpoints[-1].kind is SidecarCheckpointKind.INTENT
        # No completion exists and none is inferred; the replacement
        # owner must prove and append the exact completion key.
        rows = _checkpoint_rows(tmp_path / "ambiguous.db")
        assert [row[2] for row in rows] == ["intent", "completed", "intent"]


# -- matrix 8: SQL-level corruption -----------------------------------------------


def test_registration_row_corruption_fails_closed(tmp_path):
    cases = {
        "fingerprint": (
            "UPDATE daily_review_sidecar_occurrences "
            "SET parent_job_fingerprint = '" + "d" * 64 + "'",
        ),
        "registered-offset": (
            "UPDATE daily_review_sidecar_occurrences "
            "SET registered_at = '2026-09-24T12:00:00+01:00'",
        ),
    }
    for label, statements in cases.items():
        name = f"corrupt-reg-{label}.db"
        with _registered_running(tmp_path, name):
            pass
        _mutate(tmp_path / name, *statements)
        with _open(tmp_path, name) as store:
            with pytest.raises(SidecarOccurrenceCorruption):
                store.sidecar_repository().get("occ-dr-1")
            with pytest.raises(SidecarOccurrenceCorruption):
                store.sidecar_repository().get_by_job_id("job-dr-1")
        # The corrupted row is still present: nothing was repaired.
        assert _occurrence_rows(tmp_path / name) == [("occ-dr-1", "job-dr-1")]


def test_checkpoint_row_corruption_fails_closed(tmp_path):
    cases = {
        "fingerprint": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET semantic_fingerprint = '" + "d" * 64 + "'",
        ),
        "checkpoint-id": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET checkpoint_id = '"
            + SIDECAR_CHECKPOINT_ID_PREFIX
            + "e" * 64
            + "' WHERE sequence = 1",
        ),
        "evidence": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET evidence_json = 'not json at all'",
        ),
        "operation-key": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET operation_key = 'op-BROKEN' WHERE sequence = 2",
        ),
        "sequence-out-of-prefix": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET sequence = 5 WHERE sequence = 2",
        ),
        "key-change": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET idempotency_key = 'k-OTHER' WHERE sequence = 1",
        ),
        "predecessor-link": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET predecessor_checkpoint_id = '"
            + SIDECAR_CHECKPOINT_ID_PREFIX
            + "f" * 64
            + "' WHERE sequence = 2",
        ),
        "occurred-offset": (
            "UPDATE daily_review_sidecar_checkpoints "
            "SET occurred_at = '2026-09-24T12:06:00+01:00' WHERE sequence = 1",
        ),
    }
    for label, statements in cases.items():
        name = f"corrupt-cp-{label}.db"
        with _registered_running(tmp_path, name) as (store, _):
            _append_chain(store, 4)
        _mutate(tmp_path / name, *statements)
        head = sqlite3.connect(str(tmp_path / name))
        try:
            head_id = head.execute(
                "SELECT checkpoint_id FROM daily_review_sidecar_checkpoints "
                "WHERE sequence = 4"
            ).fetchone()[0]
        finally:
            head.close()
        with _open(tmp_path, name) as store:
            with pytest.raises(SidecarCheckpointCorruption):
                store.sidecar_repository().get("occ-dr-1")
            with pytest.raises(SidecarCheckpointCorruption):
                store.sidecar_repository().append_checkpoint(
                    _command(
                        SidecarPhase.COLLECT,
                        SidecarCheckpointKind.INTENT,
                        key="k-next",
                        predecessor=head_id,
                    )
                )


def test_relationship_corruption_fails_closed_or_reads_absence(tmp_path):
    # The parent job row vanishes under a foreign-keys-off rival: the
    # occurrence read is typed corruption, never absence.
    name = "orphan-job.db"
    with _registered_running(tmp_path, name):
        pass
    conn = sqlite3.connect(str(tmp_path / name))
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM jobs")
        conn.commit()
    finally:
        conn.close()
    with _open(tmp_path, name) as store:
        with pytest.raises(SidecarOccurrenceCorruption):
            store.sidecar_repository().get("occ-dr-1")

    # Orphaned checkpoint rows without a registration read as absence
    # for the lookup and are never surfaced or repaired.
    name = "orphan-occ.db"
    with _registered_running(tmp_path, name) as (store, _):
        _append_chain(store, 2)
    conn = sqlite3.connect(str(tmp_path / name))
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM daily_review_sidecar_occurrences")
        conn.commit()
    finally:
        conn.close()
    with _open(tmp_path, name) as store:
        assert store.sidecar_repository().get("occ-dr-1") is None
        assert store.sidecar_repository().get_by_job_id("job-dr-1") is None


def test_mutated_parent_projection_and_event_chain_fail_closed(tmp_path):
    # A mutated immutable parent field changes the recomputed
    # registration fingerprint: corruption, never new truth.
    path = tmp_path / "projection.db"
    with _registered_running(tmp_path, "projection.db") as (store, _):
        _append_chain(store, 2)
    _mutate(path, "UPDATE jobs SET input_hash = '" + "e" * 64 + "'")
    with _open(tmp_path, "projection.db") as store:
        # The shared strict chain validator rejects the mutated
        # projection first; either typed corruption fails the read.
        with pytest.raises((JobEventCorruption, SidecarOccurrenceCorruption)):
            store.sidecar_repository().get("occ-dr-1")

    # A mutated job transition event chain fails the occurrence read
    # through the shared strict chain validator.
    path = tmp_path / "events.db"
    with _registered_running(tmp_path, "events.db") as (store, _):
        _append_chain(store, 2)
    _mutate(path, "UPDATE job_transition_events SET command_json = 'x'")
    with _open(tmp_path, "events.db") as store:
        with pytest.raises(JobEventCorruption):
            store.sidecar_repository().get("occ-dr-1")


def test_reads_never_return_a_shorter_prefix_or_partial_value(tmp_path):
    # A corrupt third row rejects the entire occurrence read; the
    # valid first two rows are never returned as a shortened prefix.
    name = "short-prefix.db"
    with _registered_running(tmp_path, name) as (store, _):
        _append_chain(store, 3)
    _mutate(
        tmp_path / name,
        "UPDATE daily_review_sidecar_checkpoints "
        "SET evidence_json = '[]' WHERE sequence = 3",
    )
    with _open(tmp_path, name) as store:
        with pytest.raises(SidecarCheckpointCorruption):
            store.sidecar_repository().get("occ-dr-1")


# -- matrix 9: historical incident fixture catalog ---------------------------------


def _incident_store(tmp_path, name: str, append_count: int):
    with _registered_running(tmp_path, name) as (store, _):
        records = _append_chain(store, append_count)
    return records


INCIDENT_CATALOG = {
    # #226 / #255 zero spawn: prepare completed and spawn intent are
    # durable, no spawn completion exists, and the next durable
    # boundary remains spawn completion.
    "zero-spawn": {
        "issues": ("226", "255"),
        "prefix": 3,
    },
    # #142 spawn then executor exit: restart begins at collect intent.
    "spawn-then-exit": {
        "issues": ("142",),
        "prefix": 4,
    },
    # #142/#226 collect or finalize missing.
    "collect-intent-missing-finalize": {
        "issues": ("142", "226"),
        "prefix": 5,
    },
    "collect-completed-missing-finalize": {
        "issues": ("142", "226"),
        "prefix": 6,
    },
    # #322 timeout: an incomplete intent survives the parent deadline
    # transition while the stale owner is fenced.
    "timeout": {
        "issues": ("322",),
        "prefix": 5,
    },
    # #226/#322 ad-hoc shell failure: prepare intent only, with the
    # parent operationally failed.
    "adhoc-shell": {
        "issues": ("226", "322"),
        "prefix": 1,
    },
}


def test_incident_catalog_is_test_owned_and_carries_no_production_artifacts():
    assert set(INCIDENT_CATALOG) == {
        "zero-spawn",
        "spawn-then-exit",
        "collect-intent-missing-finalize",
        "collect-completed-missing-finalize",
        "timeout",
        "adhoc-shell",
    }
    for entry in INCIDENT_CATALOG.values():
        assert entry["issues"]
        assert 1 <= entry["prefix"] <= 8
    # The catalog itself contains no prompt, transcript, credential,
    # or production path material — only issue numbers and prefixes.
    catalog_text = repr(INCIDENT_CATALOG)
    for forbidden in (
        "openclaw",
        "trader.db",
        "api_key",
        "passphrase",
        "prompt",
        "transcript",
    ):
        assert forbidden not in catalog_text


def test_incident_zero_spawn_prefix_never_completes_spawn(tmp_path):
    records = _incident_store(
        tmp_path, "i226.db", INCIDENT_CATALOG["zero-spawn"]["prefix"]
    )
    with _open(tmp_path, "i226.db") as store:
        occurrence = store.sidecar_repository().get("occ-dr-1")
        assert [r.sequence for r in occurrence.checkpoints] == [1, 2, 3]
        # Never a complete occurrence...
        assert len(occurrence.checkpoints) < 8
        # ...no spawn completion exists...
        assert not any(
            r.phase is SidecarPhase.SPAWN
            and r.kind is SidecarCheckpointKind.COMPLETED
            for r in occurrence.checkpoints
        )
        # ...and the next durable boundary remains spawn completion.
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.COLLECT,
                    SidecarCheckpointKind.INTENT,
                    key="k-next",
                    predecessor=records[-1].checkpoint_id,
                )
            )
        record = store.sidecar_repository().append_checkpoint(
            _command(
                SidecarPhase.SPAWN,
                SidecarCheckpointKind.COMPLETED,
                key="k-next",
                predecessor=records[-1].checkpoint_id,
                evidence_step="spawn-completed",
            )
        )
        assert record.sequence == 4


def test_incident_spawn_then_executor_exit_restarts_at_collect(tmp_path):
    records = _incident_store(
        tmp_path, "i142.db", INCIDENT_CATALOG["spawn-then-exit"]["prefix"]
    )
    with _open(tmp_path, "i142.db") as store:
        occurrence = store.sidecar_repository().get("occ-dr-1")
        assert [r.kind for r in occurrence.checkpoints] == [
            SidecarCheckpointKind.INTENT,
            SidecarCheckpointKind.COMPLETED,
        ] * 2
        assert not any(
            r.phase is SidecarPhase.COLLECT for r in occurrence.checkpoints
        )
        # Restart begins at collect intent: nothing else is assumed
        # (no session wakeup), and the collect intent is the next
        # appendable boundary.
        before = len(_checkpoint_rows(tmp_path / "i142.db"))
        store.sidecar_repository().get("occ-dr-1")
        assert len(_checkpoint_rows(tmp_path / "i142.db")) == before
        record = store.sidecar_repository().append_checkpoint(
            _command(
                SidecarPhase.COLLECT,
                SidecarCheckpointKind.INTENT,
                key="k-restart",
                predecessor=records[-1].checkpoint_id,
                evidence_step="collect-intent",
            )
        )
        assert record.sequence == 5


def test_incident_missing_boundary_stays_visible(tmp_path):
    # With the collect intent durable and its completion missing, the
    # missing finalize boundary remains visible and cannot be inferred
    # from process status: the read exposes exactly the durable prefix
    # and a finalize boundary is not appendable out of order.
    prefix = INCIDENT_CATALOG["collect-intent-missing-finalize"]["prefix"]
    records = _incident_store(tmp_path, "i142c-intent.db", prefix)
    with _open(tmp_path, "i142c-intent.db") as store:
        occurrence = store.sidecar_repository().get("occ-dr-1")
        assert not any(
            r.phase is SidecarPhase.FINALIZE for r in occurrence.checkpoints
        )
        assert len(occurrence.checkpoints) == prefix
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.FINALIZE,
                    SidecarCheckpointKind.INTENT,
                    key="k-jump",
                    predecessor=records[-1].checkpoint_id,
                )
            )

    # With collect completed and finalize absent, finalize intent is
    # exactly the next durable boundary and nothing beyond the prefix
    # is reported.
    prefix = INCIDENT_CATALOG["collect-completed-missing-finalize"]["prefix"]
    records = _incident_store(tmp_path, "i142c-completed.db", prefix)
    with _open(tmp_path, "i142c-completed.db") as store:
        occurrence = store.sidecar_repository().get("occ-dr-1")
        assert not any(
            r.phase is SidecarPhase.FINALIZE for r in occurrence.checkpoints
        )
        assert len(occurrence.checkpoints) == prefix
        record = store.sidecar_repository().append_checkpoint(
            _command(
                SidecarPhase.FINALIZE,
                SidecarCheckpointKind.INTENT,
                key="k-next",
                predecessor=records[-1].checkpoint_id,
                evidence_step="finalize-intent",
            )
        )
        assert record.sequence == 7


def test_incident_timeout_prefix_survives_and_stale_owner_is_fenced(tmp_path):
    records = _incident_store(
        tmp_path, "i322.db", INCIDENT_CATALOG["timeout"]["prefix"]
    )
    with _open(tmp_path, "i322.db") as store:
        # The parent's lease expires and the deadline passes: the
        # timeout records the operational expiry transition.
        store.job_repository().apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.EXPIRE,
                idempotency_key="expire-1",
                expected_attempt_count=1,
                occurred_at=DEADLINE,
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DEADLINE_EXPIRED,
                    error_scope=ErrorScope.OCCURRENCE,
                ),
            ),
        )
        # The checkpoint prefix survives the deadline transition.
        occurrence = store.sidecar_repository().get("occ-dr-1")
        assert [r.sequence for r in occurrence.checkpoints] == [1, 2, 3, 4, 5]
        assert occurrence.checkpoints[-1].kind is SidecarCheckpointKind.INTENT
        # The stale owner is fenced and no completion is fabricated.
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.COLLECT,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-fabricate",
                    predecessor=records[-1].checkpoint_id,
                )
            )
        assert len(_checkpoint_rows(tmp_path / "i322.db")) == 5
        # The last durable intent replays exactly.
        replay = store.sidecar_repository().append_checkpoint(
            _command(
                SidecarPhase.COLLECT,
                SidecarCheckpointKind.INTENT,
                key="k-5",
                predecessor=records[-1].predecessor_checkpoint_id,
                evidence_step="step-5",
            )
        )
        assert replay == records[-1]


def test_incident_adhoc_shell_failure_creates_no_semantic_success(tmp_path):
    records = _incident_store(
        tmp_path, "i226s.db", INCIDENT_CATALOG["adhoc-shell"]["prefix"]
    )
    with _open(tmp_path, "i226s.db") as store:
        store.job_repository().apply_transition(
            "job-dr-1",
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="fail-1",
                expected_attempt_count=1,
                occurred_at=CLAIMED_AT,
                claim_token=OWNER_A[1],
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DETERMINISTIC,
                    error_scope=ErrorScope.OCCURRENCE,
                ),
            ),
        )
        occurrence = store.sidecar_repository().get("occ-dr-1")
        # Operational failure does not create semantic phase success:
        # the prepare intent exists, its completion does not.
        assert [r.sequence for r in occurrence.checkpoints] == [1]
        assert occurrence.checkpoints[0].kind is SidecarCheckpointKind.INTENT
        with pytest.raises(SidecarCheckpointRejection):
            store.sidecar_repository().append_checkpoint(
                _command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="k-infer",
                    predecessor=records[-1].checkpoint_id,
                )
            )
        assert len(_checkpoint_rows(tmp_path / "i226s.db")) == 1


def test_incident_routing_and_completeness_remain_later_requirements():
    # #238 and #260 stay recorded as later routing/completeness/
    # delivery requirements: the delivered modules expose no such
    # authority — no routing/fallback selector, no reconciler, no
    # delivery manifest or publisher exists in their public names. The
    # one narrow exception is the Codex-frozen V3-04V3c4b3a
    # provider-neutral reconciliation-truth surface
    # (docs/architecture/2026-10-07-v3-04v3c4b3a-provider-neutral-spawn-
    # reconciliation-plan.md):
    # its exact repository method and error-text names are allowed
    # below, and every other reconcile/completeness name — a batch or
    # global reconciler, expected-vs-actual completeness, delivery —
    # still rejects.
    import trader.persistence.sidecar_checkpoint as codec
    import trader.persistence.sidecar_repository as repository

    allowed = {
        "list_spawn_provider_reconciliations",
        "append_spawn_provider_reconciliation",
        "get_spawn_provider_reconciliation",
        "_append_reconciliation_locked",
        "_load_reconciliation_pair",
        "_reconciliation_records",
        "_read_reconciliation_row",
        "_decode_reconciliation_row",
        "_reconciliation_rows",
        "_reconciliation_row",
        "_SPAWN_PROVIDER_RECONCILIATION_APPEND_ERROR_TEXT",
        "_SPAWN_PROVIDER_RECONCILIATION_READ_ERROR_TEXT",
        "_SPAWN_PROVIDER_RECONCILIATION_INSERT_COLUMNS",
        "reconciliation_alias",
    }

    for module in (codec, repository):
        tree = ast.parse(
            Path(module.__file__).read_text(encoding="utf-8"),
            filename=str(module.__file__),
        )
        names = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }
        names.update(
            target.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        )
        for fragment in (
            "rout",
            "fallback_select",
            "reconcil",
            "deliver",
            "publish",
            "complete",
        ):
            offenders = {
                name
                for name in names
                if fragment in name.lower() and name not in allowed
            }
            assert not offenders, (module.__name__, fragment, offenders)


# -- matrix 10/11: no expanded authority ------------------------------------------


def test_no_production_module_imports_the_sidecar_authority():
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    v3_packages = {"jobs", "persistence", "domain", "application", "compat"}
    forbidden = ("sidecar",)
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


def test_product_control_does_not_read_the_sidecar_tables():
    application_root = (
        Path(__file__).resolve().parents[1] / "trader" / "application"
    )
    for path in sorted(application_root.glob("*.py")):
        # V3-04V3b1 added the one authorized sidecar consumer module
        # (the intent-issuance service) and its additive re-export in
        # the package initializer; V3-04V3b2a added the read-only
        # collect phase-effect proof module over the same public
        # sidecar/C2a/C2b value contracts; V3-04V3b2b added the
        # proof-gated collect completion module over the same public
        # contracts and the existing repository port; V3-04V3c2a added
        # the pure deterministic prepare assembler over the same public
        # sidecar/C1 values (no persistence, no tables); V3-04V3c2b
        # added the prepare persistence application module over the
        # same public contracts and the unchanged repository port;
        # V3-04V3c3b added the read-only prepare effect-proof module
        # over the same public values (no persistence, no tables);
        # V3-04V3c3c added the proof-gated prepare completion module
        # over the same public values and the existing repository
        # port; V3-04V3c4a added the spawn-intent issuance module over
        # the same public values and the existing repository port;
        # V3-04V3c4b1 added the one-unit spawn-attempt request module
        # over the same public values and the new c4b1 repository
        # port; V3-04V3c4b2 added the provider-neutral one-unit spawn
        # executor/outcome module over the same public values and the
        # new c4b2 repository port; V3-04V3c4b3b added the read-only
        # terminal spawn-effect proof module over the same public
        # values and the existing c4b2/c4b3a read semantics (no
        # persistence, no tables), V3-04V3c4c1 added the
        # read-only descriptor-scoped terminal-proof inventory module
        # over the same public values and the existing
        # occurrence/c4b2/c4b3a read semantics (no persistence, no
        # tables), V3-04V3c4c2 added the inventory-gated spawn
        # completion module over the same public values and the
        # unchanged occurrence/c4b2/c4b3a reads plus the existing
        # append_checkpoint port, V3-04V3d1 added the pure
        # prospective child-job specification projection module over
        # the same public values with no port and no persistence,
        # V3-04V3d3b added the pure child-binding evidence codec
        # module over the same public values with no port and no
        # persistence, V3-04V3d3c1 added the read-only persisted
        # child-binding structural read composition whose one-method
        # port delegates to the read-only sidecar repository seam over
        # the same public values (a read-only table-scoped seam, never
        # a Product Control surface and never a write), and
        # V3-04V3d3c2 added the read-only durable parent sequence-4
        # chain proof composition whose one-method port delegates to
        # the read-only durable parent scene repository seam over the
        # same public values (likewise a read-only table-scoped seam,
        # never a Product Control surface and never a write), and
        # V3-04V3d3c3 added the read-only persisted child-job chain
        # proof composition whose one-method port delegates to the
        # read-only durable child-chain scene repository seam over the
        # same public values (likewise a read-only table-scoped seam,
        # never a Product Control surface and never a write), and
        # V3-04V3d3c4a added the read-only unified structural read
        # proof composition whose one-method port delegates to the
        # read-only durable unified scene repository seam over the
        # same public values (likewise a read-only table-scoped seam,
        # never a Product Control surface and never a write), and
        # V3-04V3d4b1 added the pure canonical child-input content
        # namespace and read-only resolver composition whose one
        # composed read entry delegates the filesystem mechanics to
        # the read-only content store seam (no SQLite surface and
        # never a write), and V3-04V3d4b2b1 added the private
        # child-input content root initializer/verifier composition
        # whose two public operations delegate the POSIX private-root
        # mechanics to the one new private root-store seam (no SQLite
        # surface and never a content write), and V3-04V3d4b2b2a
        # added the source-bound child-input owned staging
        # composition whose one public operation delegates the POSIX
        # staging mechanics to the one new private staging seam (no
        # SQLite surface and never a canonical content or commit
        # write), and V3-04V3d4b2b2b added the source-bound
        # child-input durable publication composition whose one
        # public operation delegates the POSIX content/commit
        # publication mechanics to that same private seam extended by
        # its frozen plan (likewise no SQLite surface; the sole
        # COMMITTED disposition is filesystem evidence only), and
        # V3-04V3d4c1 added the pure source-bound child-envelope
        # policy module (zero IO and no SQLite surface; pure
        # candidate evidence only), V3-04V3d4c2 added the
        # atomic all-unit child registration module over the same
        # public values whose one write transaction delegates to the
        # one new private registration writer seam behind the store
        # factory (the only all-unit write authority of this family,
        # never exported from the package public API), and
        # V3-04V3d4c3 added the exact registered-child claim module
        # over the same public values whose one write transaction
        # delegates to the one new private claim writer seam behind
        # the store factory (one explicitly named child only, never
        # exported from the package public API), and V3-04V3d4c4
        # added the exact registered-child START module over the
        # same public values whose one write transaction delegates to
        # the one new private start writer seam behind the store
        # factory (one explicitly named previously claimed child
        # only, never exported from the package public API), and
        # V3-04V3d4c5b added the additive task-binding evidence
        # publication service and read-only lineage verifier over the
        # same public values plus the one new evidence repository
        # seam (likewise never exported from the package public API),
        # and V3-04V3d4c5c added the read-only STARTED-child routed
        # task projection composing the same public values, the c5b
        # lineage verifier, and the d3c3 child-chain proof into one
        # inert V2a-routed task (likewise zero writes and never
        # exported from the package public API), and V3-04V3d4c5d1
        # added the read-only dispatch-intent boundary proof over the
        # same public values and the same two read-only seams — under
        # that ADR's blocked-write conditional it names the one
        # missing trusted profile-evidence binding and implements no
        # write capability at all (likewise zero writes and never
        # exported from the package public API), and V3-04V3d4c6b
        # added the read-only private STARTED-child binding capability
        # mint over the single unchanged c5c projection call — an
        # observation-only capability with no consumer, validator, or
        # authorization surface (likewise zero writes and never
        # exported from the package public API), and V3-04V3d4c7a
        # added the exact registered-child lease RENEW module over
        # the same public values whose one write transaction delegates
        # to the one new private renew writer seam behind the store
        # factory (one explicitly named currently claimed-or-running
        # child's owned lease only, never exported from the package
        # public API), and V3-04V3d4c7b added the exact
        # registered-child pre-START RECLAIM module over the same
        # public values whose one write transaction delegates to the
        # one new private reclaim writer seam behind the store
        # factory (one explicitly named currently claimed child
        # proven never started only, never exported from the package
        # public API), and V3-04V3d4c7c added the exact
        # registered-child never-STARTed EXPIRE module over the same
        # public values whose one write transaction delegates to the
        # one new private expire writer seam behind the store
        # factory (one explicitly named currently scheduled-or-
        # claimed child proven never started at or after its hard
        # deadline only, never exported from the package public
        # API), and V3-04V3e1a added the read-only occurrence-scoped
        # PREPARE/SPAWN evidence audit composition whose one-method
        # port delegates to the one new read-only durable prepare/
        # spawn audit scene repository seam over the same public
        # values (likewise a read-only table-scoped seam, never a
        # Product Control surface and never a write);
        # every other application module —
        # the Product Control read/store boundary this fence was
        # written for — still must not touch sidecar tables.
        if path.name in (
            "__init__.py",
            "sidecar_intent_issuance.py",
            "sidecar_collect_effect_proof.py",
            "sidecar_collect_completion.py",
            "sidecar_prepare_assembler.py",
            "sidecar_prepare_completion.py",
            "sidecar_prepare_effect_proof.py",
            "sidecar_prepare_fact_producer.py",
            "sidecar_prepare_persistence.py",
            "sidecar_prepare_evidence_publication.py",
            "sidecar_prepare_evidence_lineage.py",
            "sidecar_prepare_spawn_audit.py",
            "sidecar_spawn_intent.py",
            "sidecar_spawn_attempt_request.py",
            "sidecar_spawn_completion.py",
            "sidecar_spawn_effect_proof.py",
            "sidecar_spawn_provider_outcome.py",
            "sidecar_spawn_provider_reconciliation.py",
            "sidecar_spawn_terminal_inventory.py",
            "sidecar_child_job_spec.py",
            "sidecar_child_binding_evidence.py",
            "sidecar_child_binding_structural_read.py",
            "sidecar_child_chain_proof.py",
            "sidecar_child_input_content.py",
            "sidecar_child_input_content_root.py",
            "sidecar_child_input_staging.py",
            "sidecar_child_input_publication.py",
            "sidecar_child_envelope_policy.py",
            "sidecar_child_registration.py",
            "sidecar_child_claim.py",
            "sidecar_child_start.py",
            "sidecar_child_renew.py",
            "sidecar_child_reclaim.py",
            "sidecar_child_expire.py",
            "sidecar_child_routed_task_projection.py",
            "sidecar_child_dispatch_intent_boundary.py",
            "sidecar_started_child_binding_capability.py",
            "sidecar_parent_sequence4_proof.py",
            "sidecar_unified_structural_proof.py",
        ):
            continue
        source = path.read_text(encoding="utf-8")
        assert "sidecar" not in source.lower(), path.name


def test_sidecar_values_are_public_handoffs_and_repository_stays_private():
    import trader.persistence as package

    assert "DailyReviewSidecarOccurrence" in package.__all__
    assert "SidecarCheckpointRecord" in package.__all__
    assert "SidecarCheckpointCommand" in package.__all__
    assert "SidecarEvidenceRef" in package.__all__
    for error_name in (
        "SidecarRegistrationRejection",
        "SidecarOccurrenceConflict",
        "SidecarCheckpointRejection",
        "SidecarCheckpointConflict",
        "SidecarOccurrenceCorruption",
        "SidecarCheckpointCorruption",
        "SidecarStoreError",
    ):
        assert error_name in package.__all__
    assert "DailyReviewSidecarRepository" not in package.__all__
