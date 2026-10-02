"""Focused V3-04V3c2b PREPARE persistence-application tests.

Adversarial coverage for the frozen ADR
``docs/architecture/2026-09-30-v3-04v3c2b-prepare-persistence-application-plan.md``
(section 10 matrix):

1. a genuine c2a result over a fresh exact sequence-1 occurrence
   persists through one exact C1 command call, returns the exact C1
   record, and leaves one row after close/reopen;
2. the exact ``result.accept_command`` object is passed by identity and
   no command is ever constructed or rebuilt by the service;
3. a repeated identical invocation replays the original C1 record and
   metadata with one accept call per invocation and one total row;
4. exact replay still succeeds after ownership reclaim, parent
   advancement/terminal state, and checkpoint-chain growth; the initial
   service read never shadows C1's replay-first rule;
5. two-thread/two-connection equal-result races return equal records
   and one row; conflicting genuine results produce one winner and one
   typed C1 conflict with no duplicate or partial row;
6. direct construction, subclassing, mapping/tuple/duck-type
   lookalikes, copied/wrong capability, and reflective mutation of
   every c2a result field fail through the private genuine-result
   validator before any port call;
7. an absent occurrence rejects before accept; strict occurrence
   corruption and store unavailability propagate unchanged and are
   never converted to absence or success;
8. stale attempt/token after reclaim, terminal parent, advanced
   prefix, and TOCTOU changes between the initial read and the accept
   remain exact C1 outcomes that propagate unchanged;
9. a returned wrong type, foreign manifest, changed manifest
   id/fingerprint, or same-shape forged record fails closed with
   nothing persisted or normalized;
10. failure injection before insert, at commit, during rollback, and
    under lock proves accept is called at most once, the one strict
    resolution read returns success only for the exact c2a manifest,
    absence/different record yields ``SidecarPrepareCommitUnknown``,
    and a resolution corruption/store failure propagates its own typed
    category;
11. unknown-outcome re-invocation with the same genuine semantics
    resolves by unchanged C1 replay and never writes a second row;
12. claim tokens, refs, hashes, payloads, paths, and SQLite/source
    exception text never appear in the service, exception, or fixed
    failure text; claim tokens remain unpersisted; and
13. AST/import/API guards prove the module has no concrete
    repository/store, SQLite/schema/codec, IO, Agent, runtime,
    checkpoint/proof/completion, #260/#229, delivery, Product Control,
    V2, or trading authority, and the private genuine validator is not
    publicly exported.

Everything is hermetic: exact in-memory values, recording fakes, and
explicit temporary isolated V3 stores under ``tmp_path`` only. No test
reads, moves, renames, replaces, or mutates ``data/`` or
``data/trader.db``, and no provider, credential, network, Agent
backend, subprocess, or production artifact is contacted.
"""

import ast
import dataclasses
import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.agents import AgentRole
from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
    AssembleSidecarPrepareManifestRequest,
    DailyReviewPrepareFactSet,
    PrepareBlindPacketFact,
    PrepareCandidateDisposition,
    PrepareCandidateFact,
    PrepareSourceFact,
    SidecarPrepareAssemblyRejection,
    SidecarPrepareAssemblyResult,
    SidecarPrepareCommitUnknown,
    SidecarPreparePersistenceService,
    assemble_sidecar_prepare_manifest,
)
from trader.application import sidecar_prepare_assembler as assembler_module
from trader.application import sidecar_prepare_persistence as persistence_module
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
    SidecarPrepareManifestRecord,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    PersistenceError,
    SidecarPrepareManifestConflict,
    SidecarPrepareManifestCorruption,
    SidecarPrepareManifestRejection,
    SidecarStoreError,
)

NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
SCHEDULED_AT = NOW + timedelta(minutes=5)
CLAIMED_AT = NOW + timedelta(minutes=6)
INTENT_AT = NOW + timedelta(minutes=7)
ACCEPT_AT = NOW + timedelta(minutes=8)
CUTOFF = NOW + timedelta(hours=2)
LEASE_UNTIL = NOW + timedelta(hours=1)
DEADLINE = NOW + timedelta(hours=4)
FAIL_AT = NOW + timedelta(minutes=30)

SENTINEL_TOKEN = "s3cr3t-SENTINEL-zzz"
OWNER = ("worker-a", SENTINEL_TOKEN)
OWNER_B = ("worker-b", "token-b")
CODE_REVISION = "d" * 40
OCCURRENCE_ID = "occ-dr-1"
JOB_ID = "job-dr-1"
SHA_A = "a" * 64
SHA_B = "b" * 64


def _digest(char: str, index: int) -> str:
    return (char * 63 + str(index))[:64]


def _pkt(ordinal: int, judge: str) -> str:
    """A distinct packet digest per candidate ordinal and judge."""

    return "4" * 58 + f"{ordinal:05d}" + judge


# -- durable scene builders (mirrors of the frozen C1 fixtures) --------------------


def _open(tmp_path, name: str = "prepare.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _sidecar_job(
    *,
    job_id: str = JOB_ID,
    occurrence_id: str = OCCURRENCE_ID,
    deadline: datetime = DEADLINE,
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
        deadline_at=deadline,
        attempt_count=0,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW,
    )


def _running_owner(store: CandidateStore, owner: tuple[str, str] = OWNER) -> None:
    repo = store.job_repository()
    repo.apply_transition(
        JOB_ID,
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
    repo.apply_transition(
        JOB_ID,
        JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key="start-1",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=owner[1],
        ),
    )


def _intent_command(owner: tuple[str, str] = OWNER) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=OCCURRENCE_ID,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.INTENT,
        idempotency_key="pi-1",
        operation_key="op-prepare",
        expected_attempt_count=1,
        occurred_at=INTENT_AT,
        claim_token=owner[1],
        predecessor_checkpoint_id=None,
        evidence=(SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_B),),
    )


