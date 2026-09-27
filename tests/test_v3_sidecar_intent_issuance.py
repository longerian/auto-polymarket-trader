"""Hermetic V3-04V3b1 one-step sidecar next-intent issuance tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the application issuance
service against the real V3-04V1 repository and V3-04V3a projector:
the full prefix/parent-status matrix, the exact ownership/attempt/
lease/deadline fences, deterministic TOCTOU hooks between projection
and append, genuine two-connection threaded races, commit-uncertainty
resolution, corruption fail-closed behavior, the domain-separated
deterministic key derivation, the strict request/result contracts, and
the closed source/import surface. No Agent, backend, network,
filesystem-under-test, runtime, V2, or production surface is touched.
"""

import ast
import contextlib
import dataclasses
import sqlite3
import threading
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

import trader.application.sidecar_intent_issuance as issuance_module
from trader.application import (
    SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_INTENT_OPERATION_KEY_PREFIX,
    SIDECAR_INTENT_OPERATION_KEY_SCHEMA,
    IssueSidecarNextIntentRequest,
    SidecarIntentIssuanceDisposition,
    SidecarIntentIssuanceResult,
    SidecarNextIntentIssuanceService,
)
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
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
    project_daily_review_sidecar_continuation,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarOccurrenceCorruption,
    SidecarStoreError,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
DEADLINE = NOW + timedelta(hours=4)
CLAIMED_AT = NOW + timedelta(minutes=6)
LEASE_UNTIL = NOW + timedelta(hours=1)
MID_LEASE = NOW + timedelta(minutes=30)
MICROSECOND = timedelta(microseconds=1)
SHA_A = "a" * 64
SHA_B = "b" * 64
OWNER_A = ("worker-a", "token-a")
OWNER_B = ("worker-b", "token-b")
ERROR = ErrorClassification(
    error_class=ErrorClass.DETERMINISTIC, error_scope=ErrorScope.OCCURRENCE
)
DEADLINE_ERROR = ErrorClassification(
    error_class=ErrorClass.DEADLINE_EXPIRED, error_scope=ErrorScope.OCCURRENCE
)


# -- isolated store / occurrence fixtures -----------------------------------


def _open(tmp_path, name: str = "issuance.db") -> CandidateStore:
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


def _apply(store: CandidateStore, job_id: str, transition: JobTransition) -> None:
    store.job_repository().apply_transition(job_id, transition)


def _running_owner(
    store: CandidateStore,
    job_id: str = "job-dr-1",
    owner: tuple[str, str] = OWNER_A,
) -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key="claim-1",
            expected_attempt_count=0,
            occurred_at=CLAIMED_AT,
            lease_owner=owner[0],
            claim_token=owner[1],
            lease_until=LEASE_UNTIL,
        ),
    )
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-1",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=owner[1],
        ),
    )


def _reclaim_owner(
    store: CandidateStore,
    owner: tuple[str, str],
    job_id: str = "job-dr-1",
) -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key="reclaim-1",
            expected_attempt_count=1,
            occurred_at=LEASE_UNTIL,
            lease_owner=owner[0],
            claim_token=owner[1],
            lease_until=DEADLINE - timedelta(minutes=30),
        ),
    )
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-2",
            expected_attempt_count=2,
            occurred_at=LEASE_UNTIL,
            claim_token=owner[1],
        ),
    )


def _requeue(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.REQUEUE,
            idempotency_key="requeue-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        ),
    )


def _claim_again(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key="claim-2",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            lease_owner=OWNER_B[0],
            claim_token=OWNER_B[1],
            lease_until=DEADLINE - timedelta(minutes=30),
        ),
    )


def _fail(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.FAIL,
            idempotency_key="fail-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
            error_classification=ERROR,
        ),
    )


def _complete(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.COMPLETE,
            idempotency_key="complete-1",
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
            output_ref="runs/run-1/outputs.json",
            output_hash=SHA_B,
        ),
    )


def _expire(store: CandidateStore, job_id: str = "job-dr-1") -> None:
    _apply(
        store,
        job_id,
        JobTransition(
            kind=JobTransitionKind.EXPIRE,
            idempotency_key="expire-1",
            expected_attempt_count=1,
            occurred_at=DEADLINE,
            error_classification=DEADLINE_ERROR,
        ),
    )


_STATUS_SETUPS = {
    "running": lambda store: None,
    "scheduled": _requeue,
    "claimed": lambda store: (_requeue(store), _claim_again(store)),
    "completed": _complete,
    "failed": _fail,
    "expired": _expire,
}


def _evidence(step: str) -> tuple[SidecarEvidenceRef, ...]:
    return (SidecarEvidenceRef(ref=f"evidence://{step}", sha256=SHA_B),)


def _repo_command(
    phase: SidecarPhase,
    kind: SidecarCheckpointKind,
    *,
    key: str,
    operation: str,
    predecessor: str | None,
    occurrence_id: str = "occ-dr-1",
    evidence_step: str,
) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=occurrence_id,
        phase=phase,
        kind=kind,
        idempotency_key=key,
        operation_key=operation,
        expected_attempt_count=1,
        occurred_at=CLAIMED_AT,
        claim_token=OWNER_A[1],
        predecessor_checkpoint_id=predecessor,
        evidence=_evidence(evidence_step),
    )


def _append_fixture_chain(store: CandidateStore, count: int) -> None:
    """Append the first ``count`` boundaries through the repository itself.

    Test-only chain fixtures: hand-rolled keys unrelated to the
    service's derivation, exactly like the V3-04V1 repository tests.
    """

    sidecar = store.sidecar_repository()
    predecessor = None
    for index, (phase, kind) in enumerate(
        SIDECAR_CHECKPOINT_SEQUENCE[:count], start=1
    ):
        record = sidecar.append_checkpoint(
            _repo_command(
                phase,
                kind,
                key=f"fx-k-{index}",
                operation=f"fx-op-{phase.value}",
                predecessor=predecessor,
                evidence_step=f"fx-step-{index}",
            )
        )
        predecessor = record.checkpoint_id


