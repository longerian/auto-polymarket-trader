"""Hermetic V3-04V3c4b3b terminal per-unit spawn-effect proof tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the c4b3b boundary against
the real strict repository reads over genuine durable c4b2 provider
attempt/outcome pairs and c4b3a reconciliation histories minted by the
unchanged predecessor chain, loaded file-direct from the focused c4b2
suite: the complete terminal-original/terminal-reconciled matrix with
exact original-versus-reconciled truth, exact replay with the same
proof id/fingerprint, the exact one-read order with immediate
fail-closed stops, full pair/history revalidation under every hostile
shape (wrong class, drift, aliasing, foreign binding, conflicting or
post-terminal history, nonempty history for a terminal original),
rejected-as-no-spawn-effect truth, the one-object proof capability
defenses (direct construction, clone, replace, copy, pickle, subclass,
duck types, reused capability, reflective mutation), secret-safe fixed
errors and reprs, distinct store failure/absence/unresolved outcomes,
and the closed source/import/API surface — including byte-for-byte
predecessor source identity. Only hermetic in-memory fake sources run
here; no real provider, network, process, credential,
filesystem-under-test, Agent, backend, runtime, spawn call, V2, or
production surface is touched, no write is ever performed by the
verifier, and exactly-once external effects are never claimed.
"""

import ast
import contextlib
import copy
import dataclasses
import hashlib
import importlib.util
import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.application import (
    SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX,
    SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA,
    SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
    SidecarSpawnEffectDisposition,
    SidecarSpawnEffectProof,
    SidecarSpawnEffectProofRejection,
    SidecarSpawnEffectProofSource,
    SidecarSpawnEffectVerifier,
    SidecarSpawnEffectVerifierIdentity,
    VerifySidecarSpawnEffectRequest,
)
from trader.application.sidecar_spawn_effect_proof import (
    _validate_genuine_spawn_effect_proof,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import SidecarStoreError
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    build_sidecar_spawn_provider_binding,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    SidecarSpawnProviderReconciliationObservationRecord,
    SidecarSpawnProviderReconciliationUnknownReason,
    _mint_spawn_provider_reconciliation_command,
    build_sidecar_spawn_provider_reconciliation_binding,
    build_sidecar_spawn_provider_reconciliation_observation,
    build_sidecar_spawn_provider_reconciliation_request,
)

# The focused c4b2 suite is the single source of the genuine
# predecessor scene harness; loading it file-direct keeps this suite
# synchronized with the real c4a/c4b1/c4b2 chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4b2_spawn_effect_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_spawn_provider_outcome.py",
)
c4b2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4b2)
c4b1 = c4b2.c4b1

NOW = c4b1.NOW
DISPATCH_AT = c4b2.DISPATCH_AT
OWNER_A = c4b1.OWNER_A
BINDING = c4b2.BINDING
RECONCILIATION_BINDING = (
    build_sidecar_spawn_provider_reconciliation_binding(
        spawn_provider_binding=BINDING
    )
)
OTHER_PROVIDER_BINDING = build_sidecar_spawn_provider_binding(
    provider_id="evil-provider", adapter_id="hostile-adapter"
)
OTHER_RECONCILIATION_BINDING = (
    build_sidecar_spawn_provider_reconciliation_binding(
        spawn_provider_binding=OTHER_PROVIDER_BINDING
    )
)

#: Predecessor source digests at the frozen plan commit 17a30df; this
#: slice must leave every one of these modules byte-for-byte unchanged.
_PREDECESSOR_SOURCE_DIGESTS = {
    "trader/application/sidecar_spawn_intent.py": (
        "ea758b1ba68d33a3ccf446a44d18d10d14371964d17e80b04f24077a68fed126"
    ),
    "trader/application/sidecar_spawn_attempt_request.py": (
        "e77eefb5d3ec1c48c4acd941f5f30a38396ea7c6819d2addad585e3fa6d1ef24"
    ),
    "trader/application/sidecar_spawn_provider_outcome.py": (
        "cdb6ce6fe7c810c59407f6bd7e7282fe4ed0834a258604cbe7e01bb31e80b9c7"
    ),
    "trader/application/sidecar_spawn_provider_reconciliation.py": (
        "8b8047c0e7fa0a4e641d91f4c6fc8837b5a35939bdb8a510fa6e4aa95a60292e"
    ),
    "trader/persistence/sidecar_spawn_attempt_request.py": (
        "1f763caf532760daa9aaa94938dc6d79400c150310d9ab80dcdd7f96feea2355"
    ),
    "trader/persistence/sidecar_spawn_provider_outcome.py": (
        "60cfbcdbaf839048b307c9b518589a54f2fcdf376a225b84ae7e9a315891a24b"
    ),
    "trader/persistence/sidecar_spawn_provider_reconciliation.py": (
        "788f46eb4f3daf9aee0e244ca2e83279f2f1ed0c9843ada8acbe6f705e78fd41"
    ),
    "trader/persistence/sidecar_checkpoint.py": (
        "104961c9b006c55a7cf27e23b71c0c91345b3dc09a6736fd912bc895ba9700d2"
    ),
    "trader/persistence/sidecar_prepare_manifest.py": (
        "84f51da806dc06840a2cc125834c5124d055f4630eb52d4e48d95c5fb8e4ec76"
    ),
    "trader/persistence/serialization.py": (
        "f45792bd8808c73c76597fd747faa6352a4e7bfdde3e433cf94a695d0080c036"
    ),
    "trader/persistence/job_repository.py": (
        "53921a932aa56891e4a4266f6e2a6685ceaa7ecb201371cdcca97d42b50dd698"
    ),
    "trader/persistence/job_events.py": (
        "88ef2035f75e3130b451abe1641e3b1839cb7d3d2ad18f91519e8efe9807bb6f"
    ),
}


# -- scene and fake plumbing ---------------------------------------------------------


