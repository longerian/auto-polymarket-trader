"""Hermetic V3-04V3d4c1 source-bound child-envelope policy tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the frozen d4c1 contract
over genuine original and reconciled V3-04V3c4c2 completions minted by
the unchanged predecessor chain and loaded file-direct from the
focused c4c2 suite: one immutable pure candidate envelope per complete
ordered descriptor unit, with every child value derived inside from
the genuine source alone.

Two test-local scene controls make the wall-clock-stamped
store-observed ``recorded_at`` deterministic without touching any
production code: the sidecar repository's ``datetime`` is spoofed by
one frozen subclass — the established clock-spoof pattern of these
suites — so every appended checkpoint row (including the bound
sequence-4 completion) carries one chosen UTC instant, and the scene
harness's parent-job deadline module global is extended past that
instant so the genuine scene sits inside the parent's remaining
lifetime. Neither control reaches the policy: the policy module
itself still has no clock, and the parent deadline stays a durable
fact pinned by the immutable parent fingerprint.

The frozen choices are asserted exactly: creation and schedule are
the checkpoint's exact ``recorded_at`` normalized to UTC and equal;
the deadline is the next 00:00/12:00 UTC boundary strictly after it
(an on-boundary instant receives the following boundary twelve hours
later), capped at the parent deadline, with the calendar rolling over
in UTC and any boundary overflow rejecting; every child carries
``attempt_count = 0`` and ``max_attempts = 3`` while no accepted spawn
consumes a child attempt; each unit binds its exact d3b input bytes,
canonical d4b1 reference, and SHA-256; and the closed canonical policy
proof binds the completion identity/checkpoint, the complete ordered
c4d1 unit/spec/proof/handle set, every input/snapshot/envelope byte
vector with its fingerprint, the parent cap provenance, and the fixed
policy key/version with every derived time/attempt field, hashed as
the frozen ADR spells the domain separator. Publication is explicitly
labeled unverified and never claimed committed from a ref, hash,
filename, or enum; no version or profile parameter exists to callers;
the same genuine source replays byte-identically; a changed source or
cap changes the proof; and hostile completion, parent, or value
inputs fail closed with one of the closed fixed value-free texts with
suppressed chaining before any candidate exists.

Old-candidate invalidation and persisted snapshots (frozen contract,
documented here because this slice adds no persistence path): a future
policy version must use a new schema/domain separator under a
separately reviewed ADR, candidate evidence produced under version 1
is stale for new registration under that later version and must be
regenerated, while every already persisted snapshot stays an
immutable historical fact whose original policy proof is never
rewritten, promoted, or silently reauthorized by the upgrade.

Genuine-source and embedded-handle drift against a different or
mutated completion is deliberately not duplicated here: it is owned
and proven by the focused c4c2 genuine-result suite and the d3b
``test_different_durable_scenes_never_alias_source_bytes``,
``test_source_subset_and_altered_handle_return_none``,
``test_altered_embedded_handle_returns_none``, and
``test_nested_handle_mutation_cannot_source`` tests, whose continued
existence this module guards. Nothing here registers a DomainJob or
binding, claims or leases work, touches the content store, or changes
one durable table.

The policy module is deliberately NOT a ``trader.application`` package
export: the frozen ADR forbids any runtime, scheduler, Product Control,
CLI, UI, V2, or trading module from importing it, and importing the
package executes its ``__init__``. This suite imports the module
directly and guards, in a fresh interpreter, that importing
``trader.application`` never loads it.
"""

import contextlib
import copy
import dataclasses
import hashlib
import importlib.util
import inspect
import json
import subprocess
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.persistence.sidecar_repository as sidecar_repository_module
from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_input_payload,
)
from trader.application.sidecar_child_envelope_policy import (
    _BOUNDARY_OVERFLOW_TEXT,
    _CANDIDATE_VALUE_TEXT,
    _CANONICAL_ENCODING_TEXT,
    _EXPIRED_CAP_TEXT,
    _NOT_GENUINE_COMPLETION_TEXT,
    _NOT_PROJECTABLE_TEXT,
    _PARENT_ARGUMENT_TEXT,
    _PARENT_LIFETIME_TEXT,
    _PROJECTION_RELATION_TEXT,
    _PROOF_VALUE_TEXT,
    _RESULT_VALUE_TEXT,
    SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT,
    SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS,
    SIDECAR_CHILD_ENVELOPE_POLICY_KEY,
    SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_DOMAIN_PREFIX,
    SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_SCHEMA,
    SidecarChildEnvelopeCandidate,
    SidecarChildEnvelopePolicyProof,
    SidecarChildEnvelopePolicyRejection,
    SidecarChildEnvelopePolicyResult,
    SidecarChildEnvelopePublicationLabel,
    _next_twelve_hour_boundary,
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_envelope_policy_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

# The d3b tests that own genuine source/embedded-handle drift
# admission; this module characterizes the d4c1 deltas and never
# repeats their probes.
_D3B_DRIFT_OWNERS = (
    "test_different_durable_scenes_never_alias_source_bytes",
    "test_source_subset_and_altered_handle_return_none",
    "test_altered_embedded_handle_returns_none",
    "test_nested_handle_mutation_cannot_source",
)

#: The closed set of fixed value-free policy rejection texts; every
#: hostile probe below must land in exactly this set.
_POLICY_TEXTS = frozenset(
    {
        _NOT_GENUINE_COMPLETION_TEXT,
        _NOT_PROJECTABLE_TEXT,
        _PROJECTION_RELATION_TEXT,
        _PARENT_ARGUMENT_TEXT,
        _PARENT_LIFETIME_TEXT,
        _EXPIRED_CAP_TEXT,
        _BOUNDARY_OVERFLOW_TEXT,
        _CANONICAL_ENCODING_TEXT,
    }
)

#: The closed set of fixed value-free value-constructor texts.
_VALUE_TEXTS = frozenset({_PROOF_VALUE_TEXT, _CANDIDATE_VALUE_TEXT, _RESULT_VALUE_TEXT})

#: Every durable table the genuine scene can touch; the no-write proof
#: counts them all before and after each policy call.
_DURABLE_TABLES = (
    "jobs",
    "job_transition_events",
    "job_due_selections",
    "daily_review_sidecar_occurrences",
    "daily_review_sidecar_checkpoints",
    "daily_review_sidecar_prepare_manifests",
    "daily_review_sidecar_spawn_attempt_requests",
    "daily_review_sidecar_spawn_provider_attempts",
    "daily_review_sidecar_spawn_provider_outcomes",
    "daily_review_sidecar_spawn_provider_reconciliations",
    "daily_review_sidecar_child_job_bindings",
)

#: One far-future parent deadline under which the twelve-hour grid
#: boundary — never the cap — always binds (the boundary is at most
#: twelve hours past any recorded instant).
_FAR_PARENT_DEADLINE = datetime(2027, 1, 5, 0, 0, tzinfo=UTC)


# -- deterministic scene plumbing ----------------------------------------------------


class _FrozenClock:
    """One facade clock returning one exact ``datetime`` instant.

    Replacing a module's ``datetime`` name with this object freezes
    that module's ``datetime.now`` while delegating every other
    attribute to the real class. The returned instants are exact
    ``datetime`` values, so every exact-type gate downstream holds.
    """

    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self, tz=None) -> datetime:
        return self._moment

    def __getattr__(self, name: str):
        return getattr(datetime, name)