@contextlib.contextmanager
def _occurrence(
    tmp_path,
    name: str,
    *,
    chain: int = 0,
    status: str = "running",
    job_id: str = "job-dr-1",
    occurrence_id: str = "occ-dr-1",
    owner: tuple[str, str] = OWNER_A,
):
    """One isolated occurrence fixture at an exact chain prefix and
    parent status.

    ``status="scheduled-at-zero"`` is the only shape built without a
    running owner (an empty prefix on the still-scheduled parent);
    every other status is reached from the running owner through the
    real job transition kernel.
    """

    store = _open(tmp_path, name)
    try:
        job = _sidecar_job(job_id=job_id, occurrence_id=occurrence_id)
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        if status == "scheduled-at-zero":
            assert chain == 0
        else:
            _running_owner(store, job_id, owner)
            _append_fixture_chain(store, chain)
            _STATUS_SETUPS[status](store)
        yield store
    finally:
        store.close()


_UNSET_TOKEN = object()


def _request(
    *,
    occurrence_id: str = "occ-dr-1",
    attempt: int = 1,
    owner: tuple[str, str] = OWNER_A,
    claim_token: object = _UNSET_TOKEN,
    occurred_at: datetime = CLAIMED_AT,
    evidence: tuple[SidecarEvidenceRef, ...] | None = None,
) -> IssueSidecarNextIntentRequest:
    """Build one request; ``claim_token`` overrides ``owner[1]`` verbatim.

    The explicit sentinel keeps ``claim_token=None`` (and every other
    malformed value) reaching the strict constructor unchanged.
    """

    return IssueSidecarNextIntentRequest(
        occurrence_id=occurrence_id,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
        claim_token=(
            owner[1] if claim_token is _UNSET_TOKEN else claim_token
        ),
        evidence=(
            _evidence("service-intent") if evidence is None else evidence
        ),
    )


class _HookPort:
    """Test-only port wrapper delegating to the real repository.

    Counts every port call, captures the exact commands submitted to
    the one append operation, and runs one optional deterministic hook
    immediately before the delegated append — the projection/append
    TOCTOU seam.
    """

    def __init__(self, repository, before_append=None) -> None:
        self._repository = repository
        self._before_append = before_append
        self.get_calls = 0
        self.append_calls = 0
        self.commands: list[SidecarCheckpointCommand] = []

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        self.get_calls += 1
        return self._repository.get(occurrence_id)

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ):
        self.append_calls += 1
        self.commands.append(command)
        if self._before_append is not None:
            self._before_append()
        return self._repository.append_checkpoint(command)


class _UncertainCommitPort(_HookPort):
    """Delegates the append — it commits — then reports an unknown outcome."""

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ):
        self.append_calls += 1
        self.commands.append(command)
        self._repository.append_checkpoint(command)
        raise SidecarStoreError("injected unknown commit outcome")


class _FailingAppendPort(_HookPort):
    """Fails the append before any write with an unknown-outcome error."""

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ):
        self.append_calls += 1
        self.commands.append(command)
        raise SidecarStoreError("injected pre-commit failure")


class _UncertainCommitThenRivalRowPort(_HookPort):
    """Delegates the append — it commits — then reports an unknown
    outcome; before the service's one resolution read, a rival
    connection appends the following ``COMPLETED`` checkpoint on top of
    the committed intent.
    """

    def __init__(self, repository, tmp_path, name: str) -> None:
        super().__init__(repository)
        self._tmp_path = tmp_path
        self._name = name

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ):
        self.append_calls += 1
        self.commands.append(command)
        self._repository.append_checkpoint(command)
        raise SidecarStoreError("injected unknown commit outcome")

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        if self.get_calls == 1:
            rival = _open(self._tmp_path, self._name)
            try:
                repo = rival.sidecar_repository()
                chain = repo.get(occurrence_id).checkpoints
                phase = SIDECAR_CHECKPOINT_SEQUENCE[len(chain)][0]
                repo.append_checkpoint(
                    _repo_command(
                        phase,
                        SidecarCheckpointKind.COMPLETED,
                        key="rival-completed-key",
                        operation=chain[-1].operation_key,
                        predecessor=chain[-1].checkpoint_id,
                        evidence_step="rival-completed",
                    )
                )
            finally:
                rival.close()
        self.get_calls += 1
        return self._repository.get(occurrence_id)


def _checkpoint_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT sequence, phase, kind, idempotency_key, "
                "operation_key FROM daily_review_sidecar_checkpoints "
                "ORDER BY sequence"
            )
        ]
    finally:
        conn.close()


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _is_hex_key(value: str, prefix: str) -> bool:
    return (
        type(value) is str
        and value.startswith(prefix)
        and len(value) == len(prefix) + 64
        and all(char in "0123456789abcdef" for char in value[len(prefix) :])
    )


# -- request contract -------------------------------------------------------


def test_request_contract_is_frozen_bounded_and_secret_safe():
    request = _request()
    assert request.occurrence_id == "occ-dr-1"
    assert request.expected_attempt_count == 1
    assert request.occurred_at == CLAIMED_AT
    assert request.claim_token == OWNER_A[1]
    assert request.evidence == _evidence("service-intent")
    rendered = repr(request)
    assert "occ-dr-1" in rendered
    assert OWNER_A[1] not in rendered
    names = [field.name for field in dataclasses.fields(request)]
    assert names == [
        "occurrence_id",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
        "evidence",
    ]
    claim_field = next(
        field for field in dataclasses.fields(request) if field.name == "claim_token"
    )
    assert claim_field.repr is False
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        request.occurrence_id = "other"


class _StrSub(str):
    pass


class _IntSub(int):
    pass


class _DateTimeSub(datetime):
    pass


