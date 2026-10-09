"""Hermetic V3-04V3c4c1 descriptor-scoped terminal-proof inventory tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the c4c1 inventory
boundary against the real strict repository reads over genuine c4a
committed spawn-intent results and genuine c4b3b terminal per-unit
effect proofs minted by the unchanged predecessor chain, loaded
file-direct from the focused c4b3b/c4b2/c4b1 suites: the complete
``all_accepted``/``rejected_units``/``empty`` classification matrix
over multi-unit, all-rejected, mixed, and terminal
original/reconciled combinations; permutation canonicalization with
stable identity and exact replay; missing/extra/duplicate/foreign/
aliased/handle-colliding inputs; the complete stale/absent/advanced/
corrupt scene family and the unproven per-unit evidence family with
exact read counts, order, and immediate fail-closed stops; the
review-R1/R2/R3 regressions — reconstructed parent-fingerprint and
per-record checkpoint identity recomputation against authorized-
attempt/occurrence-time/recorded-time drift per slot, the documented
sequence-1 recorded-time non-anchor, nested exact-type impostors,
cardinality bounds proven to fire before traversal, and source
interface/property sentinel capture at this and the delegated
verifier; the review-R2 residual regressions — the inventory seal
detects post-mint nested recorded-time and exact-type mutations of
the carried sequence-2/3 records through complete canonical record
binding, the proof preflight bounds nested provider and
reconciliation request outputs before the delegated handoff is ever
invoked, and the occurrence checkpoint tuple is count-bounded before
any traversal; request
and entry hostility including bool integers and subclasses; the
cardinality boundaries including a genuine 64-unit inventory; the
one-object inventory capability defenses and predecessor capability
attacks; secret-safe fixed errors and reprs; and the closed
source/import/API surface including byte-for-byte predecessor source
identity. Only hermetic in-memory fake strict-read wrappers run here;
no real provider, network, process, credential,
filesystem-under-test, Agent, backend, runtime, spawn call, V2, or
production surface is touched, the verifier performs no write, and
exactly-once external effects are never claimed.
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
    SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION,
    SidecarSpawnEffectDisposition,
    SidecarSpawnEffectProofSource,
    SidecarSpawnIntentDisposition,
    SidecarSpawnIntentResult,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderDecision,
    SidecarSpawnProviderEvidence,
    SidecarSpawnProviderOutcomeRecord,
    SidecarSpawnTerminalInventory,
    SidecarSpawnTerminalInventoryClassification,
    SidecarSpawnTerminalInventoryRejection,
    SidecarSpawnTerminalInventoryVerifier,
    VerifySidecarSpawnTerminalInventoryRequest,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    _validate_genuine_spawn_terminal_inventory,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
    SidecarCheckpointRecord,
    project_daily_review_sidecar_continuation,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import SidecarStoreError
from trader.persistence.sidecar_spawn_provider_outcome import (
    build_sidecar_spawn_provider_attempt,
    build_sidecar_spawn_provider_outcome,
    build_sidecar_spawn_provider_request,
)

# The focused c4b3b suite is the single source of the genuine
# predecessor scene harness (which itself loads the c4b2 and c4b1
# suites); loading it file-direct keeps this suite synchronized with
# the real c4a/c4b1/c4b2/c4b3a/c4b3b chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4b3b_terminal_inventory_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_spawn_effect_proof.py",
)
c4b3b = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4b3b)
c4b2 = c4b3b.c4b2
c4b1 = c4b2.c4b1

DISPATCH_AT = c4b2.DISPATCH_AT
OWNER_A = c4b1.OWNER_A

#: Predecessor source digests at the frozen plan commit 918bcc9; this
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
    "trader/application/sidecar_spawn_effect_proof.py": (
        "798a2452a580f504a3f8eeef40de422db48f5403f221c109d3e890c59a0dd5e1"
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


def _accepted(handle: str):
    """One provider behavior accepting with one exact external handle."""

    def behavior(request):
        return SidecarSpawnProviderEvidence(
            request=request,
            decision=SidecarSpawnProviderDecision.ACCEPTED,
            observed_at=datetime.now(UTC),
            external_handle=handle,
        )

    return behavior


def _dispatch(scene, unit_ordinal: int, behavior):
    """One genuine c4b1 request plus c4b2 dispatch over one unit."""

    record = c4b2._record_attempt(scene, unit_ordinal=unit_ordinal)
    outcome = c4b2._execute(
        scene.repository, c4b2._FakeProvider(behavior), record
    )
    attempt = scene.repository.get_spawn_provider_attempt(
        outcome.outcome.provider_idempotency_key
    )
    return SimpleNamespace(
        scene=scene,
        record=record,
        attempt_record=attempt,
        outcome_record=outcome,
    )


def _terminal_original(scene, unit_ordinal: int, behavior):
    """One genuine terminal-original c4b3b proof over one unit."""

    pair = _dispatch(scene, unit_ordinal, behavior)
    proof = c4b3b._verify(
        scene.repository, pair.attempt_record, pair.outcome_record
    )
    return proof, pair


def _terminal_reconciled(scene, unit_ordinal: int, *, state, handle=None):
    """One genuine terminal-reconciled c4b3b proof over one unit."""

    pair = _dispatch(scene, unit_ordinal, c4b2._provider_unknown)
    c4b3b._append(
        pair,
        c4b3b._observation_for(pair, state=state, external_handle=handle),
    )
    proof = c4b3b._verify(
        scene.repository, pair.attempt_record, pair.outcome_record
    )
    return proof, pair


def _accepted_inventory_proofs(scene, count: int = 4):
    """One accepted terminal original proof per unit, in order."""

    return tuple(
        _terminal_original(scene, ordinal, _accepted(f"run-{ordinal}"))[0]
        for ordinal in range(1, count + 1)
    )


def _unit_key(proof) -> str:
    return (
        proof.attempt_record.authorization.provider_request
        .provider_idempotency_key
    )


def _unit_authorization_id(proof) -> str:
    return proof.attempt_record.authorization.authorization_id


class _CountingInventorySource:
    """Test-only source wrapper recording call order, counts, keys."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.calls: list[str] = []
        self.attempt_keys: list[str] = []

    def get(self, occurrence_id):
        self.calls.append("occurrence")
        return self._repository.get(occurrence_id)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        self.attempt_keys.append(provider_idempotency_key)
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        return self._repository.get_spawn_provider_outcome(authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _OccurrenceSource(_CountingInventorySource):
    """Test-only source serving one fixed occurrence value."""

    def __init__(self, repository, occurrence) -> None:
        super().__init__(repository)
        self._occurrence = occurrence

    def get(self, occurrence_id):
        self.calls.append("occurrence")
        return self._occurrence


class _FailingInventorySource(_CountingInventorySource):
    """Test-only source failing one named read with an injected error.

    ``provider_key`` scopes an attempt-read failure to one exact
    provider idempotency key; ``authorization_id`` scopes an outcome-
    or history-read failure to one exact authorization.
    """

    def __init__(
        self,
        repository,
        *,
        fail_at,
        error,
        provider_key=None,
        authorization_id=None,
    ) -> None:
        super().__init__(repository)
        self._fail_at = fail_at
        self._error = error
        self._provider_key = provider_key
        self._authorization_id = authorization_id

    def _raise_if(self, fail_at, key) -> None:
        if fail_at != self._fail_at:
            return
        scoped = (
            self._provider_key
            if fail_at == "attempt"
            else self._authorization_id
        )
        if scoped is None or scoped == key:
            raise self._error

    def get(self, occurrence_id):
        self.calls.append("occurrence")
        self._raise_if("occurrence", None)
        return self._repository.get(occurrence_id)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        self.attempt_keys.append(provider_idempotency_key)
        self._raise_if("attempt", provider_idempotency_key)
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        self._raise_if("outcome", authorization_id)
        return self._repository.get_spawn_provider_outcome(authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        self._raise_if("history", authorization_id)
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _AbsentInventorySource(_CountingInventorySource):
    """Test-only source answering one read with absence."""

    def __init__(self, repository, *, absent_at, key=None) -> None:
        super().__init__(repository)
        self._absent_at = absent_at
        self._key = key

    def get(self, occurrence_id):
        self.calls.append("occurrence")
        if self._absent_at == "occurrence":
            return None
        return self._repository.get(occurrence_id)

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        self.attempt_keys.append(provider_idempotency_key)
        if self._absent_at == "attempt" and (
            self._key is None or self._key == provider_idempotency_key
        ):
            return None
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )


class _FakeUnitSceneSource(_CountingInventorySource):
    """One per-unit fake strict-read substitution.

    Serves an independently rebuilt constructor-valid attempt/outcome
    pair (and an optional fixed history) for one exact provider key;
    every other read delegates to the real repository unchanged.
    """

    def __init__(
        self,
        repository,
        *,
        attempt_record,
        outcome_record,
        history=(),
    ) -> None:
        super().__init__(repository)
        self._key = (
            attempt_record.authorization.provider_request
            .provider_idempotency_key
        )
        self._authorization_id = (
            attempt_record.authorization.authorization_id
        )
        self._attempt_record = attempt_record
        self._outcome_record = outcome_record
        self._history = history

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.calls.append("attempt")
        self.attempt_keys.append(provider_idempotency_key)
        if provider_idempotency_key == self._key:
            return self._attempt_record
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.calls.append("outcome")
        if authorization_id == self._authorization_id:
            return self._outcome_record
        return self._repository.get_spawn_provider_outcome(authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.calls.append("history")
        if authorization_id == self._authorization_id:
            return self._history
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


def _rebuilt_accepted_pair(record, handle: str):
    """One independently valid c4b2 accepted pair for one c4b1 record.

    Built only through the public pure persistence builders over the
    genuine durable c4b1 record; never appended to any store, so no
    repository handle-uniqueness fence applies to the chosen handle.
    """

    provider_request = build_sidecar_spawn_provider_request(
        binding=c4b2.BINDING, record=record, dispatch_at=DISPATCH_AT
    )
    authorization = build_sidecar_spawn_provider_attempt(
        provider_request=provider_request
    )
    attempt_record = SidecarSpawnProviderAttemptRecord(
        authorization=authorization,
        recorded_at=DISPATCH_AT + timedelta(seconds=1),
    )
    outcome_record = SidecarSpawnProviderOutcomeRecord(
        outcome=build_sidecar_spawn_provider_outcome(
            authorization=authorization,
            state="accepted",
            observed_at=DISPATCH_AT + timedelta(seconds=2),
            external_handle=handle,
        ),
        recorded_at=DISPATCH_AT + timedelta(seconds=3),
    )
    return attempt_record, outcome_record


def _verify(source, spawn_result, proofs):
    return SidecarSpawnTerminalInventoryVerifier(
        source
    ).verify_spawn_terminal_inventory(
        VerifySidecarSpawnTerminalInventoryRequest(
            spawn_intent_result=spawn_result,
            proofs=proofs,
        )
    )


# -- 1. classifications, canonical order, and replay --------------------------------


def test_multi_unit_all_accepted_mints_all_accepted_inventory(tmp_path):
    with c4b1._attempt_scene(tmp_path, "all-accepted.db") as scene:
        result = scene.spawn_result
        units = result.descriptor.spawn_units
        proofs = _accepted_inventory_proofs(scene)
        source = _CountingInventorySource(scene.repository)
        inventory = _verify(source, result, tuple(reversed(proofs)))
        assert inventory.inventory_contract_version == 1
        assert inventory.verifier_version == 1
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        )
        # Canonical descriptor order regardless of the reversed input,
        # carrying the freshly verified proofs, never the inputs.
        assert [p.justified_external_handle for p in inventory.proofs] == [
            f"run-{unit.ordinal}" for unit in units
        ]
        assert all(
            fresh is not supplied
            for fresh, supplied in zip(inventory.proofs, reversed(proofs))
        )
        assert inventory.spawn_intent_result is result
        assert inventory.inventory_id.startswith(
            SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX
        )
        _validate_genuine_spawn_terminal_inventory(inventory)
        # The exact one-occurrence-read then per-unit read order, each
        # method exactly once per unit, in descriptor order.
        assert source.calls == ["occurrence"] + [
            "attempt",
            "outcome",
            "history",
        ] * len(units)
        assert source.attempt_keys == [_unit_key(p) for p in proofs]
        assert repr(inventory) == "<genuine sidecar spawn terminal inventory>"


def test_all_rejected_inventory_is_rejected_units(tmp_path):
    with c4b1._attempt_scene(tmp_path, "all-rejected.db") as scene:
        result = scene.spawn_result
        original_rejected_1, _ = _terminal_original(
            scene, 1, c4b2._rejected
        )
        original_rejected_2, _ = _terminal_original(
            scene, 2, c4b2._rejected
        )
        reconciled_rejected_3, _ = _terminal_reconciled(
            scene,
            3,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE),
        )
        reconciled_rejected_4, _ = _terminal_reconciled(
            scene,
            4,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE),
        )
        proofs = (
            original_rejected_1,
            original_rejected_2,
            reconciled_rejected_3,
            reconciled_rejected_4,
        )
        # An entirely rejected inventory remains rejected_units.
        inventory = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
        )
        assert all(
            p.effect_disposition is SidecarSpawnEffectDisposition.REJECTED
            for p in inventory.proofs
        )
        assert all(
            p.justified_external_handle is None for p in inventory.proofs
        )