def _loaded_suite_modules(root):
    """Every file-direct-loaded test-suite module reachable from root."""

    tests_dir = Path(__file__).resolve().parent
    found = []
    seen = set()
    stack = [root]
    while stack:
        module = stack.pop()
        if id(module) in seen:
            continue
        seen.add(id(module))
        found.append(module)
        for value in vars(module).values():
            if type(value) is types.ModuleType:
                file = getattr(value, "__file__", None)
                if file and Path(file).parent == tests_dir:
                    stack.append(value)
    return found


@contextlib.contextmanager
def _genuine(
    tmp_path,
    name: str,
    *,
    recorded_at: datetime,
    parent_deadline: datetime,
    reconciled: bool = False,
):
    """One genuine committed completion at one chosen frozen instant.

    Freezes the store clock at ``recorded_at``: the sidecar
    repository's ``datetime`` — the one store clock every durable
    ``recorded_at`` stamp samples — freezes at exactly that instant,
    so the appended sequence-4 completion checkpoint carries exactly
    that store-observed UTC time, while the ``datetime`` of every
    file-direct-loaded suite module in the genuine chain freezes one
    second earlier, so provider outcome and reconciliation observation
    fixtures — which sample a strictly increasing sequence of
    microseconds around their clock — always stay inside the store's
    own commit clock exactly as the real fixtures do. The scene
    harness's parent deadline extends to ``parent_deadline`` so the
    genuine scene sits inside the parent's remaining lifetime. Every
    control is test-local and restored afterward; the policy itself
    reads only the genuine values. Yields the completion, the durable
    parent snapshot, and the scene.
    """

    store_clock = _FrozenClock(recorded_at)
    fixture_clock = _FrozenClock(recorded_at - timedelta(seconds=1))
    fixture_modules = _loaded_suite_modules(c4c2)
    originals = [
        (module, module.datetime)
        for module in fixture_modules
        if hasattr(module, "datetime")
    ]
    original_repo_datetime = sidecar_repository_module.datetime
    original_deadline = c4b1.DEADLINE
    c4b1.DEADLINE = parent_deadline
    sidecar_repository_module.datetime = store_clock
    for module, _ in originals:
        module.datetime = fixture_clock
    try:
        with c4b1._attempt_scene(tmp_path, name) as scene:
            if reconciled:
                inventory = c4c2._reconciled_accepted_inventory(scene)
            else:
                inventory = c4c2._accepted_inventory(scene)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.COMMITTED
            parent = scene.repository.get("occ-dr-1").parent_job
            assert parent.deadline_at == parent_deadline
            assert result.checkpoint.recorded_at == recorded_at
            yield result, parent, scene
    finally:
        c4b1.DEADLINE = original_deadline
        sidecar_repository_module.datetime = original_repo_datetime
        for module, original in originals:
            module.datetime = original


def _expected_boundary(moment: datetime) -> datetime:
    """An independent spelling of the frozen grid rule for cross-checks."""

    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    noon = midnight + timedelta(hours=12)
    return noon if moment < noon else midnight + timedelta(days=1)


def _proof_digest(blob: bytes) -> str:
    """An independent spelling of the frozen domain-separated digest."""

    return hashlib.sha256(
        b"v3.daily-review-sidecar.child-envelope-policy-proof.v1\\0" + blob
    ).hexdigest()


def _counts(scene) -> dict:
    path = scene.store.path
    return {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}


# -- 1. one candidate per unit over genuine sources ----------------------------------