@contextlib.contextmanager
def _terminal_original_scene(
    tmp_path, name, behavior, expected_state
):
    """One genuine c4b2 dispatch ending in an immutable terminal
    original outcome."""

    with c4b1._attempt_scene(tmp_path, name) as scene:
        record = c4b2._record_attempt(scene)
        outcome_record = c4b2._execute(
            scene.repository, c4b2._FakeProvider(behavior), record
        )
        assert outcome_record.outcome.state == expected_state
        attempt_record = scene.repository.get_spawn_provider_attempt(
            outcome_record.outcome.provider_idempotency_key
        )
        yield SimpleNamespace(
            scene=scene,
            record=record,
            attempt_record=attempt_record,
            outcome_record=outcome_record,
        )


@contextlib.contextmanager
def _original_unknown_scene(tmp_path, name):
    """One genuine c4b2 dispatch ending in an immutable UNKNOWN outcome.

    Runs the unchanged predecessor chain over a brand-new isolated
    scene so the returned pair is always the one genuine durable c4b2
    attempt/outcome pair this slice consumes.
    """

    with _terminal_original_scene(
        tmp_path,
        name,
        c4b2._provider_unknown,
        SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    ) as pair:
        yield pair


_LAST_OBSERVED_AT: datetime | None = None


def _fresh_observed_at() -> datetime:
    """One strictly increasing observation time the store will accept.

    Each sample sits at the current UTC clock (never in the future
    relative to the store's own commit clock) and strictly after the
    previous sample, so canonical strict ordering never depends on
    clock-resolution luck.
    """

    global _LAST_OBSERVED_AT
    now = datetime.now(UTC)
    if _LAST_OBSERVED_AT is not None and now <= _LAST_OBSERVED_AT:
        now = _LAST_OBSERVED_AT + timedelta(microseconds=1)
    _LAST_OBSERVED_AT = now
    return now


def _observation_for(pair, *, state, **kwargs):
    """One constructor-valid observation over the canonical request."""

    request = build_sidecar_spawn_provider_reconciliation_request(
        binding=RECONCILIATION_BINDING,
        attempt_record=pair.attempt_record,
        outcome_record=pair.outcome_record,
    )
    return build_sidecar_spawn_provider_reconciliation_observation(
        request=request,
        state=state,
        provider_observed_at=kwargs.pop(
            "provider_observed_at", _fresh_observed_at()
        ),
        **kwargs,
    )


def _unknown_observation(pair, **kwargs):
    return _observation_for(
        pair,
        state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
        unknown_reason=(
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_UNKNOWN
        ),
        **kwargs,
    )


def _append(pair, observation):
    """Append one genuine immutable observation through the unchanged
    c4b3a repository transaction."""

    return pair.scene.repository.append_spawn_provider_reconciliation(
        _mint_spawn_provider_reconciliation_command(
            observation=observation
        )
    )


def _verify(source, attempt_record, outcome_record):
    return SidecarSpawnEffectVerifier(source).verify_spawn_effect(
        VerifySidecarSpawnEffectRequest(
            attempt_record=attempt_record,
            outcome_record=outcome_record,
        )
    )