def test_mixed_inventory_preserves_accepted_and_rejected(tmp_path):
    with c4b1._attempt_scene(tmp_path, "mixed.db") as scene:
        result = scene.spawn_result
        accepted_1, _ = _terminal_original(scene, 1, _accepted("run-1"))
        rejected_2, _ = _terminal_original(scene, 2, c4b2._rejected)
        reconciled_3, _ = _terminal_reconciled(
            scene,
            3,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE),
            handle="reconciled-run-3",
        )
        reconciled_4, _ = _terminal_reconciled(
            scene,
            4,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE),
        )
        inventory = _verify(
            _CountingInventorySource(scene.repository),
            result,
            (accepted_1, rejected_2, reconciled_3, reconciled_4),
        )
        # rejected_units preserves the accepted units with their exact
        # handles alongside rejected units without handles; it is never
        # a descriptor-wide no-spawn classification.
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
        )
        assert [p.proof_source for p in inventory.proofs] == [
            SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL,
            SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL,
            SidecarSpawnEffectProofSource.TERMINAL_RECONCILED,
            SidecarSpawnEffectProofSource.TERMINAL_RECONCILED,
        ]
        assert [p.justified_external_handle for p in inventory.proofs] == [
            "run-1",
            None,
            "reconciled-run-3",
            None,
        ]
        assert inventory.proofs[2].reconciliation_history != ()


def test_genuine_empty_descriptor_mints_empty_inventory(tmp_path):
    with c4b1._zero_unit_scene(tmp_path, "empty.db") as spawn_result:
        assert spawn_result.descriptor.spawn_units == ()
        # A second read-only connection to the same isolated store; the
        # verifier consumes only strict reads.
        with CandidateStore.open(tmp_path / "empty.db") as store:
            source = _CountingInventorySource(store.sidecar_repository())
            inventory = _verify(source, spawn_result, ())
            assert inventory.classification is (
                SidecarSpawnTerminalInventoryClassification.EMPTY
            )
            assert inventory.proofs == ()
            assert inventory.inventory_id.startswith(
                SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX
            )
            _validate_genuine_spawn_terminal_inventory(inventory)
            # Empty inventory performs only the occurrence read.
            assert source.calls == ["occurrence"]