class _EvidenceSub(SidecarEvidenceRef):
    pass


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"occurrence_id": _StrSub("occ-dr-1")}, "bounded non-empty text"),
        ({"occurrence_id": ""}, "bounded non-empty text"),
        ({"occurrence_id": "   "}, "bounded non-empty text"),
        ({"occurrence_id": "x" * 257}, "bounded non-empty text"),
        ({"occurrence_id": 123}, "bounded non-empty text"),
        ({"attempt": True}, "positive integer"),
        ({"attempt": 0}, "positive integer"),
        ({"attempt": -1}, "positive integer"),
        ({"attempt": _IntSub(1)}, "positive integer"),
        ({"attempt": 1.0}, "positive integer"),
        ({"occurred_at": datetime(2026, 9, 24, 12, 6)}, "UTC-aware datetime"),
        (
            {"occurred_at": CLAIMED_AT.astimezone(UTC)},
            None,
        ),  # control: real UTC passes
        ({"claim_token": ""}, "bounded non-empty text"),
        ({"claim_token": _StrSub("token-a")}, "bounded non-empty text"),
        ({"claim_token": None}, "bounded non-empty text"),
        ({"evidence": []}, "non-empty tuple"),
        ({"evidence": ()}, "non-empty tuple"),
        ({"evidence": ["not-a-tuple"]}, "non-empty tuple"),
        ({"evidence": (_StrSub("x"),)}, "SidecarEvidenceRef values"),
        (
            {
                "evidence": (
                    SidecarEvidenceRef(ref="evidence://a", sha256=SHA_B),
                    SidecarEvidenceRef(ref="evidence://a", sha256=SHA_B),
                )
            },
            "refs must not repeat",
        ),
        (
            {"evidence": (SidecarEvidenceRef(ref="evidence://x", sha256=SHA_B), 7)},
            "SidecarEvidenceRef values",
        ),
    ],
)
def test_request_rejects_malformed_inputs_with_fixed_text(kwargs, message):
    if message is None:
        _request(**kwargs)
        return
    with pytest.raises(ValueError, match=message) as excinfo:
        _request(**kwargs)
    assert excinfo.value.__cause__ is None


def test_request_rejects_datetime_subclass_and_non_utc_zone():
    with pytest.raises(ValueError, match="UTC-aware datetime"):
        _request(occurred_at=_DateTimeSub(2026, 9, 24, 12, 6, tzinfo=UTC))
    shanghai = datetime(
        2026, 9, 24, 20, 6, tzinfo=timezone(timedelta(hours=8))
    )
    with pytest.raises(ValueError, match="UTC-aware datetime"):
        _request(occurred_at=shanghai)
    with pytest.raises(ValueError, match="UTC-aware datetime"):
        _request(occurred_at=CLAIMED_AT.astimezone(shanghai.tzinfo))


def test_request_rejects_evidence_item_subclass():
    item = _EvidenceSub(ref="evidence://x", sha256=SHA_B)
    with pytest.raises(
        ValueError, match="evidence items must be SidecarEvidenceRef values"
    ):
        _request(evidence=(item,))


def test_service_requires_exact_request_type_and_port_surface(tmp_path):
    with _occurrence(tmp_path, "surface.db") as store:
        repository = store.sidecar_repository()
        with pytest.raises(TypeError):
            SidecarNextIntentIssuanceService(object())
        with pytest.raises(TypeError):
            SidecarNextIntentIssuanceService(None)
        service = SidecarNextIntentIssuanceService(repository)
        with pytest.raises(TypeError):
            service.issue_next_intent({"occurrence_id": "occ-dr-1"})

        class _RequestSub(IssueSidecarNextIntentRequest):
            pass

        base = _request()
        with pytest.raises(TypeError):
            service.issue_next_intent(
                _RequestSub(
                    occurrence_id=base.occurrence_id,
                    expected_attempt_count=base.expected_attempt_count,
                    occurred_at=base.occurred_at,
                    claim_token=base.claim_token,
                    evidence=base.evidence,
                )
            )


# -- zero-write matrix ------------------------------------------------------


@pytest.mark.parametrize("prefix", [1, 3, 5, 7])
@pytest.mark.parametrize("status", list(_STATUS_SETUPS))
def test_intent_only_prefixes_reconcile_for_every_parent_status(
    tmp_path, prefix, status
):
    name = f"odd-{prefix}-{status}.db"
    with _occurrence(tmp_path, name, chain=prefix, status=status) as store:
        port = _HookPort(store.sidecar_repository())
        service = SidecarNextIntentIssuanceService(port)
        result = service.issue_next_intent(_request())
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
        )
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == prefix
        assert result.projection.parent_status is JobStatus(status)
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == prefix


@pytest.mark.parametrize("status", list(_STATUS_SETUPS))
def test_prefix8_reports_chain_complete_for_every_parent_status(
    tmp_path, status
):
    name = f"complete-{status}.db"
    with _occurrence(tmp_path, name, chain=8, status=status) as store:
        port = _HookPort(store.sidecar_repository())
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert result.disposition is SidecarIntentIssuanceDisposition.CHAIN_COMPLETE
        assert result.checkpoint is None
        assert result.projection.checkpoint_count == 8
        assert result.projection.parent_status is JobStatus(status)
        assert port.get_calls == 1
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == 8


@pytest.mark.parametrize("prefix", [0, 2, 4, 6])
@pytest.mark.parametrize("status", ["scheduled", "claimed"])
def test_even_prefix_without_running_ownership_requires_ownership(
    tmp_path, prefix, status
):
    name = f"ownership-{prefix}-{status}.db"
    with _occurrence(tmp_path, name, chain=prefix, status=status) as store:
        port = _HookPort(store.sidecar_repository())
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.RUNNING_OWNERSHIP_REQUIRED
        )
        assert result.checkpoint is None
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == prefix


@pytest.mark.parametrize("prefix", [0, 2, 4, 6])
@pytest.mark.parametrize("status", ["completed", "failed", "expired"])
def test_even_prefix_with_terminal_parent_fails_closed(tmp_path, prefix, status):
    name = f"terminal-{prefix}-{status}.db"
    with _occurrence(tmp_path, name, chain=prefix, status=status) as store:
        port = _HookPort(store.sidecar_repository())
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.TERMINAL_INCOMPLETE
        )
        assert result.checkpoint is None
        assert port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == prefix


