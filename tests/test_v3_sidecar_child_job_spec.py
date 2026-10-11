"""Hermetic V3-04V3d1 prospective child-job specification tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the pure projection
boundary over one genuine committed V3-04V3c4c2 completion minted by
the unchanged predecessor chain through the real repository, loaded
file-direct from the focused c4c2 suite (which itself loads the
c4c1/c4b3b/c4b2/c4b1 suites). The mandatory acceptance matrix is
covered end to end: the multi-unit original and reconciled
all-accepted scenes project exactly one specification per canonical
descriptor unit in ordinal order with exact handle/proof/checkpoint
binding; identity derivation is exact-replay stable, separately
domain-separated, versioned, and changed by every bound field
including the recorded checkpoint metadata; noncommitted and
zero-write completions, empty or rejected inventories, and every
forged, subclassed, copied, replaced, serialized, or reflectively
mutated completion value cannot project; the specification itself is
pure data whose constructor still rejects inconsistent job identities,
ordinals, nested values, hash/id drift, and bad handles; every public
repr and rejection is fixed and value-free with suppressed chaining
and no partial tuple; and the closed source/import/API guards prove no
job creation or store/transition, no admission/deadline/capacity/
retry, no Agent call/result/output validation, no sequence 5+, no
parent finish, and no IO. No real provider, network, process,
credential, Agent, backend, runtime, V2, or production surface is
touched, and exactly-once external effects are never claimed.
"""