def _completed_command(intent) -> SidecarCheckpointCommand:
    return SidecarCheckpointCommand(
        occurrence_id=intent.occurrence_id,
        phase=SidecarPhase.PREPARE,
        kind=SidecarCheckpointKind.COMPLETED,
        idempotency_key="pc-1",
        operation_key=intent.operation_key,
        expected_attempt_count=1,
        occurred_at=INTENT_AT + timedelta(minutes=1),
        claim_token=OWNER[1],
        predecessor_checkpoint_id=intent.checkpoint_id,
        evidence=(SidecarEvidenceRef(ref="evidence://prepared", sha256=SHA_B),),
    )


class _Scene:
    """One registered, running sidecar occurrence with its intent row."""

    def __init__(self, tmp_path, name: str = "prepare.db", owner=OWNER) -> None:
        self.path = tmp_path / name
        self.store = _open(tmp_path, name)
        self.job = _sidecar_job()
        self.store.job_repository().create(self.job)
        self.repository = self.store.sidecar_repository()
        self.repository.register(self.job)
        _running_owner(self.store, owner)
        self.intent = self.repository.append_checkpoint(_intent_command(owner))
        self.occurrence = self.repository.get(OCCURRENCE_ID)

    def close(self) -> None:
        self.store.close()

    def __enter__(self) -> "_Scene":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


# -- genuine c2a result builders (mirrors of the frozen c2a fixtures) --------------


def _ready_candidate(
    ordinal: int,
    candidate_id: str,
    *,
    source: str,
) -> PrepareCandidateFact:
    cutoff = CUTOFF
    return PrepareCandidateFact(
        ordinal=ordinal,
        candidate_id=candidate_id,
        source_sha256=source,
        disposition=PrepareCandidateDisposition.READY,
        decision_cutoff=cutoff,
        deadline=DEADLINE,
        blind_packets=(
            PrepareBlindPacketFact(
                role=AgentRole.DAILY_REVIEW_JUDGE_A,
                packet_sha256=_pkt(ordinal, "a"),
                decision_cutoff=cutoff,
                source_sha256=source,
            ),
            PrepareBlindPacketFact(
                role=AgentRole.DAILY_REVIEW_JUDGE_B,
                packet_sha256=_pkt(ordinal, "b"),
                decision_cutoff=cutoff,
                source_sha256=source,
            ),
        ),
    )


def _oracle_fact_set_fingerprint(sources, candidates, *, bindings) -> str:
    payload = {
        "$schema": "v3.daily-review-sidecar.prepare-fact-set.fingerprint.v1",
        "fact_set_version": DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
        "occurrence_id": bindings["occurrence_id"],
        "parent_job_fingerprint": bindings["parent_job_fingerprint"],
        "intent_checkpoint_id": bindings["intent_checkpoint_id"],
        "intent_fingerprint": bindings["intent_fingerprint"],
        "sources": [[fact.source_id, fact.source_sha256] for fact in sources],
        "evaluated_candidate_count": len(candidates),
        "candidates": [
            {
                "ordinal": candidate.ordinal,
                "candidate_id": candidate.candidate_id,
                "source_sha256": candidate.source_sha256,
                "disposition": candidate.disposition.value,
                "decision_cutoff": candidate.decision_cutoff.isoformat(),
                "deadline": candidate.deadline.isoformat(),
                "blind_packets": [
                    {
                        "role": packet.role.value,
                        "packet_sha256": packet.packet_sha256,
                        "decision_cutoff": packet.decision_cutoff.isoformat(),
                        "source_sha256": packet.source_sha256,
                    }
                    for packet in candidate.blind_packets
                ],
            }
            for candidate in candidates
        ],
    }
    return sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def _facts(occurrence, candidate_ids: list[str]) -> DailyReviewPrepareFactSet:
    """One complete fact set bound to the exact durable scene truth."""

    intent = occurrence.checkpoints[0]
    candidates = tuple(
        _ready_candidate(ordinal, candidate_id, source=_digest("9", ordinal + 1))
        for ordinal, candidate_id in enumerate(candidate_ids)
    )
    sources = tuple(
        PrepareSourceFact(
            source_id=f"source-{index}", source_sha256=candidate.source_sha256
        )
        for index, candidate in enumerate(candidates)
    )
    bindings = {
        "occurrence_id": occurrence.occurrence_id,
        "parent_job_fingerprint": occurrence.parent_job_fingerprint,
        "intent_checkpoint_id": intent.checkpoint_id,
        "intent_fingerprint": intent.semantic_fingerprint,
    }
    return DailyReviewPrepareFactSet(
        contract_version=DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
        source_facts=sources,
        evaluated_candidate_count=len(candidates),
        candidates=candidates,
        fact_set_fingerprint=_oracle_fact_set_fingerprint(
            sources, candidates, bindings=bindings
        ),
        **bindings,
    )


def _genuine_result(scene: _Scene, candidate_id: str = "cand-1"):
    """Mint one genuine c2a assembly result over the exact durable scene."""

    return assemble_sidecar_prepare_manifest(
        AssembleSidecarPrepareManifestRequest(
            assembler_contract_version=(
                DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
            ),
            occurrence=scene.occurrence,
            facts=_facts(scene.occurrence, [candidate_id]),
            expected_attempt_count=1,
            occurred_at=ACCEPT_AT,
            claim_token=OWNER[1],
            code_revision=CODE_REVISION,
        )
    )


# -- recording and scripted ports --------------------------------------------------