def test_replay_and_read_only_scene_stability(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        before = scene.repository.get(result.occurrence_id)
        first = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        second = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        # Read-only replay mints a different genuine object with the
        # same content address; the durable scene never changed.
        assert first is not second
        assert first == second
        assert hash(first) == hash(second)
        assert first.inventory_id == second.inventory_id
        assert first.inventory_fingerprint == second.inventory_fingerprint
        _validate_genuine_spawn_terminal_inventory(second)
        assert scene.repository.get(result.occurrence_id) == before
        assert len(
            scene.repository.list_spawn_provider_reconciliations(
                _unit_authorization_id(proofs[0])
            )
        ) == 0
        # The same scene re-verified after a store close/reopen keeps
        # the exact content address: immutable evidence never expires.
        scene.store.close()
        with CandidateStore.open(tmp_path / "replay.db") as reopened:
            repository = reopened.sidecar_repository()
            after = _verify(repository, result, proofs)
            assert after == first
            assert after.inventory_id == first.inventory_id


@pytest.mark.parametrize("rotation", [1, 2, 3])
def test_input_permutation_keeps_stable_canonical_identity(
    tmp_path, rotation
):
    with c4b1._attempt_scene(tmp_path, f"perm-{rotation}.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        baseline = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        permuted = proofs[rotation:] + proofs[:rotation]
        source = _CountingInventorySource(scene.repository)
        inventory = _verify(source, result, permuted)
        # Permutation-insensitive identity and canonical ordering: the
        # input tuple order never participates anywhere.
        assert inventory == baseline
        assert inventory.inventory_id == baseline.inventory_id
        assert inventory.inventory_fingerprint == (
            baseline.inventory_fingerprint
        )
        assert inventory.proofs == baseline.proofs
        assert source.attempt_keys == [_unit_key(p) for p in proofs]


# -- 2. inventory relation: missing, extra, duplicate, foreign, aliased --------------


@pytest.mark.parametrize(
    "label",
    [
        "missing-one",
        "empty-for-nonempty",
        "extra-foreign",
        "same-unit-duplicate",
        "count-only-trick",
        "equal-replay-duplicate",
    ],
)
def test_incomplete_or_aliased_inventories_reject(tmp_path, label):
    with c4b1._attempt_scene(tmp_path, f"relation-{label}.db") as scene:
        result = scene.spawn_result
        proofs = list(_accepted_inventory_proofs(scene))
        with c4b1._attempt_scene(
            tmp_path, f"relation-{label}-other.db"
        ) as other:
            foreign, _ = _terminal_original(
                other, 1, _accepted("foreign-run")
            )
            if label == "missing-one":
                hostile = tuple(proofs[:3])
            elif label == "empty-for-nonempty":
                hostile = ()
            elif label == "extra-foreign":
                hostile = tuple(proofs) + (foreign,)
            elif label == "same-unit-duplicate":
                hostile = (proofs[0], proofs[1], proofs[2], proofs[0])
            elif label == "count-only-trick":
                # The count matches, but one unit is covered twice and
                # another is missing: count-only evidence establishes
                # nothing.
                hostile = (proofs[0], proofs[0], proofs[2], proofs[3])
            else:
                # Two equal genuine replay objects for one unit are
                # still duplicates: mint the twin separately and carry
                # both it and the original for unit 4 (unit 1 missing).
                twin, _ = _terminal_original(scene, 4, _accepted("run-4"))
                assert twin == proofs[3]
                hostile = (twin, proofs[1], proofs[2], proofs[3])
            source = _CountingInventorySource(scene.repository)
            with pytest.raises(ValueError) as excinfo:
                _verify(source, result, hostile)
            assert "exactly one genuine terminal proof" in str(
                excinfo.value
            )
            # Rejection before any read.
            assert source.calls == []


def test_cross_scene_proofs_reject(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cross-main.db") as scene:
        result = scene.spawn_result
        with c4b1._attempt_scene(tmp_path, "cross-other.db") as other:
            other_proofs = _accepted_inventory_proofs(other)
            # A complete, self-consistent, genuinely minted foreign
            # inventory never binds this descriptor.
            with pytest.raises(ValueError) as excinfo:
                _verify(
                    _CountingInventorySource(scene.repository),
                    result,
                    other_proofs,
                )
            assert "exactly one genuine terminal proof" in str(
                excinfo.value
            )


def test_repeated_accepted_handles_reject_even_with_fake_unit_scenes(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "handle-alias.db") as scene:
        result = scene.spawn_result
        proof_1, _ = _terminal_original(scene, 1, _accepted("shared-run"))
        proof_3, _ = _terminal_original(scene, 3, _accepted("run-3"))
        proof_4, _ = _terminal_original(scene, 4, _accepted("run-4"))
        # Unit 2's genuine durable request, crossed only through public
        # pure builders into an independently valid accepted pair that
        # reuses unit 1's handle — a shape the repository's own
        # handle-uniqueness fence could never store, so only a fake
        # read source can ever supply it.
        record_2 = c4b2._record_attempt(scene, unit_ordinal=2)
        attempt_2, aliased_2 = _rebuilt_accepted_pair(
            record_2, "shared-run"
        )
        _, distinct_2 = _rebuilt_accepted_pair(record_2, "distinct-run")
        aliased_source = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=attempt_2,
            outcome_record=aliased_2,
        )
        aliased_proof = c4b3b._verify(aliased_source, attempt_2, aliased_2)
        assert aliased_proof.justified_external_handle == "shared-run"
        # Positive control: the fake source truly supplies an
        # independently valid per-unit scene and the inventory mints
        # when the handles are distinct.
        distinct_source = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=attempt_2,
            outcome_record=distinct_2,
        )
        distinct_proof = c4b3b._verify(
            distinct_source, attempt_2, distinct_2
        )
        inventory = _verify(
            distinct_source,
            result,
            (proof_1, distinct_proof, proof_3, proof_4),
        )
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        )
        # The repeated accepted handle rejects the whole inventory at
        # the boundary, before any read the fake source could serve.
        watcher = _CountingInventorySource(scene.repository)
        with pytest.raises(ValueError, match="same external handle"):
            _verify(
                watcher,
                result,
                (proof_1, aliased_proof, proof_3, proof_4),
            )
        assert watcher.calls == []


# -- 3. stale, absent, advanced, and corrupt scenes ----------------------------------


def _unvalidated_occurrence(occurrence, checkpoints):
    """One occurrence value whose constructor never ran.

    Copies every field of the genuine occurrence onto a bare instance
    and swaps in the hostile checkpoint tuple, so the malformed shape
    reaches the boundary's own constructor revalidation instead of
    failing earlier at ``dataclasses.replace``.
    """

    hostile = object.__new__(DailyReviewSidecarOccurrence)
    for field_ in dataclasses.fields(DailyReviewSidecarOccurrence):
        object.__setattr__(
            hostile, field_.name, getattr(occurrence, field_.name)
        )
    object.__setattr__(hostile, "checkpoints", tuple(checkpoints))
    return hostile


def _advanced_occurrence(occurrence):
    """The genuine occurrence extended by one foreign fixture row.

    The fixture row mirrors the c4a suite's own chain-extension rows:
    a ``COMPLETED`` row carries its phase intent's operation key.
    """

    head = occurrence.checkpoints[-1]
    phase, kind = SIDECAR_CHECKPOINT_SEQUENCE[3]
    record = SidecarCheckpointRecord(
        checkpoint_id="f" * 64,
        schema_version=head.schema_version,
        occurrence_id=occurrence.occurrence_id,
        parent_job_id=occurrence.parent_job.identity.job_id,
        sequence=4,
        phase=phase,
        kind=kind,
        idempotency_key="fx-k-4",
        operation_key=head.operation_key,
        semantic_fingerprint="f" * 64,
        authorized_attempt_count=1,
        occurred_at=head.occurred_at,
        recorded_at=head.recorded_at,
        predecessor_checkpoint_id=head.checkpoint_id,
        predecessor_fingerprint=head.semantic_fingerprint,
        evidence=c4b1.INTENT_EVIDENCE,
    )
    return dataclasses.replace(
        occurrence, checkpoints=occurrence.checkpoints + (record,)
    )