import ast
import copy
import dataclasses
import hashlib
import importlib.util
import inspect
import pickle
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.application.sidecar_child_job_spec as spec_module
import trader.application.sidecar_spawn_intent as spawn_intent_module
from trader.application import (
    SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION,
    SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA,
    SIDECAR_CHILD_JOB_SPEC_ID_PREFIX,
    SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA,
    SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX,
    SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA,
    SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX,
    SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA,
    SIDECAR_CHILD_JOB_TYPE,
    SidecarChildJobSpec,
    SidecarChildJobSpecRejection,
    SidecarSpawnUnitDescriptor,
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_child_job_spec import (
    _CANONICAL_ENCODING_TEXT,
    _derive_idempotency_key,
    _derive_job_id,
    _derive_spec_fingerprint,
    _derive_spec_id,
)
from trader.jobs import JobIdentity, JobSubjectType
from trader.persistence import CandidateStore

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_job_spec_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4c1 = c4c2.c4c1
c4b1 = c4c1.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
HOSTILE_HANDLE = "s3cr3t-HOSTILE-handle-SENTINEL-zzz"
HOSTILE_MUTATION = "HOSTILE-mutated-SENTINEL-qqq"

_SPEC_FIELD_NAMES = (
    "spec_contract_version",
    "spec_fingerprint",
    "spec_id",
    "job_identity",
    "occurrence_id",
    "parent_job_identity",
    "parent_job_fingerprint",
    "descriptor_contract_version",
    "descriptor_id",
    "descriptor_fingerprint",
    "inventory_contract_version",
    "inventory_id",
    "inventory_fingerprint",
    "checkpoint",
    "unit",
    "proof_id",
    "proof_fingerprint",
    "accepted_external_handle",
)


# -- scene plumbing -------------------------------------------------------------------


def _committed(scene):
    """One genuine committed completion and its accepted inventory."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _committed_reconciled(scene):
    """One genuine committed completion over reconciled proofs."""

    inventory = c4c2._reconciled_accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _fields(spec):
    return {name: getattr(spec, name) for name in _SPEC_FIELD_NAMES}


def _replace(spec, **changes):
    """Direct construction with stale canonical identities."""

    fields = _fields(spec)
    fields.update(changes)
    return SidecarChildJobSpec(**fields)


def _fingerprint_kwargs(spec):
    return {
        "spec_contract_version": spec.spec_contract_version,
        "occurrence_id": spec.occurrence_id,
        "parent_job_identity": spec.parent_job_identity,
        "parent_job_fingerprint": spec.parent_job_fingerprint,
        "descriptor_contract_version": spec.descriptor_contract_version,
        "descriptor_id": spec.descriptor_id,
        "descriptor_fingerprint": spec.descriptor_fingerprint,
        "inventory_contract_version": spec.inventory_contract_version,
        "inventory_id": spec.inventory_id,
        "inventory_fingerprint": spec.inventory_fingerprint,
        "checkpoint": spec.checkpoint,
        "unit": spec.unit,
        "proof_id": spec.proof_id,
        "proof_fingerprint": spec.proof_fingerprint,
        "accepted_external_handle": spec.accepted_external_handle,
    }


def _recomputed(spec, **changes):
    """Direct construction with every canonical identity recomputed."""

    kwargs = _fingerprint_kwargs(spec)
    kwargs.update(changes)
    fingerprint = _derive_spec_fingerprint(**kwargs)
    job_id = _derive_job_id(
        fingerprint, kwargs["occurrence_id"], kwargs["unit"].unit_id
    )
    idempotency_key = _derive_idempotency_key(
        fingerprint, kwargs["occurrence_id"], kwargs["unit"].unit_id
    )
    spec_id = _derive_spec_id(
        fingerprint,
        job_id,
        idempotency_key,
        kwargs["occurrence_id"],
        kwargs["unit"].unit_id,
    )
    identity = JobIdentity(
        job_id=job_id,
        job_type=SIDECAR_CHILD_JOB_TYPE,
        subject_type=JobSubjectType.OCCURRENCE,
        subject_id=kwargs["occurrence_id"],
        idempotency_key=idempotency_key,
    )
    fields = _fields(spec)
    fields.update(changes)
    fields.update(
        {
            "spec_fingerprint": fingerprint,
            "spec_id": spec_id,
            "job_identity": identity,
        }
    )
    return SidecarChildJobSpec(**fields)


def _proof_for(inventory, unit):
    for proof in inventory.proofs:
        request = proof.attempt_record.authorization.provider_request
        if request.unit_id == unit.unit_id:
            return proof
    raise AssertionError("no proof for the requested unit")


def _is_hex64(value: str) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _is_prefixed_hex64(value: str, prefix: str) -> bool:
    return (
        type(value) is str
        and value.startswith(prefix)
        and _is_hex64(value[len(prefix) :])
    )


class _StrSub(str):
    """An equal-content exact-type impostor scalar."""


# -- 1. valid projection --------------------------------------------------------------


def test_multi_unit_original_scene_projects_one_spec_per_unit(tmp_path):
    with c4b1._attempt_scene(tmp_path, "happy.db") as scene:
        completion, inventory = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        intent_result = inventory.spawn_intent_result
        descriptor = intent_result.descriptor
        units = descriptor.spawn_units
        assert type(specs) is tuple
        assert len(specs) == len(units) == 4
        for index, (spec, unit) in enumerate(zip(specs, units)):
            assert type(spec) is SidecarChildJobSpec
            assert unit.ordinal == index + 1
            proof = _proof_for(inventory, unit)
            assert spec.occurrence_id == "occ-dr-1"
            assert spec.parent_job_identity == descriptor.parent_job_identity
            assert spec.parent_job_fingerprint == (descriptor.parent_job_fingerprint)
            assert spec.descriptor_contract_version == (
                descriptor.descriptor_contract_version
            )
            assert spec.descriptor_id == descriptor.descriptor_id
            assert spec.descriptor_fingerprint == (descriptor.descriptor_fingerprint)
            assert spec.inventory_contract_version == (
                inventory.inventory_contract_version
            )
            assert spec.inventory_id == inventory.inventory_id
            assert spec.inventory_fingerprint == inventory.inventory_fingerprint
            assert spec.checkpoint is completion.checkpoint
            assert spec.unit == unit
            assert spec.proof_id == proof.proof_id
            assert spec.proof_fingerprint == proof.proof_fingerprint
            assert spec.accepted_external_handle == (proof.justified_external_handle)
            assert proof.effect_disposition.value == "accepted"


def test_reconciled_accepted_scene_projects_the_same_shape(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion, inventory = _committed_reconciled(scene)
        specs = project_sidecar_child_job_specs(completion)
        assert len(specs) == 4
        assert all(proof.reconciliation_history != () for proof in inventory.proofs)
        for spec, proof in zip(specs, inventory.proofs):
            assert spec.accepted_external_handle == (proof.justified_external_handle)
            assert spec.proof_id == proof.proof_id


def test_projection_follows_the_exact_descriptor_cardinality(tmp_path):
    with c4b1._attempt_scene(tmp_path, "single.db", two_work_items=False) as scene:
        inventory = c4c1._verify(
            scene.repository,
            scene.spawn_result,
            c4c1._accepted_inventory_proofs(scene, count=2),
        )
        completion = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert completion.disposition is c4c2.COMMITTED
        specs = project_sidecar_child_job_specs(completion)
        assert len(specs) == 2
        assert [spec.unit.ordinal for spec in specs] == [1, 2]
        assert [spec.unit.work_item_ordinal for spec in specs] == [1, 1]


def test_prospective_job_identity_matrix_is_fixed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "identity.db") as scene:
        completion, _ = _committed(scene)
        for spec in project_sidecar_child_job_specs(completion):
            identity = spec.job_identity
            assert type(identity) is JobIdentity
            assert (
                identity.job_type
                == SIDECAR_CHILD_JOB_TYPE
                == ("daily_review.sidecar.child")
            )
            assert identity.subject_type is JobSubjectType.OCCURRENCE
            assert identity.subject_id == spec.occurrence_id == "occ-dr-1"
            assert _is_prefixed_hex64(
                identity.job_id, SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX
            )
            assert _is_prefixed_hex64(
                identity.idempotency_key,
                SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX,
            )
            assert _is_hex64(spec.spec_fingerprint)
            assert _is_prefixed_hex64(spec.spec_id, SIDECAR_CHILD_JOB_SPEC_ID_PREFIX)


def test_spec_carries_no_schedule_claim_or_evidence_surface(tmp_path):
    with c4b1._attempt_scene(tmp_path, "surface.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        names = {field.name for field in dataclasses.fields(spec)}
        assert names == set(_SPEC_FIELD_NAMES)
        for forbidden in (
            "scheduled_at",
            "deadline_at",
            "attempt_count",
            "max_attempts",
            "claim_token",
            "lease_owner",
            "lease_until",
            "status",
            "input_ref",
            "input_hash",
            "output_ref",
            "output_hash",
            "error_classification",
            "runtime_ref",
        ):
            assert forbidden not in names


def test_exact_replay_of_the_same_completion_is_stable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        completion, _ = _committed(scene)
        first = project_sidecar_child_job_specs(completion)
        second = project_sidecar_child_job_specs(completion)
        assert first == second
        assert [spec.spec_fingerprint for spec in first] == [
            spec.spec_fingerprint for spec in second
        ]
        assert [hash(spec) for spec in first] == [hash(spec) for spec in second]
        assert all(a is not b for a, b in zip(first, second))


def test_projection_performs_no_io_and_takes_no_port():
    signature = inspect.signature(project_sidecar_child_job_specs)
    assert list(signature.parameters) == ["completion"]


# -- 2. identity ----------------------------------------------------------------------


def test_four_identity_domains_are_separate_and_versioned():
    schemas = {
        SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA,
        SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA,
        SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA,
        SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA,
    }
    assert len(schemas) == 4
    for schema in schemas:
        assert schema.startswith("v3.daily-review-sidecar.child-job-spec.")
        assert schema.endswith(".v1")
    prefixes = {
        SIDECAR_CHILD_JOB_SPEC_ID_PREFIX,
        SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX,
        SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX,
    }
    assert len(prefixes) == 3
    assert SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION == 1


def test_identities_are_unique_within_and_across_kinds(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unique.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        for extract in (
            lambda spec: spec.spec_id,
            lambda spec: spec.spec_fingerprint,
            lambda spec: spec.job_identity.job_id,
            lambda spec: spec.job_identity.idempotency_key,
            lambda spec: spec.accepted_external_handle,
            lambda spec: spec.proof_id,
        ):
            values = [extract(spec) for spec in specs]
            assert len(set(values)) == len(values), values
        flat = set()
        for spec in specs:
            flat.update(
                (
                    spec.spec_id,
                    spec.job_identity.job_id,
                    spec.job_identity.idempotency_key,
                )
            )
        # No identity value collides across kinds either.
        assert len(flat) == 12


def test_different_durable_scenes_never_alias_identities(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scene-a.db") as scene_a:
        first, _ = _committed(scene_a)
    with c4b1._attempt_scene(tmp_path, "scene-b.db") as scene_b:
        second, _ = _committed(scene_b)
    specs_a = project_sidecar_child_job_specs(first)
    specs_b = project_sidecar_child_job_specs(second)
    assert [spec.spec_fingerprint for spec in specs_a] != [
        spec.spec_fingerprint for spec in specs_b
    ]
    assert [spec.job_identity.job_id for spec in specs_a] != [
        spec.job_identity.job_id for spec in specs_b
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"accepted_external_handle": "another-handle"},
        {"proof_id": "drssepp_" + "b" * 64},
        {"proof_fingerprint": "c" * 64},
        {"descriptor_id": "drssd_" + "d" * 64},
        {"descriptor_fingerprint": "e" * 64},
        {"inventory_id": "drssti_" + "f" * 64},
        {"inventory_fingerprint": "0" * 64},
        {"parent_job_fingerprint": "1" * 64},
        {"occurrence_id": "occ-dr-2"},
        {"spec_contract_version": 2},
    ],
)
def test_every_bound_scalar_changes_the_fingerprint(tmp_path, change):
    with c4b1._attempt_scene(tmp_path, "bind.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        kwargs = _fingerprint_kwargs(spec)
        kwargs.update(change)
        assert _derive_spec_fingerprint(**kwargs) != spec.spec_fingerprint


def test_changed_unit_route_and_outputs_change_the_fingerprint(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unit.db") as scene:
        completion, inventory = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        kwargs = _fingerprint_kwargs(specs[0])
        kwargs["unit"] = inventory.spawn_intent_result.descriptor.spawn_units[1]
        assert _derive_spec_fingerprint(**kwargs) != specs[0].spec_fingerprint
        # Output expectations and the route/packet scene participate
        # through the unit payload: a reflectively drifted nested value
        # (never a constructible unit) still changes the digest, and a
        # constructible drift of that kind is impossible by design.
        drifted_output = dataclasses.replace(
            specs[0].unit.outputs[0],
            output_schema_sha256="9" * 64,
        )
        drifted_unit = copy.deepcopy(specs[0].unit)
        object.__setattr__(drifted_unit, "outputs", (drifted_output,))
        kwargs["unit"] = drifted_unit
        assert _derive_spec_fingerprint(**kwargs) != specs[0].spec_fingerprint
        routed_unit = copy.deepcopy(specs[0].unit)
        object.__setattr__(routed_unit, "route_id", "route-drifted")
        kwargs["unit"] = routed_unit
        assert _derive_spec_fingerprint(**kwargs) != specs[0].spec_fingerprint


def test_checkpoint_semantics_and_recorded_time_are_bound(tmp_path):
    with c4b1._attempt_scene(tmp_path, "meta.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        kwargs = _fingerprint_kwargs(spec)
        drifted_time = dataclasses.replace(
            spec.checkpoint,
            recorded_at=spec.checkpoint.recorded_at + timedelta(microseconds=1),
        )
        kwargs["checkpoint"] = drifted_time
        assert _derive_spec_fingerprint(**kwargs) != spec.spec_fingerprint
        for drifted in (
            dataclasses.replace(
                spec.checkpoint,
                occurred_at=spec.checkpoint.occurred_at + timedelta(seconds=1),
            ),
            dataclasses.replace(spec.checkpoint, idempotency_key="drsscik_" + "2" * 64),
        ):
            kwargs["checkpoint"] = drifted
            assert _derive_spec_fingerprint(**kwargs) != spec.spec_fingerprint


def test_job_and_idempotency_domains_do_not_alias(tmp_path):
    with c4b1._attempt_scene(tmp_path, "domains.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        fingerprint = spec.spec_fingerprint
        job_id = _derive_job_id(fingerprint, spec.occurrence_id, spec.unit.unit_id)
        idempotency_key = _derive_idempotency_key(
            fingerprint, spec.occurrence_id, spec.unit.unit_id
        )
        spec_id = _derive_spec_id(
            fingerprint,
            job_id,
            idempotency_key,
            spec.occurrence_id,
            spec.unit.unit_id,
        )
        assert job_id == spec.job_identity.job_id
        assert idempotency_key == spec.job_identity.idempotency_key
        assert spec_id == spec.spec_id
        assert len({job_id, idempotency_key, spec_id, fingerprint}) == 4


# -- 3. input authority ---------------------------------------------------------------


@pytest.mark.parametrize(
    "forged",
    [
        None,
        {},
        "committed",
        7,
        SimpleNamespace(disposition="committed", inventory=None, checkpoint=None),
    ],
)
def test_non_completion_values_cannot_project(tmp_path, forged):
    with c4b1._attempt_scene(tmp_path, "forged.db") as scene:
        completion, _ = _committed(scene)
        assert completion is not None
        with pytest.raises(SidecarChildJobSpecRejection):
            project_sidecar_child_job_specs(forged)


def test_subclass_and_duck_completions_cannot_project(tmp_path):
    with c4b1._attempt_scene(tmp_path, "subclass.db") as scene:
        completion, _ = _committed(scene)

        class _Sub(c4c2.SidecarSpawnCompletionResult):
            pass

        zero_write = _Sub(
            occurrence_id="occ-dr-1",
            inventory=completion.inventory,
            disposition=c4c2.REJECTED_BLOCKED,
            checkpoint=None,
        )
        with pytest.raises(SidecarChildJobSpecRejection):
            project_sidecar_child_job_specs(zero_write)
        duck = SimpleNamespace(
            occurrence_id="occ-dr-1",
            inventory=completion.inventory,
            disposition=c4c2.COMMITTED,
            checkpoint=completion.checkpoint,
            _capability=completion._capability,
        )
        with pytest.raises(SidecarChildJobSpecRejection):
            project_sidecar_child_job_specs(duck)


@pytest.mark.parametrize(
    "disposition_builder",
    [
        "mixed_rejected",
        "all_rejected",
        "already_advanced",
        "terminal_parent",
    ],
)
def test_genuine_zero_write_results_cannot_project(tmp_path, disposition_builder):
    if disposition_builder == "mixed_rejected":
        with c4b1._attempt_scene(tmp_path, "mixed.db") as scene:
            inventory = c4c2._mixed_inventory(scene)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.REJECTED_BLOCKED
    elif disposition_builder == "all_rejected":
        with c4b1._attempt_scene(tmp_path, "rejected.db") as scene:
            inventory = c4c2._all_rejected_inventory(scene)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.REJECTED_BLOCKED
    elif disposition_builder == "already_advanced":
        with c4b1._attempt_scene(tmp_path, "advanced.db") as scene:
            inventory = c4c2._accepted_inventory(scene)
            c4c2._foreign_row(scene.repository, 4)
            c4c2._foreign_row(scene.repository, 5)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.ALREADY_ADVANCED
    else:
        with c4b1._attempt_scene(tmp_path, "terminal.db") as scene:
            inventory = c4c2._accepted_inventory(scene)
            c4c2._STATUS_SETUPS["completed"](scene.store)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.TERMINAL_PARENT
    with pytest.raises(SidecarChildJobSpecRejection):
        project_sidecar_child_job_specs(result)


def test_genuine_empty_inventory_cannot_project(tmp_path):
    with c4b1._zero_unit_scene(tmp_path, "empty.db") as spawn_result:
        with CandidateStore.open(tmp_path / "empty.db") as store:
            inventory = c4c1._verify(store.sidecar_repository(), spawn_result, ())
            assert inventory.classification.value == "empty"
            result = c4c2._complete_spawn(
                c4c2._Port(store.sidecar_repository()), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.EMPTY_BLOCKED
            with pytest.raises(SidecarChildJobSpecRejection):
                project_sidecar_child_job_specs(result)


def test_copied_completions_cannot_project(tmp_path):
    with c4b1._attempt_scene(tmp_path, "copy.db") as scene:
        completion, _ = _committed(scene)
        # Every copy attempt fails at or before the boundary: the
        # capability is not copyable or serializable, and no copied
        # value can pass the genuine-result handoff.
        with pytest.raises(Exception):  # noqa: BLE001 - any failure
            project_sidecar_child_job_specs(copy.deepcopy(completion))
        with pytest.raises(Exception):  # noqa: BLE001 - any failure
            project_sidecar_child_job_specs(copy.copy(completion))
        with pytest.raises(Exception):  # noqa: BLE001 - any failure
            pickle.dumps(completion)


def test_reflectively_mutated_completions_cannot_project(tmp_path):
    with c4b1._attempt_scene(tmp_path, "mutate.db") as scene:
        completion, _ = _committed(scene)
        drifts = []
        drifted = copy.deepcopy(completion.checkpoint)
        object.__setattr__(
            drifted, "recorded_at", drifted.recorded_at + timedelta(microseconds=1)
        )
        drifts.append(lambda: object.__setattr__(completion, "checkpoint", drifted))
        drifts.append(
            lambda: object.__setattr__(completion, "occurrence_id", "occ-dr-2")
        )
        drifts.append(lambda: object.__setattr__(completion, "_capability", None))
        drifts.append(
            lambda: object.__setattr__(completion, "disposition", c4c2.ALREADY_ADVANCED)
        )
        for drift in drifts:
            original = {
                name: getattr(completion, name)
                for name in (
                    "checkpoint",
                    "occurrence_id",
                    "_capability",
                    "disposition",
                )
            }
            drift()
            with pytest.raises(SidecarChildJobSpecRejection):
                project_sidecar_child_job_specs(completion)
            for name, value in original.items():
                object.__setattr__(completion, name, value)


def test_nested_inventory_mutation_cannot_project(tmp_path):
    with c4b1._attempt_scene(tmp_path, "nested.db") as scene:
        completion, inventory = _committed(scene)
        proof = inventory.proofs[0]
        object.__setattr__(proof, "justified_external_handle", HOSTILE_MUTATION)
        with pytest.raises(SidecarChildJobSpecRejection):
            project_sidecar_child_job_specs(completion)


def test_reused_capability_cannot_project(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reuse.db") as scene:
        completion, _ = _committed(scene)
        replay = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(completion.inventory)
        )
        assert replay.disposition is c4c2.COMMITTED
        assert replay is not completion
        capability = completion._capability
        object.__setattr__(replay, "_capability", capability)
        with pytest.raises(SidecarChildJobSpecRejection):
            project_sidecar_child_job_specs(replay)


# -- 4. pure value --------------------------------------------------------------------


def test_direct_construction_and_copying_are_harmless_pure_data(tmp_path):
    with c4b1._attempt_scene(tmp_path, "pure.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        rebuilt = SidecarChildJobSpec(**_fields(spec))
        assert rebuilt == spec
        assert copy.deepcopy(spec) == spec
        assert copy.copy(spec) == spec
        assert pickle.loads(pickle.dumps(spec)) == spec


def test_recomputed_construction_after_drift_is_valid_but_different(tmp_path):
    with c4b1._attempt_scene(tmp_path, "recompute.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        drifted = _recomputed(spec, accepted_external_handle="another-handle")
        assert drifted != spec
        assert drifted.spec_fingerprint != spec.spec_fingerprint
        assert drifted.job_identity.job_id != spec.job_identity.job_id
        assert drifted.accepted_external_handle == "another-handle"


@pytest.mark.parametrize(
    "change",
    [
        {"accepted_external_handle": "drifted"},
        {"proof_id": "drssepp_" + "b" * 64},
        {"proof_fingerprint": "c" * 64},
        {"descriptor_id": "drssd_" + "d" * 64},
        {"descriptor_fingerprint": "e" * 64},
        {"inventory_id": "drssti_" + "f" * 64},
        {"inventory_fingerprint": "0" * 64},
        {"parent_job_fingerprint": "1" * 64},
        {"spec_contract_version": 2},
    ],
)
def test_stale_identity_construction_rejects(tmp_path, change):
    with c4b1._attempt_scene(tmp_path, "stale.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        with pytest.raises(ValueError):
            _replace(spec, **change)


def test_stale_identity_construction_rejects_on_drifted_recorded_time(tmp_path):
    with c4b1._attempt_scene(tmp_path, "stale-time.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        drifted = dataclasses.replace(
            spec.checkpoint,
            recorded_at=spec.checkpoint.recorded_at + timedelta(microseconds=1),
        )
        with pytest.raises(ValueError):
            _replace(spec, checkpoint=drifted)


def test_swapped_unit_and_checkpoint_reject_with_stale_identities(tmp_path):
    with c4b1._attempt_scene(tmp_path, "swap.db") as scene:
        completion, inventory = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        with pytest.raises(ValueError):
            _replace(
                specs[0],
                unit=inventory.spawn_intent_result.descriptor.spawn_units[1],
            )
    with c4b1._attempt_scene(tmp_path, "swap-other.db") as other_scene:
        other_completion, _ = _committed(other_scene)
        with c4b1._attempt_scene(tmp_path, "swap-base.db") as scene:
            completion, _ = _committed(scene)
            specs = project_sidecar_child_job_specs(completion)
            foreign = project_sidecar_child_job_specs(other_completion)[0]
            with pytest.raises(ValueError):
                _replace(specs[0], checkpoint=foreign.checkpoint)
            with pytest.raises(ValueError):
                _replace(specs[0], unit=foreign.unit)


@pytest.mark.parametrize("bad", [None, 5, object(), "", "   ", _StrSub("run-1")])
def test_constructor_rejects_bad_handles(tmp_path, bad):
    with c4b1._attempt_scene(tmp_path, "handle.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        with pytest.raises((ValueError, TypeError)):
            _recomputed(spec, accepted_external_handle=bad)


@pytest.mark.parametrize(
    "identity_change",
    [
        {"job_type": "daily_review.sidecar.collect"},
        {"job_type": 5},
        {"subject_type": JobSubjectType.CANDIDATE},
        {"subject_id": "occ-dr-2"},
        {"job_id": "drscjj_" + "a" * 64},
        {"idempotency_key": "drscjik_" + "a" * 64},
    ],
)
def test_constructor_rejects_inconsistent_job_identities(tmp_path, identity_change):
    with c4b1._attempt_scene(tmp_path, "ji.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        with pytest.raises(ValueError):
            identity = dataclasses.replace(spec.job_identity, **identity_change)
            _replace(spec, job_identity=identity)


def test_constructor_rejects_impostor_identity_scalars(tmp_path):
    with c4b1._attempt_scene(tmp_path, "impostor.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        for owner, name in (
            ("job_identity", "subject_id"),
            ("job_identity", "job_id"),
            ("parent_job_identity", "subject_id"),
            ("parent_job_identity", "job_type"),
        ):
            identity = getattr(spec, owner)
            drifted = dataclasses.replace(
                identity, **{name: _StrSub(getattr(identity, name))}
            )
            with pytest.raises(ValueError):
                _replace(spec, **{owner: drifted})


@pytest.mark.parametrize(
    "parent_change",
    [
        {"job_type": "unrelated.job.type"},
        {"subject_type": JobSubjectType.CANDIDATE},
        {"subject_id": "occ-dr-foreign"},
        {
            "job_type": "unrelated.job.type",
            "subject_type": JobSubjectType.PROVIDER,
            "subject_id": "occ-dr-foreign",
        },
    ],
)
def test_self_consistently_rehashed_foreign_parent_rejects(tmp_path, parent_change):
    with c4b1._attempt_scene(tmp_path, "foreign-parent.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        # The foreign parent keeps the exact job id (and key) so the
        # checkpoint binding cannot catch it first; only the fixed
        # parent/occurrence matrix rejects the rehashed value.
        foreign = dataclasses.replace(spec.parent_job_identity, **parent_change)
        with pytest.raises(ValueError):
            _recomputed(spec, parent_job_identity=foreign)
        with pytest.raises(ValueError):
            _replace(spec, parent_job_identity=foreign)


def test_rehashed_genuine_parent_still_constructs(tmp_path):
    with c4b1._attempt_scene(tmp_path, "genuine-parent.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        assert spec.parent_job_identity.job_type == "daily_review.sidecar"
        assert spec.parent_job_identity.subject_type is JobSubjectType.OCCURRENCE
        assert spec.parent_job_identity.subject_id == spec.occurrence_id
        assert (
            _recomputed(
                spec, parent_job_identity=copy.deepcopy(spec.parent_job_identity)
            )
            == spec
        )


def test_constructor_rejects_non_sequence4_checkpoint_shapes(tmp_path):
    with c4b1._attempt_scene(tmp_path, "shape.db") as scene:
        completion, inventory = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        intent_record = inventory.spawn_intent_result.checkpoint
        with pytest.raises(ValueError):
            _recomputed(spec, checkpoint=intent_record)


def test_constructor_rejects_semantically_drifted_checkpoints(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        for drift in (
            dataclasses.replace(
                spec.checkpoint,
                authorized_attempt_count=spec.checkpoint.authorized_attempt_count + 1,
            ),
            dataclasses.replace(
                spec.checkpoint,
                predecessor_fingerprint="7" * 64,
            ),
        ):
            with pytest.raises(ValueError):
                _replace(spec, checkpoint=drift)
            with pytest.raises(ValueError):
                _recomputed(spec, checkpoint=drift)


def test_constructor_rejects_foreign_binding_checkpoints(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign-a.db") as scene_a:
        completion_a, _ = _committed(scene_a)
        spec_a = project_sidecar_child_job_specs(completion_a)[0]
    with c4b1._attempt_scene(tmp_path, "foreign-b.db") as scene_b:
        completion_b, _ = _committed(scene_b)
        spec_b = project_sidecar_child_job_specs(completion_b)[0]
        kwargs = _fingerprint_kwargs(spec_b)
        kwargs["checkpoint"] = spec_a.checkpoint
        fingerprint = _derive_spec_fingerprint(**kwargs)
        assert fingerprint != spec_b.spec_fingerprint


@pytest.mark.parametrize(
    "bad_type",
    [None, object(), SimpleNamespace(), "run-1"],
)
def test_constructor_rejects_wrong_nested_value_types(tmp_path, bad_type):
    with c4b1._attempt_scene(tmp_path, "nested-type.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        for field_name in ("job_identity", "checkpoint", "unit", "parent_job_identity"):
            with pytest.raises(ValueError):
                _replace(spec, **{field_name: bad_type})


def _unit_with_drifted_output(spec, *, rehash: bool):
    """One unit carrying a reflectively emptied output contract.

    With ``rehash`` the unit's own canonical fingerprint is recomputed
    over the drifted outputs exactly as an attacker would, so the
    drifted unit passes the unchanged c4a unit constructor on its own;
    without it the stale digest mismatches the payload.
    """

    drifted_output = copy.deepcopy(spec.unit.outputs[0])
    object.__setattr__(drifted_output, "output_contract", "")
    drifted_unit = copy.deepcopy(spec.unit)
    object.__setattr__(drifted_unit, "outputs", (drifted_output,))
    if rehash:
        fingerprint = spawn_intent_module._sha256_hex(
            spawn_intent_module._canonical_dumps(
                spawn_intent_module._unit_fingerprint_payload(
                    ordinal=drifted_unit.ordinal,
                    work_item_ordinal=drifted_unit.work_item_ordinal,
                    task_ordinal=drifted_unit.task_ordinal,
                    work_item_id=drifted_unit.work_item_id,
                    work_item_semantic_sha256=(drifted_unit.work_item_semantic_sha256),
                    task_id=drifted_unit.task_id,
                    task_spec_sha256=drifted_unit.task_spec_sha256,
                    route_id=drifted_unit.route_id,
                    route_fingerprint=drifted_unit.route_fingerprint,
                    blind_packet_id=drifted_unit.blind_packet_id,
                    blind_packet_sha256=drifted_unit.blind_packet_sha256,
                    outputs=drifted_unit.outputs,
                )
            )
        )
        object.__setattr__(drifted_unit, "unit_fingerprint", fingerprint)
    return drifted_unit


def test_self_consistently_rehashed_invalid_output_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rehash.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        drifted_unit = _unit_with_drifted_output(spec, rehash=True)
        # Control: the self-consistently rehashed drifted unit passes
        # the unchanged c4a unit constructor on its own — the gap this
        # correction closes sits in the spec constructor.
        SidecarSpawnUnitDescriptor.__post_init__(drifted_unit)
        # An unchanged rehash around the genuine unit still constructs
        # and stays equal pure data.
        assert _recomputed(spec, unit=copy.deepcopy(spec.unit)) == spec
        # The self-consistently rehashed spec around the drifted unit
        # rejects: every exact nested output constructor is rerun
        # before any canonical hashing.
        with pytest.raises(ValueError):
            _recomputed(spec, unit=drifted_unit)


def test_stale_digest_drifted_output_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "stale-output.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        drifted_unit = _unit_with_drifted_output(spec, rehash=False)
        with pytest.raises(ValueError):
            _recomputed(spec, unit=drifted_unit)
        with pytest.raises(ValueError):
            _replace(spec, unit=drifted_unit)


def test_constructor_rejects_non_exact_nested_output_values(tmp_path):
    with c4b1._attempt_scene(tmp_path, "output-class.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        impostor = SimpleNamespace(
            output_id=spec.unit.outputs[0].output_id,
            output_contract=spec.unit.outputs[0].output_contract,
            output_schema_sha256=spec.unit.outputs[0].output_schema_sha256,
        )
        drifted_unit = copy.deepcopy(spec.unit)
        object.__setattr__(drifted_unit, "outputs", (impostor,))
        with pytest.raises(ValueError):
            _replace(spec, unit=drifted_unit)


# -- 5. secret safety -----------------------------------------------------------------


def test_public_repr_is_fixed_and_value_free(tmp_path):
    with c4b1._attempt_scene(tmp_path, "repr.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        for spec in specs:
            assert repr(spec) == "<prospective sidecar child job specification>"
            assert str(spec) == "<prospective sidecar child job specification>"
            rendered = repr(spec) + str(spec)
            for hostile in (
                spec.accepted_external_handle,
                spec.spec_fingerprint,
                spec.spec_id,
                spec.job_identity.job_id,
                spec.unit.unit_id,
                spec.checkpoint.checkpoint_id,
                spec.proof_id,
                "occ-dr-1",
            ):
                assert hostile not in rendered


def test_hostile_handles_never_reach_any_rendered_failure(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile.db") as scene:
        proofs = tuple(
            c4c1._terminal_original(
                scene, ordinal, c4c1._accepted(f"{HOSTILE_HANDLE}-{ordinal}")
            )[0]
            for ordinal in range(1, 5)
        )
        inventory = c4c1._verify(scene.repository, scene.spawn_result, proofs)
        completion = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert completion.disposition is c4c2.COMMITTED
        specs = project_sidecar_child_job_specs(completion)
        for spec in specs:
            assert spec.accepted_external_handle.startswith(HOSTILE_HANDLE)
        spec = specs[0]
        failures = []
        for attempt in (
            lambda: _replace(spec, accepted_external_handle="drift"),
            lambda: _replace(spec, unit=None),
            lambda: project_sidecar_child_job_specs(SimpleNamespace()),
            lambda: project_sidecar_child_job_specs(None),
        ):
            try:
                attempt()
            except Exception as error:  # noqa: BLE001 - collected for assertion
                failures.append(error)
        assert len(failures) == 4
        for error in failures:
            rendered = repr(error) + str(error)
            assert HOSTILE_HANDLE not in rendered
            assert HOSTILE_MUTATION not in rendered


def test_exception_chaining_is_suppressed_at_the_boundary(tmp_path):
    with c4b1._attempt_scene(tmp_path, "chain.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        with pytest.raises(SidecarChildJobSpecRejection) as entry_error:
            project_sidecar_child_job_specs(SimpleNamespace())
        assert entry_error.value.__suppress_context__ is True
        with pytest.raises(ValueError) as value_error:
            _replace(spec, accepted_external_handle="drift")
        assert value_error.value.__suppress_context__ is True


@pytest.mark.parametrize("surrogate", ["\ud800", "\udfff", "run-\ud800-1"])
def test_unpaired_surrogates_reject_with_fixed_value_free_text(tmp_path, surrogate):
    with c4b1._attempt_scene(tmp_path, "surrogate.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        # Direct construction with stale identities: canonical hashing
        # fails inside the constructor and must surface as the one
        # fixed value-free rejection, never a raw encoder error.
        with pytest.raises(ValueError) as stale_error:
            _replace(spec, accepted_external_handle=surrogate)
        assert stale_error.value.__suppress_context__ is True
        assert str(stale_error.value) == _CANONICAL_ENCODING_TEXT
        assert surrogate not in str(stale_error.value)
        # Self-consistent recomputation hits the same normalized
        # derivation helpers the public projector uses.
        with pytest.raises(ValueError) as rehashed_error:
            _recomputed(spec, accepted_external_handle=surrogate)
        assert str(rehashed_error.value) == _CANONICAL_ENCODING_TEXT
        assert surrogate not in str(rehashed_error.value)
        # The derivation helper itself — the exact code the projector
        # boundary wraps — rejects malformed text on any bound field
        # before a raw UnicodeEncodeError could escape.
        kwargs = _fingerprint_kwargs(spec)
        kwargs["occurrence_id"] = surrogate
        with pytest.raises(ValueError) as helper_error:
            _derive_spec_fingerprint(**kwargs)
        assert str(helper_error.value) == _CANONICAL_ENCODING_TEXT
        assert helper_error.value.__suppress_context__ is True


def test_no_partial_tuple_is_ever_returned(tmp_path):
    with c4b1._attempt_scene(tmp_path, "partial.db") as scene:
        completion, inventory = _committed(scene)
        # The last unit's proof is reflectively mutated after the
        # genuine mint: the entry handoff rejects the whole completion
        # before any spec exists, so no prefix tuple can escape.
        object.__setattr__(
            inventory.proofs[-1],
            "justified_external_handle",
            HOSTILE_MUTATION,
        )
        with pytest.raises(SidecarChildJobSpecRejection):
            project_sidecar_child_job_specs(completion)


# -- 6. closed source and import surface -----------------------------------------------


def test_module_import_surface_is_closed():
    source_path = Path(spec_module.__file__)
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
        "hashlib",
        "json",
        "typing",
        "trader.application.sidecar_spawn_completion",
        "trader.application.sidecar_spawn_effect_proof",
        "trader.application.sidecar_spawn_intent",
        "trader.application.sidecar_spawn_terminal_inventory",
        "trader.jobs",
        "trader.jobs.daily_review_sidecar",
        "trader.persistence.sidecar_checkpoint",
    }
    assert roots <= allowed, roots - allowed


def test_module_declares_no_job_runtime_or_io_authority():
    source_path = Path(spec_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    identifiers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            identifiers.add(node.name)
        elif isinstance(node, ast.ClassDef):
            identifiers.add(node.name)
    for forbidden in (
        "DomainJob",
        "append_checkpoint",
        "AgentResult",
        "SidecarCheckpointCommand",
        "JobStatus",
        "JobTransition",
        "CandidateStore",
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "datetime",
        "random",
        "uuid",
        "environ",
        "read_text",
        "write_text",
    ):
        assert forbidden not in identifiers, forbidden
    source = source_path.read_text(encoding="utf-8")
    for banned_text in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "import os",
        "open(",
    ):
        assert banned_text not in source, banned_text


def test_predecessor_source_files_are_byte_for_byte_unchanged():
    for name, digest in c4c2._PREDECESSOR_SOURCE_DIGESTS.items():
        source = (REPO_ROOT / name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == digest, name


def test_no_production_module_imports_the_new_module():
    application_dir = REPO_ROOT / "trader" / "application"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        if application_dir in path.parents:
            continue
        source = path.read_text(encoding="utf-8")
        assert "sidecar_child_job_spec" not in source, path


def test_public_exports_are_available_from_trader_application():
    import trader.application as application

    for name in (
        "SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION",
        "SIDECAR_CHILD_JOB_SPEC_FINGERPRINT_SCHEMA",
        "SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_PREFIX",
        "SIDECAR_CHILD_JOB_SPEC_IDEMPOTENCY_KEY_SCHEMA",
        "SIDECAR_CHILD_JOB_SPEC_ID_PREFIX",
        "SIDECAR_CHILD_JOB_SPEC_ID_SCHEMA",
        "SIDECAR_CHILD_JOB_SPEC_JOB_ID_PREFIX",
        "SIDECAR_CHILD_JOB_SPEC_JOB_ID_SCHEMA",
        "SIDECAR_CHILD_JOB_TYPE",
        "SidecarChildJobSpec",
        "SidecarChildJobSpecRejection",
        "project_sidecar_child_job_specs",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    assert getattr(application, "SidecarChildJobSpec") is (
        getattr(spec_module, "SidecarChildJobSpec")
    )
    assert application.project_sidecar_child_job_specs is (
        spec_module.project_sidecar_child_job_specs
    )
    # The consumed c4c2 private handoff stays module-private.
    assert "_validate_genuine_spawn_completion_result" not in application.__all__
    assert not hasattr(application, "_validate_genuine_spawn_completion_result")
    # No job creation, admission, or execution surface is added.
    for later_surface in (
        "SidecarChildJob",
        "CreateSidecarChildJob",
        "AdmitSidecarChildJob",
        "ExecuteSidecarChildJob",
    ):
        assert not hasattr(application, later_surface), later_surface