# -- happy path -------------------------------------------------------------


@pytest.mark.parametrize("prefix", [0, 2, 4, 6])
def test_even_prefixes_append_exactly_one_intent(tmp_path, prefix):
    name = f"append-{prefix}.db"
    with _occurrence(tmp_path, name, chain=prefix) as store:
        repository = store.sidecar_repository()
        port = _HookPort(repository)
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[prefix]
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED
        assert result.projection.checkpoint_count == prefix
        record = result.checkpoint
        assert record is not None
        assert record.sequence == prefix + 1
        assert record.phase is phase
        assert record.kind is SidecarCheckpointKind.INTENT
        assert kind is SidecarCheckpointKind.INTENT
        assert record.occurrence_id == "occ-dr-1"
        assert record.authorized_attempt_count == 1
        assert record.occurred_at == CLAIMED_AT
        assert record.evidence == _evidence("service-intent")
        if prefix == 0:
            assert record.predecessor_checkpoint_id is None
            assert record.predecessor_fingerprint is None
        else:
            head = repository.get("occ-dr-1").checkpoints[prefix - 1]
            assert record.predecessor_checkpoint_id == head.checkpoint_id
            assert record.predecessor_fingerprint == head.semantic_fingerprint
        assert port.append_calls == 1
        rows = _checkpoint_rows(tmp_path / name)
        assert len(rows) == prefix + 1
        assert rows[-1] == (
            prefix + 1,
            phase.value,
            "intent",
            record.idempotency_key,
            record.operation_key,
        )

        # A repeated identical call never duplicates the intent.
        second_port = _HookPort(repository)
        second = SidecarNextIntentIssuanceService(second_port).issue_next_intent(
            _request()
        )
        assert (
            second.disposition
            is SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
        )
        assert second.checkpoint is None
        assert second.projection.checkpoint_count == prefix + 1
        assert second_port.append_calls == 0
        assert len(_checkpoint_rows(tmp_path / name)) == prefix + 1


def test_real_repository_satisfies_the_port_surface(tmp_path):
    with _occurrence(tmp_path, "protocol.db") as store:
        repository = store.sidecar_repository()
        assert callable(repository.get)
        assert callable(repository.append_checkpoint)
        result = SidecarNextIntentIssuanceService(repository).issue_next_intent(
            _request()
        )
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED


# -- ownership and time fences ----------------------------------------------


def test_stale_owner_after_reclaim_reports_fence_without_retry(tmp_path):
    name = "reclaim-fence.db"
    with _occurrence(tmp_path, name) as store:
        _reclaim_owner(store, OWNER_B)
        port = _HookPort(store.sidecar_repository())
        service = SidecarNextIntentIssuanceService(port)
        stale = service.issue_next_intent(
            _request(attempt=1, owner=OWNER_A, occurred_at=LEASE_UNTIL + MICROSECOND)
        )
        assert (
            stale.disposition
            is SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        )
        assert stale.checkpoint is None
        assert stale.projection.checkpoint_count == 0
        assert stale.projection.parent_status is JobStatus.RUNNING
        wrong_token = service.issue_next_intent(
            _request(attempt=2, owner=OWNER_A, occurred_at=LEASE_UNTIL + MICROSECOND)
        )
        assert (
            wrong_token.disposition
            is SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        )
        assert port.append_calls == 2
        assert port.get_calls == 4
        assert _checkpoint_rows(tmp_path / name) == []
        # The new authorized owner still appends: the fence is exact,
        # not weakened and not over-broad.
        fresh = service.issue_next_intent(
            _request(
                attempt=2, owner=OWNER_B, occurred_at=LEASE_UNTIL + MICROSECOND
            )
        )
        assert fresh.disposition is SidecarIntentIssuanceDisposition.APPENDED
        assert fresh.checkpoint.authorized_attempt_count == 2


@pytest.mark.parametrize(
    "occurred_at",
    [
        SCHEDULED_AT - MICROSECOND,
        LEASE_UNTIL,
        DEADLINE,
        DEADLINE + MICROSECOND,
    ],
)
def test_time_fences_reject_outside_the_exact_window(tmp_path, occurred_at):
    name = f"fence-{occurred_at.isoformat()}.db".replace(":", "")
    with _occurrence(tmp_path, name) as store:
        port = _HookPort(store.sidecar_repository())
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request(occurred_at=occurred_at)
        )
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        )
        assert result.checkpoint is None
        assert port.append_calls == 1
        assert _checkpoint_rows(tmp_path / name) == []


# -- TOCTOU hooks between projection and append -----------------------------


def test_foreign_intent_between_projection_and_append_reconciles(tmp_path):
    name = "toctou-foreign.db"
    with _occurrence(tmp_path, name) as store:
        rival = _open(tmp_path, name)

        def land_foreign_intent() -> None:
            rival.sidecar_repository().append_checkpoint(
                _repo_command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="foreign-key",
                    operation="foreign-op",
                    predecessor=None,
                    evidence_step="foreign",
                )
            )

        try:
            port = _HookPort(
                store.sidecar_repository(), before_append=land_foreign_intent
            )
            result = SidecarNextIntentIssuanceService(port).issue_next_intent(
                _request()
            )
            assert (
                result.disposition
                is SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
            )
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 1
            assert port.append_calls == 1
            assert port.get_calls == 2
            rows = _checkpoint_rows(tmp_path / name)
            assert len(rows) == 1
            assert rows[0][3] == "foreign-key"
        finally:
            rival.close()