@pytest.mark.parametrize(
    "label",
    [
        "short-prefix",
        "advanced",
        "bad-parent-fingerprint",
        "bad-intent-row",
        "bad-completion-row",
        "bad-spawn-intent-row",
        "corrupt-record",
        "wrong-occurrence-class",
    ],
)
def test_stale_or_corrupt_scenes_reject_before_proof_reads(tmp_path, label):
    with c4b1._attempt_scene(tmp_path, f"scene-{label}.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        occurrence = scene.repository.get(result.occurrence_id)
        checkpoints = list(occurrence.checkpoints)
        if label == "short-prefix":
            hostile_occurrence = dataclasses.replace(
                occurrence, checkpoints=tuple(checkpoints[:2])
            )
            expected = "ends before"
        elif label == "advanced":
            hostile_occurrence = _advanced_occurrence(occurrence)
            expected = "advanced past"
        elif label == "bad-parent-fingerprint":
            hostile_occurrence = dataclasses.replace(
                occurrence, parent_job_fingerprint="e" * 64
            )
            expected = "does not equal"
        elif label == "bad-intent-row":
            checkpoints[0] = dataclasses.replace(
                checkpoints[0], idempotency_key="hostile-fx-k-9"
            )
            hostile_occurrence = dataclasses.replace(
                occurrence, checkpoints=tuple(checkpoints)
            )
            expected = "does not equal"
        elif label == "bad-completion-row":
            # A replaced idempotency key keeps the record's stored
            # fingerprint but breaks the derived checkpoint id.
            checkpoints[1] = dataclasses.replace(
                checkpoints[1], idempotency_key="hostile-fx-k-9"
            )
            hostile_occurrence = dataclasses.replace(
                occurrence, checkpoints=tuple(checkpoints)
            )
            expected = "does not equal"
        elif label == "bad-spawn-intent-row":
            checkpoints[2] = dataclasses.replace(
                checkpoints[2], idempotency_key="hostile-fx-k-9"
            )
            hostile_occurrence = dataclasses.replace(
                occurrence, checkpoints=tuple(checkpoints)
            )
            expected = "does not equal"
        elif label == "corrupt-record":
            hostile_occurrence = _unvalidated_occurrence(
                occurrence,
                tuple(checkpoints[:2]) + (SimpleNamespace(),),
            )
            expected = "malformed"
        else:
            hostile_occurrence = SimpleNamespace(
                occurrence_id=result.occurrence_id
            )
            expected = "malformed"
        source = _OccurrenceSource(
            scene.repository, hostile_occurrence
        )
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as excinfo:
            _verify(source, result, proofs)
        assert expected in str(excinfo.value)
        # The scene rejects before any per-unit proof read.
        assert source.calls == ["occurrence"]


def test_absent_occurrence_and_read_failure_reject_distinctly(tmp_path):
    with c4b1._attempt_scene(tmp_path, "absent.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        absent = _AbsentInventorySource(
            scene.repository, absent_at="occurrence"
        )
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as absent_info:
            _verify(absent, result, proofs)
        assert "is not registered" in str(absent_info.value)
        failing = _FailingInventorySource(
            scene.repository,
            fail_at="occurrence",
            error=RuntimeError("secret SENTINEL occurrence failure"),
        )
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as failure_info:
            _verify(failing, result, proofs)
        assert "source failed" in str(failure_info.value)
        assert "SENTINEL" not in str(failure_info.value)
        assert failure_info.value.__cause__ is None
        assert failure_info.value.__suppress_context__
        assert str(absent_info.value) != str(failure_info.value)


@pytest.mark.parametrize(
    ("fail_at", "stop_after"),
    [
        ("attempt", ["occurrence", "aoh", "aoh", "attempt"]),
        ("outcome", ["occurrence", "aoh", "aoh", "attempt", "outcome"]),
        (
            "history",
            ["occurrence", "aoh", "aoh", "attempt", "outcome", "history"],
        ),
    ],
)
def test_per_unit_reverification_failure_stops_exactly_there(
    tmp_path, fail_at, stop_after
):
    with c4b1._attempt_scene(tmp_path, f"stop-{fail_at}.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        source = _FailingInventorySource(
            scene.repository,
            fail_at=fail_at,
            error=RuntimeError("secret SENTINEL unit failure"),
            provider_key=_unit_key(proofs[2]),
            authorization_id=_unit_authorization_id(proofs[2]),
        )
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as excinfo:
            _verify(source, result, proofs)
        assert "re-verify" in str(excinfo.value)
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        expected = []
        for token in stop_after:
            expected.extend(
                ["attempt", "outcome", "history"]
                if token == "aoh"
                else [token]
            )
        assert source.calls == expected


def test_unproven_per_unit_evidence_family_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unproven.db") as scene:
        result = scene.spawn_result
        proof_1, _ = _terminal_original(scene, 1, _accepted("run-1"))
        proof_2, _ = _terminal_original(scene, 2, _accepted("run-2"))
        proof_4, _ = _terminal_original(scene, 4, _accepted("run-4"))
        # Unit 3 keeps an original UNKNOWN durable outcome; its
        # supplied proof is genuinely minted over one fake-served
        # terminal observation, so hostile history substitutions stay
        # constructor-shaped.
        pair_3 = _dispatch(scene, 3, c4b2._provider_unknown)
        terminal = c4b3b._canonical_history_record(
            pair_3,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE),
            provider_observed_at=datetime.now(UTC),
            external_handle="terminal-a",
        )
        later = c4b3b._canonical_history_record(
            pair_3,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE),
            provider_observed_at=datetime.now(UTC) + timedelta(seconds=1),
            external_handle="terminal-b",
        )
        serving = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=pair_3.attempt_record,
            outcome_record=pair_3.outcome_record,
            history=(terminal,),
        )
        proof_3 = c4b3b._verify(
            serving, pair_3.attempt_record, pair_3.outcome_record
        )
        proofs = (proof_1, proof_2, proof_3, proof_4)
        cases = {}
        cases["absent-attempt-row"] = _AbsentInventorySource(
            scene.repository, absent_at="attempt", key=_unit_key(proof_2)
        )
        cases["store-error-at-outcome"] = _FailingInventorySource(
            scene.repository,
            fail_at="outcome",
            error=SidecarStoreError("injected unknown commit SENTINEL"),
            authorization_id=_unit_authorization_id(proof_2),
        )
        # A wrong-valid row: unit 1's genuine attempt served for unit
        # 2's key is independently valid yet not the expected pair.
        wrong = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=proof_1.attempt_record,
            outcome_record=proof_1.outcome_record,
        )
        object.__setattr__(wrong, "_key", _unit_key(proof_2))
        cases["wrong-valid-row"] = wrong
        # A conflicting two-terminal history served for unit 3.
        cases["conflicting-history"] = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=pair_3.attempt_record,
            outcome_record=pair_3.outcome_record,
            history=(terminal, later),
        )
        outcomes = set()
        for source in cases.values():
            with pytest.raises(
                SidecarSpawnTerminalInventoryRejection
            ) as excinfo:
                _verify(source, result, proofs)
            assert "SENTINEL" not in str(excinfo.value)
            assert excinfo.value.__cause__ is None
            outcomes.add(str(excinfo.value))
        # Every distinct injected durable lie shares the one fixed
        # unproven-evidence category at this boundary.
        assert len(outcomes) == 1
        assert "re-verify" in next(iter(outcomes))


def test_stripped_history_and_drifted_durable_truth_never_mint(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unproven-drift.db") as scene:
        result = scene.spawn_result
        proof_1, _ = _terminal_original(scene, 1, _accepted("run-1"))
        # A reconciled proof whose durable terminal observation is
        # stripped by a fake source stays unresolved and never re-
        # verifies.
        reconciled_2, pair_2 = _terminal_reconciled(
            scene,
            2,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE),
            handle="reconciled-run-2",
        )
        proof_3, _ = _terminal_original(scene, 3, _accepted("run-3"))
        proof_4, _ = _terminal_original(scene, 4, _accepted("run-4"))
        stripped = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=pair_2.attempt_record,
            outcome_record=pair_2.outcome_record,
            history=(),
        )
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as unresolved:
            _verify(
                stripped,
                result,
                (proof_1, reconciled_2, proof_3, proof_4),
            )
        assert "re-verify" in str(unresolved.value)
        # A supplied genuine proof whose expected pair no longer equals
        # the durable rows — the same unit under a drifted accepted
        # handle — never re-verifies and never mints.
        record_2 = c4b2._record_attempt(scene, unit_ordinal=2)
        attempt_drift, outcome_drift = _rebuilt_accepted_pair(
            record_2, "drifted-handle"
        )
        drifted_proof = c4b3b._verify(
            _FakeUnitSceneSource(
                scene.repository,
                attempt_record=attempt_drift,
                outcome_record=outcome_drift,
            ),
            attempt_drift,
            outcome_drift,
        )
        assert drifted_proof.justified_external_handle == "drifted-handle"
        _, other_outcome = _rebuilt_accepted_pair(record_2, "other-handle")
        flipped = _FakeUnitSceneSource(
            scene.repository,
            attempt_record=attempt_drift,
            outcome_record=other_outcome,
        )
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as drifted:
            _verify(
                flipped,
                result,
                (proof_1, drifted_proof, proof_3, proof_4),
            )
        assert "re-verify" in str(drifted.value)


# -- 3b. review R1/R2/R3 adversarial regressions -------------------------------------


def test_mutated_immutable_parent_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "parent-drift.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        occurrence = scene.repository.get(result.occurrence_id)
        # A constructor-valid parent snapshot whose immutable input
        # evidence mutated while the occurrence still repeats the old
        # fingerprint string: the fingerprint must be reconstructed,
        # never merely repeated.
        mutated_parent = dataclasses.replace(
            occurrence.parent_job, input_ref="runs/run-9/inputs.json"
        )
        hostile = dataclasses.replace(
            occurrence, parent_job=mutated_parent
        )
        source = _OccurrenceSource(scene.repository, hostile)
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as excinfo:
            _verify(source, result, proofs)
        assert "does not equal" in str(excinfo.value)
        assert source.calls == ["occurrence"]


