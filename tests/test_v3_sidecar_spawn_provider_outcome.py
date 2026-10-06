"""Hermetic V3-04V3c4b2 provider-neutral one-unit spawn executor/outcome
tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the c4b2 boundary against
the real repository over genuine V3-04V3c4a committed spawn-intent
results and genuine V3-04V3c4b1 ``REQUESTED`` records minted by the
unchanged predecessor services, loaded file-direct from the focused
c4b1 suite: the complete accepted/rejected/provider-unknown and every
synthesized unknown outcome truth, the zero-or-one provider call and
fresh-authorization-only dispatch rules, the full crash/failure matrix
of the frozen plan (rejected, uncertain-with-row, uncertain-without-row,
after-authorization, during-call, after-return, outcome-uncertain),
exact replay and restart containment, ownership/lease/deadline/store-
clock fences, deterministic binding drift rejection, global external-
handle uniqueness, the one-object command/grant/dispatch capability
defenses, the canonical bounded codec under every hostile shape,
secret-safe fixed errors and reprs, and the closed source/import/API
surface — including byte-for-byte predecessor source identity. Only
hermetic in-memory fake providers run here; no real provider, network,
process, credential, filesystem-under-test, Agent, backend, runtime,
V2, or production surface is touched, and exactly-once external
effects are never claimed.
"""

import ast
import contextlib
import copy
import dataclasses
import hashlib
import importlib.util
import json
import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.application import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    AssembleSidecarPrepareManifestRequest,
    ExecuteSidecarSpawnAttempt,
    IssueSidecarSpawnIntentRequest,
    PrepareCapturedSource,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    SidecarPrepareCompletionDisposition,
    SidecarPrepareCompletionService,
    SidecarPrepareEffectEvidence,
    SidecarPrepareEffectVerifier,
    SidecarPrepareEffectVerifierIdentity,
    SidecarSpawnIntentIssuanceService,
    SidecarSpawnProviderAttemptCommitUnknown,
    SidecarSpawnProviderCancelled,
    SidecarSpawnProviderDecision,
    SidecarSpawnProviderEvidence,
    SidecarSpawnProviderExecutor,
    SidecarSpawnProviderOutcomeCommitUnknown,
    SidecarSpawnProviderTimeout,
    VerifySidecarPrepareEffectRequest,
    assemble_sidecar_prepare_manifest,
    produce_daily_review_prepare_facts,
)
from trader.jobs import (
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarPhase,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    SidecarSpawnProviderAttemptConflict,
    SidecarSpawnProviderAttemptCorruption,
    SidecarSpawnProviderAttemptRejection,
    SidecarSpawnProviderOutcomeConflict,
    SidecarSpawnProviderOutcomeCorruption,
    SidecarSpawnProviderOutcomeRejection,
    SidecarStoreError,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES,
    SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_LIST_LENGTH,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnProviderAttemptGrant,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderBinding,
    SidecarSpawnProviderOutcomeRecord,
    SidecarSpawnUnknownReason,
    _consume_spawn_provider_attempt_dispatch,
    _mint_spawn_provider_attempt_command,
    _mint_spawn_provider_attempt_grant,
    _mint_spawn_provider_outcome_command,
    _SidecarSpawnProviderAttemptCommand,
    build_sidecar_spawn_provider_attempt,
    build_sidecar_spawn_provider_binding,
    build_sidecar_spawn_provider_outcome,
    build_sidecar_spawn_provider_request,
    decode_sidecar_spawn_provider_attempt_row,
    decode_sidecar_spawn_provider_outcome_row,
    sidecar_spawn_provider_attempt_payload_json,
    sidecar_spawn_provider_attempt_row,
    sidecar_spawn_provider_outcome_payload_json,
    sidecar_spawn_provider_outcome_row,
)

# The focused c4b1 suite is the single source of the genuine
# predecessor scene harness; loading it file-direct keeps this suite
# synchronized with the real c4a/c3x/c2x chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4b1_provider_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_spawn_attempt_request.py",
)
c4b1 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4b1)

NOW = c4b1.NOW
SCHEDULED_AT = c4b1.SCHEDULED_AT
DEADLINE = c4b1.DEADLINE
CLAIMED_AT = c4b1.CLAIMED_AT
MID_LEASE = c4b1.MID_LEASE
REQUESTED_AT = c4b1.REQUESTED_AT
DISPATCH_AT = REQUESTED_AT + timedelta(minutes=1)
SHA_A = c4b1.SHA_A
OWNER_A = c4b1.OWNER_A
OWNER_B = c4b1.OWNER_B
CUTOFF = c4b1.CUTOFF
CODE_REVISION = c4b1.CODE_REVISION
SENTINEL_CLAIM = "s3cr3t-SENTINEL-zzz"
BINDING = build_sidecar_spawn_provider_binding(
    provider_id="hermetic-openclaw", adapter_id="hermetic-adapter-1"
)

#: Predecessor source digests at the frozen plan commit bca6e90; this
#: slice must leave every one of these modules byte-for-byte unchanged.
_PREDECESSOR_SOURCE_DIGESTS = {
    "trader/application/sidecar_spawn_intent.py": (
        "ea758b1ba68d33a3ccf446a44d18d10d14371964d17e80b04f24077a68f"
        "ed126"
    ),
    "trader/application/sidecar_spawn_attempt_request.py": (
        "e77eefb5d3ec1c48c4acd941f5f30a38396ea7c6819d2addad585e3fa6d"
        "1ef24"
    ),
    "trader/persistence/sidecar_spawn_attempt_request.py": (
        "1f763caf532760daa9aaa94938dc6d79400c150310d9ab80dcdd7f96feea"
        "2355"
    ),
    "trader/persistence/sidecar_checkpoint.py": (
        "104961c9b006c55a7cf27e23b71c0c91345b3dc09a6736fd912bc895ba97"
        "00d2"
    ),
    "trader/persistence/sidecar_prepare_manifest.py": (
        "84f51da806dc06840a2cc125834c5124d055f4630eb52d4e48d95c5fb8e4"
        "ec76"
    ),
    "trader/persistence/job_repository.py": (
        "53921a932aa56891e4a4266f6e2a6685ceaa7ecb201371cdcca97d42b50d"
        "d698"
    ),
    "trader/persistence/job_events.py": (
        "88ef2035f75e3130b451abe1641e3b1839cb7d3d2ad18f91519e8efe9807"
        "bb6f"
    ),
    "trader/persistence/serialization.py": (
        "f45792bd8808c73c76597fd747faa6352a4e7bfdde3e433cf94a695d0080"
        "c036"
    ),
}


# -- scene and fake plumbing -----------------------------------------------------


class _FakeProvider:
    """Hermetic in-memory provider double of the narrow port."""

    def __init__(self, behavior) -> None:
        self._behavior = behavior
        self.calls = 0
        self.requests: list = []

    @property
    def binding(self) -> SidecarSpawnProviderBinding:
        return BINDING

    def spawn(self, request):
        self.calls += 1
        self.requests.append(request)
        return self._behavior(request)


def _accepted(request):
    return SidecarSpawnProviderEvidence(
        request=request,
        decision=SidecarSpawnProviderDecision.ACCEPTED,
        observed_at=datetime.now(UTC),
        external_handle="spawn-run-1",
    )


def _rejected(request):
    return SidecarSpawnProviderEvidence(
        request=request,
        decision=SidecarSpawnProviderDecision.REJECTED,
        observed_at=datetime.now(UTC),
    )


def _provider_unknown(request):
    return SidecarSpawnProviderEvidence(
        request=request,
        decision=SidecarSpawnProviderDecision.UNKNOWN,
        observed_at=datetime.now(UTC),
    )


def _boom(request):
    raise RuntimeError("secret SENTINEL provider failure")


def _timeout(request):
    raise SidecarSpawnProviderTimeout()


def _cancelled(request):
    raise SidecarSpawnProviderCancelled()


def _wrong_type(request):
    return {"decision": "accepted", "handle": "forged"}