class _HookPort:
    """Test-only port wrapper delegating to the real repository.

    Counts every port call, captures the exact command submitted to the
    one accept operation, and runs optional deterministic hooks
    immediately before the delegated accept and before the delegated
    resolution read — the read/accept and accept/read TOCTOU seams.
    """

    def __init__(self, repository, before_accept=None, before_read=None) -> None:
        self._repository = repository
        self._before_accept = before_accept
        self._before_read = before_read
        self.get_calls = 0
        self.accept_calls = 0
        self.read_calls = 0
        self.commands = []

    def get(self, occurrence_id: str):
        self.get_calls += 1
        return self._repository.get(occurrence_id)

    def accept_prepare_manifest(self, command):
        self.accept_calls += 1
        self.commands.append(command)
        if self._before_accept is not None:
            self._before_accept()
        return self._repository.accept_prepare_manifest(command)

    def get_prepare_manifest(self, occurrence_id: str):
        self.read_calls += 1
        if self._before_read is not None:
            self._before_read()
        return self._repository.get_prepare_manifest(occurrence_id)


class _UncertainCommitPort(_HookPort):
    """Delegates the accept — it commits — then reports an unknown outcome."""

    def accept_prepare_manifest(self, command):
        self.accept_calls += 1
        self.commands.append(command)
        self._repository.accept_prepare_manifest(command)
        raise SidecarStoreError("injected unknown commit outcome")


class _FailingAcceptPort(_HookPort):
    """Fails the accept before any write with an unknown-outcome error."""

    def accept_prepare_manifest(self, command):
        self.accept_calls += 1
        self.commands.append(command)
        raise SidecarStoreError("injected pre-commit failure")


class _ScriptedPort:
    """Test-only port returning scripted values; records every call."""

    def __init__(
        self,
        occurrence,
        *,
        accept=None,
        accept_error: Exception | None = None,
        read=None,
        read_error: Exception | None = None,
    ) -> None:
        self._occurrence = occurrence
        self._accept = accept
        self._accept_error = accept_error
        self._read = read
        self._read_error = read_error
        self.get_calls = 0
        self.accept_calls = 0
        self.read_calls = 0
        self.commands = []

    def get(self, occurrence_id: str):
        self.get_calls += 1
        return self._occurrence

    def accept_prepare_manifest(self, command):
        self.accept_calls += 1
        self.commands.append(command)
        if self._accept_error is not None:
            raise self._accept_error
        return self._accept

    def get_prepare_manifest(self, occurrence_id: str):
        self.read_calls += 1
        if self._read_error is not None:
            raise self._read_error
        return self._read


def _manifest_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT manifest_id, occurrence_id, intent_checkpoint_id, "
                "authorized_attempt_count, accepted_at FROM "
                "daily_review_sidecar_prepare_manifests"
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


# -- matrix 1/2: the one valid persistence application ----------------------------


def test_genuine_result_persists_once_and_returns_the_exact_c1_record(tmp_path):
    name = "happy.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        port = _HookPort(scene.repository)
        record = SidecarPreparePersistenceService(port).persist_prepare(result)

        assert type(record) is SidecarPrepareManifestRecord
        assert record.manifest == result.manifest
        assert record.manifest.manifest_id == result.manifest.manifest_id
        assert record.manifest.manifest_fingerprint == (
            result.manifest.manifest_fingerprint
        )
        assert record.authorized_attempt_count == 1
        assert record.accepted_at == ACCEPT_AT
        assert record.recorded_at >= record.accepted_at
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert port.read_calls == 0
        assert len(_manifest_rows(scene.path)) == 1

    # One row survives close/reopen and strictly reconstructs.
    with _open(tmp_path, name) as reopened:
        assert (
            reopened.sidecar_repository().get_prepare_manifest(OCCURRENCE_ID)
            == record
        )
        assert len(_manifest_rows(scene.path)) == 1


def test_exact_command_object_is_passed_by_identity(tmp_path):
    with _Scene(tmp_path, "identity.db") as scene:
        result = _genuine_result(scene)
        port = _HookPort(scene.repository)
        SidecarPreparePersistenceService(port).persist_prepare(result)
        assert port.commands == [result.accept_command]
        assert port.commands[0] is result.accept_command
        assert port.accept_calls == 1


def test_real_repository_satisfies_the_port_surface(tmp_path):
    with _Scene(tmp_path, "protocol.db") as scene:
        repository = scene.repository
        for operation in (
            "get",
            "accept_prepare_manifest",
            "get_prepare_manifest",
        ):
            assert callable(getattr(repository, operation))
        result = _genuine_result(scene)
        record = SidecarPreparePersistenceService(
            repository
        ).persist_prepare(result)
        assert record.manifest == result.manifest


def test_service_constructor_requires_the_three_operations(tmp_path):
    with _Scene(tmp_path, "ctor.db") as scene:
        for bad in (
            object(),
            None,
            SimpleNamespace(get=scene.repository.get),
            SimpleNamespace(
                get=scene.repository.get,
                accept_prepare_manifest=scene.repository.accept_prepare_manifest,
            ),
        ):
            with pytest.raises(TypeError):
                SidecarPreparePersistenceService(bad)


# -- matrix 3: replay is C1-owned and idempotent ------------------------------------


def test_repeated_invocation_replays_the_original_record_once_per_call(tmp_path):
    with _Scene(tmp_path, "replay.db") as scene:
        result = _genuine_result(scene)
        first_port = _HookPort(scene.repository)
        original = SidecarPreparePersistenceService(first_port).persist_prepare(
            result
        )

        second_port = _HookPort(scene.repository)
        replay = SidecarPreparePersistenceService(second_port).persist_prepare(
            result
        )
        assert replay == original
        assert replay.accepted_at == original.accepted_at
        assert replay.recorded_at == original.recorded_at
        assert replay.authorized_attempt_count == (
            original.authorized_attempt_count
        )
        assert first_port.accept_calls == 1
        assert second_port.get_calls == 1
        assert second_port.accept_calls == 1
        assert second_port.read_calls == 0
        assert len(_manifest_rows(scene.path)) == 1