class _CountingSource:
    """Test-only source wrapper recording call order and counts."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls: list[str] = []

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _FixedHistorySource(_CountingSource):
    """Test-only source returning one fixed history value."""

    def __init__(self, repository, history_value) -> None:
        super().__init__(repository)
        self._history_value = history_value

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        return self._history_value


class _FailingReadSource(_CountingSource):
    """Test-only source failing one read with an injected exception."""

    def __init__(self, repository, *, fail_at, error) -> None:
        super().__init__(repository)
        self._fail_at = fail_at
        self._error = error

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        if self._fail_at == "attempt":
            raise self._error
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        if self._fail_at == "outcome":
            raise self._error
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        if self._fail_at == "history":
            raise self._error
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _AbsentReadSource(_CountingSource):
    """Test-only source answering one read with absence."""

    def __init__(self, repository, *, absent_at) -> None:
        super().__init__(repository)
        self._absent_at = absent_at

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        if self._absent_at == "attempt":
            return None
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        if self._absent_at == "outcome":
            return None
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )


# -- 1. terminal truth and exact replay ------------------------------------------------


def test_original_accepted_mints_terminal_original_accepted_proof(tmp_path):
    with _terminal_original_scene(
        tmp_path,
        "orig-accepted.db",
        c4b2._accepted,
        SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    ) as pair:
        source = _CountingSource(pair.scene.repository)
        proof = _verify(
            source, pair.attempt_record, pair.outcome_record
        )
        assert proof.proof_contract_version == 1
        assert proof.verifier_identity is (
            SidecarSpawnEffectVerifierIdentity.SPAWN_C4B2_C4B3A_TERMINAL
        )
        assert proof.verifier_version == 1
        assert proof.proof_source is (
            SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
        )
        assert proof.effect_disposition is (
            SidecarSpawnEffectDisposition.ACCEPTED
        )
        assert proof.justified_external_handle == "spawn-run-1"
        assert proof.terminal_observation_id is None
        assert proof.terminal_observation_fingerprint is None
        assert proof.reconciliation_history == ()
        assert proof.attempt_record == pair.attempt_record
        assert proof.outcome_record == pair.outcome_record
        assert proof.proof_id.startswith(SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX)
        # The exact one-read order, each method exactly once, including
        # the history read for a terminal original outcome.
        assert source.calls == ["attempt", "outcome", "history"]


def test_original_rejected_mints_terminal_original_rejected_proof(tmp_path):
    with _terminal_original_scene(
        tmp_path,
        "orig-rejected.db",
        c4b2._rejected,
        SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    ) as pair:
        proof = _verify(
            _CountingSource(pair.scene.repository),
            pair.attempt_record,
            pair.outcome_record,
        )
        assert proof.proof_source is (
            SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
        )
        assert proof.effect_disposition is (
            SidecarSpawnEffectDisposition.REJECTED
        )
        # Rejection stays no-spawn-effect truth: never a handle, never
        # an invented reconciliation value.
        assert proof.justified_external_handle is None
        assert proof.terminal_observation_id is None
        assert proof.reconciliation_history == ()
        assert proof.outcome_record.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_REJECTED_STATE
        )


def test_reconciled_accepted_mints_terminal_reconciled_proof(tmp_path):
    with _original_unknown_scene(tmp_path, "rec-accepted.db") as pair:
        first = _append(pair, _unknown_observation(pair))
        second = _append(pair, _unknown_observation(pair))
        terminal = _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-1",
            ),
        )
        history = pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        )
        assert len(history) == 3
        proof = _verify(
            _CountingSource(pair.scene.repository),
            pair.attempt_record,
            pair.outcome_record,
        )
        # Original-versus-reconciled truth: the original stays visibly
        # UNKNOWN and the complete bounded history stays attached.
        assert proof.outcome_record.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        )
        assert proof.proof_source is (
            SidecarSpawnEffectProofSource.TERMINAL_RECONCILED
        )
        assert proof.effect_disposition is (
            SidecarSpawnEffectDisposition.ACCEPTED
        )
        assert proof.justified_external_handle == "reconciled-run-1"
        assert proof.terminal_observation_id == (
            terminal.observation.observation_id
        )
        assert proof.terminal_observation_fingerprint == (
            terminal.observation.observation_fingerprint
        )
        assert proof.reconciliation_history == (first, second, terminal)
        assert proof.reconciliation_history == history


def test_reconciled_rejected_mints_terminal_reconciled_proof(tmp_path):
    with _original_unknown_scene(tmp_path, "rec-rejected.db") as pair:
        _append(pair, _unknown_observation(pair))
        terminal = _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
            ),
        )
        proof = _verify(
            _CountingSource(pair.scene.repository),
            pair.attempt_record,
            pair.outcome_record,
        )
        assert proof.proof_source is (
            SidecarSpawnEffectProofSource.TERMINAL_RECONCILED
        )
        assert proof.effect_disposition is (
            SidecarSpawnEffectDisposition.REJECTED
        )
        assert proof.justified_external_handle is None
        assert proof.terminal_observation_id == (
            terminal.observation.observation_id
        )
        assert len(proof.reconciliation_history) == 2


def test_exact_replay_mints_the_same_semantic_proof(tmp_path):
    with _original_unknown_scene(tmp_path, "replay.db") as pair:
        _append(pair, _unknown_observation(pair))
        _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-1",
            ),
        )
        source = _CountingSource(pair.scene.repository)
        first = _verify(
            source, pair.attempt_record, pair.outcome_record
        )
        second = _verify(
            source, pair.attempt_record, pair.outcome_record
        )
        # Read-only replay: a new genuine object with the same content
        # address, never duplicate spawn or checkpoint authority.
        assert first is not second
        assert first == second
        assert hash(first) == hash(second)
        assert first.proof_id == second.proof_id
        assert first.proof_fingerprint == second.proof_fingerprint
        assert source.calls == [
            "attempt",
            "outcome",
            "history",
        ] * 2
        _validate_genuine_spawn_effect_proof(first)
        _validate_genuine_spawn_effect_proof(second)
        # The same scene re-verified after a store close/reopen keeps
        # the exact content address: exact durable replay.
        pair.scene.store.close()
        with CandidateStore.open(tmp_path / "replay.db") as reopened:
            repository = reopened.sidecar_repository()
            attempt = repository.get_spawn_provider_attempt(
                pair.outcome_record.outcome.provider_idempotency_key
            )
            outcome = repository.get_spawn_provider_outcome(
                attempt.authorization.authorization_id
            )
            after = _verify(repository, attempt, outcome)
            assert after == first
            assert after.proof_id == first.proof_id
            assert after.proof_fingerprint == first.proof_fingerprint


def test_scene_change_produces_a_different_proof_identity(tmp_path):
    with _original_unknown_scene(tmp_path, "identity-a.db") as pair:
        terminal = _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-1",
            ),
        )
        proof_a = _verify(
            pair.scene.repository, pair.attempt_record, pair.outcome_record
        )
        # A different selected unit under the same intent is a
        # different spawn scene and can never share the proof identity.
        second_record = c4b2._record_attempt(pair.scene, unit_ordinal=2)
        second_outcome = c4b2._execute(
            pair.scene.repository,
            c4b2._FakeProvider(c4b2._provider_unknown),
            second_record,
        )
        second_attempt = pair.scene.repository.get_spawn_provider_attempt(
            second_outcome.outcome.provider_idempotency_key
        )
        _append(
            SimpleNamespace(
                scene=pair.scene,
                attempt_record=second_attempt,
                outcome_record=second_outcome,
            ),
            _observation_for(
                SimpleNamespace(
                    scene=pair.scene,
                    attempt_record=second_attempt,
                    outcome_record=second_outcome,
                ),
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-2",
            ),
        )
        proof_b = _verify(
            pair.scene.repository, second_attempt, second_outcome
        )
        assert proof_a != proof_b
        assert proof_a.proof_id != proof_b.proof_id
        assert proof_a.proof_fingerprint != proof_b.proof_fingerprint
        assert proof_a.justified_external_handle == "reconciled-run-1"
        assert proof_b.justified_external_handle == "reconciled-run-2"
        assert terminal.observation.external_handle == "reconciled-run-1"


def test_unknown_without_terminal_truth_never_mints(tmp_path):
    with _original_unknown_scene(tmp_path, "unresolved.db") as pair:
        source = _CountingSource(pair.scene.repository)
        # Absent (empty) history.
        with pytest.raises(SidecarSpawnEffectProofRejection) as empty:
            _verify(source, pair.attempt_record, pair.outcome_record)
        # Unknown-only history, including a longer prefix.
        _append(pair, _unknown_observation(pair))
        with pytest.raises(SidecarSpawnEffectProofRejection) as single:
            _verify(source, pair.attempt_record, pair.outcome_record)
        _append(pair, _unknown_observation(pair))
        _append(pair, _unknown_observation(pair))
        with pytest.raises(SidecarSpawnEffectProofRejection) as triple:
            _verify(source, pair.attempt_record, pair.outcome_record)
        # Distinct fixed unresolved text; terminal truth absent stays
        # distinct from failure and absence.
        messages = {
            str(empty.value),
            str(single.value),
            str(triple.value),
        }
        assert messages == {str(triple.value)}
        assert "no spawn effect proof is minted" in str(triple.value)


# -- 2. reads, mismatch, conflict, and aliasing ---------------------------------------


@pytest.mark.parametrize(
    ("fail_at", "expected_calls"),
    [
        ("attempt", ["attempt"]),
        ("outcome", ["attempt", "outcome"]),
        ("history", ["attempt", "outcome", "history"]),
    ],
)
def test_source_failure_stops_immediately_with_no_later_read(
    tmp_path, fail_at, expected_calls
):
    with _original_unknown_scene(tmp_path, f"stop-{fail_at}.db") as pair:
        source = _FailingReadSource(
            pair.scene.repository,
            fail_at=fail_at,
            error=RuntimeError("secret SENTINEL read failure"),
        )
        with pytest.raises(SidecarSpawnEffectProofRejection) as excinfo:
            _verify(source, pair.attempt_record, pair.outcome_record)
        assert source.calls == expected_calls
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__


def test_every_invocation_reads_each_source_method_exactly_once_in_order(
    tmp_path,
):
    with _original_unknown_scene(tmp_path, "counts.db") as pair:
        _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-1",
            ),
        )
        source = _CountingSource(pair.scene.repository)
        _verify(source, pair.attempt_record, pair.outcome_record)
        assert source.calls == ["attempt", "outcome", "history"]
        # The history read happens even for a terminal original.
        with _terminal_original_scene(
            tmp_path,
            "counts-terminal.db",
            c4b2._accepted,
            SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
        ) as terminal_pair:
            terminal_source = _CountingSource(terminal_pair.scene.repository)
            _verify(
                terminal_source,
                terminal_pair.attempt_record,
                terminal_pair.outcome_record,
            )
            assert terminal_source.calls == [
                "attempt",
                "outcome",
                "history",
            ]


def test_absent_durable_rows_fail_closed_distinctly(tmp_path):
    with _original_unknown_scene(tmp_path, "absent.db") as pair:
        absent_attempt = _AbsentReadSource(
            pair.scene.repository, absent_at="attempt"
        )
        with pytest.raises(SidecarSpawnEffectProofRejection) as attempt_info:
            _verify(
                absent_attempt, pair.attempt_record, pair.outcome_record
            )
        absent_outcome = _AbsentReadSource(
            pair.scene.repository, absent_at="outcome"
        )
        with pytest.raises(SidecarSpawnEffectProofRejection) as outcome_info:
            _verify(
                absent_outcome, pair.attempt_record, pair.outcome_record
            )
        assert str(attempt_info.value) != str(outcome_info.value)
        assert "authorization is absent" in str(attempt_info.value)
        assert "original outcome is absent" in str(outcome_info.value)
        for excinfo in (attempt_info, outcome_info):
            assert "SENTINEL" not in str(excinfo.value)


def test_expected_pair_must_equal_the_durable_pair(tmp_path):
    with _original_unknown_scene(tmp_path, "equality.db") as pair:
        # A tampered exact-class expectation whose store-observed
        # commit time differs is still constructor-valid, so only the
        # durable equality proof rejects it.
        tampered = dataclasses.replace(
            pair.attempt_record,
            recorded_at=pair.attempt_record.recorded_at
            + timedelta(microseconds=1),
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _verify(
                _CountingSource(pair.scene.repository),
                tampered,
                pair.outcome_record,
            )
        # A different valid pair from a different genuine scene.
        with _original_unknown_scene(tmp_path, "equality-other.db") as other:
            with pytest.raises(ValueError):
                VerifySidecarSpawnEffectRequest(
                    attempt_record=pair.attempt_record,
                    outcome_record=other.outcome_record,
                )
            with pytest.raises(SidecarSpawnEffectProofRejection):
                _verify(
                    _CountingSource(pair.scene.repository),
                    other.attempt_record,
                    other.outcome_record,
                )
        # A durable attempt read returning a wrong type never equals.
        class _WrongTypeSource(_CountingSource):
            def get_spawn_provider_attempt(self, key):
                self.calls.append("attempt")
                return SimpleNamespace(
                    authorization=pair.attempt_record.authorization,
                    recorded_at=pair.attempt_record.recorded_at,
                )

        with pytest.raises(SidecarSpawnEffectProofRejection):
            _verify(
                _WrongTypeSource(pair.scene.repository),
                pair.attempt_record,
                pair.outcome_record,
            )


def test_request_is_a_pure_expectation_that_must_bind(tmp_path):
    with _original_unknown_scene(tmp_path, "request.db") as pair:
        # Wrong record types, subclasses by duck type, and a pair whose
        # outcome does not bind the attempt reject at construction.
        for hostile in (
            None,
            SimpleNamespace(),
            7,
        ):
            with pytest.raises(ValueError):
                VerifySidecarSpawnEffectRequest(
                    attempt_record=hostile,
                    outcome_record=pair.outcome_record,
                )
            with pytest.raises(ValueError):
                VerifySidecarSpawnEffectRequest(
                    attempt_record=pair.attempt_record,
                    outcome_record=hostile,
                )
        with _original_unknown_scene(tmp_path, "request-other.db") as other:
            with pytest.raises(ValueError):
                VerifySidecarSpawnEffectRequest(
                    attempt_record=pair.attempt_record,
                    outcome_record=other.outcome_record,
                )
        request = VerifySidecarSpawnEffectRequest(
            attempt_record=pair.attempt_record,
            outcome_record=pair.outcome_record,
        )
        assert repr(request) == "<sidecar spawn-effect verification request>"
        # Verifier entry independently requires the exact request class
        # and reruns the complete expectation validation.
        verifier = SidecarSpawnEffectVerifier(pair.scene.repository)
        for hostile in (
            None,
            (pair.attempt_record, pair.outcome_record),
            {
                "attempt_record": pair.attempt_record,
                "outcome_record": pair.outcome_record,
            },
            SimpleNamespace(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            ),
        ):
            with pytest.raises(TypeError):
                verifier.verify_spawn_effect(hostile)
        # A reflectively mutated expectation record that no longer
        # constructs rejects at entry before any source read.
        mutated = VerifySidecarSpawnEffectRequest(
            attempt_record=pair.attempt_record,
            outcome_record=pair.outcome_record,
        )
        with _original_unknown_scene(tmp_path, "request-mutated.db") as other:
            object.__setattr__(
                mutated,
                "outcome_record",
                other.outcome_record,
            )
            with pytest.raises(TypeError):
                verifier.verify_spawn_effect(mutated)
        # A still-valid drifted expectation passes entry validation
        # but never the durable equality proof.
        drifted = VerifySidecarSpawnEffectRequest(
            attempt_record=pair.attempt_record,
            outcome_record=pair.outcome_record,
        )
        object.__setattr__(
            drifted,
            "attempt_record",
            dataclasses.replace(
                pair.attempt_record,
                recorded_at=pair.attempt_record.recorded_at
                + timedelta(microseconds=1),
            ),
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            verifier.verify_spawn_effect(drifted)


def test_verifier_requires_the_complete_read_source(tmp_path):
    with _original_unknown_scene(tmp_path, "source.db"):
        for hostile in (
            None,
            object(),
            SimpleNamespace(
                get_spawn_provider_attempt=lambda key: None,
                get_spawn_provider_outcome=lambda key: None,
            ),
        ):
            with pytest.raises(TypeError):
                SidecarSpawnEffectVerifier(hostile)


def _canonical_history_record(
    pair,
    *,
    state: str,
    provider_observed_at,
    external_handle=None,
):
    """One constructor-valid observation record over the canonical
    request of the exact genuine pair."""

    observation = _observation_for(
        pair,
        state=state,
        provider_observed_at=provider_observed_at,
        external_handle=external_handle,
        **(
            {}
            if state != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
            else {
                "unknown_reason": (
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_UNKNOWN
                )
            }
        ),
    )
    return SidecarSpawnProviderReconciliationObservationRecord(
        observation=observation,
        recorded_at=provider_observed_at + timedelta(seconds=1),
    )


@pytest.mark.parametrize(
    "label",
    [
        "not-a-tuple",
        "over-bound",
        "wrong-class",
        "constructor-invalid",
        "duplicate-ids",
        "out-of-order",
        "two-terminals",
        "post-terminal-unknown",
        "foreign-binding-request",
    ],
)
def test_hostile_history_shapes_fail_closed(tmp_path, label):
    with _original_unknown_scene(tmp_path, f"hist-{label}.db") as pair:
        base = datetime.now(UTC)
        early = _canonical_history_record(
            pair,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
            provider_observed_at=base,
        )
        later = _canonical_history_record(
            pair,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
            provider_observed_at=base + timedelta(seconds=1),
        )
        invalid = _canonical_history_record(
            pair,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
            provider_observed_at=base,
        )
        object.__setattr__(
            invalid,
            "recorded_at",
            invalid.observation.provider_observed_at
            - timedelta(microseconds=1),
        )
        terminal_a = _canonical_history_record(
            pair,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
            provider_observed_at=base,
            external_handle="terminal-a",
        )
        terminal_b = _canonical_history_record(
            pair,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
            provider_observed_at=base + timedelta(seconds=1),
            external_handle="terminal-b",
        )
        post_terminal = _canonical_history_record(
            pair,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
            provider_observed_at=base + timedelta(seconds=2),
        )
        # A pair-compatible but different canonical request rebuilt
        # around a foreign reconciliation binding.
        drifted_request = (
            build_sidecar_spawn_provider_reconciliation_request(
                binding=OTHER_RECONCILIATION_BINDING,
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        )
        drifted = SidecarSpawnProviderReconciliationObservationRecord(
            observation=(
                build_sidecar_spawn_provider_reconciliation_observation(
                    request=drifted_request,
                    state=(
                        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
                    ),
                    provider_observed_at=base,
                    external_handle="drifted-run",
                )
            ),
            recorded_at=base + timedelta(seconds=1),
        )
        values = {
            "not-a-tuple": [early],
            "over-bound": (early,) * (
                SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY + 1
            ),
            "wrong-class": (SimpleNamespace(observation=None),),
            "constructor-invalid": (invalid,),
            "duplicate-ids": (early, early),
            "out-of-order": (later, early),
            "two-terminals": (terminal_a, terminal_b),
            "post-terminal-unknown": (terminal_a, post_terminal),
            "foreign-binding-request": (drifted,),
        }
        source = _FixedHistorySource(
            pair.scene.repository, values[label]
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _verify(source, pair.attempt_record, pair.outcome_record)
        # Nothing was adopted: the durable history is untouched.
        assert pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        ) == ()


def test_nonempty_history_for_a_terminal_original_rejects(tmp_path):
    # One constructor-valid unknown row minted over a separate unknown
    # scene: for a terminal original, any history row at all is
    # impossible under the c4b3a contract, whatever it binds.
    with _original_unknown_scene(tmp_path, "terminal-history-row.db") as row:
        injected_row = _canonical_history_record(
            row,
            state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
            provider_observed_at=_fresh_observed_at(),
        )
    for state, behavior, name in (
        (
            SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
            c4b2._accepted,
            "terminal-history-accepted.db",
        ),
        (
            SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
            c4b2._rejected,
            "terminal-history-rejected.db",
        ),
    ):
        with _terminal_original_scene(
            tmp_path, name, behavior, state
        ) as pair:
            source = _FixedHistorySource(
                pair.scene.repository, (injected_row,)
            )
            with pytest.raises(SidecarSpawnEffectProofRejection) as excinfo:
                _verify(source, pair.attempt_record, pair.outcome_record)
            assert "exactly one empty" in str(excinfo.value)
            assert pair.scene.repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            ) == ()


def test_cross_scene_history_and_binding_substitution_reject(tmp_path):
    with _original_unknown_scene(tmp_path, "cross-a.db") as pair:
        # A genuine terminal row of a different scene injected as this
        # scene's history: its canonical request binds the other pair.
        with _original_unknown_scene(tmp_path, "cross-b.db") as other:
            terminal = _append(
                other,
                _observation_for(
                    other,
                    state=(
                        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
                    ),
                    external_handle="other-scene-run",
                ),
            )
            source = _FixedHistorySource(
                pair.scene.repository, (terminal,)
            )
            with pytest.raises(SidecarSpawnEffectProofRejection):
                _verify(source, pair.attempt_record, pair.outcome_record)


def test_handle_justice_matrix(tmp_path):
    with _original_unknown_scene(tmp_path, "handle.db") as pair:
        # A genuinely appended terminal accepted observation justifies
        # exactly its own handle.
        terminal = _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-1",
            ),
        )
        proof = _verify(
            pair.scene.repository, pair.attempt_record, pair.outcome_record
        )
        assert proof.justified_external_handle == (
            terminal.observation.external_handle
        )
        # The repository transaction keeps global external-handle
        # uniqueness across both tables, so a handle copied from
        # another scene can never become terminal durable truth here.
        with _original_unknown_scene(tmp_path, "handle-other.db") as other:
            other_terminal = _append(
                other,
                _observation_for(
                    other,
                    state=(
                        SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
                    ),
                    external_handle="other-run",
                ),
            )
            aliased = _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="other-run",
            )
            with pytest.raises(Exception):
                _append(pair, aliased)
            history = pair.scene.repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            )
            assert [row.observation.state for row in history] == ["accepted"]
            still = _verify(
                pair.scene.repository,
                pair.attempt_record,
                pair.outcome_record,
            )
            assert still.justified_external_handle == "reconciled-run-1"
            assert other_terminal.observation.external_handle == "other-run"
        # A proof carrying a drifted handle, terminal identity, source,
        # or disposition never constructs: caller-selected final
        # semantics reject.
        fields = {
            "proof_contract_version": proof.proof_contract_version,
            "verifier_identity": proof.verifier_identity,
            "verifier_version": proof.verifier_version,
            "proof_id": proof.proof_id,
            "proof_fingerprint": proof.proof_fingerprint,
            "attempt_record": proof.attempt_record,
            "outcome_record": proof.outcome_record,
            "reconciliation_history": proof.reconciliation_history,
            "proof_source": proof.proof_source,
            "effect_disposition": proof.effect_disposition,
            "terminal_observation_id": proof.terminal_observation_id,
            "terminal_observation_fingerprint": (
                proof.terminal_observation_fingerprint
            ),
            "justified_external_handle": proof.justified_external_handle,
            "_capability": object.__getattribute__(proof, "_capability"),
        }
        for field, hostile in (
            ("justified_external_handle", "forged-handle"),
            ("justified_external_handle", None),
            ("terminal_observation_id", None),
            ("effect_disposition", SidecarSpawnEffectDisposition.REJECTED),
            ("proof_source", SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL),
        ):
            with pytest.raises(ValueError):
                SidecarSpawnEffectProof(**dict(fields, **{field: hostile}))


# -- 3. capability and secret safety --------------------------------------------------


def _genuine_proof(pair):
    return _verify(
        pair.scene.repository, pair.attempt_record, pair.outcome_record
    )


def test_proof_capability_defenses(tmp_path):
    with _original_unknown_scene(tmp_path, "cap-orig.db") as pair:
        _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="reconciled-run-1",
            ),
        )
        proof = _genuine_proof(pair)
        _validate_genuine_spawn_effect_proof(proof)
        capability = object.__getattribute__(proof, "_capability")
        # Direct construction without the capability is impossible.
        with pytest.raises(ValueError):
            SidecarSpawnEffectProof(
                proof_contract_version=proof.proof_contract_version,
                verifier_identity=proof.verifier_identity,
                verifier_version=proof.verifier_version,
                proof_id=proof.proof_id,
                proof_fingerprint=proof.proof_fingerprint,
                attempt_record=proof.attempt_record,
                outcome_record=proof.outcome_record,
                reconciliation_history=proof.reconciliation_history,
                proof_source=proof.proof_source,
                effect_disposition=proof.effect_disposition,
                terminal_observation_id=proof.terminal_observation_id,
                terminal_observation_fingerprint=(
                    proof.terminal_observation_fingerprint
                ),
                justified_external_handle=proof.justified_external_handle,
            )
        # A stolen genuine capability never constructs a second proof:
        # it stays bound to exactly the one original object.
        fields = {
            "proof_contract_version": proof.proof_contract_version,
            "verifier_identity": proof.verifier_identity,
            "verifier_version": proof.verifier_version,
            "proof_id": proof.proof_id,
            "proof_fingerprint": proof.proof_fingerprint,
            "attempt_record": proof.attempt_record,
            "outcome_record": proof.outcome_record,
            "reconciliation_history": proof.reconciliation_history,
            "proof_source": proof.proof_source,
            "effect_disposition": proof.effect_disposition,
            "terminal_observation_id": proof.terminal_observation_id,
            "terminal_observation_fingerprint": (
                proof.terminal_observation_fingerprint
            ),
            "justified_external_handle": proof.justified_external_handle,
        }
        with pytest.raises(ValueError):
            SidecarSpawnEffectProof(
                **dict(fields, _capability=capability)
            )
        # dataclasses.replace replays every slot including the
        # capability and still rejects.
        with pytest.raises(ValueError):
            dataclasses.replace(proof)
        # A capability copied from an equal-semantics twin proof: the
        # fields match, but the binding belongs to the twin's one
        # object.
        twin = _genuine_proof(pair)
        assert twin == proof
        with pytest.raises(ValueError):
            dataclasses.replace(proof, _capability=twin._capability)
        # A shallow copy reconstructs a raw equal object on this
        # Python, but its replayed capability can never pass the
        # private handoff; deep copy and pickle cannot even complete
        # because the capability itself rejects reconstruction.
        clone = copy.copy(proof)
        assert clone == proof
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _validate_genuine_spawn_effect_proof(clone)
        with pytest.raises(Exception):
            copy.deepcopy(proof)
        with pytest.raises(Exception):
            pickle.dumps(proof)
        with pytest.raises(ValueError):
            copy.copy(capability)
        with pytest.raises(ValueError):
            capability.__setattr__("_proof", proof)
        with pytest.raises(ValueError):
            capability.__reduce__()
        # A subclass constructs unbound and fails the private handoff.
        class _HostileSubclass(SidecarSpawnEffectProof):
            pass

        subclass_proof = _HostileSubclass(
            **dict(fields, _capability=capability)
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _validate_genuine_spawn_effect_proof(subclass_proof)
        # Mapping, tuple, and duck substitutions fail the handoff.
        for hostile in (
            None,
            fields,
            tuple(fields.values()),
            SimpleNamespace(**fields),
        ):
            with pytest.raises(SidecarSpawnEffectProofRejection):
                _validate_genuine_spawn_effect_proof(hostile)
        # A capability reused against a second equal genuine object
        # fails: the second proof's own validation is the control.
        second = _genuine_proof(pair)
        assert second == proof
        object.__setattr__(
            second, "_capability", capability
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _validate_genuine_spawn_effect_proof(second)
        # Reflectively mutated public semantics fail the handoff even
        # with the proof's own bound capability still in place.
        object.__setattr__(
            proof, "justified_external_handle", "forged-handle"
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _validate_genuine_spawn_effect_proof(proof)
        object.__setattr__(
            proof, "justified_external_handle", "reconciled-run-1"
        )
        object.__setattr__(
            proof,
            "attempt_record",
            dataclasses.replace(
                proof.attempt_record,
                recorded_at=proof.attempt_record.recorded_at
                + timedelta(microseconds=1),
            ),
        )
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _validate_genuine_spawn_effect_proof(proof)
        # A reflectively emptied history contradicts the reconciled
        # truth and rejects the same way.
        original_history = proof.reconciliation_history
        object.__setattr__(proof, "reconciliation_history", ())
        with pytest.raises(SidecarSpawnEffectProofRejection):
            _validate_genuine_spawn_effect_proof(proof)
        object.__setattr__(
            proof, "reconciliation_history", original_history
        )


def test_proof_repr_and_errors_carry_no_values(tmp_path):
    with _original_unknown_scene(tmp_path, "secrets.db") as pair:
        _append(
            pair,
            _observation_for(
                pair,
                state=SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
                external_handle="secret-handle-SENTINEL",
            ),
        )
        proof = _genuine_proof(pair)
        assert repr(proof) == "<genuine sidecar spawn-effect proof>"
        # No handle, id, fingerprint, key, or hostile value appears in
        # the fixed repr or in any rejection text.
        for rendered in (
            repr(proof),
            repr(
                VerifySidecarSpawnEffectRequest(
                    attempt_record=pair.attempt_record,
                    outcome_record=pair.outcome_record,
                )
            ),
        ):
            for sentinel in (
                "SENTINEL",
                "secret-handle",
                proof.proof_id,
                proof.proof_fingerprint,
                "reconciled-run",
                "spawn-run",
            ):
                assert sentinel not in rendered, sentinel
        # Hostile source exceptions surface only as the one fixed
        # secret-safe rejection with suppressed chaining.
        source = _FailingReadSource(
            pair.scene.repository,
            fail_at="history",
            error=RuntimeError("secret SENTINEL history failure"),
        )
        with pytest.raises(SidecarSpawnEffectProofRejection) as excinfo:
            _verify(source, pair.attempt_record, pair.outcome_record)
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__


def test_store_failure_and_commit_uncertainty_never_mint(tmp_path):
    with _original_unknown_scene(tmp_path, "uncertain.db") as pair:
        # A reported commit uncertainty and every other store failure
        # stay distinct from absence and terminal truth and never mint.
        for error in (
            SidecarStoreError("injected unknown commit SENTINEL"),
            RuntimeError("secret SENTINEL store failure"),
        ):
            source = _FailingReadSource(
                pair.scene.repository,
                fail_at="history",
                error=error,
            )
            with pytest.raises(SidecarSpawnEffectProofRejection) as excinfo:
                _verify(source, pair.attempt_record, pair.outcome_record)
            assert "SENTINEL" not in str(excinfo.value)
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__
        # The distinct fixed outcome categories never collapse.
        outcomes = set()

        def _capture(source):
            try:
                _verify(
                    source, pair.attempt_record, pair.outcome_record
                )
            except SidecarSpawnEffectProofRejection as error:
                outcomes.add(str(error))

        _capture(
            _FailingReadSource(
                pair.scene.repository,
                fail_at="attempt",
                error=SidecarStoreError("injected"),
            )
        )
        _capture(
            _AbsentReadSource(
                pair.scene.repository, absent_at="attempt"
            )
        )
        _capture(_CountingSource(pair.scene.repository))
        assert len(outcomes) == 3


# -- 4. genuine predecessor interop ----------------------------------------------------


def test_genuine_c4b3a_service_scene_proves_verbatim(tmp_path):
    from trader.application import (
        SidecarSpawnProviderReconciliationDecision,
        SidecarSpawnProviderReconciliationDisposition,
        SidecarSpawnProviderReconciliationEvidence,
        SidecarSpawnProviderReconciliationService,
    )
    from trader.application.sidecar_spawn_provider_reconciliation import (
        _mint_reconcile_sidecar_spawn_outcome,
    )

    with _original_unknown_scene(tmp_path, "interop.db") as pair:
        class _Port:
            calls = 0

            @property
            def binding(self):
                return RECONCILIATION_BINDING

            def reconcile(self, request):
                self.calls += 1
                return SidecarSpawnProviderReconciliationEvidence(
                    request=request,
                    decision=(
                        SidecarSpawnProviderReconciliationDecision.ACCEPTED
                    ),
                    observed_at=datetime.now(UTC),
                    external_handle="reconciled-run-1",
                )

        port = _Port()
        service = SidecarSpawnProviderReconciliationService(
            pair.scene.repository, port
        )
        appended = service.reconcile_one(
            _mint_reconcile_sidecar_spawn_outcome(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        )
        assert (
            appended.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        replayed = service.reconcile_one(
            _mint_reconcile_sidecar_spawn_outcome(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        )
        assert (
            replayed.disposition
            is SidecarSpawnProviderReconciliationDisposition
            .TERMINAL_RECONCILED
        )
        # The c4b3a application result carries no proof authority and
        # is not an input: only the strict durable reads prove here.
        proof = _verify(
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert proof.proof_source is (
            SidecarSpawnEffectProofSource.TERMINAL_RECONCILED
        )
        assert proof.justified_external_handle == "reconciled-run-1"
        assert proof.reconciliation_history == (
            pair.scene.repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            )
        )
        assert proof.terminal_observation_id == (
            replayed.observation.observation.observation_id
        )
        # An original terminal outcome proven through the genuine
        # c4b3a service flow (terminal original, zero queries).
        with _terminal_original_scene(
            tmp_path,
            "interop-terminal.db",
            c4b2._accepted,
            SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
        ) as terminal_pair:
            terminal_result = service.__class__(
                terminal_pair.scene.repository, _Port()
            ).reconcile_one(
                _mint_reconcile_sidecar_spawn_outcome(
                    attempt_record=terminal_pair.attempt_record,
                    outcome_record=terminal_pair.outcome_record,
                )
            )
            assert (
                terminal_result.disposition
                is SidecarSpawnProviderReconciliationDisposition
                .TERMINAL_ORIGINAL
            )
            terminal_proof = _verify(
                terminal_pair.scene.repository,
                terminal_pair.attempt_record,
                terminal_pair.outcome_record,
            )
            assert terminal_proof.proof_source is (
                SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
            )
            assert terminal_proof.justified_external_handle == "spawn-run-1"


# -- 5. closed source and scope surface ------------------------------------------------


def test_application_module_import_surface_is_closed():
    import trader.application.sidecar_spawn_effect_proof as module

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
        "enum",
        "hashlib",
        "json",
        "typing",
        "trader.persistence.sidecar_spawn_provider_outcome",
        "trader.persistence.sidecar_spawn_provider_reconciliation",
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
        "trader.persistence.errors",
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


def test_verifier_performs_no_io_query_write_or_loop():
    import trader.application.sidecar_spawn_effect_proof as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    reads = {
        "get_spawn_provider_attempt": 0,
        "get_spawn_provider_outcome": 0,
        "list_spawn_provider_reconciliations": 0,
    }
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
                attr = node.func.attr
                if attr in reads:
                    reads[attr] += 1
                assert attr not in {
                    "spawn",
                    "reconcile",
                    "now",
                    "utcnow",
                    "append_spawn_provider_reconciliation",
                    "append_spawn_provider_outcome",
                    "begin_spawn_provider_attempt",
                    "record_spawn_attempt",
                    "get_spawn_attempt",
                    "append_checkpoint",
                    "accept_prepare_manifest",
                    "register",
                    "read_text",
                    "write_text",
                    "issue_spawn_intent",
                    "complete_prepare",
                    "verify_prepare_effect",
                }, attr
    assert reads == {
        "get_spawn_provider_attempt": 1,
        "get_spawn_provider_outcome": 1,
        "list_spawn_provider_reconciliations": 1,
    }


def test_proof_module_declares_no_mutable_sql_or_transport():
    import trader.application.sidecar_spawn_effect_proof as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "INSERT INTO",
        "UPDATE ",
        "DELETE FROM",
        "CREATE TABLE",
        "DROP TABLE",
        "sqlite3",
        "CandidateStore",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "AgentTask",
        "AgentGateway",
        "requests",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
    ):
        assert forbidden not in source, forbidden


def test_predecessor_source_files_are_byte_for_byte_unchanged():
    for name, digest in _PREDECESSOR_SOURCE_DIGESTS.items():
        source = Path(name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == digest, name


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION",
        "SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA",
        "SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX",
        "SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA",
        "SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION",
        "SidecarSpawnEffectDisposition",
        "SidecarSpawnEffectProof",
        "SidecarSpawnEffectProofRejection",
        "SidecarSpawnEffectProofReadSource",
        "SidecarSpawnEffectProofSource",
        "SidecarSpawnEffectVerifier",
        "SidecarSpawnEffectVerifierIdentity",
        "VerifySidecarSpawnEffectRequest",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    assert SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION == 1
    assert SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION == 1
    assert SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX == "drssepp_"
    assert (
        SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA.endswith(
            "spawn-effect-proof.fingerprint.v1"
        )
    )
    assert SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA.endswith(
        "spawn-effect-proof.identity.v1"
    )
    assert len(SidecarSpawnEffectProofSource) == 2
    assert len(SidecarSpawnEffectDisposition) == 2
    # The module-private handoff and mint are exported nowhere.
    for private in (
        "_validate_genuine_spawn_effect_proof",
        "_ProofCapability",
        "_derive_terminal_truth",
    ):
        assert private not in application.__all__
    # No provider query, spawn call, sequence-4, child-job, or
    # production surface is added anywhere.
    for later_surface in (
        "SidecarSpawnReconciler",
        "CompleteSidecarSpawn",
        "SidecarSpawnCompleted",
        "AgentResult",
        "OpenClawGateway",
    ):
        assert not hasattr(application, later_surface), later_surface
        assert not hasattr(persistence, later_surface), later_surface


def test_no_module_touches_the_live_data_directory():
    import trader.application.sidecar_spawn_effect_proof as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "data/trader.db" not in source
    assert "AUTO_POLYMARKET_DB_PATH" not in source
