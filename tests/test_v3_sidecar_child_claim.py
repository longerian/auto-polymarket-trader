"""Hermetic V3-04V3d4c3 exact registered-child claim tests.

Every test runs against explicit isolated temporary roots and V3
stores under ``tmp_path`` (never the live DB or the live ``data/``
tree) and proves the frozen claim boundary over one genuine
multi-unit V3-04V3c4c2 completion and its complete d4c2-registered
batch, both minted by the unchanged predecessor chain and loaded
file-direct from the focused d4c2 registration suite: the one entry
re-derives the d4c1 policy and the exact expected batch from the
genuine source and rejects any caller-constructed, modified, or
foreign candidate before any verification or write; every unit's
source-bound d4b2b2b publication chain is re-verified read-only from
the explicit initialized root before any SQL; one ``BEGIN
IMMEDIATE`` transaction strictly reloads the durable
parent/event/checkpoint chains, the complete binding batch, and
every child projection with its anchored event chain, resolves the
requested id to exactly one unit, and claims only that named child
under the unchanged V3-02 kernel — writing exactly one event and one
projection update, touching no sibling, binding, parent, or
checkpoint row. The duplicate/conflict matrix proves an exact
duplicate command key returns the original result with zero writes
even after later child advancement, the same key with different
semantics is one fixed conflict, a different key cannot claim the
claimed child, and competing claims serialize with the loser
rejecting. The kernel-edge matrix covers before-scheduled, deadline
equality/after, wrong attempt, lease boundary equality, a lease
beyond the deadline, exhausted attempts, and a selected id outside
the exact batch. Injected insert/update/commit failures prove a
confirmed rollback leaves no claim, an uncertain outcome is the one
fixed unknown failure resolvable only by strict reread or replay,
and no partial, divergent, extra, cross-wired, or corrupt persisted
set is ever repaired, completed, or adopted. Fixed value-free typed
failures and redacted command/receipt reprs never leak a source
value, handle, token, payload, ref, hash, or path. On Windows the
entry refuses with the fixed durability rejection before the first
filesystem or SQL access; the POSIX protocol proofs are skipped
there.
"""

import contextlib
import dataclasses
import importlib.util
import json
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from trader.application.sidecar_child_claim import (
    _ENTRY_ARGUMENT_TEXT,
    _MALFORMED_COMMAND_TEXT,
    _POLICY_MISMATCH_TEXT,
    SidecarChildClaimCommand,
    SidecarChildClaimRejection,
    claim_sidecar_child_job,
)
from trader.application.sidecar_child_envelope_policy import (
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_registration import _DERIVATION_TEXT
from trader.jobs import JobTransition, JobTransitionKind, apply_job_transition
from trader.persistence.errors import (
    SidecarChildClaimStoreConflict,
    SidecarChildClaimStoreRejection,
    SidecarChildClaimStoreUnknown,
)
from trader.persistence.serialization import canonical_json
from trader.persistence.sidecar_child_claim_store import (
    _ABSENT_OCCURRENCE_TEXT,
    _BATCH_CONFLICT_TEXT,
    _CHILD_NOT_IN_BATCH_TEXT,
    _CLAIM_CONFLICT_TEXT,
    _INSERT_FAILED_TEXT,
    _KERNEL_REJECTION_TEXT,
    _SCENE_CORRUPT_TEXT,
    _UNKNOWN_TEXT,
    SidecarChildClaimDisposition,
    SidecarChildClaimRepository,
)
from trader.persistence.sidecar_child_input_publication_read import (
    _VERIFICATION_CONFLICT_TEXT,
    SidecarChildInputPublicationReadRejection,
)
from trader.persistence.store import CandidateStore

# The focused d4c2 registration suite is the single source of the
# genuine completion/registration scene harness (which itself loads
# the c4c2, c4c1, c4b3b, c4b2, and c4b1 suites); loading it
# file-direct keeps this suite synchronized with the real predecessor
# chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_d4c2_child_claim_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_registration.py",
)
d4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(d4c2)

posix_only = d4c2.posix_only
windows_only = d4c2.windows_only

#: The claim token doubles as the leak sentinel: every redaction
#: assertion proves this exact value never reaches a rendered string.
_CHILD_TOKEN = d4c2._SENTINEL
_CHILD_OWNER = "child-worker-1"