def test_exact_replay_survives_reclaim_advancement_and_terminal_parent(tmp_path):
    with _Scene(tmp_path, "advanced.db") as scene:
        result = _genuine_result(scene)
        original = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(result)

        # Checkpoint-chain growth past the sequence-1 prefix while the
        # original owner still holds the lease.
        scene.repository.append_checkpoint(_completed_command(scene.intent))
        # Ownership reclaim to a replacement owner on attempt two.
        repo = scene.store.job_repository()
        repo.apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-1",
                expected_attempt_count=1,
                occurred_at=LEASE_UNTIL,
                lease_owner=OWNER_B[0],
                claim_token=OWNER_B[1],
                lease_until=DEADLINE - timedelta(minutes=1),
            ),
        )
        repo.apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-2",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL,
                claim_token=OWNER_B[1],
            ),
        )
        # The initial service read observes the rotated, advanced state
        # and must not pre-classify: C1's replay-first transaction
        # alone decides.
        observed = scene.repository.get(OCCURRENCE_ID)
        assert len(observed.checkpoints) == 2
        assert observed.parent_job.claim_token == OWNER_B[1]
        port = _HookPort(scene.repository)
        replay = SidecarPreparePersistenceService(port).persist_prepare(result)
        assert replay == original
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert port.read_calls == 0

        # And after the parent went terminal (after the reclaim-start
        # time, so the transition's own time invariants hold).
        repo.apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="fail-1",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL + timedelta(minutes=1),
                claim_token=OWNER_B[1],
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DEADLINE_EXPIRED,
                    error_scope=ErrorScope.OCCURRENCE,
                ),
            ),
        )
        terminal = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(result)
        assert terminal == original
        assert len(_manifest_rows(scene.path)) == 1


# -- matrix 5: concurrent application services --------------------------------------


def _gated_persister(tmp_path, name, result, gate, results, errors):
    """One racing application caller on its own connection and thread."""

    def run():
        with _open(tmp_path, name) as store:
            gate.wait()
            try:
                results.append(
                    SidecarPreparePersistenceService(
                        store.sidecar_repository()
                    ).persist_prepare(result)
                )
            except BaseException as exc:  # noqa: BLE001 - recorded below
                errors.append(exc)

    return run