def test_chain_advances_two_between_projection_and_append(tmp_path):
    name = "toctou-advance.db"
    with _occurrence(tmp_path, name) as store:
        rival = _open(tmp_path, name)

        def advance_chain() -> None:
            repo = rival.sidecar_repository()
            first = repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="rival-k-1",
                    operation="rival-op-prepare",
                    predecessor=None,
                    evidence_step="rival-1",
                )
            )
            repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="rival-k-2",
                    operation="rival-op-prepare",
                    predecessor=first.checkpoint_id,
                    evidence_step="rival-2",
                )
            )

        try:
            port = _HookPort(
                store.sidecar_repository(), before_append=advance_chain
            )
            result = SidecarNextIntentIssuanceService(port).issue_next_intent(
                _request()
            )
            assert (
                result.disposition
                is SidecarIntentIssuanceDisposition.CURRENT_STATE_CHANGED
            )
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 2
            assert result.projection.parent_status is JobStatus.RUNNING
            assert port.append_calls == 1
            assert len(_checkpoint_rows(tmp_path / name)) == 2
        finally:
            rival.close()


def test_parent_fails_between_projection_and_append(tmp_path):
    name = "toctou-fail.db"
    with _occurrence(tmp_path, name) as store:
        port = _HookPort(
            store.sidecar_repository(), before_append=lambda: _fail(store)
        )
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.TERMINAL_INCOMPLETE
        )
        assert result.projection.parent_status is JobStatus.FAILED
        assert result.checkpoint is None
        assert port.append_calls == 1
        assert _checkpoint_rows(tmp_path / name) == []


def test_parent_reclaimed_between_projection_and_append(tmp_path):
    name = "toctou-reclaim.db"
    with _occurrence(tmp_path, name) as store:
        port = _HookPort(
            store.sidecar_repository(),
            before_append=lambda: _reclaim_owner(store, OWNER_B),
        )
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        )
        assert result.projection.checkpoint_count == 0
        assert result.projection.parent_status is JobStatus.RUNNING
        assert _checkpoint_rows(tmp_path / name) == []


# -- unknown commit outcome resolution --------------------------------------


def test_unknown_commit_outcome_resolves_to_the_proven_record(tmp_path):
    name = "uncertain-commit.db"
    with _occurrence(tmp_path, name) as store:
        repository = store.sidecar_repository()
        port = _UncertainCommitPort(repository)
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED
        committed = repository.get("occ-dr-1").checkpoints[-1]
        assert result.checkpoint == committed
        assert result.checkpoint.checkpoint_id == committed.checkpoint_id
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == 1


def test_unknown_outcome_without_commit_reports_the_fence(tmp_path):
    name = "uncertain-noop.db"
    with _occurrence(tmp_path, name) as store:
        port = _FailingAppendPort(store.sidecar_repository())
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        assert (
            result.disposition
            is SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        )
        assert result.checkpoint is None
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert _checkpoint_rows(tmp_path / name) == []


@pytest.mark.parametrize("prefix", [0, 2, 4, 6])
def test_uncertain_commit_then_later_row_resolves_to_exact_intent(
    tmp_path, prefix
):
    name = f"uncertain-then-later-{prefix}.db"
    with _occurrence(tmp_path, name, chain=prefix) as store:
        repository = store.sidecar_repository()
        port = _UncertainCommitThenRivalRowPort(repository, tmp_path, name)
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request()
        )
        # The committed intent is proven at the exact slot the original
        # projection selected, even though a later owner's COMPLETED row
        # advanced the chain head before the resolution read.
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED
        committed = repository.get("occ-dr-1").checkpoints[prefix]
        assert result.checkpoint == committed
        assert result.checkpoint.sequence == prefix + 1
        assert result.projection.checkpoint_count == prefix
        head = repository.get("occ-dr-1").checkpoints[-1]
        assert head.kind is SidecarCheckpointKind.COMPLETED
        assert head is not result.checkpoint
        assert port.append_calls == 1
        assert port.get_calls == 2
        assert len(_checkpoint_rows(tmp_path / name)) == prefix + 2


def test_foreign_intent_then_later_row_is_not_the_service_commit(tmp_path):
    name = "foreign-then-later.db"
    with _occurrence(tmp_path, name) as store:
        rival = _open(tmp_path, name)

        def land_foreign_intent_then_completion() -> None:
            repo = rival.sidecar_repository()
            # Same phase, kind, evidence, attempt, token, and occurrence
            # time as the service's minted command — only the identity
            # keys are foreign.
            foreign = repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.INTENT,
                    key="foreign-key",
                    operation="foreign-op",
                    predecessor=None,
                    evidence_step="service-intent",
                )
            )
            repo.append_checkpoint(
                _repo_command(
                    SidecarPhase.PREPARE,
                    SidecarCheckpointKind.COMPLETED,
                    key="foreign-completed-key",
                    operation="foreign-op",
                    predecessor=foreign.checkpoint_id,
                    evidence_step="service-intent",
                )
            )

        try:
            port = _HookPort(
                store.sidecar_repository(),
                before_append=land_foreign_intent_then_completion,
            )
            result = SidecarNextIntentIssuanceService(port).issue_next_intent(
                _request()
            )
            assert (
                result.disposition
                is SidecarIntentIssuanceDisposition.CURRENT_STATE_CHANGED
            )
            assert result.checkpoint is None
            assert result.projection.checkpoint_count == 2
            assert port.append_calls == 1
            assert port.get_calls == 2
            rows = _checkpoint_rows(tmp_path / name)
            assert len(rows) == 2
            assert rows[0][3] == "foreign-key"
        finally:
            rival.close()


# -- genuine two-connection races -------------------------------------------