def test_genuine_original_source_yields_one_candidate_per_unit(tmp_path):
    with _genuine(
        tmp_path,
        "original.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        assert type(policy) is SidecarChildEnvelopePolicyResult
        specs = project_sidecar_child_job_specs(completion)
        assert len(specs) == 4
        assert policy.batch_unit_count == len(policy.candidates) == 4
        assert policy.occurrence_id == specs[0].occurrence_id
        assert policy.source_checkpoint_id == completion.checkpoint.checkpoint_id
        assert (
            policy.policy_key
            == SIDECAR_CHILD_ENVELOPE_POLICY_KEY
            == ("daily-review-sidecar-child-envelope.v1")
        )
        assert policy.policy_version == 1
        assert policy.input_publication is (
            SidecarChildEnvelopePublicationLabel.UNVERIFIED
        )
        for candidate, spec in zip(policy.candidates, specs):
            assert type(candidate) is SidecarChildEnvelopeCandidate
            assert candidate.unit_ordinal == spec.unit.ordinal
            assert candidate.unit_id == spec.unit.unit_id
            assert candidate.spec_id == spec.spec_id
            assert candidate.spec_fingerprint == spec.spec_fingerprint
            assert candidate.proof_id == spec.proof_id
            assert candidate.proof_fingerprint == spec.proof_fingerprint
            assert candidate.accepted_external_handle == spec.accepted_external_handle
            assert candidate.child_job_id == spec.job_identity.job_id
            assert candidate.occurrence_id == policy.occurrence_id
            assert candidate.policy_key == policy.policy_key
            assert candidate.policy_version == policy.policy_version
            assert candidate.input_publication is policy.input_publication
        assert [item.unit_ordinal for item in policy.candidates] == [1, 2, 3, 4]


def test_genuine_reconciled_source_yields_the_same_shaped_batch(tmp_path):
    with _genuine(
        tmp_path,
        "reconciled.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
        reconciled=True,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        assert policy.batch_unit_count == 4
        handles = [item.accepted_external_handle for item in policy.candidates]
        assert handles == [f"reconciled-run-{index}" for index in range(1, 5)]
        # A different genuine source of the same shape yields its own
        # distinct proof — reconciled provenance never aliases the
        # original one.
        with _genuine(
            tmp_path,
            "original-again.db",
            recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
            parent_deadline=_FAR_PARENT_DEADLINE,
        ) as (other_completion, other_parent, _other_scene):
            other = derive_sidecar_child_envelope_policy(other_completion, other_parent)
        assert other.proof.sha256 != policy.proof.sha256
        assert other.proof.payload != policy.proof.payload


def test_public_reprs_are_frozen_and_redacted(tmp_path):
    with _genuine(
        tmp_path,
        "reprs.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        assert repr(policy) == "<sidecar child envelope policy result>"
        assert repr(policy.candidates[0]) == "<sidecar child envelope candidate>"
        assert repr(policy.proof) == "<sidecar child envelope policy proof>"
        for rendered in (
            repr(policy),
            repr(policy.candidates[0]),
            repr(policy.proof),
            repr(policy.input_publication),
        ):
            assert parent.claim_token not in rendered
            assert completion.checkpoint.checkpoint_id not in rendered
            assert policy.proof.sha256 not in rendered
            assert parent.identity.job_id not in rendered


# -- 2. the frozen time and deadline choices -----------------------------------------


def test_creation_and_schedule_are_the_exact_recorded_at(tmp_path):
    recorded_at = datetime(2026, 10, 21, 3, 0, tzinfo=UTC)
    with _genuine(
        tmp_path,
        "clock.db",
        recorded_at=recorded_at,
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        assert policy.recorded_at == recorded_at
        assert policy.recorded_at.tzinfo is UTC
        assert policy.recorded_at == completion.checkpoint.recorded_at
        # The provider occurrence time is a different earlier instant;
        # the child is never backdated to it.
        assert completion.checkpoint.occurred_at != recorded_at
        for candidate in policy.candidates:
            assert candidate.created_at == recorded_at
            assert candidate.scheduled_at == recorded_at
            assert candidate.created_at.tzinfo is UTC
            assert candidate.scheduled_at.tzinfo is UTC


def test_deadline_follows_the_utc_grid_over_genuine_sources(tmp_path):
    scenes = (
        (
            "grid-mid-interval.db",
            datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
            datetime(2026, 10, 21, 12, 0, tzinfo=UTC),
        ),
        (
            "grid-midnight-equality.db",
            datetime(2026, 10, 21, 0, 0, tzinfo=UTC),
            datetime(2026, 10, 21, 12, 0, tzinfo=UTC),
        ),
        (
            "grid-noon-equality.db",
            datetime(2026, 10, 21, 12, 0, tzinfo=UTC),
            datetime(2026, 10, 22, 0, 0, tzinfo=UTC),
        ),
        (
            "grid-calendar-rollover.db",
            datetime(2026, 12, 31, 13, 0, tzinfo=UTC),
            datetime(2027, 1, 1, 0, 0, tzinfo=UTC),
        ),
    )
    for name, recorded_at, expected in scenes:
        with _genuine(
            tmp_path,
            name,
            recorded_at=recorded_at,
            parent_deadline=_FAR_PARENT_DEADLINE,
        ) as (completion, parent, scene):
            policy = derive_sidecar_child_envelope_policy(completion, parent)
            assert policy.deadline_at == expected, name
            assert policy.deadline_at == _expected_boundary(recorded_at), name
            assert policy.deadline_at > policy.recorded_at, name
            assert all(
                candidate.deadline_at == expected for candidate in policy.candidates
            ), name


def test_parent_deadline_caps_the_grid_boundary(tmp_path):
    recorded_at = datetime(2026, 10, 21, 3, 0, tzinfo=UTC)
    capped = datetime(2026, 10, 21, 6, 0, tzinfo=UTC)
    assert capped < _expected_boundary(recorded_at)
    with _genuine(
        tmp_path,
        "capped.db",
        recorded_at=recorded_at,
        parent_deadline=capped,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        assert policy.parent_deadline_at == capped
        assert policy.deadline_at == capped
        assert policy.deadline_at == min(
            _expected_boundary(recorded_at), parent.deadline_at
        )
        # The identical recorded instant under a farther parent
        # deadline gets the later grid boundary — only the durable
        # cap differs, and the proof differs with it.
        with _genuine(
            tmp_path,
            "uncapped.db",
            recorded_at=recorded_at,
            parent_deadline=_FAR_PARENT_DEADLINE,
        ) as (other_completion, other_parent, _other_scene):
            other = derive_sidecar_child_envelope_policy(other_completion, other_parent)
        assert other.deadline_at == datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
        assert other.proof.sha256 != policy.proof.sha256


def test_boundary_helper_owns_equality_just_outside_and_overflow():
    grid = _next_twelve_hour_boundary
    utc = UTC
    # Exactly on a boundary: the following boundary, twelve hours later.
    assert grid(datetime(2026, 10, 21, 0, 0, tzinfo=utc)) == datetime(
        2026, 10, 21, 12, 0, tzinfo=utc
    )
    assert grid(datetime(2026, 10, 21, 12, 0, tzinfo=utc)) == datetime(
        2026, 10, 22, 0, 0, tzinfo=utc
    )
    # Just before and just after each boundary.
    assert grid(datetime(2026, 10, 21, 11, 59, 59, 999999, tzinfo=utc)) == (
        datetime(2026, 10, 21, 12, 0, tzinfo=utc)
    )
    assert grid(datetime(2026, 10, 21, 0, 0, 0, 1, tzinfo=utc)) == datetime(
        2026, 10, 21, 12, 0, tzinfo=utc
    )
    assert grid(datetime(2026, 10, 21, 12, 0, 0, 1, tzinfo=utc)) == datetime(
        2026, 10, 22, 0, 0, tzinfo=utc
    )
    assert grid(datetime(2026, 10, 21, 23, 59, 59, 999999, tzinfo=utc)) == (
        datetime(2026, 10, 22, 0, 0, tzinfo=utc)
    )
    # Calendar rollover in pure UTC arithmetic, leap day included.
    assert grid(datetime(2026, 12, 31, 13, 0, tzinfo=utc)) == datetime(
        2027, 1, 1, 0, 0, tzinfo=utc
    )
    assert grid(datetime(2028, 2, 29, 12, 0, tzinfo=utc)) == datetime(
        2028, 3, 1, 0, 0, tzinfo=utc
    )
    # Any overflow past the datetime range rejects with the one fixed
    # typed text — never a wrap or a clamp.
    for hostile in (
        datetime(9999, 12, 31, 12, 0, tzinfo=utc),
        datetime(9999, 12, 31, 23, 0, tzinfo=utc),
    ):
        with pytest.raises(
            SidecarChildEnvelopePolicyRejection, match=_BOUNDARY_OVERFLOW_TEXT
        ) as caught:
            grid(hostile)
        assert caught.value.__cause__ is None


def test_source_outside_parent_lifetime_rejects_value_free(tmp_path):
    recorded_at = datetime(2026, 10, 21, 3, 0, tzinfo=UTC)
    for name, deadline in (
        ("before.db", datetime(2026, 10, 21, 1, 0, tzinfo=UTC)),
        ("equal.db", recorded_at),
    ):
        with _genuine(
            tmp_path,
            name,
            recorded_at=recorded_at,
            parent_deadline=deadline,
        ) as (completion, parent, scene):
            with pytest.raises(
                SidecarChildEnvelopePolicyRejection,
                match=_PARENT_LIFETIME_TEXT,
            ) as caught:
                derive_sidecar_child_envelope_policy(completion, parent)
            assert caught.value.__cause__ is None


# -- 3. the frozen attempt envelope ---------------------------------------------------


def test_attempts_are_fixed_zero_and_three(tmp_path):
    with _genuine(
        tmp_path,
        "attempts.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        for candidate in policy.candidates:
            assert (
                candidate.attempt_count == (SIDECAR_CHILD_ENVELOPE_ATTEMPT_COUNT) == 0
            )
            assert candidate.max_attempts == (SIDECAR_CHILD_ENVELOPE_MAX_ATTEMPTS) == 3
            snapshot = json.loads(candidate.snapshot_payload.payload)
            assert snapshot["status"] == "scheduled"
            assert snapshot["attempt_count"] == 0
            assert snapshot["max_attempts"] == 3
        # The accepted spawn consumed no child attempt and the
        # candidate value carries no claim or lease surface at all.
        names = {field.name for field in dataclasses.fields(policy.candidates[0])}
        assert "claim_token" not in names
        assert "lease_owner" not in names
        assert "lease_until" not in names
        assert completion.checkpoint.authorized_attempt_count >= 1


# -- 4. the input binding -------------------------------------------------------------


def test_input_bytes_ref_and_digest_bind_to_each_unit(tmp_path):
    with _genuine(
        tmp_path,
        "inputs.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        specs = project_sidecar_child_job_specs(completion)
        for candidate, spec in zip(policy.candidates, specs):
            expected = encode_sidecar_child_input_payload(spec)
            assert candidate.input_payload.payload == expected.payload
            assert candidate.input_payload.sha256 == expected.sha256
            assert candidate.input_hash == expected.sha256
            assert candidate.input_ref == "v3://child-inputs/sha256:" + (
                expected.sha256
            )
            # The accepted handle is embedded inside the exact input
            # bytes, never only in adjacent metadata.
            decoded = json.loads(candidate.input_payload.payload)
            assert decoded["accepted_external_handle"] == (
                spec.accepted_external_handle
            )
            # Mutated input bytes always mean a changed digest.
            mutated = dict(decoded)
            mutated["accepted_external_handle"] = "mutated-handle-SENTINEL"
            blob = json.dumps(
                mutated,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
            assert hashlib.sha256(blob).hexdigest() != candidate.input_hash


# -- 5. the policy proof contract -----------------------------------------------------


def test_proof_is_the_exact_domain_separated_canonical_payload(tmp_path):
    with _genuine(
        tmp_path,
        "proof.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        blob = policy.proof.payload
        # Canonical profile: strict UTF-8 canonical JSON re-encoding
        # is byte-identical, and the digest is exactly the frozen
        # ADR's domain separator plus the payload — recomputed here
        # through an independent spelling of the same expression.
        decoded = json.loads(blob.decode("utf-8"))
        assert (
            json.dumps(
                decoded,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
            == blob
        )
        assert (
            decoded["$schema"]
            == (SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_SCHEMA)
            == "v3.daily-review-sidecar.child-envelope-policy-proof.v1"
        )
        assert SIDECAR_CHILD_ENVELOPE_POLICY_PROOF_DOMAIN_PREFIX == (
            b"v3.daily-review-sidecar.child-envelope-policy-proof.v1\\0"
        )
        assert _proof_digest(blob) == policy.proof.sha256
        # The closed payload binds the policy identity, the parent cap
        # provenance, the completion identity/checkpoint, and the
        # complete ordered unit set with the derived envelope.
        assert decoded["policy_key"] == policy.policy_key
        assert decoded["policy_version"] == 1
        assert decoded["occurrence_id"] == policy.occurrence_id
        assert decoded["parent_job_fingerprint"] == (
            completion.inventory.spawn_intent_result.descriptor.parent_job_fingerprint
        )
        assert decoded["parent_deadline_at"] == parent.deadline_at.isoformat()
        assert decoded["spawn_completion_checkpoint"] == {
            "checkpoint_id": completion.checkpoint.checkpoint_id,
            "schema_version": completion.checkpoint.schema_version,
            "occurrence_id": completion.checkpoint.occurrence_id,
            "parent_job_id": completion.checkpoint.parent_job_id,
            "sequence": 4,
            "phase": "spawn",
            "kind": "completed",
            "idempotency_key": completion.checkpoint.idempotency_key,
            "operation_key": completion.checkpoint.operation_key,
            "semantic_fingerprint": completion.checkpoint.semantic_fingerprint,
            "authorized_attempt_count": (
                completion.checkpoint.authorized_attempt_count
            ),
            "occurred_at": completion.checkpoint.occurred_at.isoformat(),
            "recorded_at": policy.recorded_at.isoformat(),
            "predecessor_checkpoint_id": (
                completion.checkpoint.predecessor_checkpoint_id
            ),
            "predecessor_fingerprint": (completion.checkpoint.predecessor_fingerprint),
            "evidence": [
                {"ref": item.ref, "sha256": item.sha256}
                for item in completion.checkpoint.evidence
            ],
        }
        assert decoded["derived_envelope"] == {
            "created_at": policy.recorded_at.isoformat(),
            "scheduled_at": policy.recorded_at.isoformat(),
            "deadline_at": policy.deadline_at.isoformat(),
            "attempt_count": 0,
            "max_attempts": 3,
        }
        assert decoded["batch_unit_count"] == 4 == len(decoded["units"])
        # Every unit's exact d3b input, snapshot, and envelope bytes
        # appear verbatim inside the proof payload — canonical nested
        # re-encoding is byte-identical — beside their references,
        # digests, and the exact c4d1 correlation.
        for candidate, unit in zip(policy.candidates, decoded["units"]):
            assert candidate.input_payload.payload in blob
            assert candidate.snapshot_payload.payload in blob
            assert candidate.envelope_payload.payload in blob
            assert unit["input_ref"] == candidate.input_ref
            assert unit["input_sha256"] == candidate.input_hash
            assert unit["snapshot_sha256"] == candidate.snapshot_payload.sha256
            assert unit["envelope_sha256"] == candidate.envelope_payload.sha256
            assert unit["accepted_external_handle"] == (
                candidate.accepted_external_handle
            )
            assert unit["proof"] == {
                "proof_id": candidate.proof_id,
                "proof_fingerprint": candidate.proof_fingerprint,
            }
            assert unit["spec"]["spec_id"] == candidate.spec_id
            assert unit["unit"]["unit_id"] == candidate.unit_id
            assert unit["unit"]["ordinal"] == candidate.unit_ordinal


def test_same_genuine_source_replays_byte_identically(tmp_path):
    with _genuine(
        tmp_path,
        "replay.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        first = derive_sidecar_child_envelope_policy(completion, parent)
        second = derive_sidecar_child_envelope_policy(completion, parent)
        assert first == second
        assert first.proof.payload == second.proof.payload
        assert first.proof.sha256 == second.proof.sha256
        for one, two in zip(first.candidates, second.candidates):
            assert one == two
            assert one.input_payload.payload == two.input_payload.payload
            assert one.snapshot_payload.payload == two.snapshot_payload.payload
            assert one.envelope_payload.payload == two.envelope_payload.payload


def test_changed_source_or_cap_changes_the_proof(tmp_path):
    recorded_at = datetime(2026, 10, 21, 3, 0, tzinfo=UTC)
    with _genuine(
        tmp_path,
        "base.db",
        recorded_at=recorded_at,
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        base = derive_sidecar_child_envelope_policy(completion, parent)
        # A different recorded instant — same wall grid slot, next
        # day — changes the checkpoint, the derived envelope, and the
        # whole proof.
        with _genuine(
            tmp_path,
            "next-day.db",
            recorded_at=datetime(2026, 10, 22, 3, 0, tzinfo=UTC),
            parent_deadline=_FAR_PARENT_DEADLINE,
        ) as (other_completion, other_parent, _other_scene):
            other = derive_sidecar_child_envelope_policy(other_completion, other_parent)
        assert other.proof.sha256 != base.proof.sha256
        assert other.deadline_at != base.deadline_at
        # A different parent cap alone changes the proof.
        with _genuine(
            tmp_path,
            "capped.db",
            recorded_at=recorded_at,
            parent_deadline=datetime(2026, 10, 21, 6, 0, tzinfo=UTC),
        ) as (capped_completion, capped_parent, _capped_scene):
            capped = derive_sidecar_child_envelope_policy(
                capped_completion, capped_parent
            )
        assert capped.proof.sha256 != base.proof.sha256


# -- 6. no caller choice, hostile inputs, and no writes -------------------------------


def test_package_import_never_loads_the_policy_module():
    """The application package import stays free of the policy module.

    The frozen ADR forbids any runtime, scheduler, Product Control,
    CLI, UI, V2, or trading module from importing the policy. Because
    importing ``trader.application`` executes the package ``__init__``,
    the strongest enforceable form of that boundary is that the package
    itself never imports the module: this guard imports the package in
    a fresh interpreter and proves the policy module stays unloaded, so
    every production import of any application submodule stays free of
    it. This suite itself imports the module directly — the only
    consumer shape the ADR allows.
    """

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, trader.application; "
            "assert 'trader.application.sidecar_child_envelope_policy' "
            "not in sys.modules",
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_version_or_profile_parameter_is_exposed():
    signature = inspect.signature(derive_sidecar_child_envelope_policy)
    assert list(signature.parameters) == ["completion", "parent_job"]
    assert [parameter.kind for parameter in signature.parameters.values()] == [
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
    ]
    # The publication label vocabulary is closed at exactly one
    # unverified member — no committed, verified, or intermediate
    # label exists on this surface.
    assert [member.name for member in SidecarChildEnvelopePublicationLabel] == [
        "UNVERIFIED"
    ]
    assert SidecarChildEnvelopePublicationLabel.UNVERIFIED.value == "unverified"


def test_hostile_completions_fail_closed_value_free(tmp_path):
    with _genuine(
        tmp_path,
        "hostile.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        probes = [
            ("not-a-result", object()),
            ("mapping", {"completion": completion}),
            (
                "non-committed",
                c4c2.SidecarSpawnCompletionResult(
                    occurrence_id=completion.occurrence_id,
                    inventory=completion.inventory,
                    disposition=(
                        c4c2.SidecarSpawnCompletionDisposition.NOT_AT_SPAWN_INTENT
                    ),
                    checkpoint=None,
                ),
            ),
            ("impostor", copy.copy(completion)),
        ]
        for name, hostile in probes:
            with pytest.raises(SidecarChildEnvelopePolicyRejection) as caught:
                derive_sidecar_child_envelope_policy(hostile, parent)
            assert str(caught.value) in _POLICY_TEXTS, name
            assert caught.value.__cause__ is None, name
        # A reflectively mutated recorded time breaks the bound
        # capability's fingerprint before any candidate exists.
        mutated = copy.copy(completion)
        object.__setattr__(
            mutated.checkpoint,
            "recorded_at",
            mutated.checkpoint.recorded_at + timedelta(hours=1),
        )
        with pytest.raises(SidecarChildEnvelopePolicyRejection) as caught:
            derive_sidecar_child_envelope_policy(mutated, parent)
        assert str(caught.value) in _POLICY_TEXTS


def test_hostile_parents_fail_closed_value_free(tmp_path):
    with _genuine(
        tmp_path,
        "parents.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        drifted = copy.copy(parent)
        object.__setattr__(
            drifted, "deadline_at", drifted.deadline_at + timedelta(hours=1)
        )
        reidentified = copy.copy(parent)
        object.__setattr__(
            reidentified,
            "identity",
            dataclasses.replace(
                parent.identity,
                idempotency_key=parent.identity.idempotency_key + "-x",
            ),
        )
        foreign = dataclasses.replace(
            parent,
            identity=dataclasses.replace(parent.identity, job_id="job-dr-other"),
        )
        probes = [
            ("not-a-job", object()),
            ("drifted-deadline", drifted),
            ("drifted-identity", reidentified),
            ("foreign-job-id", foreign),
        ]
        for name, hostile in probes:
            with pytest.raises(
                SidecarChildEnvelopePolicyRejection, match=_PARENT_ARGUMENT_TEXT
            ) as caught:
                derive_sidecar_child_envelope_policy(completion, hostile)
            assert caught.value.__cause__ is None, name
        # A parent from a different genuine scene — here one whose
        # durable deadline differs — never binds this completion's
        # occurrence. (An equal-value parent from an identical scene
        # is not a substitution and correctly derives.)
        with _genuine(
            tmp_path,
            "other-scene.db",
            recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
            parent_deadline=_FAR_PARENT_DEADLINE + timedelta(hours=1),
        ) as (_other_completion, other_parent, _other_scene):
            with pytest.raises(
                SidecarChildEnvelopePolicyRejection,
                match=_PARENT_ARGUMENT_TEXT,
            ) as caught:
                derive_sidecar_child_envelope_policy(completion, other_parent)
            assert caught.value.__cause__ is None


def _drifted(value, **changes):
    """One constructor-bypassing field drift over a copied frozen value.

    ``copy.copy`` of a frozen slots dataclass does not re-run
    ``__init__``, and ``object.__setattr__`` writes the slot directly,
    so the returned value carries the drift until the frozen
    constructor is rerun explicitly — the same mutation pattern the
    predecessor suites use for reflective drift probes.
    """

    drifted = copy.copy(value)
    for name, change in changes.items():
        object.__setattr__(drifted, name, change)
    return drifted


def test_malformed_public_values_fail_with_fixed_texts(tmp_path):
    with _genuine(
        tmp_path,
        "values.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        candidate = policy.candidates[0]
        for name, hostile in (
            ("attempt-drift", _drifted(candidate, attempt_count=1)),
            ("max-attempt-drift", _drifted(candidate, max_attempts=7)),
            (
                "deadline-inversion",
                _drifted(candidate, deadline_at=candidate.scheduled_at),
            ),
            (
                "created-schedule-split",
                _drifted(
                    candidate,
                    created_at=candidate.created_at + timedelta(seconds=1),
                ),
            ),
            (
                "ref-drift",
                _drifted(
                    candidate,
                    input_ref="v3://child-inputs/sha256:" + "0" * 64,
                ),
            ),
            ("hash-drift", _drifted(candidate, input_hash="0" * 64)),
            (
                "label-drift",
                _drifted(candidate, input_publication="unverified"),
            ),
            ("version-drift", _drifted(candidate, policy_version=2)),
        ):
            with pytest.raises(ValueError) as caught:
                SidecarChildEnvelopeCandidate.__post_init__(hostile)
            assert str(caught.value) in _VALUE_TEXTS, name
        with pytest.raises(ValueError, match=_PROOF_VALUE_TEXT):
            SidecarChildEnvelopePolicyProof.__post_init__(
                _drifted(policy.proof, sha256="0" * 64)
            )
        with pytest.raises(ValueError, match=_PROOF_VALUE_TEXT):
            SidecarChildEnvelopePolicyProof.__post_init__(
                _drifted(policy.proof, payload=b"not-json")
            )
        for name, hostile in (
            (
                "expired-deadline",
                _drifted(policy, deadline_at=policy.recorded_at),
            ),
            ("short-batch", _drifted(policy, batch_unit_count=3)),
            ("wrong-version", _drifted(policy, policy_version=2)),
            (
                "lifetime-inversion",
                _drifted(policy, parent_deadline_at=policy.recorded_at),
            ),
        ):
            with pytest.raises(ValueError) as caught:
                SidecarChildEnvelopePolicyResult.__post_init__(hostile)
            assert str(caught.value) == _RESULT_VALUE_TEXT, name


def test_unrelated_valid_proof_cannot_occupy_a_result(tmp_path):
    """The result constructor binds the carried proof to the batch.

    Two differently shaped genuine sources yield two fully valid,
    self-consistent policy proofs — yet neither can occupy the other
    result: the constructor compares the decoded proof's policy
    identity, occurrence, checkpoint, recorded time, parent cap,
    derived envelope, cardinality, and every unit's exact bytes and
    correlation against the carried scalars and candidates, so a
    swapped proof rejects even though it is a perfectly valid proof
    of another source. Pairing each result with its own proof still
    constructs.
    """

    with _genuine(
        tmp_path,
        "proof-a.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion_a, parent_a, _scene_a):
        result_a = derive_sidecar_child_envelope_policy(completion_a, parent_a)
    with _genuine(
        tmp_path,
        "proof-b.db",
        recorded_at=datetime(2026, 10, 22, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion_b, parent_b, _scene_b):
        result_b = derive_sidecar_child_envelope_policy(completion_b, parent_b)
    # A third variant at the same instant but over reconciled proofs:
    # same occurrence, same times, different embedded handles and
    # input bytes.
    with _genuine(
        tmp_path,
        "proof-c.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
        reconciled=True,
    ) as (completion_c, parent_c, _scene_c):
        result_c = derive_sidecar_child_envelope_policy(completion_c, parent_c)
    # Both foreign proofs are self-consistent values of their own.
    SidecarChildEnvelopePolicyProof.__post_init__(result_b.proof)
    SidecarChildEnvelopePolicyProof.__post_init__(result_c.proof)
    for name, foreign in (
        ("different-instant", result_b.proof),
        ("same-instant-different-handles", result_c.proof),
    ):
        with pytest.raises(ValueError, match=_RESULT_VALUE_TEXT):
            SidecarChildEnvelopePolicyResult.__post_init__(
                _drifted(result_a, proof=foreign)
            )
    # The same-batch proof keeps constructing; the check adds no
    # authority beyond the binding.
    SidecarChildEnvelopePolicyResult.__post_init__(result_a)
    SidecarChildEnvelopePolicyResult.__post_init__(result_b)
    SidecarChildEnvelopePolicyResult.__post_init__(result_c)


def test_forged_provenance_in_a_valid_proof_cannot_occupy_a_result(tmp_path):
    """Every provenance group of the proof binds to the input bytes.

    A caller can take one valid proof payload, alter one provenance
    object, re-encode under the exact canonical profile, and recompute
    the domain-separated digest — a perfectly constructible proof
    value. Each altered group still rejects when paired with the
    original candidates: the root parent identity, parent
    fingerprint, descriptor, inventory, and the full completion
    checkpoint object must equal the same-named complete objects
    embedded inside every candidate's exact input bytes, each unit
    row's unit/proof/spec objects must equal their embedded
    counterparts in full, and the closed schema key sets admit no
    extra member.
    """

    with _genuine(
        tmp_path,
        "forge.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        result = derive_sidecar_child_envelope_policy(completion, parent)
    original = json.loads(result.proof.payload)
    for name, mutate in (
        (
            "parent-identity",
            lambda forged: forged["parent_job_identity"].update(
                {"job_id": "job-forged"}
            ),
        ),
        (
            "parent-fingerprint",
            lambda forged: forged.update({"parent_job_fingerprint": "0" * 64}),
        ),
        (
            "descriptor",
            lambda forged: forged["spawn_descriptor"].update(
                {"descriptor_id": "d" * 64}
            ),
        ),
        (
            "inventory",
            lambda forged: forged["spawn_inventory"].update({"inventory_id": "i" * 64}),
        ),
        (
            "full-checkpoint",
            lambda forged: forged["spawn_completion_checkpoint"].update(
                {"checkpoint_id": "c" * 64}
            ),
        ),
        (
            "checkpoint-occurred-at",
            lambda forged: forged["spawn_completion_checkpoint"].update(
                {"occurred_at": "1999-01-01T00:00:00+00:00"}
            ),
        ),
        (
            "unit-object",
            lambda forged: forged["units"][0]["unit"].update(
                {"unit_id": "unit-forged"}
            ),
        ),
        (
            "proof-object",
            lambda forged: forged["units"][0]["proof"].update({"proof_id": "p" * 64}),
        ),
        (
            "spec-object",
            lambda forged: forged["units"][0]["spec"].update(
                {"spec_id": "drscjs_" + "s" * 64}
            ),
        ),
        (
            "row-handle",
            lambda forged: forged["units"][0].update(
                {"accepted_external_handle": "handle-forged"}
            ),
        ),
        (
            "extra-root-key",
            lambda forged: forged.update({"extra": 1}),
        ),
        (
            "extra-unit-key",
            lambda forged: forged["units"][0].update({"extra": 1}),
        ),
        (
            "missing-root-key",
            lambda forged: forged.pop("spawn_inventory"),
        ),
    ):
        forged = copy.deepcopy(original)
        mutate(forged)
        blob = json.dumps(
            forged,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        # The forged payload itself is a perfectly valid proof value:
        # canonical bytes, correct digest, the fixed schema marker.
        forged_proof = SidecarChildEnvelopePolicyProof(
            payload=blob, sha256=_proof_digest(blob)
        )
        SidecarChildEnvelopePolicyProof.__post_init__(forged_proof)
        with pytest.raises(ValueError, match=_RESULT_VALUE_TEXT):
            SidecarChildEnvelopePolicyResult.__post_init__(
                _drifted(result, proof=forged_proof)
            )


def test_policy_writes_nothing_and_registers_no_child(tmp_path):
    with _genuine(
        tmp_path,
        "no-write.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        before = _counts(scene)
        derive_sidecar_child_envelope_policy(completion, parent)
        derive_sidecar_child_envelope_policy(completion, parent)
        drifted = copy.copy(parent)
        object.__setattr__(
            drifted, "deadline_at", drifted.deadline_at + timedelta(hours=1)
        )
        with pytest.raises(SidecarChildEnvelopePolicyRejection):
            derive_sidecar_child_envelope_policy(completion, drifted)
        after = _counts(scene)
        assert after == before
        assert after["daily_review_sidecar_child_job_bindings"] == 0
        assert after["jobs"] == before["jobs"]


# -- 7. explicit non-duplication of predecessor-owned drift coverage ------------------


def test_source_and_handle_drift_stays_owned_by_the_predecessor_suites():
    """The drift gap is covered by the named owner tests, not repeated.

    Genuine-source and embedded-handle drift against a different or
    mutated completion — cross-scene aliasing, source subsets,
    reordered or partial unit sets, altered adjacent or embedded
    handles, nested mutation at the source entry, and reused
    capabilities — is owned by the focused c4c2 genuine-result suite
    and the d3b codec suite. This guard makes that ownership explicit
    and fails if any owner is renamed away.
    """

    d3b_path = (
        Path(__file__).resolve().parent / "test_v3_sidecar_child_binding_evidence.py"
    )
    d3b_spec = importlib.util.spec_from_file_location(
        "focused_d3b_child_envelope_policy_reference", d3b_path
    )
    d3b = importlib.util.module_from_spec(d3b_spec)
    d3b_spec.loader.exec_module(d3b)
    for name in _D3B_DRIFT_OWNERS:
        assert callable(getattr(d3b, name, None)), name
    c4c2_genuine = [
        name for name in dir(c4c2) if name.startswith("test_") and "genuine" in name
    ]
    assert c4c2_genuine