def test_equal_result_race_returns_equal_records_and_one_row(tmp_path):
    name = "race-equal.db"
    with _Scene(tmp_path, name) as scene:
        equal = _genuine_result(scene)

    results: list = []
    errors: list[BaseException] = []
    gate = threading.Barrier(2)
    threads = [
        threading.Thread(
            target=_gated_persister(
                tmp_path, name, equal, gate, results, errors
            )
        ),
        threading.Thread(
            target=_gated_persister(
                tmp_path, name, equal, gate, results, errors
            )
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert len(results) == 2
    assert results[0] == results[1]
    assert len(_manifest_rows(tmp_path / name)) == 1


def test_conflicting_result_race_yields_one_winner_and_one_conflict(tmp_path):
    name = "race-conflict.db"
    with _Scene(tmp_path, name) as scene:
        first = _genuine_result(scene, "cand-1")
        second = _genuine_result(scene, "cand-2")
        assert first.manifest.manifest_id != second.manifest.manifest_id

    results: list = []
    errors: list[BaseException] = []
    gate = threading.Barrier(2)
    threads = [
        threading.Thread(
            target=_gated_persister(
                tmp_path, name, first, gate, results, errors
            )
        ),
        threading.Thread(
            target=_gated_persister(
                tmp_path, name, second, gate, results, errors
            )
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) + len(errors) == 2
    conflicts = [
        exc for exc in errors if isinstance(exc, SidecarPrepareManifestConflict)
    ]
    assert len(conflicts) == 1
    assert len(errors) == 1
    assert len(results) == 1
    rows = _manifest_rows(tmp_path / name)
    assert len(rows) == 1
    stored_id = rows[0][0]
    assert stored_id in {first.manifest.manifest_id, second.manifest.manifest_id}
    assert results[0].manifest.manifest_id == stored_id


# -- matrix 6: fakes and tampering fail before any port call ------------------------


class _ResultSub(SidecarPrepareAssemblyResult):
    """A subclass can never be a genuine result even with valid fields."""


_RESULT_FIELD_NAMES = tuple(
    field.name for field in dataclasses.fields(SidecarPrepareAssemblyResult)
)


def test_lookalike_results_fail_through_the_private_validator(tmp_path):
    with _Scene(tmp_path, "fake.db") as scene:
        genuine = _genuine_result(scene)
        other = _genuine_result(scene, "cand-2")
        lookalike = SimpleNamespace(
            **{name: getattr(genuine, name) for name in _RESULT_FIELD_NAMES}
        )
        subclassed = _ResultSub(
            assembler_contract_version=genuine.assembler_contract_version,
            fact_set_fingerprint=genuine.fact_set_fingerprint,
            work_plan_bytes=genuine.work_plan_bytes,
            work_plan_sha256=genuine.work_plan_sha256,
            manifest=genuine.manifest,
            accept_command=genuine.accept_command,
            _capability=genuine._capability,
        )
        for bad in (
            None,
            True,
            genuine.manifest,
            genuine.accept_command,
            {"manifest": genuine.manifest, "accept_command": genuine.accept_command},
            (genuine.manifest, genuine.accept_command),
            lookalike,
            subclassed,
        ):
            port = _HookPort(scene.repository)
            with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
                SidecarPreparePersistenceService(port).persist_prepare(bad)
            assert str(excinfo.value) == (
                assembler_module._NOT_GENUINE_RESULT_TEXT
            )
            assert port.get_calls == 0
            assert port.accept_calls == 0
            assert port.read_calls == 0

        # Direct construction without the assembler capability never
        # yields a value at all.
        with pytest.raises(ValueError):
            SidecarPrepareAssemblyResult(
                assembler_contract_version=genuine.assembler_contract_version,
                fact_set_fingerprint=genuine.fact_set_fingerprint,
                work_plan_bytes=genuine.work_plan_bytes,
                work_plan_sha256=genuine.work_plan_sha256,
                manifest=genuine.manifest,
                accept_command=genuine.accept_command,
            )
        # A genuine result is still accepted after every fake attempt.
        record = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(genuine)
        assert record.manifest == genuine.manifest
        assert other.manifest.manifest_id != genuine.manifest.manifest_id


@pytest.mark.parametrize(
    ("field_name", "tampered"),
    [
        ("assembler_contract_version", 2),
        ("fact_set_fingerprint", "0" * 64),
        ("work_plan_bytes", b"tampered-plan-bytes"),
        ("work_plan_sha256", "0" * 64),
        ("manifest", "OTHER_MANIFEST"),
        ("accept_command", "OTHER_COMMAND"),
        ("_capability", None),
        ("_capability", "OTHER_CAPABILITY"),
    ],
)
def test_reflective_mutation_of_every_field_fails_before_any_port_call(
    tmp_path, field_name, tampered
):
    with _Scene(tmp_path, f"tamper-{field_name}.db") as scene:
        genuine = _genuine_result(scene)
        other = _genuine_result(scene, "cand-2")
        replacements = {
            "OTHER_MANIFEST": other.manifest,
            "OTHER_COMMAND": other.accept_command,
            "OTHER_CAPABILITY": other._capability,
        }
        value = replacements.get(tampered, tampered)
        original = getattr(genuine, field_name)
        object.__setattr__(genuine, field_name, value)
        port = _HookPort(scene.repository)
        try:
            with pytest.raises(SidecarPrepareAssemblyRejection):
                SidecarPreparePersistenceService(port).persist_prepare(genuine)
        finally:
            object.__setattr__(genuine, field_name, original)
        assert port.get_calls == 0
        assert port.accept_calls == 0
        assert port.read_calls == 0
        # The restored genuine result still persists exactly once.
        record = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(genuine)
        assert record.manifest == genuine.manifest


def test_exact_class_clone_with_the_exact_genuine_capability_fails_before_any_port_call(
    tmp_path,
):
    # Codex review regression: constructing a second exact-class result
    # from every genuine field plus the exact genuine capability object
    # used to pass validation and persist. Construction now fails closed,
    # and even an __init__-bypassing exact-class smuggle carrying the
    # same bound capability is rejected by the private genuine-result
    # validator before any port call.
    with _Scene(tmp_path, "clone.db") as scene:
        genuine = _genuine_result(scene)
        port = _HookPort(scene.repository)
        with pytest.raises(ValueError, match="exactly one genuine"):
            SidecarPrepareAssemblyResult(
                assembler_contract_version=genuine.assembler_contract_version,
                fact_set_fingerprint=genuine.fact_set_fingerprint,
                work_plan_bytes=genuine.work_plan_bytes,
                work_plan_sha256=genuine.work_plan_sha256,
                manifest=genuine.manifest,
                accept_command=genuine.accept_command,
                _capability=genuine._capability,
            )
        smuggled = object.__new__(SidecarPrepareAssemblyResult)
        for name in _RESULT_FIELD_NAMES:
            object.__setattr__(smuggled, name, getattr(genuine, name))
        assert type(smuggled) is SidecarPrepareAssemblyResult
        with pytest.raises(SidecarPrepareAssemblyRejection) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(smuggled)
        assert str(excinfo.value) == assembler_module._NOT_GENUINE_RESULT_TEXT
        assert port.get_calls == 0
        assert port.accept_calls == 0
        assert port.read_calls == 0
        assert _manifest_rows(tmp_path / "clone.db") == []
        # The one original genuine result still validates and persists.
        assembler_module._validate_genuine_prepare_assembly_result(genuine)
        record = SidecarPreparePersistenceService(port).persist_prepare(genuine)
        assert record.manifest == genuine.manifest
        assert port.accept_calls == 1


# -- matrix 7: presence, corruption, and store unavailability -----------------------


def test_absent_occurrence_rejects_before_any_accept(tmp_path):
    with _Scene(tmp_path, "source.db") as scene:
        result = _genuine_result(scene)
    # A fresh store that never registered this occurrence.
    with _open(tmp_path, "empty.db") as store:
        port = _HookPort(store.sidecar_repository())
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert "not registered in this store" in str(excinfo.value)
        assert port.get_calls == 1
        assert port.accept_calls == 0
        assert port.read_calls == 0
        assert _manifest_rows(tmp_path / "empty.db") == []


def test_occurrence_corruption_propagates_unchanged(tmp_path):
    name = "corrupt.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
    _mutate(
        tmp_path / name,
        "UPDATE jobs SET input_hash = '" + "e" * 64 + f"' WHERE job_id = '{JOB_ID}'",
    )
    with _open(tmp_path, name) as store:
        port = _HookPort(store.sidecar_repository())
        with pytest.raises(PersistenceError) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert not isinstance(excinfo.value, SidecarPrepareManifestRejection)
        assert not isinstance(excinfo.value, SidecarStoreError)
        assert not isinstance(excinfo.value, SidecarPrepareCommitUnknown)
        assert port.get_calls == 1
        assert port.accept_calls == 0
        assert _manifest_rows(tmp_path / name) == []


def test_store_unavailability_on_the_initial_read_propagates_unchanged(
    tmp_path, monkeypatch
):
    import trader.persistence.sidecar_repository as repository_module

    with _Scene(tmp_path, "read-fail.db") as scene:
        result = _genuine_result(scene)
        original_decoder = repository_module.decode_sidecar_occurrence_row

        def poisoned(row):
            raise RuntimeError("injected store failure")

        monkeypatch.setattr(
            repository_module, "decode_sidecar_occurrence_row", poisoned
        )
        port = _HookPort(scene.repository)
        with pytest.raises(SidecarStoreError):
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert port.get_calls == 1
        assert port.accept_calls == 0
        assert port.read_calls == 0
        assert _manifest_rows(scene.path) == []
        # With the store available again the same genuine result
        # persists exactly once.
        monkeypatch.setattr(
            repository_module,
            "decode_sidecar_occurrence_row",
            original_decoder,
        )
        record = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(result)
        assert record.manifest == result.manifest


# -- matrix 8: exact C1 outcomes between assembly and persistence --------------------


def test_moved_durable_state_keeps_exact_c1_fence_outcomes(tmp_path):
    name = "fences.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        repo = scene.store.job_repository()

        # Reclaim to a replacement owner: the genuine old-owner command
        # is now stale and C1's ownership fence rejects unchanged.
        repo.apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key="reclaim-1",
                expected_attempt_count=1,
                occurred_at=LEASE_UNTIL,
                lease_owner=OWNER_B[0],
                claim_token=OWNER_B[1],
                lease_until=DEADLINE - timedelta(minutes=1),
            ),
        )
        repo.apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-2",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL,
                claim_token=OWNER_B[1],
            ),
        )
        port = _HookPort(scene.repository)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert "expected attempt count" in str(excinfo.value)
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert port.read_calls == 0
        assert _manifest_rows(scene.path) == []

        # A terminal parent is an exact C1 rejection, never adopted.
        repo.apply_transition(
            JOB_ID,
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="fail-1",
                expected_attempt_count=2,
                occurred_at=LEASE_UNTIL + timedelta(minutes=1),
                claim_token=OWNER_B[1],
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DEADLINE_EXPIRED,
                    error_scope=ErrorScope.OCCURRENCE,
                ),
            ),
        )
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            SidecarPreparePersistenceService(scene.repository).persist_prepare(
                result
            )
        assert "currently running" in str(excinfo.value)
        assert _manifest_rows(scene.path) == []