def _race(tmp_path, name, requests):
    barrier = threading.Barrier(len(requests))
    outcomes: dict[int, object] = {}
    errors: dict[int, BaseException] = {}

    def run(index: int, request: IssueSidecarNextIntentRequest) -> None:
        store = _open(tmp_path, name)
        try:
            repository = store.sidecar_repository()

            def wait_then_append() -> None:
                barrier.wait(timeout=30)

            port = _HookPort(repository, before_append=wait_then_append)
            outcomes[index] = SidecarNextIntentIssuanceService(
                port
            ).issue_next_intent(request)
        except BaseException as error:  # noqa: BLE001 - test capture
            errors[index] = error
        finally:
            store.close()

    threads = [
        threading.Thread(target=run, args=(index, request))
        for index, request in enumerate(requests)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return outcomes, errors


def test_same_intent_race_commits_exactly_one_row(tmp_path):
    name = "race-same.db"
    with _occurrence(tmp_path, name) as store:
        store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [
                _request(evidence=_evidence("shared")),
                _request(evidence=_evidence("shared")),
            ],
        )
    assert errors == {}
    assert len(outcomes) == 2
    appended = [
        result
        for result in outcomes.values()
        if result.disposition
        is SidecarIntentIssuanceDisposition.APPENDED
    ]
    assert len(appended) == 2, [getattr(o, "disposition", o) for o in outcomes.values()]
    checkpoint_ids = {result.checkpoint.checkpoint_id for result in appended}
    assert len(checkpoint_ids) == 1
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 1


def test_distinct_evidence_race_keeps_exactly_one_winner(tmp_path):
    name = "race-distinct.db"
    with _occurrence(tmp_path, name) as store:
        store.close()
        outcomes, errors = _race(
            tmp_path,
            name,
            [
                _request(evidence=_evidence("worker-a")),
                _request(evidence=_evidence("worker-b")),
            ],
        )
    assert errors == {}
    appended = [
        result
        for result in outcomes.values()
        if result.disposition is SidecarIntentIssuanceDisposition.APPENDED
    ]
    assert len(appended) == 1
    losers = [
        result.disposition
        for result in outcomes.values()
        if result is not appended[0]
    ]
    assert losers in (
        [SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED],
        [SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED],
    )
    rows = _checkpoint_rows(tmp_path / name)
    assert len(rows) == 1
    assert appended[0].checkpoint.evidence in (
        _evidence("worker-a"),
        _evidence("worker-b"),
    )


# -- corruption and absence -------------------------------------------------


def test_corrupt_chain_fails_closed_on_read_and_during_append(tmp_path):
    name = "corrupt.db"
    with _occurrence(tmp_path, name, chain=2) as store:
        store.close()
        _mutate(
            tmp_path / name,
            "UPDATE daily_review_sidecar_checkpoints SET semantic_fingerprint = "
            "'" + "c" * 64 + "' WHERE sequence = 1",
        )
        clean = _open(tmp_path, name)
        try:
            port = _HookPort(clean.sidecar_repository())
            with pytest.raises(SidecarCheckpointCorruption) as excinfo:
                SidecarNextIntentIssuanceService(port).issue_next_intent(_request())
            assert "corrupt rows are never normalized or repaired" in str(
                excinfo.value
            )
            assert port.append_calls == 0
        finally:
            clean.close()


def test_corruption_during_append_propagates_without_resolution(tmp_path):
    name = "corrupt-append.db"
    with _occurrence(tmp_path, name) as store:
        path = tmp_path / name

        def corrupt_before_append() -> None:
            _mutate(
                path,
                "UPDATE daily_review_sidecar_occurrences SET "
                "parent_job_fingerprint = '" + "d" * 64 + "'",
            )

        port = _HookPort(
            store.sidecar_repository(), before_append=corrupt_before_append
        )
        # The registration row was mutated behind the repository's
        # back; the strict append decodes typed corruption, which the
        # service propagates — no resolution read, no second append,
        # and no mutated value or secret is ever rendered.
        with pytest.raises(SidecarOccurrenceCorruption) as excinfo:
            SidecarNextIntentIssuanceService(port).issue_next_intent(_request())
        assert port.append_calls == 1
        assert port.get_calls == 1
        rendered = str(excinfo.value)
        assert "d" * 64 not in rendered
        assert "token-a" not in rendered


def test_absent_occurrence_fails_closed(tmp_path):
    name = "absent.db"
    with _occurrence(tmp_path, name) as store:
        port = _HookPort(store.sidecar_repository())
        with pytest.raises(SidecarCheckpointRejection, match="not registered") as exc:
            SidecarNextIntentIssuanceService(port).issue_next_intent(
                _request(occurrence_id="occ-missing")
            )
        assert exc.value.__cause__ is None
        assert port.append_calls == 0


def test_no_secret_or_evidence_text_is_ever_rendered(tmp_path):
    name = "secrets.db"
    secret_token = "secret-token-xyz-9f"
    secret_ref = "evidence://secret-ref-xyz-9f"
    evidence = (SidecarEvidenceRef(ref=secret_ref, sha256=SHA_B),)
    secret_owner = ("worker", secret_token)
    with _occurrence(tmp_path, name, owner=secret_owner) as store:
        port = _HookPort(store.sidecar_repository())
        service = SidecarNextIntentIssuanceService(port)
        request = _request(owner=secret_owner, evidence=evidence)
        assert secret_token not in repr(request)
        result = service.issue_next_intent(request)
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED
        for rendered in (
            repr(result),
            str(result),
            repr(port.commands[0]),
            str(port.commands[0]),
        ):
            assert secret_token not in rendered
        # The opaque evidence ref is a public identifier the existing
        # checkpoint record contract already renders; it must never
        # leak into the derived keys, which are pure hex digests.
        for key in (
            result.checkpoint.idempotency_key,
            result.checkpoint.operation_key,
        ):
            assert secret_token not in key
            assert secret_ref not in key


# -- key derivation ---------------------------------------------------------


def test_keys_are_deterministic_prefixed_and_domain_separated(tmp_path):
    with _occurrence(tmp_path, "keys.db") as store:
        port = _FailingAppendPort(store.sidecar_repository())
        service = SidecarNextIntentIssuanceService(port)
        service.issue_next_intent(_request())
        service.issue_next_intent(_request())
        first, second = port.commands
        assert first.idempotency_key == second.idempotency_key
        assert first.operation_key == second.operation_key
        assert first.idempotency_key != first.operation_key
        assert _is_hex_key(
            first.idempotency_key, SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX
        )
        assert _is_hex_key(
            first.operation_key, SIDECAR_INTENT_OPERATION_KEY_PREFIX
        )
        assert SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA != (
            SIDECAR_INTENT_OPERATION_KEY_SCHEMA
        )