@pytest.mark.parametrize(
    ("slot", "field", "expected"),
    [
        (0, "authorized_attempt_count", "malformed"),
        (0, "occurred_at", "does not equal"),
        (1, "authorized_attempt_count", "malformed"),
        (1, "occurred_at", "does not equal"),
        (2, "authorized_attempt_count", "malformed"),
        (2, "occurred_at", "does not equal"),
        (1, "recorded_at", "does not equal"),
        (2, "recorded_at", "does not equal"),
    ],
)
def test_checkpoint_semantic_and_time_drift_rejects(
    tmp_path, slot, field, expected
):
    with c4b1._attempt_scene(
        tmp_path, f"drift-{slot}-{field}.db"
    ) as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        occurrence = scene.repository.get(result.occurrence_id)
        record = occurrence.checkpoints[slot]
        drift = {
            "authorized_attempt_count": (
                record.authorized_attempt_count + 1
            ),
            "occurred_at": record.occurred_at + timedelta(microseconds=1),
            "recorded_at": record.recorded_at + timedelta(microseconds=1),
        }[field]
        # The stale stored digest and id stay beside the drifted value:
        # only recomputed identities and complete record equality can
        # catch it. An attempt-count drift is additionally caught by
        # the ordered chain validation first.
        hostile = dataclasses.replace(
            occurrence,
            checkpoints=tuple(
                dataclasses.replace(item, **{field: drift})
                if position == slot
                else item
                for position, item in enumerate(occurrence.checkpoints)
            ),
        )
        source = _OccurrenceSource(scene.repository, hostile)
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as excinfo:
            _verify(source, result, proofs)
        assert expected in str(excinfo.value)
        assert source.calls == ["occurrence"]


def test_sequence_one_recorded_time_is_not_a_false_anchor(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seq1-time.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        occurrence = scene.repository.get(result.occurrence_id)
        # The sequence-1 store-observed recorded time is not carried
        # by the c3b proof and carries no checkpoint semantics: its
        # substitution never blocks verification and is never claimed
        # as an anchored expectation.
        hostile = dataclasses.replace(
            occurrence,
            checkpoints=(
                dataclasses.replace(
                    occurrence.checkpoints[0],
                    recorded_at=(
                        occurrence.checkpoints[0].recorded_at
                        + timedelta(hours=1)
                    ),
                ),
                *occurrence.checkpoints[1:],
            ),
        )
        inventory = _verify(
            _OccurrenceSource(scene.repository, hostile), result, proofs
        )
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        )


class _StringSubclass(str):
    """An equal-content exact-type impostor for nested text fields."""


@pytest.mark.parametrize(
    "label",
    [
        "unit-output-schema",
        "unit-work-item-id",
        "manifest-route-fingerprint",
        "manifest-task-output-contract",
    ],
)
def test_nested_exact_type_impostors_reject(tmp_path, label):
    with c4b1._attempt_scene(tmp_path, f"impostor-{label}.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        if label == "unit-output-schema":
            output = result.descriptor.spawn_units[0].outputs[0]
            object.__setattr__(
                output,
                "output_schema_sha256",
                _StringSubclass(output.output_schema_sha256),
            )
        elif label == "unit-work-item-id":
            unit = result.descriptor.spawn_units[0]
            object.__setattr__(
                unit,
                "work_item_id",
                _StringSubclass(unit.work_item_id),
            )
        else:
            task = (
                result.prepare_completion.proof.manifest.work_items[0]
                .tasks[0]
            )
            if label == "manifest-route-fingerprint":
                object.__setattr__(
                    task.route,
                    "route_fingerprint",
                    _StringSubclass(task.route.route_fingerprint),
                )
            else:
                output = task.outputs[0]
                object.__setattr__(
                    output,
                    "output_contract",
                    _StringSubclass(output.output_contract),
                )
        with pytest.raises(ValueError) as excinfo:
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=proofs,
            )
        assert "exact genuine committed spawn intent" in str(
            excinfo.value
        )


@pytest.mark.parametrize(
    "label",
    [
        "proof-count-before-iteration",
        "proof-history-before-replay",
        "task-outputs-before-replay",
    ],
)
def test_cardinality_bounds_apply_before_traversal(tmp_path, label):
    with c4b1._attempt_scene(tmp_path, f"bound-first-{label}.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        if label == "proof-count-before-iteration":
            # Sixty-five hostile non-proof items: the count limit
            # fires before any item is inspected.
            hostile_proofs = tuple(
                SimpleNamespace() for _ in range(
                    SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS + 1
                )
            )
            with pytest.raises(ValueError, match="cardinality limit"):
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=hostile_proofs,
                )
            return
        if label == "proof-history-before-replay":
            proof = proofs[0]
            object.__setattr__(
                proof,
                "reconciliation_history",
                (object(),) * (
                    c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
                    + 1
                ),
            )
            with pytest.raises(ValueError, match="cardinality limit"):
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=proofs,
                )
            return
        task = (
            result.prepare_completion.proof.manifest.work_items[0].tasks[0]
        )
        object.__setattr__(task, "outputs", task.outputs * 65)
        with pytest.raises(ValueError, match="cardinality limit"):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=proofs,
            )


class _RaisingGetSource:
    """A source whose ``get`` attribute is a raising property."""

    def __init__(self, repository) -> None:
        self._repository = repository

    @property
    def get(self):
        raise ValueError("SECRET-SENTINEL interface capture")

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        return self._repository.get_spawn_provider_outcome(authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


class _FlippingAttemptSource:
    """A source whose attempt read flips on the second interface capture.

    The verifier's own capture observes a callable; the delegated c4b3b
    verifier's repeated capture then raises a hostile sentinel.
    """

    def __init__(self, repository) -> None:
        self._repository = repository
        self._captures = 0

    def get(self, occurrence_id):
        return self._repository.get(occurrence_id)

    @property
    def get_spawn_provider_attempt(self):
        self._captures += 1
        if self._captures > 1:
            raise RuntimeError("SECRET-SENTINEL delegated capture")
        return self._repository.get_spawn_provider_attempt

    def get_spawn_provider_outcome(self, authorization_id):
        return self._repository.get_spawn_provider_outcome(authorization_id)

    def list_spawn_provider_reconciliations(self, authorization_id):
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )


def test_source_interface_exceptions_never_leak(tmp_path):
    with c4b1._attempt_scene(tmp_path, "interface.db") as scene:
        with pytest.raises(TypeError) as excinfo:
            SidecarSpawnTerminalInventoryVerifier(
                _RaisingGetSource(scene.repository)
            )
        assert "interface failed" in str(excinfo.value)
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert excinfo.value.__suppress_context__
        # The delegated c4b3b verifier's repeated interface capture is
        # wrapped too: the sentinel dies inside the bounded flow.
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        source = _FlippingAttemptSource(scene.repository)
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as delegated:
            _verify(source, result, proofs)
        assert "source failed" in str(delegated.value)
        assert "SENTINEL" not in str(delegated.value)
        assert delegated.value.__cause__ is None
        assert delegated.value.__suppress_context__


def test_inventory_seal_detects_nested_record_mutations(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seal-drift.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        inventory = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        _validate_genuine_spawn_terminal_inventory(inventory)

        def _handoff_must_reject():
            with pytest.raises(
                SidecarSpawnTerminalInventoryRejection
            ) as excinfo:
                _validate_genuine_spawn_terminal_inventory(inventory)
            assert "not an exact genuine spawn terminal inventory" in str(
                excinfo.value
            )

        # A one-microsecond drift of either carried record's persisted
        # recorded time changes the canonical content and fails the
        # seal's fingerprint re-derivation even though the capability
        # snapshot still aliases these exact objects.
        completion_record = result.prepare_completion.checkpoint
        object.__setattr__(
            completion_record,
            "recorded_at",
            completion_record.recorded_at + timedelta(microseconds=1),
        )
        _handoff_must_reject()
        object.__setattr__(
            completion_record,
            "recorded_at",
            completion_record.recorded_at - timedelta(microseconds=1),
        )
        _validate_genuine_spawn_terminal_inventory(inventory)
        intent_record = result.checkpoint
        object.__setattr__(
            intent_record,
            "recorded_at",
            intent_record.recorded_at + timedelta(microseconds=1),
        )
        _handoff_must_reject()
        object.__setattr__(
            intent_record,
            "recorded_at",
            intent_record.recorded_at - timedelta(microseconds=1),
        )
        # Equal-content exact-type impostors inside the carried
        # records and their evidence reject at the exact nested
        # constructor rerun before any seal hashing.
        object.__setattr__(
            intent_record,
            "operation_key",
            _StringSubclass(intent_record.operation_key),
        )
        _handoff_must_reject()
        object.__setattr__(
            intent_record,
            "operation_key",
            str(intent_record.operation_key),
        )
        object.__setattr__(
            intent_record.evidence[0],
            "ref",
            _StringSubclass(intent_record.evidence[0].ref),
        )
        _handoff_must_reject()
        object.__setattr__(
            intent_record.evidence[0],
            "ref",
            str(intent_record.evidence[0].ref),
        )
        # The untouched seal still revalidates.
        _validate_genuine_spawn_terminal_inventory(inventory)


def test_proof_preflight_bounds_before_delegated_handoff(
    tmp_path, monkeypatch
):
    import trader.application.sidecar_spawn_terminal_inventory as module

    spy_calls: list = []

    def _spy(proof):
        spy_calls.append(proof)

    monkeypatch.setattr(
        module, "_validate_genuine_spawn_effect_proof", _spy
    )
    with c4b1._attempt_scene(tmp_path, "preflight.db") as scene:
        result = scene.spawn_result
        # Unit 1 is reconciled-accepted; units 2-4 are terminal
        # originals, so the reconciled history is genuinely carried.
        reconciled, _ = _terminal_reconciled(
            scene,
            1,
            state=(c4b3b.SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE),
            handle="reconciled-run-1",
        )
        proofs = (
            (reconciled,)
            + tuple(
                _terminal_original(scene, ordinal, _accepted(f"run-{ordinal}"))[0]
                for ordinal in (2, 3, 4)
            )
        )
        # A 65-output provider request nested inside a carried proof
        # must hit the local bound before the delegated predecessor
        # validator is ever invoked.
        provider_request = (
            proofs[1].attempt_record.authorization.provider_request
        )
        original_outputs = provider_request.outputs
        object.__setattr__(
            provider_request,
            "outputs",
            original_outputs * 65,
        )
        with pytest.raises(ValueError, match="cardinality limit"):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=proofs,
            )
        assert spy_calls == []
        # The canonical reconciliation request embedded in the carried
        # history observation is preflighted the same way.
        object.__setattr__(
            provider_request, "outputs", original_outputs
        )
        request = reconciled.reconciliation_history[0].observation.request
        object.__setattr__(request, "outputs", request.outputs * 65)
        with pytest.raises(ValueError, match="cardinality limit"):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=proofs,
            )
        assert spy_calls == []