_REJECTION_TEXTS = frozenset(
    {
        _ENTRY_ARGUMENT_TEXT,
        _POLICY_MISMATCH_TEXT,
        _MALFORMED_COMMAND_TEXT,
        _DERIVATION_TEXT,
        _VERIFICATION_CONFLICT_TEXT,
        _ABSENT_OCCURRENCE_TEXT,
        _SCENE_CORRUPT_TEXT,
        _BATCH_CONFLICT_TEXT,
        _CHILD_NOT_IN_BATCH_TEXT,
        _CLAIM_CONFLICT_TEXT,
        _KERNEL_REJECTION_TEXT,
        _INSERT_FAILED_TEXT,
        _UNKNOWN_TEXT,
    }
)


# -- deterministic scene plumbing ------------------------------------------------


@contextlib.contextmanager
def _registered(tmp_path, name: str, *, reconciled: bool = False):
    """One fully registered genuine scene: inputs published, batch in."""

    with d4c2._prepared(tmp_path, name, reconciled=reconciled) as (
        completion,
        parent,
        scene,
        root,
    ):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        receipt = d4c2._register(
            scene, root, completion, parent, authorization=d4c2._authorization()
        )
        assert len(receipt.children) == 4
        yield completion, parent, scene, root, policy, receipt


def _claim(scene, root, completion, parent, command, *, policy=None):
    policy = policy or derive_sidecar_child_envelope_policy(completion, parent)
    return claim_sidecar_child_job(
        scene.store, root, completion, parent, policy, command
    )


def _command(
    candidate,
    *,
    key: str = "claim-k-1",
    token: str = _CHILD_TOKEN,
    owner: str = _CHILD_OWNER,
    attempt: int = 0,
    occurred_at=None,
    lease_until=None,
) -> SidecarChildClaimCommand:
    """One exact claim command for one candidate's claim window."""

    span = candidate.deadline_at - candidate.scheduled_at
    occurred = (
        candidate.scheduled_at + span / 2 if occurred_at is None else occurred_at
    )
    until = occurred + span / 8 if lease_until is None else lease_until
    return SidecarChildClaimCommand(
        child_job_id=candidate.child_job_id,
        idempotency_key=key,
        expected_attempt_count=attempt,
        occurred_at=occurred,
        lease_owner=owner,
        claim_token=token,
        lease_until=until,
    )


def _child_events(store, job_id: str) -> int:
    return store.conn.execute(
        "SELECT COUNT(*) FROM job_transition_events WHERE job_id = ?",
        (job_id,),
    ).fetchone()[0]


def _jobs_snapshot(store) -> dict:
    return {
        row["job_id"]: tuple(row)
        for row in store.conn.execute("SELECT * FROM jobs ORDER BY job_id")
    }


def _bindings_snapshot(store) -> list:
    return [
        tuple(row)
        for row in store.conn.execute(
            "SELECT * FROM daily_review_sidecar_child_job_bindings "
            "ORDER BY unit_ordinal"
        )
    ]


def _events_snapshot(store) -> list:
    return [
        tuple(row)
        for row in store.conn.execute(
            "SELECT job_id, sequence, idempotency_key, fingerprint, "
            "prior_status, result_status, prior_attempt_count, "
            "result_attempt_count FROM job_transition_events "
            "ORDER BY job_id, sequence"
        )
    ]


def _assert_value_free(error: BaseException) -> None:
    assert str(error) in _REJECTION_TEXTS, str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True


def _drift_event_anchor(store, job_id: str) -> None:
    """Codec-canonically drift one event's prior-snapshot input_ref.

    The rewritten ``prior_job_json`` is the exact canonical encoding
    of a different initially-reachable scheduled snapshot, so the
    strict event decoder, the first-record anchor predicate, and the
    full chain/head validation all stay valid while the chain leaves
    the binding-encoded exact initial snapshot — the internally valid
    foreign-anchor corruption.
    """

    row = store.conn.execute(
        "SELECT sequence, prior_job_json FROM job_transition_events "
        "WHERE job_id = ? ORDER BY sequence LIMIT 1",
        (job_id,),
    ).fetchone()
    payload = json.loads(row["prior_job_json"])
    payload["input_ref"] = payload["input_ref"] + "-drifted"
    store.conn.execute(
        "UPDATE job_transition_events SET prior_job_json = ? "
        "WHERE job_id = ? AND sequence = ?",
        (canonical_json(payload), job_id, row["sequence"]),
    )


# -- 1. the fresh exact claim -----------------------------------------------------