def test_advanced_chain_before_persist_is_the_exact_c1_prefix_fence(tmp_path):
    name = "advanced-fence.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        scene.repository.append_checkpoint(_completed_command(scene.intent))
        port = _HookPort(scene.repository)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert "no late manifest registration" in str(excinfo.value)
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert _manifest_rows(scene.path) == []


def test_toctou_between_initial_read_and_accept_lands_in_c1_revalidation(tmp_path):
    name = "toctou.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)

        # The chain advances between the service's initial read and the
        # accept call; C1's same-transaction revalidation rejects.
        def advance_chain():
            scene.repository.append_checkpoint(_completed_command(scene.intent))

        port = _HookPort(scene.repository, before_accept=advance_chain)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert "no late manifest registration" in str(excinfo.value)
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert _manifest_rows(scene.path) == []

    name = "toctou-parent.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)

        def fail_parent():
            scene.store.job_repository().apply_transition(
                JOB_ID,
                JobTransition(
                    kind=JobTransitionKind.FAIL,
                    idempotency_key="fail-1",
                    expected_attempt_count=1,
                    occurred_at=FAIL_AT,
                    claim_token=OWNER[1],
                    error_classification=ErrorClassification(
                        error_class=ErrorClass.DEADLINE_EXPIRED,
                        error_scope=ErrorScope.OCCURRENCE,
                    ),
                ),
            )

        port = _HookPort(scene.repository, before_accept=fail_parent)
        with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert "currently running" in str(excinfo.value)
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert _manifest_rows(scene.path) == []


# -- matrix 9: unprovable returned records fail closed ------------------------------


def test_unprovable_returned_records_fail_closed(tmp_path):
    with _Scene(tmp_path, "unproven.db") as scene:
        genuine = _genuine_result(scene)
        other = _genuine_result(scene, "cand-2")
        foreign_record = SidecarPrepareManifestRecord(
            manifest=other.manifest,
            authorized_attempt_count=1,
            accepted_at=ACCEPT_AT,
            recorded_at=ACCEPT_AT,
        )
        forged_same_shape = SimpleNamespace(
            manifest=genuine.manifest,
            authorized_attempt_count=1,
            accepted_at=ACCEPT_AT,
            recorded_at=ACCEPT_AT,
        )
        for bad in (
            None,
            genuine.manifest,
            (genuine.manifest,),
            {"manifest": genuine.manifest},
            foreign_record,
            forged_same_shape,
        ):
            port = _ScriptedPort(
                scene.occurrence, accept=bad, read=foreign_record
            )
            with pytest.raises(SidecarPrepareManifestConflict) as excinfo:
                SidecarPreparePersistenceService(port).persist_prepare(genuine)
            assert "does not reconstruct" in str(excinfo.value)
            assert port.accept_calls == 1
            assert port.read_calls == 0
        assert _manifest_rows(scene.path) == []


# -- matrix 10/11: commit uncertainty, resolution, and re-invocation -----------------


class _OnceFailingConn:
    """Connection proxy failing the first matching SQL statement only."""

    def __init__(self, conn, fail_prefix: str) -> None:
        self._conn = conn
        self._fail_prefix = fail_prefix
        self._armed = True

    def execute(self, sql, *args):
        if self._armed and sql.strip().upper().startswith(self._fail_prefix):
            self._armed = False
            raise sqlite3.OperationalError("injected failure")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _PoisonedAcceptPort(_HookPort):
    """Poisons the repository lineage validator for exactly the accept.

    The initial occurrence read stays healthy; the failure lands inside
    the accept transaction before any insert, which is the exact
    before-insert seam the matrix names.
    """

    def __init__(self, repository) -> None:
        super().__init__(repository)
        import trader.persistence.sidecar_repository as repository_module

        self._module = repository_module
        self._original = repository_module.validate_sidecar_checkpoint_chain

    @staticmethod
    def _poisoned(*args, **kwargs):
        raise RuntimeError("injected before insert")

    def accept_prepare_manifest(self, command):
        self.accept_calls += 1
        self.commands.append(command)
        self._module.validate_sidecar_checkpoint_chain = self._poisoned
        try:
            return self._repository.accept_prepare_manifest(command)
        finally:
            self._module.validate_sidecar_checkpoint_chain = self._original