def test_occurrence_checkpoint_count_bounded_before_traversal(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversized-source.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        occurrence = scene.repository.get(result.occurrence_id)
        hostile = _unvalidated_occurrence(
            occurrence,
            tuple(SimpleNamespace() for _ in range(
                len(SIDECAR_CHECKPOINT_SEQUENCE) + 1
            )),
        )
        source = _OccurrenceSource(scene.repository, hostile)
        with pytest.raises(
            SidecarSpawnTerminalInventoryRejection
        ) as excinfo:
            _verify(source, result, proofs)
        assert "malformed" in str(excinfo.value)
        assert source.calls == ["occurrence"]


# -- 4. request and entry hostility --------------------------------------------------


def test_request_construction_rejects_hostile_shapes(tmp_path):
    with c4b1._attempt_scene(tmp_path, "request.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)

        class _RequestSub(VerifySidecarSpawnTerminalInventoryRequest):
            pass

        for hostile_result in (None, SimpleNamespace(), 7):
            with pytest.raises(ValueError):
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=hostile_result,
                    proofs=proofs,
                )
        # A drifted pure descriptor value is also only a duck input
        # here, and building it already rejects on its own contract.
        with pytest.raises(ValueError):
            dataclasses.replace(result.descriptor, occurrence_id="x")
        with pytest.raises(ValueError):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result.descriptor,
                proofs=proofs,
            )
        for hostile_proofs in (
            None,
            list(proofs),
            (proofs[0], SimpleNamespace()),
            (proofs[0], True),
            (proofs[0], 7),
            {"proofs": proofs},
        ):
            with pytest.raises(ValueError):
                VerifySidecarSpawnTerminalInventoryRequest(
                    spawn_intent_result=result,
                    proofs=hostile_proofs,
                )
        # A non-committed zero-write c4a result never enters, even
        # though it constructs legally as a harmless copyable value.
        zero_write = SidecarSpawnIntentResult(
            occurrence_id=result.occurrence_id,
            prepare_completion=result.prepare_completion,
            descriptor=result.descriptor,
            disposition=SidecarSpawnIntentDisposition.SPAWN_INTENT_CONFLICT,
            projection=project_daily_review_sidecar_continuation(
                scene.repository.get(result.occurrence_id)
            ),
            checkpoint=None,
        )
        with pytest.raises(ValueError, match="committed spawn intent"):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=zero_write,
                proofs=proofs,
            )
        # A copied or cloned committed result cannot even exist.
        with pytest.raises(Exception):
            copy.copy(result)
        with pytest.raises(Exception):
            dataclasses.replace(result)
        request = VerifySidecarSpawnTerminalInventoryRequest(
            spawn_intent_result=result, proofs=proofs
        )
        assert repr(request) == (
            "<sidecar spawn terminal-inventory verification request>"
        )
        # A subclass request never enters the verifier.
        with pytest.raises(TypeError):
            SidecarSpawnTerminalInventoryVerifier(
                scene.repository
            ).verify_spawn_terminal_inventory(
                _RequestSub(
                    spawn_intent_result=result, proofs=proofs
                )
            )


def test_verifier_entry_requires_the_exact_genuine_request(tmp_path):
    with c4b1._attempt_scene(tmp_path, "entry.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        verifier = SidecarSpawnTerminalInventoryVerifier(
            scene.repository
        )
        for hostile in (
            None,
            (result, proofs),
            {
                "spawn_intent_result": result,
                "proofs": proofs,
            },
            SimpleNamespace(spawn_intent_result=result, proofs=proofs),
        ):
            with pytest.raises(TypeError):
                verifier.verify_spawn_terminal_inventory(hostile)
        # A reflectively mutated genuine request re-fails entry
        # validation before any read.
        mutated = VerifySidecarSpawnTerminalInventoryRequest(
            spawn_intent_result=result, proofs=proofs
        )
        object.__setattr__(mutated, "proofs", proofs[:3])
        source = _CountingInventorySource(scene.repository)
        with pytest.raises(TypeError):
            verifier.verify_spawn_terminal_inventory(mutated)
        assert source.calls == []
        # A drifted-but-shaped tuple with one non-proof item also
        # rejects at entry with no read.
        drifted = VerifySidecarSpawnTerminalInventoryRequest(
            spawn_intent_result=result, proofs=proofs
        )
        object.__setattr__(
            drifted,
            "proofs",
            (proofs[0], SimpleNamespace(), proofs[2], proofs[3]),
        )
        with pytest.raises(TypeError):
            verifier.verify_spawn_terminal_inventory(drifted)


def test_verifier_requires_the_complete_read_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "source.db"):
        for hostile in (
            None,
            object(),
            SimpleNamespace(
                get=lambda occurrence_id: None,
                get_spawn_provider_attempt=lambda key: None,
                get_spawn_provider_outcome=lambda key: None,
            ),
        ):
            with pytest.raises(TypeError):
                SidecarSpawnTerminalInventoryVerifier(hostile)


# -- 5. cardinality boundaries --------------------------------------------------------