@posix_only
def test_a_named_due_scheduled_child_is_claimed_in_one_transaction(tmp_path):
    with _registered(tmp_path, "fresh.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[1]
        command = _command(candidate)
        jobs_before = _jobs_snapshot(scene.store)
        bindings_before = _bindings_snapshot(scene.store)
        outcome = _claim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildClaimDisposition.CLAIMED
        assert outcome.child_job_id == candidate.child_job_id
        assert outcome.occurrence_id == policy.occurrence_id
        # The unchanged V3-02 claim semantics over the exact initial
        # snapshot the registration persisted.
        expected = JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key=command.idempotency_key,
            expected_attempt_count=0,
            occurred_at=command.occurred_at,
            lease_owner=command.lease_owner,
            claim_token=command.claim_token,
            lease_until=command.lease_until,
        )
        assert outcome.result == apply_job_transition(
            receipt.children[1], expected
        )
        assert outcome.result.prior_status.value == "scheduled"
        assert outcome.result.result_status.value == "claimed"
        assert outcome.result.prior_attempt_count == 0
        assert outcome.result.result_attempt_count == 1
        # Exactly one event and one projection update for the named
        # child; every other row — siblings, parent, bindings — is
        # byte-identical.
        assert _child_events(scene.store, candidate.child_job_id) == 1
        claimed = scene.store.job_repository().get(candidate.child_job_id)
        assert claimed == outcome.result.job
        assert claimed.claim_token == _CHILD_TOKEN
        jobs_after = _jobs_snapshot(scene.store)
        assert set(jobs_after) == set(jobs_before)
        changed = {
            job_id
            for job_id in jobs_after
            if jobs_after[job_id] != jobs_before[job_id]
        }
        assert changed == {candidate.child_job_id}
        assert _bindings_snapshot(scene.store) == bindings_before
        for other in policy.candidates[0], policy.candidates[2], policy.candidates[3]:
            assert _child_events(scene.store, other.child_job_id) == 0
            assert (
                scene.store.job_repository().get(other.child_job_id).status.value
                == "scheduled"
            )
        events = scene.store.job_repository().events(candidate.child_job_id)
        assert len(events) == 1
        assert events[0].result == outcome.result
        assert events[0].idempotency_key == command.idempotency_key
        # A rival connection sees the committed claim.
        with d4c2._rival(scene) as rival:
            assert (
                rival.job_repository().get(candidate.child_job_id) == claimed
            )


@posix_only
def test_a_lease_exactly_at_the_deadline_is_claimed(tmp_path):
    with _registered(tmp_path, "lease-deadline.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        command = _command(
            candidate, lease_until=candidate.deadline_at
        )
        outcome = _claim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildClaimDisposition.CLAIMED
        assert outcome.result.job.lease_until == candidate.deadline_at


@posix_only
def test_a_reconciled_source_claim_its_own_named_child(tmp_path):
    with _registered(
        tmp_path, "reconciled.db", reconciled=True
    ) as (completion, parent, scene, root, policy, receipt):
        candidate = policy.candidates[2]
        outcome = _claim(scene, root, completion, parent, _command(candidate))
        assert outcome.disposition is SidecarChildClaimDisposition.CLAIMED
        assert outcome.child_job_id == candidate.child_job_id


@posix_only
def test_claiming_after_sibling_advancement_touches_no_sibling(tmp_path):
    with _registered(tmp_path, "sibling.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        first = _claim(
            scene, root, completion, parent, _command(policy.candidates[0])
        )
        advanced = scene.store.job_repository().get(
            policy.candidates[0].child_job_id
        )
        second = _claim(
            scene, root, completion, parent, _command(policy.candidates[2])
        )
        assert second.disposition is SidecarChildClaimDisposition.CLAIMED
        # The advanced sibling is untouched by the later claim.
        assert (
            scene.store.job_repository().get(policy.candidates[0].child_job_id)
            == advanced
        )
        assert _child_events(scene.store, policy.candidates[0].child_job_id) == 1
        assert _child_events(scene.store, policy.candidates[2].child_job_id) == 1
        assert advanced.claim_token == first.result.job.claim_token


# -- 2. duplicates, conflicts, and competition ------------------------------------