def test_keys_stay_stable_across_reclaim_while_command_carries_new_facts(
    tmp_path,
):
    with _occurrence(tmp_path, "reclaim-keys.db") as store:
        capture = _FailingAppendPort(store.sidecar_repository())
        SidecarNextIntentIssuanceService(capture).issue_next_intent(
            _request(owner=OWNER_A, occurred_at=CLAIMED_AT)
        )
        original = capture.commands[0]
        _reclaim_owner(store, OWNER_B)
        port = _HookPort(store.sidecar_repository())
        result = SidecarNextIntentIssuanceService(port).issue_next_intent(
            _request(
                attempt=2,
                owner=OWNER_B,
                occurred_at=LEASE_UNTIL + MICROSECOND,
            )
        )
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED
        command = port.commands[0]
        assert command.idempotency_key == original.idempotency_key
        assert command.operation_key == original.operation_key
        assert command.expected_attempt_count == 2
        assert command.claim_token == OWNER_B[1]
        assert command.occurred_at == LEASE_UNTIL + MICROSECOND
        assert result.checkpoint.authorized_attempt_count == 2


def test_keys_are_distinct_across_occurrences_phases_and_evidence(tmp_path):
    with _occurrence(tmp_path, "distinct.db") as store:
        second_job = _sidecar_job(job_id="job-dr-2", occurrence_id="occ-dr-2")
        store.job_repository().create(second_job)
        store.sidecar_repository().register(second_job)
        _running_owner(store, "job-dr-2")

        keys = {}

        def capture_for(occurrence_id: str, evidence) -> None:
            port = _FailingAppendPort(store.sidecar_repository())
            SidecarNextIntentIssuanceService(port).issue_next_intent(
                _request(occurrence_id=occurrence_id, evidence=evidence)
            )
            command = port.commands[0]
            keys[command.idempotency_key] = occurrence_id
            keys[command.operation_key] = occurrence_id

        capture_for("occ-dr-1", _evidence("shared"))
        capture_for("occ-dr-2", _evidence("shared"))
        capture_for("occ-dr-1", _evidence("different"))
        _append_fixture_chain(store, 2)
        capture_for("occ-dr-1", _evidence("shared"))
        assert len(keys) == 8


# -- result construction matrix ---------------------------------------------


def _projection_for(store, occurrence_id="occ-dr-1"):
    return project_daily_review_sidecar_continuation(
        store.sidecar_repository().get(occurrence_id)
    )


def test_result_direct_construction_matrix(tmp_path):
    with _occurrence(tmp_path, "matrix.db") as store:
        repository = store.sidecar_repository()
        running_prefix0 = _projection_for(store)
        appended = SidecarNextIntentIssuanceService(
            repository
        ).issue_next_intent(_request())
        assert appended.disposition is SidecarIntentIssuanceDisposition.APPENDED
        record = appended.checkpoint

        # A valid appended pair constructs.
        assert SidecarIntentIssuanceResult(
            occurrence_id="occ-dr-1",
            disposition=SidecarIntentIssuanceDisposition.APPENDED,
            projection=running_prefix0,
            checkpoint=record,
        )

        # Forgery matrix: every mismatch rejects with fixed text.
        with pytest.raises(ValueError, match="exactly one checkpoint record"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.APPENDED,
                projection=running_prefix0,
                checkpoint=None,
            )
        after = _projection_for(store)
        assert after.checkpoint_count == 1
        with pytest.raises(ValueError, match="append-eligible"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.APPENDED,
                projection=after,
                checkpoint=record,
            )
        with pytest.raises(ValueError, match="only the appended disposition"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=(
                    SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED
                ),
                projection=after,
                checkpoint=record,
            )
        with pytest.raises(ValueError, match="intent-only"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.RECONCILIATION_REQUIRED,
                projection=running_prefix0,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="member"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition="appended",
                projection=running_prefix0,
                checkpoint=None,
            )

    with _occurrence(tmp_path, "matrix-status.db", chain=2, status="failed") as store:
        failed_even = _projection_for(store)
        assert failed_even.parent_status is JobStatus.FAILED
        assert SidecarIntentIssuanceResult(
            occurrence_id="occ-dr-1",
            disposition=SidecarIntentIssuanceDisposition.TERMINAL_INCOMPLETE,
            projection=failed_even,
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="ownership-pending"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=(
                    SidecarIntentIssuanceDisposition.RUNNING_OWNERSHIP_REQUIRED
                ),
                projection=failed_even,
                checkpoint=None,
            )
        with pytest.raises(ValueError, match="append-eligible current"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=(
                    SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
                ),
                projection=failed_even,
                checkpoint=None,
            )

    with _occurrence(tmp_path, "matrix-scheduled.db", status="scheduled-at-zero") as (
        store
    ):
        scheduled = _projection_for(store)
        assert scheduled.parent_status is JobStatus.SCHEDULED
        assert SidecarIntentIssuanceResult(
            occurrence_id="occ-dr-1",
            disposition=(
                SidecarIntentIssuanceDisposition.RUNNING_OWNERSHIP_REQUIRED
            ),
            projection=scheduled,
            checkpoint=None,
        )


def test_result_chain_complete_requires_the_complete_chain(tmp_path):
    with _occurrence(tmp_path, "matrix-8.db", chain=8) as store:
        complete = _projection_for(store)
        assert SidecarIntentIssuanceResult(
            occurrence_id="occ-dr-1",
            disposition=SidecarIntentIssuanceDisposition.CHAIN_COMPLETE,
            projection=complete,
            checkpoint=None,
        )
    with _occurrence(tmp_path, "matrix-8-failed.db", chain=8, status="failed") as (
        store
    ):
        complete_failed = _projection_for(store)
        assert SidecarIntentIssuanceResult(
            occurrence_id="occ-dr-1",
            disposition=SidecarIntentIssuanceDisposition.CHAIN_COMPLETE,
            projection=complete_failed,
            checkpoint=None,
        )
    with _occurrence(tmp_path, "matrix-7.db", chain=7) as store:
        incomplete = _projection_for(store)
        with pytest.raises(ValueError, match="complete checkpoint"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.CHAIN_COMPLETE,
                projection=incomplete,
                checkpoint=None,
            )