@contextlib.contextmanager
def _n_unit_scene(tmp_path, name, sources: int):
    """One genuine c4a committed result with ``2 * sources`` units.

    Runs the unchanged predecessor chain over a brand-new isolated
    store with a parameterized ready-candidate source inventory, so
    the returned scene is always the one genuine one-object-bound c4a
    authority this slice consumes.
    """

    def _issue(store, sidecar):
        occurrence = sidecar.get("occ-dr-1")
        intent = occurrence.checkpoints[0]
        specs = {
            f"source-{index}": c4b1._ready_candidate(
                f"cand-{index}", index
            )
            for index in range(sources)
        }

        def envelope(source_id, candidate):
            return {
                "$schema": c4b1.DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
                "source_id": source_id,
                "occurrence_id": "occ-dr-1",
                "parent_job_fingerprint": occurrence.parent_job_fingerprint,
                "intent_checkpoint_id": intent.checkpoint_id,
                "intent_fingerprint": intent.semantic_fingerprint,
                "candidate": candidate,
            }

        captures = tuple(
            c4b1.PrepareCapturedSource(
                source_id=source_id,
                content_bytes=c4b1._capture_bytes(
                    envelope(source_id, candidate)
                ),
            )
            for source_id, candidate in specs.items()
        )
        inventory = tuple(
            c4b1.PrepareSourceInventoryEntry(
                source_id=capture.source_id,
                captured_sha256=hashlib.sha256(
                    capture.content_bytes
                ).hexdigest(),
            )
            for capture in captures
        )
        production = c4b1.produce_daily_review_prepare_facts(
            c4b1.ProduceDailyReviewPrepareFactsRequest(
                producer_contract_version=(
                    c4b1.DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                source_inventory=inventory,
                captures=captures,
            )
        )
        assembled = c4b1.assemble_sidecar_prepare_manifest(
            c4b1.AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=(
                    c4b1.DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                facts=production.fact_set,
                expected_attempt_count=1,
                occurred_at=c4b1.ACCEPTED_AT,
                claim_token=OWNER_A[1],
                code_revision=c4b1.CODE_REVISION,
            )
        )
        manifest_record = sidecar.accept_prepare_manifest(
            assembled.accept_command
        )
        bundle = c4b1.SidecarPrepareEffectEvidence(
            source_inventory=inventory,
            captures=captures,
            code_revision=c4b1.CODE_REVISION,
        )
        current = sidecar.get("occ-dr-1")
        current_intent = current.checkpoints[0]
        proof = c4b1.SidecarPrepareEffectVerifier(
            c4b1._FakeProofSource(current, (manifest_record,), bundle)
        ).verify_prepare_effect(
            c4b1.VerifySidecarPrepareEffectRequest(
                proof_contract_version=1,
                verifier_identity=(
                    c4b1.SidecarPrepareEffectVerifierIdentity
                    .PREPARE_C3A_C2A_C1_REPLAY
                ),
                verifier_version=1,
                occurrence_id="occ-dr-1",
                parent_job_identity=current.parent_job.identity,
                parent_job_fingerprint=current.parent_job_fingerprint,
                intent_checkpoint_id=current_intent.checkpoint_id,
                intent_fingerprint=current_intent.semantic_fingerprint,
                phase=c4b1.SidecarPhase.PREPARE,
                intent_idempotency_key=current_intent.idempotency_key,
                operation_key=current_intent.operation_key,
                evidence=current_intent.evidence,
                expected_manifest_id=(
                    manifest_record.manifest.manifest_id
                ),
                expected_manifest_fingerprint=(
                    manifest_record.manifest.manifest_fingerprint
                ),
            )
        )
        completion = c4b1.SidecarPrepareCompletionService(
            sidecar
        ).complete_prepare(
            c4b1.CompleteSidecarPrepareRequest(
                proof=proof,
                expected_attempt_count=1,
                occurred_at=c4b1.MID_LEASE,
                claim_token=OWNER_A[1],
            )
        )
        spawn_result = c4b1.SidecarSpawnIntentIssuanceService(
            sidecar
        ).issue_spawn_intent(
            c4b1.IssueSidecarSpawnIntentRequest(
                prepare_completion=completion,
                expected_attempt_count=1,
                occurred_at=c4b1.MID_LEASE,
                claim_token=OWNER_A[1],
            )
        )
        assert spawn_result.disposition is (
            c4b1.SidecarSpawnIntentDisposition.COMMITTED
        )
        return spawn_result

    store = CandidateStore.open(tmp_path / name)
    try:
        job = c4b1._scheduled_job()
        store.job_repository().create(job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)
        c4b1._running_owner(store)
        sidecar.append_checkpoint(
            c4b1.SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=c4b1.SidecarPhase.PREPARE,
                kind=c4b1.SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-1",
                operation_key="fx-op-prepare",
                expected_attempt_count=1,
                occurred_at=c4b1.CLAIMED_AT,
                claim_token=OWNER_A[1],
                predecessor_checkpoint_id=None,
                evidence=c4b1.INTENT_EVIDENCE,
            )
        )
        spawn_result = _issue(store, sidecar)
        yield SimpleNamespace(
            store=store,
            repository=sidecar,
            spawn_result=spawn_result,
            descriptor=spawn_result.descriptor,
        )
    finally:
        store.close()


def test_sixty_four_unit_inventory_mints_at_the_exact_bound(tmp_path):
    with _n_unit_scene(tmp_path, "n64.db", sources=32) as scene:
        result = scene.spawn_result
        assert len(result.descriptor.spawn_units) == (
            SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS
        )
        proofs = tuple(
            _terminal_original(
                scene, ordinal, _accepted(f"run-{ordinal}")
            )[0]
            for ordinal in range(1, 65)
        )
        inventory = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        assert inventory.classification is (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        )
        assert len(inventory.proofs) == 64
        _validate_genuine_spawn_terminal_inventory(inventory)


@pytest.mark.parametrize(
    ("label", "mutate"),
    [
        ("units", lambda result: object.__setattr__(
            result.descriptor,
            "spawn_units",
            result.descriptor.spawn_units * 17,
        )),
        ("outputs-per-unit", lambda result: object.__setattr__(
            result.descriptor.spawn_units[0],
            "outputs",
            result.descriptor.spawn_units[0].outputs * 65,
        )),
        ("work-items", lambda result: object.__setattr__(
            result.prepare_completion.proof.manifest,
            "work_items",
            result.prepare_completion.proof.manifest.work_items * 33,
        )),
        ("tasks-per-item", lambda result: object.__setattr__(
            result.prepare_completion.proof.manifest.work_items[0],
            "tasks",
            result.prepare_completion.proof.manifest.work_items[0].tasks
            * 33,
        )),
    ],
)
def test_over_bound_shapes_reject_before_any_validation(
    tmp_path, label, mutate
):
    with c4b1._attempt_scene(tmp_path, f"bound-{label}.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        mutate(result)
        with pytest.raises(ValueError, match="cardinality limit"):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=proofs,
            )


def test_over_bound_proof_count_rejects_before_any_validation(tmp_path):
    with _n_unit_scene(tmp_path, "bound-proofs.db", sources=32) as scene:
        result = scene.spawn_result
        proofs = tuple(
            _terminal_original(
                scene, ordinal, _accepted(f"run-{ordinal}")
            )[0]
            for ordinal in range(1, 65)
        )
        hostile = proofs + (proofs[0],)
        assert len(hostile) > SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS
        with pytest.raises(ValueError, match="cardinality limit"):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=hostile,
            )


# -- 6. the inventory capability ------------------------------------------------------