@posix_only
def test_an_exact_duplicate_returns_the_original_result_with_zero_writes(
    tmp_path,
):
    with _registered(tmp_path, "duplicate.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[1]
        command = _command(candidate)
        first = _claim(scene, root, completion, parent, command)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        second = _claim(scene, root, completion, parent, command)
        assert second.disposition is SidecarChildClaimDisposition.EXACT_REPLAY
        assert second.result == first.result
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _child_events(scene.store, candidate.child_job_id) == 1


@posix_only
def test_duplicate_replay_survives_later_child_advancement(tmp_path):
    with _registered(tmp_path, "duplicate-advanced.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        command = _command(candidate)
        first = _claim(scene, root, completion, parent, command)
        # The claimed child legitimately advances past its claim.
        scene.store.job_repository().apply_transition(
            candidate.child_job_id,
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-k-1",
                expected_attempt_count=1,
                occurred_at=command.occurred_at + timedelta(minutes=1),
                claim_token=_CHILD_TOKEN,
            ),
        )
        assert _child_events(scene.store, candidate.child_job_id) == 2
        replay = _claim(scene, root, completion, parent, command)
        assert replay.disposition is SidecarChildClaimDisposition.EXACT_REPLAY
        assert replay.result == first.result
        # No third event was created by the replay.
        assert _child_events(scene.store, candidate.child_job_id) == 2


@posix_only
def test_the_same_key_with_different_semantics_is_a_fixed_conflict(tmp_path):
    with _registered(tmp_path, "key-conflict.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[3]
        command = _command(candidate)
        _claim(scene, root, completion, parent, command)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        drifted = _command(
            candidate,
            key=command.idempotency_key,
            owner="child-worker-other",
        )
        with pytest.raises(
            SidecarChildClaimStoreConflict, match=_CLAIM_CONFLICT_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, drifted)
        _assert_value_free(caught.value)
        assert _CHILD_TOKEN not in str(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
def test_a_different_key_cannot_claim_the_claimed_child(tmp_path):
    with _registered(tmp_path, "second-key.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[1]
        _claim(scene, root, completion, parent, _command(candidate))
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        rival_command = _command(candidate, key="claim-k-other")
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_KERNEL_REJECTION_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, rival_command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        # No second attempt was created: the child still sits at 1.
        assert (
            scene.store.job_repository().get(candidate.child_job_id).attempt_count
            == 1
        )


@posix_only
def test_competing_distinct_key_claims_serialize_the_loser_rejects(tmp_path):
    with _registered(tmp_path, "compete.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[2]
        command = _command(candidate)
        policy_value = derive_sidecar_child_envelope_policy(completion, parent)
        winner = claim_sidecar_child_job(
            scene.store, root, completion, parent, policy_value, command
        )
        assert winner.disposition is SidecarChildClaimDisposition.CLAIMED
        with d4c2._rival(scene) as rival:
            loser = _command(candidate, key="claim-k-rival")
            with pytest.raises(
                SidecarChildClaimStoreRejection, match=_KERNEL_REJECTION_TEXT
            ) as caught:
                claim_sidecar_child_job(
                    rival, root, completion, parent, policy_value, loser
                )
            _assert_value_free(caught.value)
            # The committed winner is what the rival connection sees.
            assert (
                rival.job_repository().get(candidate.child_job_id)
                == winner.result.job
            )
            assert _child_events(rival, candidate.child_job_id) == 1
            # The rival's exact replay of the winner's key still
            # resolves to the original result.
            replay = claim_sidecar_child_job(
                rival, root, completion, parent, policy_value, command
            )
            assert replay.disposition is (
                SidecarChildClaimDisposition.EXACT_REPLAY
            )
            assert replay.result == winner.result


# -- 3. the kernel-edge matrix through the claim gate -----------------------------


@posix_only
@pytest.mark.parametrize(
    "edge",
    [
        "before-scheduled",
        "at-deadline",
        "after-deadline",
        "wrong-attempt",
        "lease-eq-occurred",
        "lease-past-deadline",
    ],
)
def test_kernel_edges_reject_the_claim_without_writes(tmp_path, edge):
    with _registered(tmp_path, f"edge-{edge}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[1]
        span = candidate.deadline_at - candidate.scheduled_at
        occurred = candidate.scheduled_at + span / 2
        kwargs = {}
        if edge == "before-scheduled":
            kwargs["occurred_at"] = candidate.scheduled_at - timedelta(minutes=1)
        elif edge == "at-deadline":
            kwargs["occurred_at"] = candidate.deadline_at
        elif edge == "after-deadline":
            kwargs["occurred_at"] = candidate.deadline_at + timedelta(minutes=5)
        elif edge == "wrong-attempt":
            kwargs["attempt"] = 1
        elif edge == "lease-eq-occurred":
            kwargs["lease_until"] = occurred
        elif edge == "lease-past-deadline":
            kwargs["lease_until"] = candidate.deadline_at + timedelta(minutes=1)
        command = _command(candidate, **kwargs)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        bindings = _bindings_snapshot(scene.store)
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_KERNEL_REJECTION_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _CHILD_TOKEN not in str(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _bindings_snapshot(scene.store) == bindings
        assert _child_events(scene.store, candidate.child_job_id) == 0


@posix_only
def test_an_exhausted_attempt_budget_rejects_through_the_claim_gate(tmp_path):
    # A scheduled child at its attempt budget is unreachable through
    # any legitimate predecessor chain, so the kernel's exhaustion
    # edge — like the d4c2 fence's deadline edge — is proven directly
    # against the frozen mapping step over the genuine scene's child
    # shape (the d4c2 deadline-boundary precedent).
    with _registered(tmp_path, "exhausted.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        command = _command(candidate, attempt=1)
        exhausted = dataclasses.replace(
            receipt.children[0], attempt_count=1, max_attempts=1
        )
        repository = scene.store._child_claim_repository
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_KERNEL_REJECTION_TEXT
        ) as caught:
            repository._apply_claim_kernel(
                exhausted,
                JobTransition(
                    kind=JobTransitionKind.CLAIM,
                    idempotency_key=command.idempotency_key,
                    expected_attempt_count=1,
                    occurred_at=command.occurred_at,
                    lease_owner=command.lease_owner,
                    claim_token=command.claim_token,
                    lease_until=command.lease_until,
                ),
            )
        _assert_value_free(caught.value)


@posix_only
@pytest.mark.parametrize(
    "foreign",
    ["job-not-in-batch", "job-dr-1", ""],
)
def test_a_selected_id_outside_the_exact_batch_rejects(tmp_path, foreign):
    with _registered(tmp_path, f"foreign-{foreign or 'empty'}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        # An empty id cannot even construct the frozen command value.
        if foreign == "":
            with pytest.raises(ValueError, match=_MALFORMED_COMMAND_TEXT):
                dataclasses.replace(_command(candidate), child_job_id=foreign)
            return
        command = dataclasses.replace(_command(candidate), child_job_id=foreign)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_CHILD_NOT_IN_BATCH_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


# -- 4. the pre-SQL authority and publication gates -------------------------------


@posix_only
def test_a_foreign_or_modified_policy_rejects_before_any_write(tmp_path):
    with _registered(tmp_path, "policy-authority.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        with d4c2._genuine(
            tmp_path,
            "policy-other.db",
            recorded_at=d4c2.datetime(2026, 10, 21, 3, 0, tzinfo=d4c2.UTC),
            parent_deadline=d4c2._FAR_PARENT_DEADLINE,
            reconciled=True,
        ) as (other_completion, other_parent, _other_scene):
            foreign = derive_sidecar_child_envelope_policy(
                other_completion, other_parent
            )
        command = _command(policy.candidates[0])
        jobs = _jobs_snapshot(scene.store)
        with pytest.raises(
            SidecarChildClaimRejection, match=_POLICY_MISMATCH_TEXT
        ) as caught:
            _claim(
                scene, root, completion, parent, command, policy=foreign
            )
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs


@posix_only
@pytest.mark.parametrize("mutate", ["absent-target", "content-drift"])
def test_a_mutated_unit_publication_rejects_before_sql(tmp_path, mutate):
    with _registered(tmp_path, f"publication-{mutate}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        digest = d4c2._digest_of(completion, 2)
        target = d4c2._target(root, digest)
        if mutate == "absent-target":
            target.unlink()
        else:
            target.write_bytes(target.read_bytes()[:-1])
        command = _command(policy.candidates[1])
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert str(caught.value) == _VERIFICATION_CONFLICT_TEXT
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
@pytest.mark.parametrize(
    "invalid",
    [object(), "claim-k-1", 3, None],
)
def test_an_invalid_command_or_entry_rejects_before_any_access(
    tmp_path, invalid
):
    with _registered(tmp_path, "entry-fence.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        jobs = _jobs_snapshot(scene.store)
        with pytest.raises(
            SidecarChildClaimRejection, match=_ENTRY_ARGUMENT_TEXT
        ) as caught:
            claim_sidecar_child_job(
                scene.store,
                root,
                completion,
                parent,
                policy,
                invalid,
            )
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs


@posix_only
def test_a_malformed_lease_triple_cannot_construct_a_command(tmp_path):
    with _registered(tmp_path, "malformed.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        base = _command(policy.candidates[0])
        for changes in (
            {"claim_token": ""},
            {"lease_owner": " "},
            {"idempotency_key": ""},
            {"child_job_id": "x" * 257},
            {"expected_attempt_count": -1},
        ):
            with pytest.raises(ValueError, match=_MALFORMED_COMMAND_TEXT):
                dataclasses.replace(base, **changes)


# -- 5. injected insert/update/commit failures ------------------------------------


@posix_only
def test_an_event_insert_failure_rolls_the_claim_back(tmp_path, monkeypatch):
    with _registered(tmp_path, "inject-insert.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]

        def failing(self, *args, **kwargs):
            raise RuntimeError("injected-" + d4c2._SENTINEL)

        monkeypatch.setattr(
            SidecarChildClaimRepository, "_insert_transition_event", failing
        )
        command = _command(candidate)
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert d4c2._SENTINEL not in str(caught.value)
        # No observer sees any claim: the child is still scheduled
        # with no events, and the store stays writable afterwards.
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, candidate.child_job_id) == 0
            assert (
                rival.job_repository().get(candidate.child_job_id).status.value
                == "scheduled"
            )
        monkeypatch.undo()
        outcome = _claim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildClaimDisposition.CLAIMED


@posix_only
def test_a_projection_update_failure_rolls_the_event_back(
    tmp_path, monkeypatch
):
    with _registered(tmp_path, "inject-update.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[1]

        def failing(self, current, result):
            raise sqlite3.OperationalError("update-" + d4c2._SENTINEL)

        monkeypatch.setattr(
            SidecarChildClaimRepository, "_cas_update_projection", failing
        )
        command = _command(candidate)
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, candidate.child_job_id) == 0
            assert (
                rival.job_repository().get(candidate.child_job_id).status.value
                == "scheduled"
            )


@posix_only
def test_a_commit_failure_with_proven_rollback_is_a_non_commit_rejection(
    tmp_path, monkeypatch
):
    with _registered(tmp_path, "inject-commit.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[2]

        def failing(self):
            raise sqlite3.OperationalError("commit-" + d4c2._SENTINEL)

        monkeypatch.setattr(SidecarChildClaimRepository, "_commit", failing)
        command = _command(candidate)
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert d4c2._SENTINEL not in str(caught.value)
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, candidate.child_job_id) == 0
            assert rival.job_repository().get(candidate.child_job_id) == (
                receipt.children[2]
            )


@posix_only
def test_a_lost_response_after_commit_resolves_by_exact_replay(
    tmp_path, monkeypatch
):
    with _registered(tmp_path, "inject-lost.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]

        def committing(self):
            self._conn.execute("COMMIT")
            raise sqlite3.OperationalError("lost-" + d4c2._SENTINEL)

        monkeypatch.setattr(SidecarChildClaimRepository, "_commit", committing)
        command = _command(candidate)
        with pytest.raises(
            SidecarChildClaimStoreUnknown, match=_UNKNOWN_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert d4c2._SENTINEL not in str(caught.value)
        monkeypatch.undo()
        # SQLite committed but the response was lost: the exact
        # replay of the claim command returns the original result.
        replay = _claim(scene, root, completion, parent, command)
        assert replay.disposition is SidecarChildClaimDisposition.EXACT_REPLAY
        assert replay.child_job_id == candidate.child_job_id


@posix_only
def test_an_unprovable_outcome_is_resolved_only_by_strict_reread(
    tmp_path, monkeypatch
):
    with _registered(tmp_path, "inject-unknown.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[3]

        def failing(self):
            raise sqlite3.OperationalError("commit-" + d4c2._SENTINEL)

        monkeypatch.setattr(SidecarChildClaimRepository, "_commit", failing)
        monkeypatch.setattr(
            SidecarChildClaimRepository,
            "_rollback_proven",
            lambda self, begun: False,
        )
        command = _command(candidate)
        with pytest.raises(
            SidecarChildClaimStoreUnknown, match=_UNKNOWN_TEXT
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        monkeypatch.undo()
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, candidate.child_job_id) == 0
        scene.store.close()
        with CandidateStore.open(scene.store.path) as recovered:
            policy_value = derive_sidecar_child_envelope_policy(
                completion, parent
            )
            outcome = claim_sidecar_child_job(
                recovered,
                root,
                completion,
                parent,
                policy_value,
                command,
            )
            assert outcome.disposition is SidecarChildClaimDisposition.CLAIMED


# -- 6. persisted corruption never becomes a repair ---------------------------------


@posix_only
@pytest.mark.parametrize(
    "corrupt",
    [
        "partial-set",
        "divergent-sibling",
        "extra-row",
        "child-projection-drift",
        "child-input-drift",
        "foreign-anchor",
        "cross-wired",
        "sibling-event-corruption",
        "parent-chain",
        "noncanonical-registered-at",
        "absent-occurrence",
    ],
)
def test_persisted_corruption_never_becomes_a_repair_or_claim(
    tmp_path, corrupt
):
    with _registered(tmp_path, f"corrupt-{corrupt}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        conn = scene.store.conn
        if corrupt == "partial-set":
            conn.execute(
                "DELETE FROM daily_review_sidecar_child_job_bindings "
                "WHERE unit_ordinal = 4"
            )
        elif corrupt == "divergent-sibling":
            conn.execute(
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET accepted_external_handle = "
                "'drifted-' || accepted_external_handle "
                "WHERE unit_ordinal = 2"
            )
        elif corrupt == "extra-row":
            row = dict(
                conn.execute(
                    "SELECT * FROM daily_review_sidecar_child_job_bindings "
                    "WHERE unit_ordinal = 1"
                ).fetchone()
            )
            row["binding_id"] = "v3cjb_" + "9" * 64
            row["unit_ordinal"] = 5
            row["unit_id"] = "unit-fx-extra"
            row["spec_id"] = "spec-fx-extra"
            row["child_job_id"] = "job-dr-1"
            row["batch_unit_count"] = 5
            columns = ", ".join(row)
            conn.execute(
                f"INSERT INTO daily_review_sidecar_child_job_bindings "
                f"({columns}) VALUES ({', '.join('?' for _ in row)})",
                tuple(row.values()),
            )
        elif corrupt == "child-projection-drift":
            conn.execute(
                "UPDATE jobs SET attempt_count = 1 WHERE job_id = "
                "(SELECT child_job_id FROM "
                "daily_review_sidecar_child_job_bindings "
                "WHERE unit_ordinal = 3)"
            )
        elif corrupt == "child-input-drift":
            # The projection stays an initially reachable scheduled
            # snapshot over its empty ledger — the chain/head proof
            # alone accepts it — but it no longer equals the binding's
            # exact initial snapshot.
            conn.execute(
                "UPDATE jobs SET input_ref = input_ref || '-drifted' "
                "WHERE job_id = (SELECT child_job_id FROM "
                "daily_review_sidecar_child_job_bindings "
                "WHERE unit_ordinal = 3)"
            )
        elif corrupt == "foreign-anchor":
            # The named child carries one genuine claim event; its
            # prior snapshot is then codec-canonically drifted, so the
            # single-event chain stays internally valid and head-equal
            # while anchored at a foreign initially-reachable
            # snapshot. The corrupted replay of the same key must
            # still fail closed before the replay decision.
            named = policy.candidates[1]
            _claim(scene, root, completion, parent, _command(named))
            _drift_event_anchor(scene.store, named.child_job_id)
        elif corrupt == "cross-wired":
            # Unit 1's binding is rewired at the durable parent job:
            # every local foreign-key target stays satisfied while
            # the row's child evidence is foreign to its unit.
            conn.execute(
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET child_job_id = 'job-dr-1' WHERE unit_ordinal = 1"
            )
        elif corrupt == "sibling-event-corruption":
            sibling = policy.candidates[0]
            _claim(
                scene, root, completion, parent, _command(sibling)
            )
            conn.execute(
                "DELETE FROM job_transition_events WHERE job_id = ?",
                (sibling.child_job_id,),
            )
        elif corrupt == "parent-chain":
            conn.execute(
                "DELETE FROM job_transition_events WHERE job_id = 'job-dr-1' "
                "AND sequence = 1"
            )
        elif corrupt == "noncanonical-registered-at":
            conn.execute(
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET registered_at = '2026-10-21T03:00:00+00:00'"
            )
        elif corrupt == "absent-occurrence":
            plant = sqlite3.connect(str(scene.store.path), isolation_level=None)
            try:
                plant.execute("PRAGMA foreign_keys = OFF")
                plant.execute("BEGIN IMMEDIATE")
                plant.execute(
                    "DELETE FROM daily_review_sidecar_occurrences "
                    "WHERE occurrence_id = ?",
                    (policy.occurrence_id,),
                )
                plant.execute("COMMIT")
            finally:
                plant.close()
        bindings = _bindings_snapshot(scene.store)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        command = _command(policy.candidates[1])
        if corrupt == "parent-chain":
            text = _SCENE_CORRUPT_TEXT
        elif corrupt == "absent-occurrence":
            text = _ABSENT_OCCURRENCE_TEXT
        else:
            text = _BATCH_CONFLICT_TEXT
        with pytest.raises(
            (SidecarChildClaimStoreConflict, SidecarChildClaimStoreRejection),
            match=text,
        ) as caught:
            _claim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        # The planted corruption and every preexisting fact stay
        # byte-identical: the failed claim neither repairs, mutates,
        # nor rewrites one persisted value.
        assert _bindings_snapshot(scene.store) == bindings
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


# -- 7. redaction and the fresh-process import guards ------------------------------


@posix_only
def test_reprs_and_failures_never_leak_values(tmp_path):
    with _registered(tmp_path, "redact.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        command = _command(candidate)
        assert repr(command) == "<sidecar child claim command>"
        assert d4c2._SENTINEL not in repr(command)
        # A sentinel-bearing command that the kernel rejects never
        # renders the token in any failure rendering.
        with pytest.raises(
            SidecarChildClaimStoreRejection, match=_KERNEL_REJECTION_TEXT
        ) as caught:
            _claim(
                scene,
                root,
                completion,
                parent,
                _command(
                    candidate,
                    occurred_at=candidate.scheduled_at - timedelta(minutes=1),
                ),
            )
        assert d4c2._SENTINEL not in str(caught.value)
        assert d4c2._SENTINEL not in repr(caught.value)
        receipt_value = _claim(scene, root, completion, parent, command)
        assert repr(receipt_value) == "<sidecar child claim receipt>"
        assert d4c2._SENTINEL not in repr(receipt_value)
        # The writer-level outcome repr is fixed on one more child.
        writer_command = _command(policy.candidates[3])
        outcome = scene.store._child_claim_repository.claim_sidecar_child_job(
            _batch_of(completion, policy),
            writer_command.child_job_id,
            JobTransition(
                kind=JobTransitionKind.CLAIM,
                idempotency_key=writer_command.idempotency_key,
                expected_attempt_count=0,
                occurred_at=writer_command.occurred_at,
                lease_owner=writer_command.lease_owner,
                claim_token=writer_command.claim_token,
                lease_until=writer_command.lease_until,
            ),
        )
        assert outcome.disposition is SidecarChildClaimDisposition.CLAIMED
        assert repr(outcome) == "<sidecar child claim store outcome>"
        assert d4c2._SENTINEL not in repr(outcome)


def _batch_of(completion, policy):
    """The exact expected batch over the genuine registered scene."""

    from trader.application.sidecar_child_binding_evidence import (
        encode_sidecar_child_binding_source_payload,
    )
    from trader.application.sidecar_child_job_spec import (
        project_sidecar_child_job_specs,
    )
    from trader.application.sidecar_child_registration import (
        _derived_unit as build_unit,
    )
    from trader.persistence.sidecar_child_registration_store import (
        SidecarChildRegistrationBatch,
    )

    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    units = tuple(
        build_unit(spec, candidate, source, len(specs))
        for spec, candidate in zip(specs, policy.candidates)
    )
    return SidecarChildRegistrationBatch(
        occurrence_id=policy.occurrence_id,
        parent_job_id=specs[0].parent_job_identity.job_id,
        parent_job_fingerprint=specs[0].parent_job_fingerprint,
        source_checkpoint=completion.checkpoint,
        units=units,
    )


def test_package_import_never_loads_the_claim_module():
    """The application package import stays free of the authority."""

    code = (
        "import sys, trader.application, trader.persistence; "
        "assert 'trader.application.sidecar_child_claim' not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_runtime_surface_imports_the_claim_module():
    """No CLI, automation, execution, or dashboard surface loads it."""

    surfaces = (
        "trader.cli",
        "trader.automation",
        "trader.execution",
        "trader.dashboard_server",
    )
    for surface in surfaces:
        code = (
            f"import sys, {surface}; "
            "assert 'trader.application.sidecar_child_claim' "
            "not in sys.modules"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (surface, completed.stderr)


def test_the_claim_seam_exists_exactly_once(tmp_path):
    """The V3-04V3d4c3 seam is the one deliberate private claim surface."""

    from trader.persistence.job_repository import JobRepository

    def _public_names(value: object) -> set:
        return {name for name in dir(value) if not name.startswith("_")}

    with CandidateStore.open(tmp_path / "api.db") as store:
        repository = store._child_claim_repository
        assert type(repository) is SidecarChildClaimRepository
        # The one public claim method; no other public write surface.
        assert _public_names(repository) == {"claim_sidecar_child_job"}
        # No public store-level name carries a child-claim seam token:
        # the writer is reachable only through the private field.
        for surface in (CandidateStore, store):
            for name in _public_names(surface):
                for token in ("child_claim", "claim_sidecar_child"):
                    assert token not in name, (name, token)
        # The generic job repository is untouched by this slice.
        import inspect

        assert list(inspect.signature(JobRepository.create).parameters) == [
            "self",
            "job",
        ]
        assert list(
            inspect.signature(JobRepository.apply_transition).parameters
        ) == ["self", "job_id", "command"]


@windows_only
def test_windows_refuses_before_filesystem_or_sql_access(tmp_path):
    with d4c2._genuine(
        tmp_path,
        "windows.db",
        recorded_at=d4c2.datetime(2026, 10, 21, 3, 0, tzinfo=d4c2.UTC),
        parent_deadline=d4c2._FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        root = tmp_path / "windows-root"
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        command = _command(policy.candidates[0])
        before = d4c2._counts(scene)
        with pytest.raises(Exception) as caught:
            claim_sidecar_child_job(
                scene.store, root, completion, parent, policy, command
            )
        assert d4c2._SENTINEL not in str(caught.value)
        assert d4c2._counts(scene) == before