def test_committed_but_unknown_outcome_resolves_by_the_one_read(tmp_path):
    name = "uncertain.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        port = _UncertainCommitPort(scene.repository)
        record = SidecarPreparePersistenceService(port).persist_prepare(result)
        assert record.manifest == result.manifest
        assert record.manifest.manifest_id == result.manifest.manifest_id
        assert port.accept_calls == 1
        assert port.read_calls == 1
        assert len(_manifest_rows(scene.path)) == 1


def test_pre_commit_failure_proves_nothing_and_fails_closed(tmp_path):
    name = "precommit.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        port = _FailingAcceptPort(scene.repository)
        with pytest.raises(SidecarPrepareCommitUnknown) as excinfo:
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert excinfo.value.__cause__ is None
        assert port.accept_calls == 1
        assert port.read_calls == 1
        assert _manifest_rows(scene.path) == []


def test_injected_failures_before_insert_and_at_commit_fail_closed(tmp_path):
    name = "inject.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        repository = scene.repository

        # Before insert: the accept transaction's lineage validator
        # itself fails while the initial read stays healthy.
        port = _PoisonedAcceptPort(repository)
        with pytest.raises(SidecarPrepareCommitUnknown):
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert port.get_calls == 1
        assert port.accept_calls == 1
        assert port.read_calls == 1
        assert _manifest_rows(scene.path) == []

    name = "inject-commit.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        repository = scene.repository
        real_conn = repository._conn

        # After insert / before commit: the accept transaction's COMMIT
        # boundary fails once, armed only at the accept seam so the
        # initial read stays healthy and the same connection stays
        # usable for the resolution read.
        def install_commit_failure():
            repository._conn = _OnceFailingConn(real_conn, "COMMIT")

        port = _HookPort(repository, before_accept=install_commit_failure)
        try:
            with pytest.raises(SidecarPrepareCommitUnknown):
                SidecarPreparePersistenceService(port).persist_prepare(result)
        finally:
            repository._conn = real_conn
        assert port.accept_calls == 1
        assert port.read_calls == 1
        assert _manifest_rows(scene.path) == []


def test_resolution_failure_and_corruption_propagate_their_own_category(tmp_path):
    # A resolution read that is itself unavailable propagates its exact
    # typed store category rather than being masked as commit-unknown.
    with _Scene(tmp_path, "resolution-store.db") as scene:
        result = _genuine_result(scene)
        port = _ScriptedPort(
            scene.occurrence,
            accept_error=SidecarStoreError("injected unknown accept outcome"),
            read_error=SidecarStoreError("injected resolution failure"),
        )
        with pytest.raises(SidecarStoreError):
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert port.accept_calls == 1
        assert port.read_calls == 1

    # A committed row tampered before the resolution read is typed C1
    # corruption on that read, never a guessed outcome.
    name = "resolution-corrupt.db"

    def tamper_manifest_row():
        _mutate(
            tmp_path / name,
            "UPDATE daily_review_sidecar_prepare_manifests "
            "SET manifest_fingerprint = '" + "e" * 64 + "'",
        )

    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        port = _UncertainCommitPort(
            scene.repository, before_read=tamper_manifest_row
        )
        with pytest.raises(SidecarPrepareManifestCorruption):
            SidecarPreparePersistenceService(port).persist_prepare(result)
        assert port.accept_calls == 1
        assert port.read_calls == 1


def test_resolution_read_proves_only_the_exact_manifest(tmp_path):
    with _Scene(tmp_path, "resolution-proof.db") as scene:
        genuine = _genuine_result(scene)
        other = _genuine_result(scene, "cand-2")
        foreign_record = SidecarPrepareManifestRecord(
            manifest=other.manifest,
            authorized_attempt_count=1,
            accepted_at=ACCEPT_AT,
            recorded_at=ACCEPT_AT,
        )
        for unproven in (None, foreign_record, foreign_record.manifest, ()):
            port = _ScriptedPort(
                scene.occurrence,
                accept_error=SidecarStoreError("injected unknown accept outcome"),
                read=unproven,
            )
            with pytest.raises(SidecarPrepareCommitUnknown):
                SidecarPreparePersistenceService(port).persist_prepare(genuine)
            assert port.accept_calls == 1
            assert port.read_calls == 1
        assert _manifest_rows(scene.path) == []


def test_unknown_outcome_reinvocation_resolves_by_replay_never_duplicates(tmp_path):
    name = "reinvoke.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        failing = _FailingAcceptPort(scene.repository)
        with pytest.raises(SidecarPrepareCommitUnknown):
            SidecarPreparePersistenceService(failing).persist_prepare(result)
        assert _manifest_rows(scene.path) == []

        record = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(result)
        assert record.manifest == result.manifest
        assert len(_manifest_rows(scene.path)) == 1

        again = SidecarPreparePersistenceService(
            scene.repository
        ).persist_prepare(result)
        assert again == record
        assert len(_manifest_rows(scene.path)) == 1