def test_inventory_capability_defenses(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cap.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        inventory = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        _validate_genuine_spawn_terminal_inventory(inventory)
        capability = object.__getattribute__(inventory, "_capability")
        fields = {
            "inventory_contract_version": (
                inventory.inventory_contract_version
            ),
            "verifier_version": inventory.verifier_version,
            "spawn_intent_result": inventory.spawn_intent_result,
            "proofs": inventory.proofs,
            "classification": inventory.classification,
            "inventory_fingerprint": inventory.inventory_fingerprint,
            "inventory_id": inventory.inventory_id,
        }
        # Direct construction without the capability is impossible.
        with pytest.raises(ValueError):
            SidecarSpawnTerminalInventory(**fields)
        # A stolen genuine capability never constructs a second
        # inventory: it stays bound to exactly the one original object.
        with pytest.raises(ValueError):
            SidecarSpawnTerminalInventory(
                **dict(fields, _capability=capability)
            )
        with pytest.raises(ValueError):
            dataclasses.replace(inventory)
        # A capability copied from an equal-semantics twin inventory:
        # the fields match, but the binding belongs to the twin.
        twin = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        assert twin == inventory
        with pytest.raises(ValueError):
            SidecarSpawnTerminalInventory(
                **dict(
                    fields,
                    _capability=object.__getattribute__(
                        twin, "_capability"
                    ),
                )
            )
        # A shallow copy reconstructs a raw equal object on this
        # Python, but its replayed capability can never pass the
        # private handoff; deep copy and pickle cannot even complete.
        clone = copy.copy(inventory)
        assert clone == inventory
        with pytest.raises(SidecarSpawnTerminalInventoryRejection):
            _validate_genuine_spawn_terminal_inventory(clone)
        with pytest.raises(Exception):
            copy.deepcopy(inventory)
        with pytest.raises(Exception):
            pickle.dumps(inventory)
        with pytest.raises(ValueError):
            copy.copy(capability)
        with pytest.raises(ValueError):
            capability.__setattr__("_inventory", inventory)
        with pytest.raises(ValueError):
            capability.__reduce__()
        # A subclass constructs unbound and fails the private handoff.
        class _HostileSubclass(SidecarSpawnTerminalInventory):
            pass

        subclass_inventory = _HostileSubclass(
            **dict(fields, _capability=capability)
        )
        with pytest.raises(SidecarSpawnTerminalInventoryRejection):
            _validate_genuine_spawn_terminal_inventory(subclass_inventory)
        # Mapping, tuple, and duck substitutions fail the handoff.
        for hostile in (
            None,
            fields,
            tuple(fields.values()),
            SimpleNamespace(**fields),
        ):
            with pytest.raises(SidecarSpawnTerminalInventoryRejection):
                _validate_genuine_spawn_terminal_inventory(hostile)
        # A reused capability against a second equal genuine inventory
        # fails: the second inventory's own binding is the control.
        second = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        object.__setattr__(second, "_capability", capability)
        with pytest.raises(SidecarSpawnTerminalInventoryRejection):
            _validate_genuine_spawn_terminal_inventory(second)
        # Reflectively mutated public semantics fail the handoff even
        # with the inventory's own bound capability still in place.
        object.__setattr__(
            inventory,
            "classification",
            SidecarSpawnTerminalInventoryClassification.EMPTY,
        )
        with pytest.raises(SidecarSpawnTerminalInventoryRejection):
            _validate_genuine_spawn_terminal_inventory(inventory)
        object.__setattr__(
            inventory,
            "classification",
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED,
        )
        object.__setattr__(inventory, "proofs", inventory.proofs[:3])
        with pytest.raises(SidecarSpawnTerminalInventoryRejection):
            _validate_genuine_spawn_terminal_inventory(inventory)


def test_result_construction_requires_canonical_order_and_derived_values(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "canonical.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        inventory = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        capability = object.__getattribute__(inventory, "_capability")
        base = {
            "inventory_contract_version": (
                inventory.inventory_contract_version
            ),
            "verifier_version": inventory.verifier_version,
            "spawn_intent_result": inventory.spawn_intent_result,
            "classification": inventory.classification,
            "inventory_fingerprint": inventory.inventory_fingerprint,
            "inventory_id": inventory.inventory_id,
            "_capability": capability,
        }
        # A permuted proofs tuple with the minted identity rejects.
        with pytest.raises(ValueError, match="canonical descriptor"):
            SidecarSpawnTerminalInventory(
                **dict(base, proofs=tuple(reversed(inventory.proofs)))
            )
        # Derived-value drift rejects: classification, fingerprint, id.
        with pytest.raises(ValueError, match="classification"):
            SidecarSpawnTerminalInventory(
                **dict(
                    base,
                    proofs=inventory.proofs,
                    classification=(
                        SidecarSpawnTerminalInventoryClassification.EMPTY
                    ),
                )
            )
        with pytest.raises(ValueError, match="inventory_fingerprint"):
            SidecarSpawnTerminalInventory(
                **dict(base, proofs=inventory.proofs, inventory_fingerprint="0" * 64)
            )
        with pytest.raises(ValueError, match="inventory_id"):
            SidecarSpawnTerminalInventory(
                **dict(
                    base,
                    proofs=inventory.proofs,
                    inventory_id=SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX
                    + "0" * 64,
                )
            )


def test_predecessor_result_and_proof_capabilities_attach(tmp_path):
    with c4b1._attempt_scene(tmp_path, "predecessor-cap.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene)
        # A cloned c4b3b proof (shallow copy of the genuine object)
        # never passes the genuine-proof handoff inside the request.
        clone_proof = copy.copy(proofs[0])
        with pytest.raises(ValueError):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=(clone_proof, proofs[1], proofs[2], proofs[3]),
            )
        # A reflectively mutated proof fails the same way.
        object.__setattr__(
            proofs[1], "justified_external_handle", "forged-handle"
        )
        with pytest.raises(ValueError):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=(clone_proof, proofs[1], proofs[2], proofs[3]),
            )
        # A reflectively mutated genuine c4a result whose nested value
        # no longer reconstructs rejects at request construction.
        object.__setattr__(
            result.descriptor, "descriptor_fingerprint", "0" * 64
        )
        with pytest.raises(ValueError):
            VerifySidecarSpawnTerminalInventoryRequest(
                spawn_intent_result=result,
                proofs=proofs,
            )


# -- 7. secret safety -----------------------------------------------------------------


def test_repr_and_errors_carry_no_values(tmp_path):
    with c4b1._attempt_scene(tmp_path, "secrets.db") as scene:
        result = scene.spawn_result
        proofs = _accepted_inventory_proofs(scene, count=1)
        proof_2, _ = _terminal_original(scene, 2, _accepted("secret-run-2"))
        proof_3, _ = _terminal_original(scene, 3, _accepted("run-3"))
        proof_4, _ = _terminal_original(scene, 4, _accepted("run-4"))
        proofs = (proofs[0], proof_2, proof_3, proof_4)
        inventory = _verify(
            _CountingInventorySource(scene.repository), result, proofs
        )
        request = VerifySidecarSpawnTerminalInventoryRequest(
            spawn_intent_result=result, proofs=proofs
        )
        for rendered in (repr(inventory), repr(request)):
            for sentinel in (
                "SENTINEL",
                "secret-run",
                "run-1",
                inventory.inventory_id,
                inventory.inventory_fingerprint,
                result.occurrence_id,
            ):
                assert sentinel not in rendered, sentinel
        # Every rejection category stays fixed and value-free with
        # suppressed chaining.
        for error in (
            RuntimeError("secret SENTINEL read failure"),
            SidecarStoreError("injected unknown commit SENTINEL"),
        ):
            source = _FailingInventorySource(
                scene.repository,
                fail_at="occurrence",
                error=error,
            )
            with pytest.raises(
                SidecarSpawnTerminalInventoryRejection
            ) as excinfo:
                _verify(source, result, proofs)
            assert "SENTINEL" not in str(excinfo.value)
            assert excinfo.value.__cause__ is None
            assert excinfo.value.__suppress_context__


# -- 8. closed source and scope surface ------------------------------------------------


def test_application_module_import_surface_is_closed():
    import trader.application.sidecar_spawn_terminal_inventory as module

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
        "trader.jobs",
        "trader.application.sidecar_spawn_effect_proof",
        "trader.application.sidecar_spawn_intent",
        "trader.persistence.sidecar_checkpoint",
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
    import trader.application.sidecar_spawn_terminal_inventory as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    calls = {"get": 0, "verify_spawn_effect": 0}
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
                if attr in calls:
                    calls[attr] += 1
                assert attr not in {
                    "spawn",
                    "reconcile",
                    "now",
                    "utcnow",
                    "append_checkpoint",
                    "append_spawn_provider_outcome",
                    "append_spawn_provider_reconciliation",
                    "begin_spawn_provider_attempt",
                    "record_spawn_attempt",
                    "get_spawn_attempt",
                    "accept_prepare_manifest",
                    "register",
                    "read_text",
                    "write_text",
                    "issue_spawn_intent",
                    "complete_prepare",
                    "verify_prepare_effect",
                    "request_spawn_attempt",
                    "execute_one",
                    "reconcile_one",
                }, attr
    # One occurrence read call site and one per-unit c4b3b verifier
    # invocation call site, both inside the single bounded flow.
    assert calls == {"get": 1, "verify_spawn_effect": 1}


def test_module_declares_no_mutable_sql_or_transport():
    import trader.application.sidecar_spawn_terminal_inventory as module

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
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS",
        "SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION",
        "SidecarSpawnTerminalInventory",
        "SidecarSpawnTerminalInventoryClassification",
        "SidecarSpawnTerminalInventoryReadSource",
        "SidecarSpawnTerminalInventoryRejection",
        "SidecarSpawnTerminalInventoryVerifier",
        "VerifySidecarSpawnTerminalInventoryRequest",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    assert (
        SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION == 1
        and SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION == 1
    )
    assert SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_PREFIX == "drssti_"
    assert SIDECAR_SPAWN_TERMINAL_INVENTORY_FINGERPRINT_SCHEMA.endswith(
        "spawn-terminal-inventory.fingerprint.v1"
    )
    assert SIDECAR_SPAWN_TERMINAL_INVENTORY_ID_SCHEMA.endswith(
        "spawn-terminal-inventory.identity.v1"
    )
    assert (
        SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_UNITS
        == SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_PROOFS
        == SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_OUTPUTS_PER_UNIT
        == SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_WORK_ITEMS
        == SIDECAR_SPAWN_TERMINAL_INVENTORY_MAX_TASKS_PER_WORK_ITEM
        == 64
    )
    assert len(SidecarSpawnTerminalInventoryClassification) == 3
    # The module-private handoff and mint are exported nowhere.
    for private in (
        "_validate_genuine_spawn_terminal_inventory",
        "_InventoryCapability",
        "_prove_inventory_relation",
        "_prevalidate_request",
    ):
        assert private not in application.__all__
    # No sequence-4 append, child-job, dispatch, or production surface
    # is added anywhere.
    for later_surface in (
        "AppendSidecarSpawnCompletion",
        "SidecarSpawnCompleted",
        "CompleteSidecarSpawn",
        "DispatchSidecarSpawn",
        "AgentResult",
        "OpenClawGateway",
    ):
        assert not hasattr(application, later_surface), later_surface
        assert not hasattr(persistence, later_surface), later_surface


def test_no_module_touches_the_live_data_directory():
    import trader.application.sidecar_spawn_terminal_inventory as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "data/trader.db" not in source
    assert "AUTO_POLYMARKET_DB_PATH" not in source