def test_result_rejects_foreign_boundary_records(tmp_path):
    with _occurrence(tmp_path, "foreign-record.db", chain=2) as store:
        repository = store.sidecar_repository()
        prefix2 = _projection_for(store)
        assert prefix2.checkpoint_count == 2
        result = SidecarNextIntentIssuanceService(repository).issue_next_intent(
            _request()
        )
        spawn_intent = result.checkpoint
        assert spawn_intent.sequence == 3
        # A record from an earlier boundary cannot ride an appended
        # result, and a post-append projection is not issuance-eligible.
        with pytest.raises(ValueError, match="exact next boundary"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.APPENDED,
                projection=prefix2,
                checkpoint=repository.get("occ-dr-1").checkpoints[0],
            )
        with pytest.raises(ValueError, match="append-eligible"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.APPENDED,
                projection=_projection_for(store),
                checkpoint=spawn_intent,
            )


def test_result_binds_occurrence_identity_and_rejects_cross_occurrence_forgery(
    tmp_path,
):
    with _occurrence(tmp_path, "cross-occurrence.db") as store:
        repository = store.sidecar_repository()
        second_job = _sidecar_job(job_id="job-dr-2", occurrence_id="occ-dr-2")
        store.job_repository().create(second_job)
        store.sidecar_repository().register(second_job)
        _running_owner(store, "job-dr-2")
        prefix0 = _projection_for(store)
        # The projection deliberately carries no occurrence identity, so
        # a same-boundary record from another occurrence is invisible to
        # every other construction check.
        rival = SidecarNextIntentIssuanceService(repository).issue_next_intent(
            _request(occurrence_id="occ-dr-2")
        )
        foreign_record = rival.checkpoint
        assert foreign_record.occurrence_id == "occ-dr-2"
        assert foreign_record.sequence == 1
        assert foreign_record.phase is SidecarPhase.PREPARE
        assert foreign_record.kind is SidecarCheckpointKind.INTENT

        result = SidecarNextIntentIssuanceService(repository).issue_next_intent(
            _request()
        )
        assert result.disposition is SidecarIntentIssuanceDisposition.APPENDED
        assert result.occurrence_id == "occ-dr-1"
        assert result.checkpoint.occurrence_id == "occ-dr-1"
        names = [field.name for field in dataclasses.fields(result)]
        assert names == [
            "occurrence_id",
            "disposition",
            "projection",
            "checkpoint",
        ]
        assert repr(result).startswith("SidecarIntentIssuanceResult(")
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            result.occurrence_id = "occ-dr-2"

        assert SidecarIntentIssuanceResult(
            occurrence_id="occ-dr-1",
            disposition=SidecarIntentIssuanceDisposition.APPENDED,
            projection=prefix0,
            checkpoint=result.checkpoint,
        )
        with pytest.raises(ValueError, match="exact occurrence"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-1",
                disposition=SidecarIntentIssuanceDisposition.APPENDED,
                projection=prefix0,
                checkpoint=foreign_record,
            )
        with pytest.raises(ValueError, match="exact occurrence"):
            SidecarIntentIssuanceResult(
                occurrence_id="occ-dr-2",
                disposition=SidecarIntentIssuanceDisposition.APPENDED,
                projection=prefix0,
                checkpoint=result.checkpoint,
            )
        for malformed in (
            _StrSub("occ-dr-1"),
            "",
            "   ",
            "x" * 257,
            123,
        ):
            with pytest.raises(ValueError, match="bounded non-empty text"):
                SidecarIntentIssuanceResult(
                    occurrence_id=malformed,
                    disposition=(
                        SidecarIntentIssuanceDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
                    ),
                    projection=prefix0,
                    checkpoint=None,
                )


# -- closed source and import surface ---------------------------------------


def test_module_import_surface_is_closed():
    source_path = Path(issuance_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    allowed = {
        "__future__",
        "hashlib",
        "json",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "trader.jobs",
        "trader.jobs.daily_review_sidecar",
        "trader.persistence.errors",
    }
    assert roots <= allowed, roots - allowed
    source = source_path.read_text(encoding="utf-8")
    for forbidden in ("sqlite3", "subprocess", "socket", "threading", "os.path"):
        assert forbidden not in source


def test_module_has_no_completion_loop_or_retry_constructs():
    tree = ast.parse(
        Path(issuance_module.__file__).read_text(encoding="utf-8")
    )
    append_calls = 0
    get_calls = 0
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "COMPLETED"
            assert node.attr != "GatewayOutcome"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "append_checkpoint":
                append_calls += 1
            if node.func.attr == "sleep":
                raise AssertionError("no sleep/retry construct may exist")
    assert append_calls == 1
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
        ):
            get_calls += 1
    assert get_calls == 2


def test_request_exposes_no_policy_or_capability_fields():
    names = {field.name for field in dataclasses.fields(IssueSidecarNextIntentRequest)}
    assert names == {
        "occurrence_id",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
        "evidence",
    }


def test_public_exports_are_available_from_trader_application():
    import trader.application as package

    for name in (
        "SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_INTENT_IDEMPOTENCY_KEY_SCHEMA",
        "SIDECAR_INTENT_OPERATION_KEY_PREFIX",
        "SIDECAR_INTENT_OPERATION_KEY_SCHEMA",
        "IssueSidecarNextIntentRequest",
        "SidecarIntentIssuanceDisposition",
        "SidecarIntentIssuancePort",
        "SidecarIntentIssuanceResult",
        "SidecarNextIntentIssuanceService",
    ):
        assert name in package.__all__
        assert getattr(package, name) is not None