def test_locked_store_accept_calls_c1_at_most_once_and_never_guesses(tmp_path):
    name = "locked-accept.db"
    with _Scene(tmp_path, name) as scene:
        result = _genuine_result(scene)
        store = scene.store
        store.conn.execute("PRAGMA busy_timeout = 0")
        rival = sqlite3.connect(str(scene.path), isolation_level=None)
        try:
            rival.execute("BEGIN IMMEDIATE")
            port = _HookPort(scene.repository)
            # The accept's write lock is unavailable (typed store
            # failure) while the deferred resolution read still
            # succeeds and proves nothing committed: the one fail-closed
            # application outcome, never a guessed fence rejection or
            # success, and exactly one accept call.
            with pytest.raises(SidecarPrepareCommitUnknown):
                SidecarPreparePersistenceService(port).persist_prepare(result)
            assert port.get_calls == 1
            assert port.accept_calls == 1
            assert port.read_calls == 1
        finally:
            rival.execute("ROLLBACK")
            rival.close()
            store.conn.execute("PRAGMA busy_timeout = 5000")
        assert _manifest_rows(scene.path) == []


# -- matrix 12: secret safety -------------------------------------------------------


def test_fixed_failures_and_reprs_are_secret_safe(tmp_path):
    with _Scene(tmp_path, "secrets.db") as scene:
        result = _genuine_result(scene)
        service = SidecarPreparePersistenceService(scene.repository)
        token = OWNER[1]
        secrets = (
            token,
            result.work_plan_sha256,
            result.fact_set_fingerprint,
            result.manifest.manifest_fingerprint,
            result.manifest.manifest_id,
            result.manifest.intent_checkpoint_id,
            OCCURRENCE_ID,
            JOB_ID,
            "sqlite",
            "injected",
        )
        texts = [
            SidecarPrepareCommitUnknown().args[0],
            repr(service),
            repr(SidecarPrepareCommitUnknown()),
            persistence_module._ABSENT_OCCURRENCE_TEXT,
            persistence_module._UNPROVEN_RECORD_TEXT,
        ]
        for text in texts:
            for secret in secrets:
                assert secret not in text, (secret, text[:64])

        # The absent-occurrence rejection and the unproven-record
        # conflict echo none of it either.
        with _open(tmp_path, "empty-secrets.db") as store:
            with pytest.raises(SidecarPrepareManifestRejection) as excinfo:
                SidecarPreparePersistenceService(
                    store.sidecar_repository()
                ).persist_prepare(result)
            for secret in secrets:
                assert secret not in str(excinfo.value)

        # The committed row carries no claim-token material.
        record = service.persist_prepare(result)
        assert record is not None
        conn = sqlite3.connect(str(scene.path))
        try:
            row = conn.execute(
                "SELECT * FROM daily_review_sidecar_prepare_manifests"
            ).fetchone()
            assert token not in json.dumps(
                [str(value) for value in row], default=str
            )
        finally:
            conn.close()


# -- matrix 13: AST/import/API guards ------------------------------------------------


_ALLOWED_IMPORT_ROOTS = {
    "__future__",
    "typing",
    "trader.application.sidecar_prepare_assembler",
    "trader.jobs",
    "trader.persistence.errors",
}


def _import_roots(source: Path) -> set[str]:
    tree = ast.parse(source.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    return roots


def test_module_imports_only_the_allowed_surface():
    source = Path(persistence_module.__file__)
    assert _import_roots(source) <= _ALLOWED_IMPORT_ROOTS


def test_no_store_io_or_later_authority_exists():
    source = Path(persistence_module.__file__).read_text(encoding="utf-8")
    for banned_text in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "import os",
        "from pathlib",
        "Path(",
        "open(",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "trader.persistence.sidecar_repository",
        "trader.persistence.schema",
        "trader.persistence.sidecar_prepare_manifest",
        "trader.store",
        "trader.storage",
        "trader.cli",
        "trader.strategy",
        "trader.risk",
        "trader.execution",
        "trader.agents",
        "trader.jobs.daily_review_sidecar",
    ):
        assert banned_text not in source, banned_text

    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {
                    "append_checkpoint",
                    "register",
                    "now",
                    "today",
                    "utcnow",
                }, node.func.attr
                assert not node.func.attr.startswith("spawn"), node.func.attr
            if isinstance(node.func, ast.Name):
                # No command, manifest, or record is ever constructed.
                assert node.func.id not in {
                    "AcceptSidecarPrepareManifestCommand",
                    "DailyReviewSidecarPrepareManifest",
                    "SidecarPrepareManifestRecord",
                    "build_daily_review_sidecar_prepare_manifest",
                    "open",
                    "exec",
                    "eval",
                    "compile",
                }, node.func.id
        if isinstance(node, ast.Attribute):
            assert node.attr != "environ", node.attr
        if isinstance(node, ast.Name):
            assert node.id != "os", node.id
        assert not isinstance(node, (ast.While, ast.AsyncFor))


def test_no_checkpoint_proof_or_policy_authority_is_named():
    tree = ast.parse(Path(persistence_module.__file__).read_text(encoding="utf-8"))
    identifiers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            identifiers.add(node.name)
    for later_authority in (
        "append_checkpoint",
        "SidecarCheckpointCommand",
        "spawn",
        "finalize",
        "finalization",
        "fairness",
        "capacity",
        "delivery",
        "product_control",
        "reconcile_adjudication",
        "proof",
        "complete",
    ):
        assert later_authority not in identifiers, later_authority


def test_private_genuine_validator_is_not_publicly_exported():
    import trader.application as application_package

    for name in (
        "SidecarPrepareCommitUnknown",
        "SidecarPreparePersistencePort",
        "SidecarPreparePersistenceService",
    ):
        assert name in application_package.__all__
    assert (
        "_validate_genuine_prepare_assembly_result"
        not in application_package.__all__
    )
    assert not hasattr(
        application_package, "_validate_genuine_prepare_assembly_result"
    )
    assert callable(
        assembler_module._validate_genuine_prepare_assembly_result
    )