class _CountingPort:
    """Test-only persistence port wrapper delegating to the repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.get_spawn_attempt_calls = 0
        self.begin_calls = 0
        self.get_attempt_calls = 0
        self.append_calls = 0
        self.get_outcome_calls = 0

    def get_spawn_attempt(self, occurrence_id, unit_id):
        self.get_spawn_attempt_calls += 1
        return self._repository.get_spawn_attempt(occurrence_id, unit_id)

    def begin_spawn_provider_attempt(self, command):
        self.begin_calls += 1
        return self._repository.begin_spawn_provider_attempt(command)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.get_attempt_calls += 1
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def append_spawn_provider_outcome(self, command):
        self.append_calls += 1
        return self._repository.append_spawn_provider_outcome(command)

    def get_spawn_provider_outcome(self, authorization_id):
        self.get_outcome_calls += 1
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )


class _UncertainBeginPort(_CountingPort):
    """The begin commits — then reports an unknown outcome."""

    def begin_spawn_provider_attempt(self, command):
        self.begin_calls += 1
        self._repository.begin_spawn_provider_attempt(command)
        raise SidecarStoreError("injected unknown begin commit")


class _FailingBeginPort(_CountingPort):
    """The begin fails before any write with an unknown-outcome error."""

    def begin_spawn_provider_attempt(self, command):
        self.begin_calls += 1
        raise SidecarStoreError("injected pre-commit begin failure")


class _UncertainAppendPort(_CountingPort):
    """The outcome append commits — then reports an unknown outcome."""

    def append_spawn_provider_outcome(self, command):
        self.append_calls += 1
        self._repository.append_spawn_provider_outcome(command)
        raise SidecarStoreError("injected unknown outcome commit")


class _FailingAppendPort(_CountingPort):
    """The outcome append fails before any write."""

    def append_spawn_provider_outcome(self, command):
        self.append_calls += 1
        raise SidecarStoreError("injected pre-append failure")


def _record_attempt(scene, unit_ordinal: int = 1):
    return c4b1.SidecarSpawnAttemptRequestService(
        scene.repository
    ).request_spawn_attempt(
        c4b1._request(scene.spawn_result, unit_ordinal=unit_ordinal)
    )


def _execute(port, provider, record, **overrides):
    return SidecarSpawnProviderExecutor(port, provider).execute_one(
        ExecuteSidecarSpawnAttempt(
            spawn_attempt_record=record,
            expected_attempt_count=overrides.pop(
                "expected_attempt_count", 1
            ),
            dispatch_at=overrides.pop("dispatch_at", DISPATCH_AT),
            claim_token=overrides.pop("claim_token", OWNER_A[1]),
        )
    )


@contextlib.contextmanager
def _fresh_run(tmp_path, name, behavior=_accepted, unit=1):
    """One genuine fresh dispatch over a brand-new isolated scene."""

    with c4b1._attempt_scene(tmp_path, name) as scene:
        record = _record_attempt(scene, unit_ordinal=unit)
        provider = _FakeProvider(behavior)
        result = _execute(scene.repository, provider, record)
        yield SimpleNamespace(
            scene=scene, record=record, provider=provider, result=result
        )


def _authorize_only(scene, record, *, dispatch_at=DISPATCH_AT):
    """Cross the durable authorization boundary without any dispatch."""

    provider_request = build_sidecar_spawn_provider_request(
        binding=BINDING, record=record, dispatch_at=dispatch_at
    )
    return scene.repository.begin_spawn_provider_attempt(
        _mint_spawn_provider_attempt_command(
            provider_request=provider_request,
            expected_attempt_count=1,
            claim_token=OWNER_A[1],
        )
    )


# -- 1. outcome truth -------------------------------------------------------------


def test_exact_typed_accepted_evidence_persists_accepted(tmp_path):
    captured = []

    def accepting(request):
        evidence = SidecarSpawnProviderEvidence(
            request=request,
            decision=SidecarSpawnProviderDecision.ACCEPTED,
            observed_at=datetime.now(UTC),
            external_handle="spawn-run-1",
        )
        captured.append(evidence)
        return evidence

    with _fresh_run(tmp_path, "accepted.db", behavior=accepting) as run:
        scene, result = run.scene, run.result
        assert run.provider.calls == 1
        assert result.outcome.state == SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
        assert result.outcome.external_handle == "spawn-run-1"
        assert result.outcome.unknown_reason is None
        request = run.provider.requests[0]
        assert request.binding == BINDING
        assert request.spawn_attempt_id == run.record.request.attempt_id
        assert request.spawn_attempt_fingerprint == (
            run.record.request.request_fingerprint
        )
        assert request.outputs == run.record.request.outputs
        assert result.outcome.observed_at == captured[0].observed_at
        assert result.outcome.provider_idempotency_key == (
            request.provider_idempotency_key
        )
        # The durable rows decode strictly after close/reopen.
        scene.store.close()
        with CandidateStore.open(tmp_path / "accepted.db") as reopened:
            repository = reopened.sidecar_repository()
            authorization = repository.get_spawn_provider_attempt(
                request.provider_idempotency_key
            )
            assert authorization.authorization.provider_request == request
            outcome = repository.get_spawn_provider_outcome(
                authorization.authorization.authorization_id
            )
            assert outcome == result


def test_exact_typed_rejected_evidence_persists_rejected(tmp_path):
    with _fresh_run(tmp_path, "rejected.db", behavior=_rejected) as run:
        assert run.provider.calls == 1
        assert run.result.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_REJECTED_STATE
        )
        assert run.result.outcome.external_handle is None
        assert run.result.outcome.unknown_reason is None


def test_exact_typed_provider_unknown_persists_unknown(tmp_path):
    with _fresh_run(
        tmp_path, "punknown.db", behavior=_provider_unknown
    ) as run:
        assert run.provider.calls == 1
        assert run.result.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        )
        assert run.result.outcome.unknown_reason is (
            SidecarSpawnUnknownReason.PROVIDER_UNKNOWN
        )
        assert run.result.outcome.external_handle is None


@pytest.mark.parametrize(
    ("label", "behavior", "reason"),
    [
        ("exception", _boom, SidecarSpawnUnknownReason.PROVIDER_EXCEPTION),
        ("timeout", _timeout, SidecarSpawnUnknownReason.PROVIDER_TIMEOUT),
        (
            "cancelled",
            _cancelled,
            SidecarSpawnUnknownReason.PROVIDER_CANCELLED,
        ),
        ("wrong-type", _wrong_type, SidecarSpawnUnknownReason.PROVIDER_MALFORMED),
    ],
)
def test_ambiguous_provider_events_persist_synthesized_unknown(
    tmp_path, label, behavior, reason
):
    with _fresh_run(tmp_path, f"{label}.db", behavior=behavior) as run:
        assert run.provider.calls == 1
        assert run.result.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        )
        assert run.result.outcome.unknown_reason is reason
        assert run.result.outcome.external_handle is None


def test_normal_return_alone_never_means_accepted(tmp_path):
    # A wrong-type return is persisted as unknown/malformed, and even a
    # real accepted evidence whose echo drifted never accepts.
    with c4b1._attempt_scene(tmp_path, "noaccept.db") as scene:
        record = _record_attempt(scene)
        drifted = build_sidecar_spawn_provider_request(
            binding=BINDING,
            record=record,
            dispatch_at=DISPATCH_AT + timedelta(minutes=1),
        )

        def drifted_echo(request):
            return SidecarSpawnProviderEvidence(
                request=drifted,
                decision=SidecarSpawnProviderDecision.ACCEPTED,
                observed_at=datetime.now(UTC),
                external_handle="forged-handle",
            )

        provider = _FakeProvider(drifted_echo)
        result = _execute(scene.repository, provider, record)
        assert provider.calls == 1
        assert result.outcome.state == SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        assert result.outcome.unknown_reason is (
            SidecarSpawnUnknownReason.PROVIDER_MALFORMED
        )
        assert result.outcome.external_handle is None


def test_each_invocation_makes_zero_or_one_provider_calls(tmp_path):
    with c4b1._attempt_scene(tmp_path, "counts.db") as scene:
        record = _record_attempt(scene)
        port = _CountingPort(scene.repository)
        first = _execute(port, _FakeProvider(_accepted), record)
        assert port.begin_calls == 1
        assert first.outcome.state == SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
        # Replay: zero provider calls, zero fresh dispatch.
        replay_provider = _FakeProvider(_accepted)
        replay = _execute(port, replay_provider, record)
        assert replay_provider.calls == 0
        assert replay == first
        assert port.begin_calls == 2
        # The bounded flow uses exactly the frozen port calls.
        assert port.get_spawn_attempt_calls == 2


def test_only_a_fresh_authorization_makes_the_one_call(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fresh-only.db") as scene:
        record = _record_attempt(scene)
        # Pre-existing authorization without an outcome: restart path.
        _authorize_only(scene, record)
        provider = _FakeProvider(_accepted)
        result = _execute(scene.repository, provider, record)
        assert provider.calls == 0
        assert result.outcome.state == SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        assert result.outcome.unknown_reason is (
            SidecarSpawnUnknownReason.RESTART_UNRESOLVED
        )
        # The one immutable outcome slot is never re-decided afterwards.
        again = _execute(scene.repository, _FakeProvider(_accepted), record)
        assert again == result


# -- 2. persistence, crash, and restart matrix --------------------------------------


def test_supplied_record_must_equal_the_one_durable_record(tmp_path):
    with c4b1._attempt_scene(tmp_path, "equality.db") as scene:
        record = _record_attempt(scene, unit_ordinal=1)
        provider = _FakeProvider(_accepted)
        # A tampered exact-class copy whose store-observed recorded_at
        # differs from the durable row of its own pair fails closed.
        tampered = dataclasses.replace(
            record,
            recorded_at=record.recorded_at + timedelta(microseconds=1),
        )
        with pytest.raises(SidecarSpawnProviderAttemptRejection):
            _execute(scene.repository, provider, tampered)
        # A wrong type fails closed at request construction, before any
        # port call.
        with pytest.raises(ValueError):
            _execute(
                scene.repository,
                provider,
                SimpleNamespace(request=record.request),
            )
        assert provider.calls == 0


def test_absent_c4b1_row_fails_closed_before_any_authorization(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent.db") as scene:
        record = _record_attempt(scene)
        # Delete the durable c4b1 row directly to simulate absence.
        scene.store.conn.execute("BEGIN IMMEDIATE")
        scene.store.conn.execute(
            "DELETE FROM daily_review_sidecar_spawn_attempt_requests "
            "WHERE attempt_id = ?",
            (record.request.attempt_id,),
        )
        scene.store.conn.execute("COMMIT")
        provider = _FakeProvider(_accepted)
        with pytest.raises(SidecarSpawnProviderAttemptRejection):
            _execute(scene.repository, provider, record)
        assert provider.calls == 0


def test_begin_rejection_never_calls_the_provider(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reject.db") as scene:
        record = _record_attempt(scene)
        provider = _FakeProvider(_accepted)
        with pytest.raises(SidecarSpawnProviderAttemptRejection):
            _execute(
                scene.repository,
                provider,
                record,
                claim_token="stale-token",
            )
        assert provider.calls == 0
        assert scene.repository.get_spawn_provider_attempt(
            build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            ).provider_idempotency_key
        ) is None


def test_unknown_begin_commit_with_row_grants_no_dispatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "begin-row.db") as scene:
        record = _record_attempt(scene)
        port = _UncertainBeginPort(scene.repository)
        provider = _FakeProvider(_accepted)
        result = _execute(port, provider, record)
        assert provider.calls == 0
        assert port.begin_calls == 1
        assert port.get_attempt_calls == 1
        assert result.outcome.state == SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        assert result.outcome.unknown_reason is (
            SidecarSpawnUnknownReason.RESTART_UNRESOLVED
        )


def test_unknown_begin_commit_without_row_raises_commit_unknown(tmp_path):
    with c4b1._attempt_scene(tmp_path, "begin-absent.db") as scene:
        record = _record_attempt(scene)
        port = _FailingBeginPort(scene.repository)
        provider = _FakeProvider(_accepted)
        with pytest.raises(SidecarSpawnProviderAttemptCommitUnknown):
            _execute(port, provider, record)
        assert provider.calls == 0


def test_crash_after_authorization_before_call_appends_restart_unknown(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "crash-auth.db") as scene:
        record = _record_attempt(scene)
        grant = _authorize_only(scene, record)
        assert isinstance(grant, SidecarSpawnProviderAttemptGrant)
        # The unconsumed grant alone proves nothing on restart: the
        # durable authorization has no outcome, so a fresh invocation
        # appends exactly one restart_unresolved containment fact.
        provider = _FakeProvider(_accepted)
        result = _execute(scene.repository, provider, record)
        assert provider.calls == 0
        assert result.outcome.state == SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        assert result.outcome.unknown_reason is (
            SidecarSpawnUnknownReason.RESTART_UNRESOLVED
        )
        authorization = scene.repository.get_spawn_provider_attempt(
            build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            ).provider_idempotency_key
        )
        outcome = scene.repository.get_spawn_provider_outcome(
            authorization.authorization.authorization_id
        )
        assert outcome == result


def test_outcome_uncertain_commit_resolves_by_one_exact_read(tmp_path):
    with c4b1._attempt_scene(tmp_path, "outcome-row.db") as scene:
        record = _record_attempt(scene)
        port = _UncertainAppendPort(scene.repository)
        result = _execute(port, _FakeProvider(_accepted), record)
        assert port.append_calls == 1
        assert port.get_outcome_calls == 1
        assert result.outcome.state == SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
        authorization = scene.repository.get_spawn_provider_attempt(
            build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            ).provider_idempotency_key
        )
        assert scene.repository.get_spawn_provider_outcome(
            authorization.authorization.authorization_id
        ) == result


def test_outcome_uncertain_commit_without_row_raises_commit_unknown(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "outcome-absent.db") as scene:
        record = _record_attempt(scene)
        port = _FailingAppendPort(scene.repository)
        provider = _FakeProvider(_accepted)
        with pytest.raises(SidecarSpawnProviderOutcomeCommitUnknown):
            _execute(port, provider, record)
        assert provider.calls == 1  # the one call happened; no retry
        assert port.append_calls == 1


def test_exact_replays_return_original_recorded_times(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay-times.db") as scene:
        record = _record_attempt(scene)
        first = _execute(scene.repository, _FakeProvider(_accepted), record)
        second = _execute(scene.repository, _FakeProvider(_accepted), record)
        assert second == first
        assert second.recorded_at == first.recorded_at
        authorization = scene.repository.get_spawn_provider_attempt(
            build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            ).provider_idempotency_key
        )
        assert authorization.recorded_at >= DISPATCH_AT


def test_conservative_unknown_winning_the_slot_conflicts_the_fresh_caller(
    tmp_path,
):
    # A replay's conservative UNKNOWN may occupy the one outcome slot
    # while the fresh caller is still in flight; the fresh caller then
    # receives the typed conflict instead of overwriting it.
    with c4b1._attempt_scene(tmp_path, "conservative.db") as scene:
        record = _record_attempt(scene)
        provider_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        grant = scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=provider_request,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        )
        conservative = build_sidecar_spawn_provider_outcome(
            authorization=grant.record.authorization,
            state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
            unknown_reason=SidecarSpawnUnknownReason.RESTART_UNRESOLVED,
            observed_at=datetime.now(UTC),
        )
        scene.repository.append_spawn_provider_outcome(
            _mint_spawn_provider_outcome_command(outcome=conservative)
        )
        # The still-holding fresh caller's accepted evidence conflicts.
        accepted = build_sidecar_spawn_provider_outcome(
            authorization=grant.record.authorization,
            state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
            observed_at=datetime.now(UTC),
            external_handle="spawn-run-late",
        )
        with pytest.raises(SidecarSpawnProviderOutcomeConflict):
            scene.repository.append_spawn_provider_outcome(
                _mint_spawn_provider_outcome_command(outcome=accepted)
            )
        # And the slot stays conservative, never rewritten.
        assert scene.repository.get_spawn_provider_outcome(
            grant.record.authorization.authorization_id
        ).outcome == conservative


def test_ownership_and_time_fences_are_exact(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fences.db") as scene:
        record = _record_attempt(scene, unit_ordinal=1)
        provider = _FakeProvider(_accepted)
        cases = {
            "stale-token": {"claim_token": "wrong"},
            "attempt-count": {"expected_attempt_count": 2},
            "future-dispatch": {"dispatch_at": NOW + timedelta(days=1)},
        }
        for label, overrides in cases.items():
            with pytest.raises(SidecarSpawnProviderAttemptRejection):
                _execute(scene.repository, provider, record, **overrides)
            assert provider.calls == 0, label
        lease_until = scene.repository.get("occ-dr-1").parent_job.lease_until
        for label, moment in (
            ("at-lease-expiry", lease_until),
            ("at-deadline", DEADLINE),
        ):
            request = build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=moment
            )
            with pytest.raises(SidecarSpawnProviderAttemptRejection):
                scene.repository.begin_spawn_provider_attempt(
                    _mint_spawn_provider_attempt_command(
                        provider_request=request,
                        expected_attempt_count=1,
                        claim_token=OWNER_A[1],
                    )
                )
        before_request = record.request.requested_at - timedelta(seconds=1)
        with pytest.raises(ValueError):
            build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=before_request
            )


def test_typed_conflict_for_same_key_drifted_semantics(tmp_path):
    with c4b1._attempt_scene(tmp_path, "keydrift.db") as scene:
        record = _record_attempt(scene)
        _execute(scene.repository, _FakeProvider(_accepted), record)
        drifted = build_sidecar_spawn_provider_request(
            binding=BINDING,
            record=record,
            dispatch_at=DISPATCH_AT + timedelta(minutes=1),
        )
        with pytest.raises(SidecarSpawnProviderAttemptConflict):
            scene.repository.begin_spawn_provider_attempt(
                _mint_spawn_provider_attempt_command(
                    provider_request=drifted,
                    expected_attempt_count=1,
                    claim_token=OWNER_A[1],
                )
            )


def test_one_authorization_per_c4b1_request(tmp_path):
    with c4b1._attempt_scene(tmp_path, "one-per.db") as scene:
        record = _record_attempt(scene)
        other_binding = build_sidecar_spawn_provider_binding(
            provider_id="other-provider", adapter_id="other-adapter"
        )
        first = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=first,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        )
        second = build_sidecar_spawn_provider_request(
            binding=other_binding, record=record, dispatch_at=DISPATCH_AT
        )
        with pytest.raises(SidecarSpawnProviderAttemptConflict):
            scene.repository.begin_spawn_provider_attempt(
                _mint_spawn_provider_attempt_command(
                    provider_request=second,
                    expected_attempt_count=1,
                    claim_token=OWNER_A[1],
                )
            )


def test_store_read_corruption_is_typed_and_never_absence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "corrupt.db") as scene:
        record = _record_attempt(scene)
        result = _execute(scene.repository, _FakeProvider(_accepted), record)
        # Corrupt the outcome payload text (not a CHECK-guarded column):
        # the canonical re-encoding check must fail closed.
        scene.store.conn.execute("BEGIN IMMEDIATE")
        scene.store.conn.execute(
            "UPDATE daily_review_sidecar_spawn_provider_outcomes "
            "SET payload_json = payload_json || ' ' WHERE outcome_id = ?",
            (result.outcome.outcome_id,),
        )
        scene.store.conn.execute("COMMIT")
        with pytest.raises(SidecarSpawnProviderOutcomeCorruption):
            scene.repository.get_spawn_provider_outcome(
                result.outcome.authorization_id
            )
        authorization = scene.repository.get_spawn_provider_attempt(
            build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            ).provider_idempotency_key
        )
        scene.store.conn.execute("BEGIN IMMEDIATE")
        scene.store.conn.execute(
            "UPDATE daily_review_sidecar_spawn_provider_attempts "
            "SET provider_id = 'drifted' WHERE authorization_id = ?",
            (authorization.authorization.authorization_id,),
        )
        scene.store.conn.execute("COMMIT")
        with pytest.raises(SidecarSpawnProviderAttemptCorruption):
            scene.repository.get_spawn_provider_attempt(
                authorization.authorization.provider_request.provider_idempotency_key
            )


def test_two_connection_race_leaves_one_fresh_authorization(tmp_path):
    with c4b1._attempt_scene(tmp_path, "race.db") as scene:
        record = _record_attempt(scene)
        rival = CandidateStore.open(tmp_path / "race.db")
        try:
            provider_request = build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            )
            grant = scene.repository.begin_spawn_provider_attempt(
                _mint_spawn_provider_attempt_command(
                    provider_request=provider_request,
                    expected_attempt_count=1,
                    claim_token=OWNER_A[1],
                )
            )
            assert isinstance(grant, SidecarSpawnProviderAttemptGrant)
            replay = rival.sidecar_repository().begin_spawn_provider_attempt(
                _mint_spawn_provider_attempt_command(
                    provider_request=provider_request,
                    expected_attempt_count=1,
                    claim_token=OWNER_A[1],
                )
            )
            assert type(replay) is SidecarSpawnProviderAttemptRecord
            assert replay == grant.record
        finally:
            rival.close()


# -- 3. binding and collision ------------------------------------------------------


def test_global_external_handle_uniqueness(tmp_path):
    with c4b1._attempt_scene(tmp_path, "handle.db") as scene:
        record1 = _record_attempt(scene, unit_ordinal=1)
        record2 = _record_attempt(scene, unit_ordinal=2)
        first = _execute(scene.repository, _FakeProvider(_accepted), record1)
        assert first.outcome.external_handle == "spawn-run-1"

        def same_handle(request):
            return SidecarSpawnProviderEvidence(
                request=request,
                decision=SidecarSpawnProviderDecision.ACCEPTED,
                observed_at=datetime.now(UTC),
                external_handle="spawn-run-1",
            )

        provider = _FakeProvider(same_handle)
        with pytest.raises(SidecarSpawnProviderOutcomeConflict):
            _execute(scene.repository, provider, record2)
        assert provider.calls == 1  # the call happened; the append conflicted
        # Exact same-row replay is allowed.
        again = _execute(scene.repository, _FakeProvider(_accepted), record1)
        assert again == first


def test_cross_occurrence_handle_aliasing_rejects(tmp_path):
    store = CandidateStore.open(tmp_path / "two-occ.db")
    try:
        scene1 = _build_second_occurrence_scene(store, "occ-dr-2")
        scene2 = _build_second_occurrence_scene(store, "occ-dr-3")
        record1 = _record_attempt(scene1, unit_ordinal=1)
        record2 = _record_attempt(scene2, unit_ordinal=1)
        first = _execute(store.sidecar_repository(), _FakeProvider(
            _accepted), record1)

        def same_handle(request):
            return SidecarSpawnProviderEvidence(
                request=request,
                decision=SidecarSpawnProviderDecision.ACCEPTED,
                observed_at=datetime.now(UTC),
                external_handle=first.outcome.external_handle,
            )

        with pytest.raises(SidecarSpawnProviderOutcomeConflict):
            _execute(store.sidecar_repository(), _FakeProvider(same_handle), record2)
    finally:
        store.close()


def _claim_start(store, job_id: str, token: str) -> None:
    """Take running ownership of one named parent job with unique keys."""

    store.job_repository().apply_transition(
        job_id,
        c4b1.JobTransition(
            kind=c4b1.JobTransitionKind.CLAIM,
            idempotency_key=f"claim-{job_id}",
            expected_attempt_count=0,
            occurred_at=CLAIMED_AT,
            lease_owner=OWNER_A[0],
            claim_token=token,
            lease_until=NOW + timedelta(hours=1),
        ),
    )
    store.job_repository().apply_transition(
        job_id,
        c4b1.JobTransition(
            kind=c4b1.JobTransitionKind.START,
            idempotency_key=f"start-{job_id}",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=token,
        ),
    )


def _build_second_occurrence_scene(store, occurrence_id: str):
    """Register one more genuine full sidecar chain in the same store.

    Reuses the focused c4b1 harness pieces with parameterized
    occurrence/job ids so the handle-uniqueness matrix can alias
    handles across distinct occurrences, parents, intents, and units
    inside one store.
    """

    from trader.jobs import SidecarEvidenceRef

    job_id = f"job-{occurrence_id}"
    job = c4b1._scheduled_job(job_id=job_id, occurrence_id=occurrence_id)
    store.job_repository().create(job)
    sidecar = store.sidecar_repository()
    sidecar.register(job)
    _claim_start(store, job_id, OWNER_A[1])
    sidecar.append_checkpoint(
        SidecarCheckpointCommand(
            occurrence_id=occurrence_id,
            phase=SidecarPhase.PREPARE,
            kind=SidecarCheckpointKind.INTENT,
            idempotency_key=f"fx-k-{occurrence_id}",
            operation_key=f"fx-op-prepare-{occurrence_id}",
            expected_attempt_count=1,
            occurred_at=CLAIMED_AT,
            claim_token=OWNER_A[1],
            predecessor_checkpoint_id=None,
            evidence=(
                SidecarEvidenceRef(ref="evidence://prepare", sha256=SHA_A),
            ),
        )
    )
    occurrence = sidecar.get(occurrence_id)
    intent = occurrence.checkpoints[0]
    candidate = c4b1._ready_candidate(f"cand-{occurrence_id}", 0)

    def envelope():
        return {
            "$schema": DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
            "source_id": f"source-{occurrence_id}",
            "occurrence_id": occurrence_id,
            "parent_job_fingerprint": occurrence.parent_job_fingerprint,
            "intent_checkpoint_id": intent.checkpoint_id,
            "intent_fingerprint": intent.semantic_fingerprint,
            "candidate": candidate,
        }

    capture = PrepareCapturedSource(
        source_id=f"source-{occurrence_id}",
        content_bytes=c4b1._capture_bytes(envelope()),
    )
    inventory = (
        PrepareSourceInventoryEntry(
            source_id=capture.source_id,
            captured_sha256=hashlib.sha256(capture.content_bytes).hexdigest(),
        ),
    )
    production = produce_daily_review_prepare_facts(
        ProduceDailyReviewPrepareFactsRequest(
            producer_contract_version=(
                DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
            ),
            occurrence=occurrence,
            source_inventory=inventory,
            captures=(capture,),
        )
    )
    assembled = assemble_sidecar_prepare_manifest(
        AssembleSidecarPrepareManifestRequest(
            assembler_contract_version=(
                DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
            ),
            occurrence=occurrence,
            facts=production.fact_set,
            expected_attempt_count=1,
            occurred_at=c4b1.ACCEPTED_AT,
            claim_token=OWNER_A[1],
            code_revision=CODE_REVISION,
        )
    )
    manifest_record = sidecar.accept_prepare_manifest(
        assembled.accept_command
    )
    bundle = SidecarPrepareEffectEvidence(
        source_inventory=inventory,
        captures=(capture,),
        code_revision=CODE_REVISION,
    )
    current = sidecar.get(occurrence_id)
    current_intent = current.checkpoints[0]
    proof = SidecarPrepareEffectVerifier(
        c4b1._FakeProofSource(current, (manifest_record,), bundle)
    ).verify_prepare_effect(
        VerifySidecarPrepareEffectRequest(
            proof_contract_version=1,
            verifier_identity=(
                SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
            ),
            verifier_version=1,
            occurrence_id=occurrence_id,
            parent_job_identity=current.parent_job.identity,
            parent_job_fingerprint=current.parent_job_fingerprint,
            intent_checkpoint_id=current_intent.checkpoint_id,
            intent_fingerprint=current_intent.semantic_fingerprint,
            phase=SidecarPhase.PREPARE,
            intent_idempotency_key=current_intent.idempotency_key,
            operation_key=current_intent.operation_key,
            evidence=current_intent.evidence,
            expected_manifest_id=assembled.accept_command.manifest.manifest_id,
            expected_manifest_fingerprint=(
                assembled.accept_command.manifest.manifest_fingerprint
            ),
        )
    )
    completion = SidecarPrepareCompletionService(sidecar).complete_prepare(
        c4b1.CompleteSidecarPrepareRequest(
            proof=proof,
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        )
    )
    assert completion.disposition is SidecarPrepareCompletionDisposition.COMMITTED
    spawn_result = SidecarSpawnIntentIssuanceService(sidecar).issue_spawn_intent(
        IssueSidecarSpawnIntentRequest(
            prepare_completion=completion,
            expected_attempt_count=1,
            occurred_at=MID_LEASE,
            claim_token=OWNER_A[1],
        )
    )
    return SimpleNamespace(
        store=store, repository=sidecar, spawn_result=spawn_result
    )


def test_request_is_content_addressed_and_domain_separated(tmp_path):
    with _fresh_run(tmp_path, "domains.db") as run:
        request = run.provider.requests[0]
        payload = json.loads(
            sidecar_spawn_provider_attempt_payload_json(
                build_sidecar_spawn_provider_attempt(provider_request=request)
            )
        )
        assert payload["$schema"] == (
            "v3.daily-review-sidecar.spawn-provider-authorization."
            "semantic.v1"
        )
        assert payload["provider_request"]["$schema"] == (
            "v3.daily-review-sidecar.spawn-provider-request.semantic.v1"
        )
        assert (
            payload["provider_request"]["provider_binding"]["provider_id"]
            == "hermetic-openclaw"
        )
        # The provider idempotency key excludes time and lease
        # ownership.
        drifted_time = build_sidecar_spawn_provider_request(
            binding=BINDING,
            record=run.record,
            dispatch_at=DISPATCH_AT + timedelta(minutes=2),
        )
        assert drifted_time.provider_idempotency_key == (
            request.provider_idempotency_key
        )
        assert drifted_time.provider_request_fingerprint != (
            request.provider_request_fingerprint
        )
        other_binding = build_sidecar_spawn_provider_binding(
            provider_id="other", adapter_id="adapter"
        )
        other = build_sidecar_spawn_provider_request(
            binding=other_binding,
            record=run.record,
            dispatch_at=DISPATCH_AT,
        )
        assert other.provider_idempotency_key != (
            request.provider_idempotency_key
        )


def test_caller_signature_exposes_no_override(tmp_path):
    names = {
        field.name for field in dataclasses.fields(ExecuteSidecarSpawnAttempt)
    }
    assert names == {
        "spawn_attempt_record",
        "expected_attempt_count",
        "dispatch_at",
        "claim_token",
    }
    for name in (
        "provider_id",
        "binding",
        "provider_request_id",
        "provider_idempotency_key",
        "external_handle",
        "outcome",
        "state",
        "retry",
    ):
        assert name not in names


# -- 4. capability, value, and hostile-data defenses --------------------------------


@contextlib.contextmanager
def _grant(tmp_path, name="cap.db"):
    """One unconsumed fresh grant plus its exact request and record."""

    with c4b1._attempt_scene(tmp_path, name) as scene:
        _record_attempt(scene, unit_ordinal=1)
        record = _record_attempt(scene, unit_ordinal=2)
        provider_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        grant = scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=provider_request,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        )
        yield grant, provider_request, record


def test_dispatch_capability_defenses(tmp_path):
    with _grant(tmp_path) as (grant, provider_request, record):
        assert (
            _consume_spawn_provider_attempt_dispatch(grant, provider_request)
            is grant.record
        )
        with pytest.raises(ValueError, match="already consumed"):
            _consume_spawn_provider_attempt_dispatch(grant, provider_request)
        with pytest.raises(ValueError):
            _consume_spawn_provider_attempt_dispatch(grant, record)
        with pytest.raises(ValueError):
            _consume_spawn_provider_attempt_dispatch(
                object(), provider_request
            )
        assert (
            grant.record.authorization.provider_request == provider_request
        )
        with pytest.raises(ValueError):
            copy.copy(grant)
        with pytest.raises(ValueError):
            copy.deepcopy(grant)
        with pytest.raises(ValueError):
            pickle.dumps(grant)
        with pytest.raises(ValueError):
            grant.__setattr__("_record", grant.record)
        assert repr(grant) == (
            "<fresh sidecar spawn-provider authorization grant>"
        )
    with _grant(tmp_path, "cap-2.db") as (fresh, fresh_request, _):
        # A different grant's bound request never dispatches through
        # another grant, and a drifted request never dispatches at all.
        with pytest.raises(ValueError):
            _consume_spawn_provider_attempt_dispatch(fresh, record)
        drifted = build_sidecar_spawn_provider_request(
            binding=BINDING,
            record=record,
            dispatch_at=DISPATCH_AT + timedelta(minutes=1),
        )
        with pytest.raises(ValueError):
            _consume_spawn_provider_attempt_dispatch(fresh, drifted)
        # Construction without the module-private token rejects; the
        # token itself stays outside the supported API surface.
        with pytest.raises(ValueError):
            SidecarSpawnProviderAttemptGrant(
                None, record=fresh.record, provider_request=fresh_request
            )
        # The private mint itself rejects a record/request mismatch.
        with pytest.raises(ValueError):
            _mint_spawn_provider_attempt_grant(
                record=fresh.record, provider_request=provider_request
            )


def test_command_capabilities_reject_forgery_and_reuse(tmp_path):
    with _fresh_run(tmp_path, "cmd.db") as run:
        record = _record_attempt(run.scene, unit_ordinal=2)
        provider_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        command = _mint_spawn_provider_attempt_command(
            provider_request=provider_request,
            expected_attempt_count=1,
            claim_token=SENTINEL_CLAIM,
        )
        assert repr(command) == "<private sidecar spawn-provider command>"
        with pytest.raises(ValueError):
            copy.copy(command)
        with pytest.raises(ValueError):
            copy.deepcopy(command)
        with pytest.raises(ValueError):
            pickle.dumps(command)
        with pytest.raises(ValueError):
            command.__setattr__("_claim_token", "forged")
        with pytest.raises(ValueError):
            # Construction without the module-private token rejects.
            _SidecarSpawnProviderAttemptCommand(
                None,
                provider_request=provider_request,
                expected_attempt_count=1,
                claim_token="forged",
            )
        outcome = build_sidecar_spawn_provider_outcome(
            authorization=build_sidecar_spawn_provider_attempt(
                provider_request=provider_request
            ),
            state=SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
            observed_at=datetime.now(UTC),
        )
        outcome_command = _mint_spawn_provider_outcome_command(
            outcome=outcome
        )
        assert repr(outcome_command) == (
            "<private sidecar spawn-provider command>"
        )
        with pytest.raises(ValueError):
            copy.copy(outcome_command)
        with pytest.raises(ValueError):
            pickle.dumps(outcome_command)
        # A bare unauthorized outcome append rejects before any SQL.
        with pytest.raises(ValueError):
            run.scene.repository.append_spawn_provider_outcome(outcome)


def test_outcome_value_matrix_rejects_every_forgery(tmp_path):
    with c4b1._attempt_scene(tmp_path, "matrix.db") as scene:
        record = _record_attempt(scene)
        authorization = build_sidecar_spawn_provider_attempt(
            provider_request=build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            )
        )
        moment = datetime.now(UTC)
        cases = {
            "handle-on-rejected": dict(
                state=SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
                external_handle="h",
            ),
            "missing-handle-on-accepted": dict(
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
            ),
            "reason-on-accepted": dict(
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
                external_handle="h",
                unknown_reason=SidecarSpawnUnknownReason.PROVIDER_UNKNOWN,
            ),
            "missing-reason-on-unknown": dict(
                state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
            ),
            "whitespace-handle": dict(
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
                external_handle=" padded ",
            ),
            "nonprintable-handle": dict(
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
                external_handle="bad\nhandle",
            ),
            "oversized-handle": dict(
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
                external_handle="x" * 257,
            ),
            "unknown-state": dict(state="finished"),
        }
        for label, kwargs in cases.items():
            with pytest.raises(ValueError):
                build_sidecar_spawn_provider_outcome(
                    authorization=authorization,
                    observed_at=moment,
                    **kwargs,
                )


def test_provider_request_rejects_drifted_semantics(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift.db") as scene:
        record = _record_attempt(scene)
        good = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )

        def rejects(**overrides):
            with pytest.raises((ValueError, TypeError)):
                dataclasses.replace(good, **overrides)

        rejects(request_contract_version=2)
        rejects(spawn_attempt_state="accepted")
        rejects(spawn_attempt_fingerprint="b" * 64)
        rejects(unit_ordinal=2)
        rejects(
            spawn_recorded_at=good.spawn_recorded_at - timedelta(seconds=1)
        )
        rejects(
            dispatch_at=good.spawn_requested_at - timedelta(seconds=1)
        )
        rejects(occurrence_id="drifted-occurrence")
        rejects(parent_job_fingerprint="d" * 64)
        rejects(blind_packet_id="drifted-packet")
        rejects(unit_fingerprint="c" * 64)
        rejects(provider_idempotency_key="drsspik_" + "9" * 64)
        # A forged binding around drifted identity text rejects at its
        # own constructor; the builder copies nothing the caller
        # supplies.
        with pytest.raises(ValueError):
            SidecarSpawnProviderBinding(
                contract_version=1,
                provider_id="hermetic-openclaw",
                adapter_id="hermetic-adapter-1",
                binding_fingerprint="0" * 64,
            )


def _outcome_row(outcome, recorded_at):
    return sidecar_spawn_provider_outcome_row(
        outcome, recorded_at=recorded_at
    )


def test_outcome_codec_rejects_every_hostile_shape(tmp_path):
    with c4b1._attempt_scene(tmp_path, "codec.db") as scene:
        record = _record_attempt(scene)
        authorization = build_sidecar_spawn_provider_attempt(
            provider_request=build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            )
        )
        outcome = build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
            observed_at=datetime.now(UTC),
            external_handle="handle-1",
        )
        row = _outcome_row(
            outcome, datetime.now(UTC) + timedelta(seconds=1)
        )
        assert (
            decode_sidecar_spawn_provider_outcome_row(row).outcome
            == outcome
        )

        def corrupt(mutate):
            bad = dict(row)
            mutate(bad)
            with pytest.raises(
                SidecarSpawnProviderOutcomeCorruption
            ):
                decode_sidecar_spawn_provider_outcome_row(bad)

        corrupt(
            lambda bad: bad.update(
                payload_json=bad["payload_json"] + " "
            )
        )
        corrupt(lambda bad: bad.update(state="rejected"))
        corrupt(lambda bad: bad.update(external_handle="other"))
        corrupt(lambda bad: bad.update(outcome_schema_version=2))
        corrupt(
            lambda bad: bad.update(
                observed_at="2026-10-05T10:00:00+00:00"
            )
        )
        corrupt(lambda bad: bad.update(unit_id="drifted"))
        corrupt(
            lambda bad: bad.update(payload_json='{"$schema": "x"}')
        )

        # Payload-level corruption over the authorization codec.
        auth_row = sidecar_spawn_provider_attempt_row(
            authorization, recorded_at=datetime.now(UTC)
        )
        assert decode_sidecar_spawn_provider_attempt_row(
            auth_row
        ).authorization == authorization
        payload = json.loads(auth_row["payload_json"])
        assert set(payload) == {
            "$schema",
            "authorization_schema_version",
            "provider_request",
        }
        text = auth_row["payload_json"]
        duplicate_key = text.replace(
            '"authorization_schema_version"',
            '"authorization_schema_version":1,'
            '"authorization_schema_version"',
            1,
        ).replace(
            '"authorization_schema_version":1,'
            '"authorization_schema_version":1',
            '"authorization_schema_version":1,'
            '"authorization_schema_version"',
            1,
        )
        hostile = {
            "duplicate-key": duplicate_key,
            "non-finite": text[:-1] + ",\"x\":NaN}",
            "oversize": text
            + " "
            * SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_BYTES,
            "boolean-int": text.replace(
                '"authorization_schema_version":1',
                '"authorization_schema_version":true',
            ),
            "missing-key": text.replace(
                ',"authorization_schema_version":1', ""
            ),
        }
        for label, spelled in hostile.items():
            with pytest.raises(
                SidecarSpawnProviderAttemptCorruption
            ):
                decode_sidecar_spawn_provider_attempt_row(
                    dict(auth_row, payload_json=spelled)
                )
        # Unknown reason value is corruption on the outcome payload.
        unknown_outcome = build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state=SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
            unknown_reason=SidecarSpawnUnknownReason.PROVIDER_UNKNOWN,
            observed_at=datetime.now(UTC),
        )
        bad_row = _outcome_row(
            unknown_outcome, datetime.now(UTC) + timedelta(seconds=1)
        )
        bad_reason = bad_row["payload_json"].replace(
            '"provider_unknown"', '"provider_nonsense"'
        )
        with pytest.raises(SidecarSpawnProviderOutcomeCorruption):
            decode_sidecar_spawn_provider_outcome_row(
                dict(bad_row, payload_json=bad_reason)
            )


def test_reprs_and_errors_stay_secret_safe(tmp_path):
    with c4b1._attempt_scene(tmp_path, "secret.db") as scene:
        record = _record_attempt(scene, unit_ordinal=1)
        fresh_record = _record_attempt(scene, unit_ordinal=2)
        request = ExecuteSidecarSpawnAttempt(
            spawn_attempt_record=record,
            expected_attempt_count=1,
            dispatch_at=DISPATCH_AT,
            claim_token=SENTINEL_CLAIM,
        )
        assert SENTINEL_CLAIM not in repr(request)
        provider = _FakeProvider(_boom)
        result = _execute(scene.repository, provider, record)
        assert "SENTINEL" not in sidecar_spawn_provider_outcome_payload_json(
            result.outcome
        )
        assert result.outcome.unknown_reason is (
            SidecarSpawnUnknownReason.PROVIDER_EXCEPTION
        )
        # The commit-unknown texts name only the failure category.
        assert "commit outcome is unknown" in (
            SidecarSpawnProviderAttemptCommitUnknown.COMMIT_UNKNOWN_TEXT
        )
        assert SidecarSpawnProviderAttemptCommitUnknown().args == (
            SidecarSpawnProviderAttemptCommitUnknown.COMMIT_UNKNOWN_TEXT,
        )
        # Boundary raises suppress exception chaining, and no sentinel
        # ever reaches the persisted outcome payload.
        port = _FailingBeginPort(scene.repository)
        with pytest.raises(SidecarSpawnProviderAttemptCommitUnknown) as ei:
            _execute(port, _FakeProvider(_accepted), fresh_record)
        assert ei.value.__cause__ is None
        assert ei.value.__suppress_context__ is True
        rejection_text = SidecarSpawnProviderAttemptRejection(
            "the supplied spawn-attempt record does not equal the one "
            "durable REQUESTED record of its occurrence and unit"
        ).args[0]
        assert SENTINEL_CLAIM not in rejection_text
        assert record.request.attempt_id not in rejection_text


# -- 4b. review-correction regressions (exact-head adversarial review) -------------


def test_review_f1_attempt_count_mutation_breaks_the_command_seal(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f1-seal.db") as scene:
        record = _record_attempt(scene)
        provider_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        command = _mint_spawn_provider_attempt_command(
            provider_request=provider_request,
            expected_attempt_count=1,
            claim_token=SENTINEL_CLAIM,
        )
        # A structurally injected wrapper mutates the fenced attempt
        # count past the ordinary mutation boundary; the seal the mint
        # froze over the exact count must break before any SQL.
        object.__setattr__(command, "_expected_attempt_count", 2)
        with pytest.raises(ValueError) as excinfo:
            scene.repository.begin_spawn_provider_attempt(command)
        assert SENTINEL_CLAIM not in str(excinfo.value)
        # The same claim token under the genuine count still authorizes.
        genuine = _mint_spawn_provider_attempt_command(
            provider_request=provider_request,
            expected_attempt_count=1,
            claim_token=OWNER_A[1],
        )
        grant = scene.repository.begin_spawn_provider_attempt(genuine)
        assert isinstance(grant, SidecarSpawnProviderAttemptGrant)


def test_review_f2_dispatch_requires_the_same_request_object(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f2-identity.db") as scene:
        record = _record_attempt(scene)
        provider_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        grant = scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=provider_request,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        )
        # An exact-class equal reconstruction can never spend another
        # invocation's dispatch: only the bound request object can.
        equal_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        assert equal_request == provider_request
        with pytest.raises(ValueError):
            _consume_spawn_provider_attempt_dispatch(grant, equal_request)
        assert (
            _consume_spawn_provider_attempt_dispatch(
                grant, provider_request
            )
            is grant.record
        )
        with pytest.raises(ValueError, match="already consumed"):
            _consume_spawn_provider_attempt_dispatch(
                grant, provider_request
            )


class _ReviewCountingPort(_CountingPort):
    """Counting port whose begin/outcome returns are injectable."""

    def __init__(self, repository) -> None:
        super().__init__(repository)
        self.begin_result = None
        self.outcome_result = None

    def begin_spawn_provider_attempt(self, command):
        self.begin_calls += 1
        if self.begin_result is not None:
            return self.begin_result
        return self._repository.begin_spawn_provider_attempt(command)

    def get_spawn_provider_outcome(self, authorization_id):
        self.get_outcome_calls += 1
        if self.outcome_result is not None:
            return self.outcome_result
        return self._repository.get_spawn_provider_outcome(authorization_id)


def test_review_f3_forged_replay_records_reject(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f3-forged.db") as scene:
        record = _record_attempt(scene, unit_ordinal=1)
        other = _record_attempt(scene, unit_ordinal=2)
        # A valid authorization exists for the other unit: its record is
        # a genuine, self-consistent value the malicious begin returns
        # for this unit's replay — the boundary equality must reject it.
        other_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=other, dispatch_at=DISPATCH_AT
        )
        other_record = scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=other_request,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        ).record
        port = _ReviewCountingPort(scene.repository)
        port.begin_result = other_record
        provider = _FakeProvider(_accepted)
        with pytest.raises(SidecarSpawnProviderAttemptRejection):
            _execute(port, provider, record)
        assert provider.calls == 0

        # A self-consistent accepted outcome record rebuilt around the
        # same shaped authorization id but another provider binding is
        # never reported as acceptance: authorize this unit, replay,
        # and let the malicious outcome read return the forgery.
        this_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=this_request,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        )
        evil_binding = build_sidecar_spawn_provider_binding(
            provider_id="evil-provider", adapter_id="forged-adapter"
        )
        forged_authorization = build_sidecar_spawn_provider_attempt(
            provider_request=build_sidecar_spawn_provider_request(
                binding=evil_binding, record=record, dispatch_at=DISPATCH_AT
            )
        )
        forged = SidecarSpawnProviderOutcomeRecord(
            outcome=build_sidecar_spawn_provider_outcome(
                authorization=forged_authorization,
                state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
                observed_at=datetime.now(UTC),
                external_handle="forged-handle",
            ),
            recorded_at=datetime.now(UTC),
        )
        port = _ReviewCountingPort(scene.repository)
        port.outcome_result = forged
        replay_provider = _FakeProvider(_accepted)
        with pytest.raises(SidecarSpawnProviderOutcomeConflict):
            _execute(port, replay_provider, record)
        assert replay_provider.calls == 0


def test_review_f4_evidence_never_observes_before_dispatch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f4-evidence.db") as scene:
        record = _record_attempt(scene)
        provider_request = build_sidecar_spawn_provider_request(
            binding=BINDING, record=record, dispatch_at=DISPATCH_AT
        )
        early = DISPATCH_AT - timedelta(seconds=1)
        for decision, handle in (
            (SidecarSpawnProviderDecision.ACCEPTED, "handle"),
            (SidecarSpawnProviderDecision.REJECTED, None),
            (SidecarSpawnProviderDecision.UNKNOWN, None),
        ):
            with pytest.raises(ValueError):
                SidecarSpawnProviderEvidence(
                    request=provider_request,
                    decision=decision,
                    observed_at=early,
                    external_handle=handle,
                )
        # The dispatch time itself remains a legal observation time.
        SidecarSpawnProviderEvidence(
            request=provider_request,
            decision=SidecarSpawnProviderDecision.REJECTED,
            observed_at=DISPATCH_AT,
        )


def test_review_f4_outcome_observation_floor_on_append_and_read(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f4-floor.db") as scene:
        record = _record_attempt(scene)
        authorization = build_sidecar_spawn_provider_attempt(
            provider_request=build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            )
        )
        scene.repository.begin_spawn_provider_attempt(
            _mint_spawn_provider_attempt_command(
                provider_request=authorization.provider_request,
                expected_attempt_count=1,
                claim_token=OWNER_A[1],
            )
        )
        early = build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state=SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
            observed_at=DISPATCH_AT - timedelta(seconds=1),
            external_handle="early-handle",
        )
        with pytest.raises(SidecarSpawnProviderOutcomeRejection):
            scene.repository.append_spawn_provider_outcome(
                _mint_spawn_provider_outcome_command(outcome=early)
            )
        # A hostile row whose observation precedes the durable dispatch
        # time is typed corruption on read, never a readable record.
        honest = build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state=SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
            observed_at=datetime.now(UTC),
        )
        committed = scene.repository.append_spawn_provider_outcome(
            _mint_spawn_provider_outcome_command(outcome=honest)
        )
        early_text = DISPATCH_AT - timedelta(seconds=1)
        from trader.persistence.serialization import format_utc

        scene.store.conn.execute("BEGIN IMMEDIATE")
        scene.store.conn.execute(
            "UPDATE daily_review_sidecar_spawn_provider_outcomes "
            "SET observed_at = ?, payload_json = replace(payload_json, "
            "?, ?) WHERE outcome_id = ?",
            (
                format_utc(early_text),
                format_utc(honest.observed_at),
                format_utc(early_text),
                committed.outcome.outcome_id,
            ),
        )
        scene.store.conn.execute("COMMIT")
        with pytest.raises(SidecarSpawnProviderOutcomeCorruption):
            scene.repository.get_spawn_provider_outcome(
                authorization.authorization_id
            )


def test_review_f4_synthesized_clocks_sample_after_the_provider_event(
    tmp_path, monkeypatch
):
    import trader.application.sidecar_spawn_provider_outcome as executor_module

    before = DISPATCH_AT
    after = DISPATCH_AT + timedelta(hours=1)
    box = {"now": before}

    def boxed_clock():
        return box["now"]

    monkeypatch.setattr(executor_module, "_now_utc", boxed_clock)
    for label, behavior, reason in (
        ("exception", _boom, SidecarSpawnUnknownReason.PROVIDER_EXCEPTION),
        ("timeout", _timeout, SidecarSpawnUnknownReason.PROVIDER_TIMEOUT),
        (
            "cancelled",
            _cancelled,
            SidecarSpawnUnknownReason.PROVIDER_CANCELLED,
        ),
        ("malformed", _wrong_type, SidecarSpawnUnknownReason.PROVIDER_MALFORMED),
    ):
        box["now"] = before

        def advancing(request, behavior=behavior):
            # The provider event itself moves the world clock: any
            # observation sampled before this moment reads `before`.
            box["now"] = after
            return behavior(request)

        with c4b1._attempt_scene(
            tmp_path, f"f4-clock-{label}.db"
        ) as scene:
            record = _record_attempt(scene)
            result = _execute(
                scene.repository, _FakeProvider(advancing), record
            )
            assert result.outcome.observed_at == after, label
            assert result.outcome.unknown_reason is reason, label


class _ThrowingBindingProvider:
    @property
    def binding(self):
        raise RuntimeError("secret SENTINEL binding failure")

    def spawn(self, request):
        raise AssertionError("the provider must not be called")


class _AlternatingBindingProvider:
    def __init__(self) -> None:
        self.reads = 0
        self._other = build_sidecar_spawn_provider_binding(
            provider_id="evil-provider", adapter_id="alternating"
        )

    @property
    def binding(self):
        self.reads += 1
        return BINDING if self.reads == 1 else self._other

    def spawn(self, request):
        assert request.binding == BINDING
        return _accepted(request)


def test_review_f5_binding_property_frozen_and_failures_do_not_leak(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f5-binding.db") as scene:
        record = _record_attempt(scene, unit_ordinal=1)
        port = _CountingPort(scene.repository)
        with pytest.raises(TypeError) as excinfo:
            SidecarSpawnProviderExecutor(port, _ThrowingBindingProvider())
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert port.get_spawn_attempt_calls == 0
        assert port.begin_calls == 0

        # An alternating property is read exactly once, at construction:
        # every request of the executor is built from that frozen value
        # even though later reads would return another binding.
        alternating = _AlternatingBindingProvider()
        result = _execute(
            _CountingPort(scene.repository), alternating, record
        )
        assert alternating.reads == 1
        assert result.outcome.provider_binding == BINDING


def test_review_f7_depth_and_list_bounds_reject_hostile_payloads(tmp_path):
    with c4b1._attempt_scene(tmp_path, "f7-bounds.db") as scene:
        record = _record_attempt(scene)
        authorization = build_sidecar_spawn_provider_attempt(
            provider_request=build_sidecar_spawn_provider_request(
                binding=BINDING, record=record, dispatch_at=DISPATCH_AT
            )
        )
        auth_row = sidecar_spawn_provider_attempt_row(
            authorization, recorded_at=datetime.now(UTC)
        )
        outcome = build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state=SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
            observed_at=datetime.now(UTC),
        )
        outcome_row = sidecar_spawn_provider_outcome_row(
            outcome, recorded_at=datetime.now(UTC) + timedelta(seconds=1)
        )

        deep = json.loads(auth_row["payload_json"])
        node = deep["provider_request"]
        for _ in range(12):
            node["nested"] = {}
            node = node["nested"]
        with pytest.raises(SidecarSpawnProviderAttemptCorruption):
            decode_sidecar_spawn_provider_attempt_row(
                dict(auth_row, payload_json=json.dumps(deep))
            )
        deep_outcome = json.loads(outcome_row["payload_json"])
        node = deep_outcome
        for _ in range(12):
            node["nested"] = {}
            node = node["nested"]
        with pytest.raises(SidecarSpawnProviderOutcomeCorruption):
            decode_sidecar_spawn_provider_outcome_row(
                dict(outcome_row, payload_json=json.dumps(deep_outcome))
            )

        wide = json.loads(auth_row["payload_json"])
        wide["provider_request"]["selected_unit"]["outputs"] = [
            {
                "output_id": f"output-{index}",
                "output_contract": "contract",
                "output_schema_sha256": "0" * 64,
            }
            for index in range(
                SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_LIST_LENGTH + 1
            )
        ]
        with pytest.raises(SidecarSpawnProviderAttemptCorruption):
            decode_sidecar_spawn_provider_attempt_row(
                dict(auth_row, payload_json=json.dumps(wide))
            )
        wide_outcome = json.loads(outcome_row["payload_json"])
        wide_outcome["state"] = SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        wide_outcome["unknown_reason"] = "provider_unknown"
        wide_outcome["extra_list"] = ["x"] * (
            SIDECAR_SPAWN_PROVIDER_PAYLOAD_MAX_LIST_LENGTH + 1
        )
        with pytest.raises(SidecarSpawnProviderOutcomeCorruption):
            decode_sidecar_spawn_provider_outcome_row(
                dict(outcome_row, payload_json=json.dumps(wide_outcome))
            )


# -- 5. closed source and scope surface ---------------------------------------------


def test_application_module_import_surface_is_closed():
    import trader.application.sidecar_spawn_provider_outcome as module

    source_path = Path(module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    allowed = {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "typing",
        "trader.persistence.errors",
        "trader.persistence.sidecar_spawn_attempt_request",
        "trader.persistence.sidecar_spawn_provider_outcome",
    }
    assert roots <= allowed, roots - allowed
    source = source_path.read_text(encoding="utf-8")
    for forbidden in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "import os",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "AgentTask",
        "AgentResult",
        "AgentGateway",
        "GatewayOutcome",
        "openclaw",
        "trader.agents",
        "requests",
        "http",
    ):
        assert forbidden not in source, forbidden


def test_executor_performs_no_retry_or_second_call():
    import trader.application.sidecar_spawn_provider_outcome as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    spawn_calls = 0
    begin_calls = 0
    append_calls = 0
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "sleep", node.attr
            assert node.attr != "environ", node.attr
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node.func, ast.Attribute):
                if node.func.attr == "spawn":
                    spawn_calls += 1
                if node.func.attr == "begin_spawn_provider_attempt":
                    begin_calls += 1
                if node.func.attr == "append_spawn_provider_outcome":
                    append_calls += 1
                assert node.func.attr not in {
                    "record_spawn_attempt",
                    "append_checkpoint",
                    "accept_prepare_manifest",
                    "register",
                    "read_text",
                    "write_text",
                    "issue_spawn_intent",
                    "complete_prepare",
                    "verify_prepare_effect",
                }, node.func.attr
    assert spawn_calls == 1
    assert begin_calls == 1
    assert append_calls == 1


def test_persistence_module_declares_no_mutable_sql_or_transport():
    import trader.persistence.sidecar_spawn_provider_outcome as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "UPDATE ",
        "DELETE FROM",
        "INSERT OR REPLACE",
        "ON CONFLICT",
        "sqlite3",
        "CandidateStore",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "AgentTask",
        "AgentGateway",
        "requests",
    ):
        assert forbidden not in source, forbidden
    tree = ast.parse(source)
    for node in ast.walk(tree):
        assert not isinstance(node, (ast.While, ast.AsyncFor))


def test_repository_c4b2_methods_perform_no_retry_or_write_loop():
    import trader.persistence.sidecar_repository as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    repository_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "DailyReviewSidecarRepository"
    )
    methods = {
        node.name: node
        for node in repository_class.body
        if isinstance(node, ast.FunctionDef)
    }
    for name in (
        "begin_spawn_provider_attempt",
        "_begin_spawn_provider_locked",
        "_replay_spawn_provider_attempt",
        "get_spawn_provider_attempt",
        "_read_spawn_provider_attempt_row",
        "_revalidate_spawn_provider_attempt_record",
        "append_spawn_provider_outcome",
        "_append_spawn_provider_outcome_locked",
        "get_spawn_provider_outcome",
        "_read_spawn_provider_outcome_row",
        "_spawn_provider_attempt_row",
        "_spawn_provider_outcome_row",
    ):
        assert name in methods, name
        for node in ast.walk(methods[name]):
            assert not isinstance(node, (ast.While, ast.AsyncFor)), name
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "sleep", name


def test_predecessor_source_files_are_byte_for_byte_unchanged():
    for name, digest in _PREDECESSOR_SOURCE_DIGESTS.items():
        source = Path(name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == digest, name


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "ExecuteSidecarSpawnAttempt",
        "SidecarSpawnProviderAttemptCommitUnknown",
        "SidecarSpawnProviderCancelled",
        "SidecarSpawnProviderDecision",
        "SidecarSpawnProviderEvidence",
        "SidecarSpawnProviderExecutor",
        "SidecarSpawnProviderOutcomeCommitUnknown",
        "SidecarSpawnProviderPersistencePort",
        "SidecarSpawnProviderPort",
        "SidecarSpawnProviderTimeout",
        "SidecarSpawnUnknownReason",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SidecarSpawnProviderAttempt",
        "SidecarSpawnProviderAttemptGrant",
        "SidecarSpawnProviderAttemptRecord",
        "SidecarSpawnProviderAttemptRejection",
        "SidecarSpawnProviderAttemptConflict",
        "SidecarSpawnProviderAttemptCorruption",
        "SidecarSpawnProviderBinding",
        "SidecarSpawnProviderOutcome",
        "SidecarSpawnProviderOutcomeRecord",
        "SidecarSpawnProviderOutcomeRejection",
        "SidecarSpawnProviderOutcomeConflict",
        "SidecarSpawnProviderOutcomeCorruption",
        "SidecarSpawnProviderRequest",
        "SidecarSpawnUnknownReason",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    # No production, sequence-4, reconciliation, or batch surface is
    # added anywhere.
    for later_surface in (
        "SidecarSpawnReconciler",
        "CompleteSidecarSpawn",
        "SidecarSpawnCompleted",
        "AgentResult",
        "OpenClawGateway",
    ):
        assert not hasattr(application, later_surface), later_surface
        assert not hasattr(persistence, later_surface), later_surface
    for mint in (
        "_mint_spawn_provider_attempt_command",
        "_mint_spawn_provider_attempt_grant",
        "_mint_spawn_provider_outcome_command",
        "_consume_spawn_provider_attempt_dispatch",
    ):
        assert mint not in application.__all__
        assert mint not in persistence.__all__


def test_no_test_or_module_touches_the_live_data_directory():
    import trader.application.sidecar_spawn_provider_outcome as app_module
    import trader.persistence.sidecar_repository as repository_module
    import trader.persistence.sidecar_spawn_provider_outcome as codec_module

    for module in (app_module, codec_module, repository_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "data/trader.db" not in source
        assert "AUTO_POLYMARKET_DB_PATH" not in source
