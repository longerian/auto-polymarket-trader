"""Hermetic V3-04V3d4c7b exact registered-child pre-START RECLAIM
tests.

Every test runs against explicit isolated temporary roots and V3
stores under ``tmp_path`` (never the live DB or the live ``data/``
tree) and proves the frozen reclaim boundary over one genuine
multi-unit V3-04V3c4c2 completion, its complete d4c2-registered
batch, and one validly claimed never-started child — all minted by
the unchanged predecessor chain and loaded file-direct from the
focused c5c suite (which itself loads the d4c4 start, d4c3 claim, and
d4c2 registration suites): the one entry re-derives the d4c1 policy
and the exact expected batch from the genuine source and rejects any
caller-constructed, modified, or foreign candidate before any
verification or write; every unit's source-bound d4b2b2b publication
chain is re-verified read-only from the explicit initialized root
before any SQL — including before any exact replay decision; one
``BEGIN IMMEDIATE`` transaction strictly reloads the durable
parent/event/checkpoint chains, the complete binding batch, and
every child projection with its anchored event chain, resolves the
requested id to exactly one unit, and reclaims only that named child
under the unchanged V3-02 kernel — writing exactly one event and one
lease-fenced projection update that increments the attempt exactly
once, keeps the status claimed, rotates the lease triple, and
changes no sibling, binding, parent, or checkpoint row. The
state-gate matrix proves a currently running child — live or expired
lease alike — a scheduled, terminal, or attempt-exhausted child, and
above all a child whose complete anchored history contains a START
event (including start followed by a generic running-to-claimed
reclaim) are all refused by the locked pre-kernel proof with zero
writes, so the generic kernel's running edge is unreachable through
this seam. The duplicate/conflict matrix proves an exact duplicate
command key returns the original result with zero writes even after
later child advancement, the same key with different semantics is
one fixed conflict, a key recorded by the generic writer as a
running-source reclaim is never replay authority, a later distinct
key may recover only the newly proven expired lease, and competing
reclaims serialize with the loser re-evaluating against the
committed lease — proven again by two connections whose begin
transactions queue behind one deliberately held write lock, are
signalled only by a per-connection begin-attempt trace, and are
then released to serialize: the same expired child and occurrence
moment under distinct keys commit exactly one reclaim while the
loser rejects against the winner's fresh lease. The kernel-edge
matrix covers before-scheduled,
deadline equality/after, wrong attempts, before the expired lease,
token not rotated, and at/before-occurrence and beyond-deadline new
leases. Injected insert/update/commit failures prove a confirmed
rollback leaves no reclaim, an uncertain outcome is the one fixed
unknown failure resolvable only by strict reread or replay, and no
partial, divergent, extra, cross-wired, or corrupt persisted set is
ever repaired, completed, or adopted. A pre-minted c6b STARTED-child
binding capability — possible only over a started chain this seam
refuses to reclaim — stays stale and unconsumed, and the reclaim
receipt carries no capability or dispatch value. Fixed value-free
typed failures and redacted command/receipt reprs never leak a
source value, handle, token, payload, ref, hash, or path. On Windows
the entry refuses with the fixed durability rejection before the
first filesystem or SQL access; the POSIX protocol proofs are
skipped there.
"""

import ast
import contextlib
import dataclasses
import importlib.util
import inspect
import json
import sqlite3
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from trader.application.sidecar_child_envelope_policy import (
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_reclaim import (
    _ENTRY_ARGUMENT_TEXT,
    _MALFORMED_COMMAND_TEXT,
    _POLICY_MISMATCH_TEXT,
    SidecarChildReclaimCommand,
    SidecarChildReclaimRejection,
    reclaim_sidecar_child_job,
)
from trader.application.sidecar_child_registration import _DERIVATION_TEXT
from trader.application.sidecar_started_child_binding_capability import (
    mint_started_sidecar_child_binding_capability,
)
from trader.jobs import (
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobTransition,
    JobTransitionKind,
    apply_job_transition,
)
from trader.persistence.errors import (
    SidecarChildReclaimStoreConflict,
    SidecarChildReclaimStoreRejection,
    SidecarChildReclaimStoreUnknown,
)
from trader.persistence.serialization import canonical_json
from trader.persistence.sidecar_child_input_publication_read import (
    _VERIFICATION_CONFLICT_TEXT,
    SidecarChildInputPublicationReadRejection,
)
from trader.persistence.sidecar_child_reclaim_store import (
    _ABSENT_OCCURRENCE_TEXT,
    _BATCH_CONFLICT_TEXT,
    _CHILD_NOT_IN_BATCH_TEXT,
    _INSERT_FAILED_TEXT,
    _KERNEL_REJECTION_TEXT,
    _PRIOR_START_TEXT,
    _RECLAIM_CONFLICT_TEXT,
    _REPLAY_NOT_RECLAIM_TEXT,
    _SCENE_CORRUPT_TEXT,
    _STATE_REJECTION_TEXT,
    _UNKNOWN_TEXT,
    SidecarChildReclaimDisposition,
    SidecarChildReclaimRepository,
)
from trader.persistence.store import CandidateStore

# The focused c5c suite is the single source of the genuine
# evidence-registered scene harness and of the started-child mint
# path (which itself loads the d4c4 start, d4c3 claim, d4c2
# registration, c4c2, c4b3b, c4b2, and c4b1 suites); loading it
# file-direct keeps this suite synchronized with the real
# predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c5c_child_reclaim_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_child_routed_task_projection.py",
)
c5c = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c5c)

d4c4 = c5c.d4c4
d4c3 = c5c.d4c3
d4c2 = c5c.d4c2

posix_only = c5c.posix_only
windows_only = d4c2.windows_only

#: The claim token doubles as the leak sentinel: every redaction
#: assertion proves this exact value never reaches a rendered string.
_CHILD_TOKEN = d4c2._SENTINEL
_CHILD_OWNER = "child-worker-1"

#: The rotated recovery token stays sentinel-bearing for the same
#: reason: a leak of either lease generation trips the same fence.
_ROTATED_TOKEN = "rotated-1-" + d4c2._SENTINEL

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
        _STATE_REJECTION_TEXT,
        _PRIOR_START_TEXT,
        _RECLAIM_CONFLICT_TEXT,
        _REPLAY_NOT_RECLAIM_TEXT,
        _KERNEL_REJECTION_TEXT,
        _INSERT_FAILED_TEXT,
        _UNKNOWN_TEXT,
    }
)


# -- deterministic scene plumbing ------------------------------------------------


@contextlib.contextmanager
def _claimed(tmp_path, name: str, *, reconciled: bool = False, index: int = 1):
    """One fully registered scene with child ``index`` validly claimed."""

    with d4c4._claimed(tmp_path, name, reconciled=reconciled, index=index) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        yield completion, parent, scene, root, policy, receipt, claimed


@contextlib.contextmanager
def _started(tmp_path, name: str, *, index: int = 1):
    """One fully registered scene with child ``index`` validly started."""

    with _claimed(tmp_path, name, index=index) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        d4c4._start(scene, root, completion, parent, d4c4._command(claimed))
        running = scene.store.job_repository().get(claimed.identity.job_id)
        assert running.status.value == "running"
        yield completion, parent, scene, root, policy, receipt, running


@contextlib.contextmanager
def _started_then_generic_reclaimed(
    tmp_path, name: str, *, index: int = 1, key: str = "generic-reclaim-k"
):
    """One claimed child that started and then generic-reclaimed back.

    The claim and START run through the unchanged predecessor seams;
    the RUNNING-to-CLAIMED recovery then runs through the store's own
    generic V3-02 writer, producing one internally valid chain whose
    current projection is ``claimed`` while its anchored history
    holds a START — the exact shape this seam must refuse by history,
    never by current projection alone.
    """

    with _started(tmp_path, name, index=index) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        running,
    ):
        span = running.deadline_at - running.scheduled_at
        scene.store.job_repository().apply_transition(
            running.identity.job_id,
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key=key,
                expected_attempt_count=1,
                occurred_at=running.scheduled_at + span * 11 / 16,
                lease_owner=_CHILD_OWNER,
                claim_token="generic-rotated-" + d4c2._SENTINEL,
                lease_until=running.scheduled_at + span * 3 / 4,
            ),
        )
        recovered = scene.store.job_repository().get(running.identity.job_id)
        assert recovered.status.value == "claimed"
        assert recovered.attempt_count == 2
        assert recovered.started_at is None
        yield completion, parent, scene, root, policy, receipt, recovered


def _reclaim(scene, root, completion, parent, command, *, policy=None):
    policy = policy or derive_sidecar_child_envelope_policy(completion, parent)
    return reclaim_sidecar_child_job(
        scene.store, root, completion, parent, policy, command
    )


def _command(
    job,
    *,
    key: str = "reclaim-k-1",
    token: str = _ROTATED_TOKEN,
    owner: str = _CHILD_OWNER,
    attempt: int = 1,
    occurred_at=None,
    lease_until=None,
) -> SidecarChildReclaimCommand:
    """One exact reclaim command after the job's current lease expiry.

    The d4c3 claim occurs at half the schedule span and ends its
    lease at five eighths; the default recovery occurrence sits at
    eleven sixteenths — strictly past that expired lease, equality
    being the first reclaimable moment — and the default fresh lease
    ends at three quarters of the span, strictly after the occurrence
    and strictly before the deadline, with a rotated token and an
    owner that deliberately stays the same logical worker.
    """

    span = job.deadline_at - job.scheduled_at
    occurred = (
        job.scheduled_at + span * 11 / 16 if occurred_at is None else occurred_at
    )
    until = (
        job.scheduled_at + span * 3 / 4 if lease_until is None else lease_until
    )
    return SidecarChildReclaimCommand(
        child_job_id=job.identity.job_id,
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


# -- 1. the fresh exact RECLAIM ---------------------------------------------------


@posix_only
def test_a_named_claimed_child_is_reclaimed_in_one_transaction(tmp_path):
    with _claimed(tmp_path, "fresh.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed)
        jobs_before = _jobs_snapshot(scene.store)
        bindings_before = _bindings_snapshot(scene.store)
        outcome = _reclaim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert outcome.child_job_id == claimed.identity.job_id
        assert outcome.occurrence_id == policy.occurrence_id
        # The unchanged V3-02 reclaim semantics over the exact current
        # claimed head: the same transition applied purely.
        expected = JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key=command.idempotency_key,
            expected_attempt_count=1,
            occurred_at=command.occurred_at,
            lease_owner=command.lease_owner,
            claim_token=command.claim_token,
            lease_until=command.lease_until,
        )
        assert outcome.result == apply_job_transition(claimed, expected)
        assert outcome.result.prior_status.value == "claimed"
        assert outcome.result.result_status.value == "claimed"
        assert outcome.result.prior_attempt_count == 1
        assert outcome.result.result_attempt_count == 2
        # Exactly one new event and one lease-fenced projection update
        # for the named child; every other row — siblings, parent,
        # bindings — is byte-identical.
        assert _child_events(scene.store, claimed.identity.job_id) == 2
        reclaimed = scene.store.job_repository().get(claimed.identity.job_id)
        assert reclaimed == outcome.result.job
        assert reclaimed.status.value == "claimed"
        # The recovery installs a fresh attempt exactly like a first
        # claim: the attempt increments exactly once, the complete
        # lease triple rotates (the owner may stay the same logical
        # worker), and every trace of the prior attempt's evidence
        # clears.
        assert reclaimed.attempt_count == 2
        assert reclaimed.lease_owner == _CHILD_OWNER
        assert reclaimed.claim_token == _ROTATED_TOKEN
        assert reclaimed.claim_token != claimed.claim_token
        assert reclaimed.lease_until == command.lease_until
        assert reclaimed.started_at is None
        assert reclaimed.completed_at is None
        assert reclaimed.runtime_ref is None
        assert reclaimed.output_ref is None
        assert reclaimed.error_classification is None
        jobs_after = _jobs_snapshot(scene.store)
        assert set(jobs_after) == set(jobs_before)
        changed = {
            job_id
            for job_id in jobs_after
            if jobs_after[job_id] != jobs_before[job_id]
        }
        assert changed == {claimed.identity.job_id}
        assert _bindings_snapshot(scene.store) == bindings_before
        for other in policy.candidates[0], policy.candidates[2], policy.candidates[3]:
            assert _child_events(scene.store, other.child_job_id) == 0
            assert (
                scene.store.job_repository().get(other.child_job_id).status.value
                == "scheduled"
            )
        events = scene.store.job_repository().events(claimed.identity.job_id)
        assert len(events) == 2
        assert events[1].result == outcome.result
        assert events[1].idempotency_key == command.idempotency_key
        # A rival connection sees the committed reclaim.
        with d4c2._rival(scene) as rival:
            assert rival.job_repository().get(claimed.identity.job_id) == reclaimed


@posix_only
def test_a_reconciled_source_reclaims_its_own_named_child(tmp_path):
    with _claimed(
        tmp_path, "reconciled.db", reconciled=True, index=2
    ) as (completion, parent, scene, root, policy, receipt, claimed):
        outcome = _reclaim(scene, root, completion, parent, _command(claimed))
        assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert outcome.child_job_id == claimed.identity.job_id


@posix_only
def test_occurrence_exactly_at_the_expired_lease_is_reclaimable(tmp_path):
    # Equality at the expired lease is the first reclaimable moment:
    # the unchanged kernel allows occurred_at == lease_until.
    with _claimed(tmp_path, "expiry-eq.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed, occurred_at=claimed.lease_until)
        outcome = _reclaim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert outcome.result.prior_attempt_count == 1
        assert outcome.result.result_attempt_count == 2


@posix_only
def test_a_fresh_lease_exactly_at_the_deadline_is_allowed(tmp_path):
    with _claimed(tmp_path, "deadline-lease.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed, lease_until=claimed.deadline_at)
        outcome = _reclaim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert outcome.result.job.lease_until == claimed.deadline_at


@posix_only
def test_a_second_reclaim_recovers_the_rotated_lease(tmp_path):
    # A never-started child may be recovered repeatedly: each fresh
    # command proves the newly current claimed head, its expired
    # lease, and the still-never-started history.
    with _claimed(tmp_path, "twice.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        first = _reclaim(scene, root, completion, parent, _command(claimed))
        assert first.result.result_attempt_count == 2
        second_command = _command(
            first.result.job,
            key="reclaim-k-2",
            token="rotated-2-" + d4c2._SENTINEL,
            attempt=2,
            occurred_at=claimed.scheduled_at + span * 13 / 16,
            lease_until=claimed.scheduled_at + span * 7 / 8,
        )
        second = _reclaim(scene, root, completion, parent, second_command)
        assert second.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert second.result.prior_attempt_count == 2
        assert second.result.result_attempt_count == 3
        assert _child_events(scene.store, claimed.identity.job_id) == 3


# -- 2. duplicates, conflicts, and competition -------------------------------------


@posix_only
def test_an_exact_duplicate_returns_the_original_result_with_zero_writes(
    tmp_path,
):
    with _claimed(tmp_path, "duplicate.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed)
        first = _reclaim(scene, root, completion, parent, command)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        second = _reclaim(scene, root, completion, parent, command)
        assert second.disposition is SidecarChildReclaimDisposition.EXACT_REPLAY
        assert second.result == first.result
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _child_events(scene.store, claimed.identity.job_id) == 2


@posix_only
def test_duplicate_replay_survives_later_child_advancement(tmp_path):
    with _claimed(tmp_path, "duplicate-advanced.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        command = _command(claimed)
        first = _reclaim(scene, root, completion, parent, command)
        recovered = first.result.job
        # The recovered child legitimately advances past its reclaim:
        # one exact START under the fresh lease — before the lease
        # end at three quarters of the span — leaving every reclaim
        # fact intact. The later START never turns the historical
        # replay into a second reclaim.
        d4c4._start(
            scene,
            root,
            completion,
            parent,
            d4c4._command(
                recovered,
                key="start-k-1",
                token=_ROTATED_TOKEN,
                attempt=2,
                occurred_at=claimed.scheduled_at + span * 23 / 32,
            ),
        )
        assert _child_events(scene.store, claimed.identity.job_id) == 3
        replay = _reclaim(scene, root, completion, parent, command)
        assert replay.disposition is SidecarChildReclaimDisposition.EXACT_REPLAY
        assert replay.result == first.result
        # No fourth event was created by the replay.
        assert _child_events(scene.store, claimed.identity.job_id) == 3
        # A fresh command after that advancement is refused by the
        # locked state gate — the started child is currently running,
        # and its history now holds the START as well.
        started = scene.store.job_repository().get(claimed.identity.job_id)
        assert started.status.value == "running"
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_STATE_REJECTION_TEXT
        ) as caught:
            _reclaim(
                scene,
                root,
                completion,
                parent,
                _command(
                    started,
                    key="reclaim-k-after-start",
                    attempt=2,
                    occurred_at=claimed.scheduled_at + span * 15 / 16,
                    lease_until=claimed.deadline_at,
                ),
            )
        _assert_value_free(caught.value)


@posix_only
def test_the_same_key_with_different_semantics_is_a_fixed_conflict(tmp_path):
    with _claimed(tmp_path, "key-conflict.db", index=3) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed)
        _reclaim(scene, root, completion, parent, command)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        drifted = _command(
            claimed,
            key=command.idempotency_key,
            occurred_at=command.occurred_at + timedelta(minutes=1),
            lease_until=command.lease_until + timedelta(minutes=1),
        )
        with pytest.raises(
            SidecarChildReclaimStoreConflict, match=_RECLAIM_CONFLICT_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, drifted)
        _assert_value_free(caught.value)
        assert _CHILD_TOKEN not in str(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
def test_a_generic_running_reclaim_key_is_never_replay_authority(tmp_path):
    # A command whose exact semantics were recorded by the generic
    # writer as a RUNNING-source reclaim matches the stored
    # fingerprint, but the recorded record does not prove one reclaim
    # from a claimed prior snapshot with no earlier start: it is one
    # typed fixed conflict, never an exact replay.
    with _started_then_generic_reclaimed(
        tmp_path, "generic-key.db", key="shared-reclaim-key"
    ) as (completion, parent, scene, root, policy, receipt, recovered):
        span = recovered.deadline_at - recovered.scheduled_at
        command = _command(
            recovered,
            key="shared-reclaim-key",
            attempt=1,
            occurred_at=recovered.scheduled_at + span * 11 / 16,
            token="generic-rotated-" + d4c2._SENTINEL,
        )
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreConflict, match=_REPLAY_NOT_RECLAIM_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
def test_a_later_distinct_key_recovers_the_newly_proven_lease(tmp_path):
    with _claimed(tmp_path, "second-key.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        first = _reclaim(scene, root, completion, parent, _command(claimed))
        assert first.result.job.lease_until == claimed.scheduled_at + span * 3 / 4
        second = _reclaim(
            scene,
            root,
            completion,
            parent,
            _command(
                first.result.job,
                key="reclaim-k-2",
                token="rotated-2-" + d4c2._SENTINEL,
                attempt=2,
                occurred_at=claimed.scheduled_at + span * 13 / 16,
                lease_until=claimed.scheduled_at + span * 7 / 8,
            ),
        )
        assert second.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert second.result.prior_status.value == "claimed"
        assert second.result.prior_attempt_count == 2
        assert second.result.result_attempt_count == 3
        assert second.result.job.lease_until == claimed.scheduled_at + span * 7 / 8
        assert _child_events(scene.store, claimed.identity.job_id) == 3


@posix_only
def test_competing_distinct_key_reclaims_serialize_the_loser_re_evaluates(
    tmp_path,
):
    with _claimed(tmp_path, "compete.db", index=2) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        command = _command(claimed)
        policy_value = derive_sidecar_child_envelope_policy(completion, parent)
        winner = reclaim_sidecar_child_job(
            scene.store, root, completion, parent, policy_value, command
        )
        assert winner.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert winner.result.job.lease_until == (
            claimed.scheduled_at + span * 3 / 4
        )
        with d4c2._rival(scene) as rival:
            # The loser reuses the winner's exact occurrence moment:
            # re-evaluated against the committed fresh lease — whose
            # expiry now sits at three quarters of the span — its
            # occurrence is no longer at or after the current lease,
            # so it fails closed with zero writes.
            loser = _command(
                winner.result.job,
                key="reclaim-k-rival",
                attempt=2,
            )
            with pytest.raises(
                SidecarChildReclaimStoreRejection, match=_KERNEL_REJECTION_TEXT
            ) as caught:
                reclaim_sidecar_child_job(
                    rival, root, completion, parent, policy_value, loser
                )
            _assert_value_free(caught.value)
            # The committed winner is what the rival connection sees.
            assert (
                rival.job_repository().get(claimed.identity.job_id)
                == winner.result.job
            )
            assert _child_events(rival, claimed.identity.job_id) == 2
            # A rival recovery at or after the newly proven expired
            # lease applies only against that proven lease.
            later = _command(
                winner.result.job,
                key="reclaim-k-later",
                token="rotated-2-" + d4c2._SENTINEL,
                attempt=2,
                occurred_at=claimed.scheduled_at + span * 13 / 16,
                lease_until=claimed.scheduled_at + span * 7 / 8,
            )
            applied = reclaim_sidecar_child_job(
                rival, root, completion, parent, policy_value, later
            )
            assert applied.disposition is (
                SidecarChildReclaimDisposition.RECLAIMED
            )
            assert _child_events(rival, claimed.identity.job_id) == 3
            # The rival's exact replay of the winner's key still
            # resolves to the original result.
            replay = reclaim_sidecar_child_job(
                rival, root, completion, parent, policy_value, command
            )
            assert replay.disposition is (
                SidecarChildReclaimDisposition.EXACT_REPLAY
            )
            assert replay.result == winner.result


@posix_only
def test_two_connections_queued_at_begin_immediate_commit_exactly_one_reclaim(
    tmp_path,
):
    """Two reclaims deterministically queue at one BEGIN IMMEDIATE.

    A separate lock connection holds ``BEGIN IMMEDIATE`` over the
    same isolated store before either worker starts. Each worker
    then opens its own store inside its own thread, installs a
    connection trace callback that signals only when the exact
    ``BEGIN IMMEDIATE`` statement itself is attempted — recording no
    other SQL text — and calls the entry over the same expired
    CLAIMED/no-START child at the same occurrence moment with a
    distinct command key and rotated token. Both transactions
    therefore provably attempt their begin while the write lock is
    held and block there; the test waits for both begin signals,
    rolls the lock connection back, and lets the two queued
    transactions serialize. Exactly one reclaim commits, and the
    loser — granted the write lock only after the winner's commit —
    strictly reloads the current head inside its own transaction and
    fails closed through the kernel, because its frozen command now
    proves the superseded attempt and an occurrence strictly before
    the winner's committed fresh lease_until. The durable result is
    exactly one event and one projection mutation whatever the
    interleaving.
    """

    with _claimed(tmp_path, "concurrent.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        policy_value = derive_sidecar_child_envelope_policy(completion, parent)
        commands = {
            key: _command(claimed, key=key, token=f"rotated-{mark}-" + d4c2._SENTINEL)
            for key, mark in (("reclaim-k-race-a", "a"), ("reclaim-k-race-b", "b"))
        }
        jobs_before = _jobs_snapshot(scene.store)
        events_before = _events_snapshot(scene.store)
        bindings_before = _bindings_snapshot(scene.store)
        begins = {key: threading.Event() for key in commands}
        results = {}
        # One separate connection holds the database write lock so
        # both transactions queue at the very same ``BEGIN IMMEDIATE``
        # boundary: a barrier before the entry cannot prove that,
        # because each caller verifies the source and the unit
        # publications before any SQL begins.
        lock_store = CandidateStore.open(scene.store.path)
        threads = []
        try:
            lock_store.conn.execute("BEGIN IMMEDIATE")

            def attempt(key: str) -> None:
                store = CandidateStore.open(scene.store.path)
                try:
                    store.conn.execute("PRAGMA busy_timeout = 30000")

                    def traced(statement: str) -> None:
                        # Only the exact begin statement is matched;
                        # no SQL text is recorded, logged, or rendered
                        # anywhere.
                        if statement == "BEGIN IMMEDIATE":
                            begins[key].set()

                    store.conn.set_trace_callback(traced)
                    results[key] = (
                        "reclaimed",
                        reclaim_sidecar_child_job(
                            store,
                            root,
                            completion,
                            parent,
                            policy_value,
                            commands[key],
                        ),
                    )
                except Exception as caught:
                    results[key] = ("failed", caught)
                finally:
                    store.close()

            threads = [
                threading.Thread(target=attempt, args=(key,), name=key)
                for key in commands
            ]
            for thread in threads:
                thread.start()
            # Both transactions have signalled their begin attempt
            # and are blocked on the held lock; releasing it lets the
            # two queued transactions serialize.
            for key, begin in begins.items():
                assert begin.wait(timeout=30), key
            lock_store.conn.execute("ROLLBACK")
        finally:
            # Even on an assertion or timeout the held lock is
            # released first, both workers are joined and their own
            # connections closed, and the lock connection closes.
            with contextlib.suppress(sqlite3.Error):
                lock_store.conn.execute("ROLLBACK")
            for thread in threads:
                thread.join(timeout=60)
            lock_store.close()
            assert all(not thread.is_alive() for thread in threads)
        assert set(results) == set(commands)

        # Exactly one of the two serialized reclaims commits.
        winners = [
            key for key, (kind, _) in results.items() if kind == "reclaimed"
        ]
        assert len(winners) == 1, {key: results[key][0] for key in results}
        winner_key = winners[0]
        loser_key = next(key for key in commands if key != winner_key)
        winner = results[winner_key][1]
        assert winner.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert winner.child_job_id == claimed.identity.job_id
        assert winner.result.prior_status.value == "claimed"
        assert winner.result.prior_attempt_count == 1
        assert winner.result.result_attempt_count == 2
        # The loser failed closed after its locked reload: the fixed
        # value-free failure shape is proven before any diagnostic,
        # and no assertion message ever renders the raw exception.
        loser_kind, loser_error = results[loser_key]
        assert loser_kind == "failed"
        _assert_value_free(loser_error)
        assert isinstance(
            loser_error, SidecarChildReclaimStoreRejection
        ), type(loser_error).__name__
        assert str(loser_error) == _KERNEL_REJECTION_TEXT
        assert d4c2._SENTINEL not in str(loser_error)
        # The rejection is explained by the strict reload: the
        # loser's frozen command — the winner's very occurrence
        # moment and prior attempt — now proves an attempt already
        # superseded and an occurrence strictly before the winner's
        # committed fresh lease_until, so the kernel's exact-prior
        # and expired-lease boundaries both fail closed after the
        # reload.
        assert commands[loser_key].occurred_at == commands[winner_key].occurred_at
        assert commands[loser_key].occurred_at < winner.result.job.lease_until
        assert commands[loser_key].expected_attempt_count == 1
        assert winner.result.job.attempt_count == 2
        assert winner.result.job.lease_until == commands[winner_key].lease_until
        assert winner.result.job.claim_token == commands[winner_key].claim_token
        # Exactly one mutation survives: one new event for the named
        # child under the winner's key alone, one projection row
        # changed, and no sibling, binding, or parent row touched.
        assert _child_events(scene.store, claimed.identity.job_id) == 2
        final = scene.store.job_repository().get(claimed.identity.job_id)
        assert final == winner.result.job
        events_after = _events_snapshot(scene.store)
        assert len(events_after) == len(events_before) + 1
        (added,) = [row for row in events_after if row not in events_before]
        assert added[0] == claimed.identity.job_id
        assert added[2] == winner_key
        jobs_after = _jobs_snapshot(scene.store)
        assert set(jobs_after) == set(jobs_before)
        changed = {
            job_id
            for job_id in jobs_after
            if jobs_after[job_id] != jobs_before[job_id]
        }
        assert changed == {claimed.identity.job_id}
        assert _bindings_snapshot(scene.store) == bindings_before
        for other in (
            policy.candidates[0],
            policy.candidates[2],
            policy.candidates[3],
        ):
            assert _child_events(scene.store, other.child_job_id) == 0
        # A fresh third connection sees the one committed reclaim.
        with d4c2._rival(scene) as fresh:
            assert fresh.job_repository().get(claimed.identity.job_id) == final
            assert _child_events(fresh, claimed.identity.job_id) == 2


# -- 3. the pre-kernel state gate: claimed-only, never-started ---------------------


@posix_only
@pytest.mark.parametrize("lease", ["live", "expired"])
def test_a_running_child_never_reaches_the_kernel(tmp_path, lease):
    # A currently RUNNING child is always rejected by the locked
    # state gate — regardless of lease expiry or history — so the
    # generic kernel's running-to-claimed edge is unreachable through
    # this seam.
    with _started(tmp_path, f"running-{lease}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        running,
    ):
        span = running.deadline_at - running.scheduled_at
        occurred = (
            running.scheduled_at + span * 23 / 32
            if lease == "live"
            else running.scheduled_at + span * 7 / 8
        )
        command = _command(
            running, occurred_at=occurred, lease_until=running.deadline_at
        )
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_STATE_REJECTION_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _CHILD_TOKEN not in str(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _child_events(scene.store, running.identity.job_id) == 2


@posix_only
def test_a_started_then_generic_reclaimed_child_never_reclaims(tmp_path):
    # The central never-START proof: the child is currently CLAIMED
    # with a complete live lease, yet its complete anchored history
    # contains a START — the refusal comes from the history, never
    # from the current projection alone.
    with _started_then_generic_reclaimed(tmp_path, "start-history.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        recovered,
    ):
        span = recovered.deadline_at - recovered.scheduled_at
        command = _command(
            recovered,
            key="reclaim-k-history",
            attempt=2,
            occurred_at=recovered.scheduled_at + span * 13 / 16,
            lease_until=recovered.scheduled_at + span * 7 / 8,
        )
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_PRIOR_START_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _CHILD_TOKEN not in str(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _child_events(scene.store, recovered.identity.job_id) == 3


@posix_only
def test_an_unclaimed_scheduled_child_rejects_the_reclaim(tmp_path):
    # A scheduled never-claimed child has no lease to recover: the
    # state gate refuses it before the kernel.
    with d4c3._registered(tmp_path, "unclaimed.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
    ):
        candidate = policy.candidates[0]
        scheduled = scene.store.job_repository().get(candidate.child_job_id)
        command = _command(scheduled, attempt=0)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_STATE_REJECTION_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
def test_a_terminal_child_rejects_the_reclaim(tmp_path):
    # A failed child is terminal: no recovery edge exists, and the
    # state gate refuses it before the kernel with zero writes.
    with _claimed(tmp_path, "terminal.db", index=2) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        scene.store.job_repository().apply_transition(
            claimed.identity.job_id,
            JobTransition(
                kind=JobTransitionKind.FAIL,
                idempotency_key="generic-fail-k",
                expected_attempt_count=1,
                occurred_at=claimed.scheduled_at + span * 9 / 16,
                claim_token=_CHILD_TOKEN,
                error_classification=ErrorClassification(
                    error_class=ErrorClass.DETERMINISTIC,
                    error_scope=ErrorScope.TASK,
                ),
            ),
        )
        failed = scene.store.job_repository().get(claimed.identity.job_id)
        assert failed.status.value == "failed"
        command = _command(failed)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_STATE_REJECTION_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
def test_an_attempt_exhausted_child_never_reclaims(tmp_path):
    # The frozen child budget is max_attempts = 3: after two
    # recoveries the third attempt is the last consumable one, and a
    # further reclaim is refused by the locked state gate.
    with _claimed(tmp_path, "exhausted.db", index=3) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        first = _reclaim(scene, root, completion, parent, _command(claimed))
        second = _reclaim(
            scene,
            root,
            completion,
            parent,
            _command(
                first.result.job,
                key="reclaim-k-2",
                token="rotated-2-" + d4c2._SENTINEL,
                attempt=2,
                occurred_at=claimed.scheduled_at + span * 13 / 16,
                lease_until=claimed.scheduled_at + span * 7 / 8,
            ),
        )
        assert second.result.result_attempt_count == 3
        exhausted = second.result.job
        command = _command(
            exhausted,
            key="reclaim-k-3",
            token="rotated-3-" + d4c2._SENTINEL,
            attempt=3,
            occurred_at=claimed.scheduled_at + span * 15 / 16,
            lease_until=claimed.deadline_at,
        )
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_STATE_REJECTION_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _child_events(scene.store, claimed.identity.job_id) == 3


# -- 4. the kernel-edge matrix through the reclaim gate -----------------------------


@posix_only
@pytest.mark.parametrize(
    "edge",
    [
        "before-scheduled",
        "at-deadline",
        "after-deadline",
        "wrong-attempt-low",
        "wrong-attempt-high",
        "before-lease-expiry",
        "token-not-rotated",
        "equal-new-lease",
        "before-new-lease",
        "beyond-deadline-lease",
    ],
)
def test_kernel_edges_reject_the_reclaim_without_writes(tmp_path, edge):
    with _claimed(tmp_path, f"edge-{edge}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        span = claimed.deadline_at - claimed.scheduled_at
        kwargs = {}
        if edge == "before-scheduled":
            # created_at equals scheduled_at for these children, so
            # this edge is simultaneously the before-created floor.
            kwargs["occurred_at"] = claimed.scheduled_at - timedelta(minutes=1)
        elif edge == "at-deadline":
            kwargs["occurred_at"] = claimed.deadline_at
        elif edge == "after-deadline":
            kwargs["occurred_at"] = claimed.deadline_at + timedelta(minutes=5)
        elif edge == "wrong-attempt-low":
            kwargs["attempt"] = 0
        elif edge == "wrong-attempt-high":
            kwargs["attempt"] = 2
        elif edge == "before-lease-expiry":
            # One moment strictly before the expired lease is not
            # reclaimable: the kernel requires occurred_at at or
            # after lease_until.
            kwargs["occurred_at"] = claimed.scheduled_at + span * 19 / 32
        elif edge == "token-not-rotated":
            kwargs["token"] = _CHILD_TOKEN
        elif edge == "equal-new-lease":
            kwargs["lease_until"] = (
                claimed.scheduled_at + span * 11 / 16
            )
        elif edge == "before-new-lease":
            kwargs["lease_until"] = claimed.scheduled_at + span * 5 / 16
        elif edge == "beyond-deadline-lease":
            kwargs["lease_until"] = claimed.deadline_at + timedelta(minutes=1)
        command = _command(claimed, **kwargs)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        bindings = _bindings_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_KERNEL_REJECTION_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _CHILD_TOKEN not in str(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _bindings_snapshot(scene.store) == bindings
        assert _child_events(scene.store, claimed.identity.job_id) == 1


@posix_only
@pytest.mark.parametrize(
    "foreign",
    ["job-not-in-batch", "job-dr-1", ""],
)
def test_a_selected_id_outside_the_exact_batch_rejects(tmp_path, foreign):
    with _claimed(tmp_path, f"foreign-{foreign or 'empty'}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        # An empty id cannot even construct the frozen command value.
        if foreign == "":
            with pytest.raises(ValueError, match=_MALFORMED_COMMAND_TEXT):
                dataclasses.replace(_command(claimed), child_job_id=foreign)
            return
        command = dataclasses.replace(_command(claimed), child_job_id=foreign)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_CHILD_NOT_IN_BATCH_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


# -- 5. the pre-SQL authority and publication gates --------------------------------


@posix_only
def test_a_foreign_or_modified_policy_rejects_before_any_write(tmp_path):
    with _claimed(tmp_path, "policy-authority.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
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
        command = _command(claimed)
        jobs = _jobs_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimRejection, match=_POLICY_MISMATCH_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command, policy=foreign)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs


@posix_only
@pytest.mark.parametrize("mutate", ["absent-target", "content-drift"])
def test_a_mutated_unit_publication_rejects_before_sql(tmp_path, mutate):
    with _claimed(tmp_path, f"publication-{mutate}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        digest = d4c2._digest_of(completion, 2)
        target = d4c2._target(root, digest)
        if mutate == "absent-target":
            target.unlink()
        else:
            target.write_bytes(target.read_bytes()[:-1])
        command = _command(claimed)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert str(caught.value) == _VERIFICATION_CONFLICT_TEXT
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


@posix_only
def test_an_exact_replay_still_requires_the_published_inputs(tmp_path):
    # The entry demands the genuine source and the complete current
    # registered batch proof even for an exact replay: a mutated
    # publication rejects before the replay decision, with zero
    # writes to the already-reclaimed child.
    with _claimed(tmp_path, "replay-publication.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed)
        _reclaim(scene, root, completion, parent, command)
        jobs = _jobs_snapshot(scene.store)
        events = _events_snapshot(scene.store)
        digest = d4c2._digest_of(completion, 1)
        d4c2._target(root, digest).unlink()
        with pytest.raises(SidecarChildInputPublicationReadRejection) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events
        assert _child_events(scene.store, claimed.identity.job_id) == 2


@posix_only
@pytest.mark.parametrize(
    "invalid",
    [object(), "reclaim-k-1", 3, None],
)
def test_an_invalid_command_or_entry_rejects_before_any_access(
    tmp_path, invalid
):
    with _claimed(tmp_path, "entry-fence.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        jobs = _jobs_snapshot(scene.store)
        with pytest.raises(
            SidecarChildReclaimRejection, match=_ENTRY_ARGUMENT_TEXT
        ) as caught:
            reclaim_sidecar_child_job(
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
def test_a_malformed_command_cannot_construct(tmp_path):
    with _claimed(tmp_path, "malformed.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        base = _command(claimed)
        naive = d4c2.datetime(2026, 10, 21, 4, 0)
        for changes in (
            {"claim_token": ""},
            {"idempotency_key": " "},
            {"child_job_id": "x" * 257},
            {"lease_owner": " "},
            {"expected_attempt_count": -1},
            {"expected_attempt_count": True},
            {"occurred_at": naive},
            {"lease_until": naive},
        ):
            with pytest.raises(ValueError, match=_MALFORMED_COMMAND_TEXT):
                dataclasses.replace(base, **changes)


# -- 6. injected insert/update/commit failures ---------------------------------------


@posix_only
def test_an_event_insert_failure_rolls_the_reclaim_back(
    tmp_path, monkeypatch
):
    with _claimed(tmp_path, "inject-insert.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        def failing(self, *args, **kwargs):
            raise RuntimeError("injected-" + d4c2._SENTINEL)

        monkeypatch.setattr(
            SidecarChildReclaimRepository, "_insert_transition_event", failing
        )
        command = _command(claimed)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert d4c2._SENTINEL not in str(caught.value)
        # No observer sees any reclaim: the child still sits on its
        # claim lease with exactly its one claim event, and the store
        # stays writable.
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, claimed.identity.job_id) == 1
            assert (
                rival.job_repository().get(claimed.identity.job_id) == claimed
            )
        monkeypatch.undo()
        outcome = _reclaim(scene, root, completion, parent, command)
        assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED


@posix_only
def test_a_projection_update_failure_rolls_the_event_back(
    tmp_path, monkeypatch
):
    with _claimed(tmp_path, "inject-update.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        def failing(self, current, result):
            raise sqlite3.OperationalError("update-" + d4c2._SENTINEL)

        monkeypatch.setattr(
            SidecarChildReclaimRepository, "_cas_update_projection", failing
        )
        command = _command(claimed)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, claimed.identity.job_id) == 1
            assert rival.job_repository().get(claimed.identity.job_id) == claimed


@posix_only
def test_a_commit_failure_with_proven_rollback_is_a_non_commit_rejection(
    tmp_path, monkeypatch
):
    with _claimed(tmp_path, "inject-commit.db", index=2) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        def failing(self):
            raise sqlite3.OperationalError("commit-" + d4c2._SENTINEL)

        monkeypatch.setattr(SidecarChildReclaimRepository, "_commit", failing)
        command = _command(claimed)
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert d4c2._SENTINEL not in str(caught.value)
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, claimed.identity.job_id) == 1
            assert rival.job_repository().get(claimed.identity.job_id) == claimed


@posix_only
def test_a_lost_response_after_commit_resolves_by_exact_replay(
    tmp_path, monkeypatch
):
    with _claimed(tmp_path, "inject-lost.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        def committing(self):
            self._conn.execute("COMMIT")
            raise sqlite3.OperationalError("lost-" + d4c2._SENTINEL)

        monkeypatch.setattr(SidecarChildReclaimRepository, "_commit", committing)
        command = _command(claimed)
        with pytest.raises(
            SidecarChildReclaimStoreUnknown, match=_UNKNOWN_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        assert d4c2._SENTINEL not in str(caught.value)
        monkeypatch.undo()
        # SQLite committed but the response was lost: the exact
        # replay of the reclaim command returns the original result.
        replay = _reclaim(scene, root, completion, parent, command)
        assert replay.disposition is SidecarChildReclaimDisposition.EXACT_REPLAY
        assert replay.child_job_id == claimed.identity.job_id


@posix_only
def test_an_unprovable_outcome_is_resolved_only_by_strict_reread(
    tmp_path, monkeypatch
):
    with _claimed(tmp_path, "inject-unknown.db", index=3) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        def failing(self):
            raise sqlite3.OperationalError("commit-" + d4c2._SENTINEL)

        monkeypatch.setattr(SidecarChildReclaimRepository, "_commit", failing)
        monkeypatch.setattr(
            SidecarChildReclaimRepository,
            "_rollback_proven",
            lambda self, begun: False,
        )
        command = _command(claimed)
        with pytest.raises(
            SidecarChildReclaimStoreUnknown, match=_UNKNOWN_TEXT
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        monkeypatch.undo()
        with d4c2._rival(scene) as rival:
            assert _child_events(rival, claimed.identity.job_id) == 1
        scene.store.close()
        with CandidateStore.open(scene.store.path) as recovered:
            policy_value = derive_sidecar_child_envelope_policy(
                completion, parent
            )
            outcome = reclaim_sidecar_child_job(
                recovered,
                root,
                completion,
                parent,
                policy_value,
                command,
            )
            assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED


# -- 7. persisted corruption never becomes a repair ---------------------------------


@posix_only
@pytest.mark.parametrize(
    "corrupt",
    [
        "partial-set",
        "divergent-sibling",
        "extra-row",
        "ambiguous-duplicate",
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
def test_persisted_corruption_never_becomes_a_repair_or_reclaim(
    tmp_path, corrupt
):
    with _claimed(tmp_path, f"corrupt-{corrupt}.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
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
        elif corrupt == "ambiguous-duplicate":
            # A duplicated persisted child id — the requested id
            # naming two units of one batch — is unrepresentable
            # through this schema: the existing UNIQUE constraint on
            # ``daily_review_sidecar_child_job_bindings.child_job_id``
            # rejects the rewiring mutation itself, so an ambiguous
            # batch can never exist for the RECLAIM gate (or any
            # seam) to observe, and the failed mutation changes
            # nothing.
            duplicate_bindings = _bindings_snapshot(scene.store)
            duplicate_jobs = _jobs_snapshot(scene.store)
            duplicate_events = _events_snapshot(scene.store)
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "UPDATE daily_review_sidecar_child_job_bindings "
                    "SET child_job_id = (SELECT child_job_id FROM "
                    "daily_review_sidecar_child_job_bindings "
                    "WHERE unit_ordinal = 1) WHERE unit_ordinal = 2"
                )
            assert _bindings_snapshot(scene.store) == duplicate_bindings
            assert _jobs_snapshot(scene.store) == duplicate_jobs
            assert _events_snapshot(scene.store) == duplicate_events
            return
        elif corrupt == "child-projection-drift":
            conn.execute(
                "UPDATE jobs SET attempt_count = 2 WHERE job_id = "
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
            # The named child carries its genuine claim event; that
            # event's prior snapshot is then codec-canonically
            # drifted, so the single-event chain stays internally
            # valid and head-equal while anchored at a foreign
            # initially-reachable snapshot. The corrupted replay of
            # the same reclaim key must still fail closed before the
            # replay decision.
            _drift_event_anchor(scene.store, claimed.identity.job_id)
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
            d4c3._claim(
                scene, root, completion, parent, d4c3._command(sibling)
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
        command = _command(claimed)
        if corrupt == "parent-chain":
            text = _SCENE_CORRUPT_TEXT
        elif corrupt == "absent-occurrence":
            text = _ABSENT_OCCURRENCE_TEXT
        else:
            text = _BATCH_CONFLICT_TEXT
        with pytest.raises(
            (SidecarChildReclaimStoreConflict, SidecarChildReclaimStoreRejection),
            match=text,
        ) as caught:
            _reclaim(scene, root, completion, parent, command)
        _assert_value_free(caught.value)
        # The planted corruption and every preexisting fact stay
        # byte-identical: the failed reclaim neither repairs, mutates,
        # nor rewrites one persisted value.
        assert _bindings_snapshot(scene.store) == bindings
        assert _jobs_snapshot(scene.store) == jobs
        assert _events_snapshot(scene.store) == events


# -- 8. the downstream capability observation ---------------------------------------


@posix_only
def test_no_capability_or_remote_call_touches_the_reclaim(tmp_path):
    # A c6b STARTED-child binding capability can exist only over a
    # started chain — exactly the chain this seam refuses to reclaim
    # — so a pre-minted observation stays stale and unconsumed by any
    # reclaim, the reclaim target can never mint one, and the receipt
    # carries no capability, task, route, or dispatch value. No
    # refresh, consume, Gateway, C2a/C2b, Agent, or provider call
    # follows from the reclaim itself.
    with c5c._started(tmp_path, "capability-stale.db", index=1) as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        result,
    ):
        started_id = policy.candidates[1].child_job_id
        mint = mint_started_sidecar_child_binding_capability(
            scene.store, root, completion, parent, policy, started_id
        )
        assert mint.capability.transition_event_count == 2
        stale_head = mint.capability.event_head_fingerprint
        # The reclaim target is a different, never-started child.
        target = policy.candidates[2]
        d4c3._claim(
            scene, root, completion, parent, d4c3._command(target)
        )
        claimed_target = scene.store.job_repository().get(target.child_job_id)
        reclaim = _reclaim(
            scene,
            root,
            completion,
            parent,
            _command(claimed_target, key="reclaim-k-capability"),
        )
        assert reclaim.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert _child_events(scene.store, target.child_job_id) == 2
        # The minted capability is frozen evidence of the started
        # sibling's pre-reclaim head: it neither mutates nor observes
        # the reclaim, and no refresh or consume surface exists.
        assert mint.capability.transition_event_count == 2
        assert mint.capability.event_head_fingerprint == stale_head
        # The never-started reclaim target can never mint a
        # capability at all: the c6b surface requires a STARTED chain.
        with pytest.raises(Exception) as caught:
            mint_started_sidecar_child_binding_capability(
                scene.store,
                root,
                completion,
                parent,
                policy,
                target.child_job_id,
            )
        assert d4c2._SENTINEL not in str(caught.value)
        # The receipt proves the one recovery only.
        assert not hasattr(reclaim, "capability")
        assert not hasattr(reclaim, "routed_task")


# -- 9. redaction and the fresh-process import guards --------------------------------


@posix_only
def test_reprs_and_failures_never_leak_values(tmp_path):
    with _claimed(tmp_path, "redact.db") as (
        completion,
        parent,
        scene,
        root,
        policy,
        receipt,
        claimed,
    ):
        command = _command(claimed)
        assert repr(command) == "<sidecar child reclaim command>"
        assert d4c2._SENTINEL not in repr(command)
        # A sentinel-bearing command that the kernel rejects never
        # renders the token in any failure rendering.
        with pytest.raises(
            SidecarChildReclaimStoreRejection, match=_KERNEL_REJECTION_TEXT
        ) as caught:
            _reclaim(
                scene,
                root,
                completion,
                parent,
                _command(claimed, token=_CHILD_TOKEN),
            )
        assert d4c2._SENTINEL not in str(caught.value)
        assert d4c2._SENTINEL not in repr(caught.value)
        receipt_value = _reclaim(scene, root, completion, parent, command)
        assert repr(receipt_value) == "<sidecar child reclaim receipt>"
        assert d4c2._SENTINEL not in repr(receipt_value)
        # The writer-level outcome repr is fixed on one more child.
        other = policy.candidates[3]
        d4c3._claim(
            scene, root, completion, parent, d4c3._command(other, key="claim-k-4")
        )
        other_claimed = scene.store.job_repository().get(other.child_job_id)
        writer_command = _command(other_claimed, key="reclaim-k-4")
        outcome = scene.store._child_reclaim_repository.reclaim_sidecar_child_job(
            _batch_of(completion, policy),
            writer_command.child_job_id,
            JobTransition(
                kind=JobTransitionKind.RECLAIM,
                idempotency_key=writer_command.idempotency_key,
                expected_attempt_count=1,
                occurred_at=writer_command.occurred_at,
                lease_owner=writer_command.lease_owner,
                claim_token=writer_command.claim_token,
                lease_until=writer_command.lease_until,
            ),
        )
        assert outcome.disposition is SidecarChildReclaimDisposition.RECLAIMED
        assert repr(outcome) == "<sidecar child reclaim store outcome>"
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


def test_package_import_never_loads_the_reclaim_module():
    """The application package import stays free of the authority."""

    code = (
        "import sys, trader.application, trader.persistence; "
        "assert 'trader.application.sidecar_child_reclaim' not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_runtime_surface_imports_the_reclaim_module():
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
            "assert 'trader.application.sidecar_child_reclaim' "
            "not in sys.modules"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (surface, completed.stderr)


def test_the_reclaim_seam_exists_exactly_once(tmp_path):
    """The V3-04V3d4c7b seam is the one deliberate private reclaim
    surface."""

    from trader.persistence.job_repository import JobRepository

    def _public_names(value: object) -> set:
        return {name for name in dir(value) if not name.startswith("_")}

    with CandidateStore.open(tmp_path / "api.db") as store:
        repository = store._child_reclaim_repository
        assert type(repository) is SidecarChildReclaimRepository
        # The one public reclaim method; no other public write surface.
        assert _public_names(repository) == {"reclaim_sidecar_child_job"}
        # No public store-level name carries a child-reclaim seam
        # token: the writer is reachable only through the private
        # field.
        for surface in (CandidateStore, store):
            for name in _public_names(surface):
                for token in ("child_reclaim", "reclaim_sidecar_child"):
                    assert token not in name, (name, token)
        # The generic job repository is untouched by this slice.
        assert list(inspect.signature(JobRepository.create).parameters) == [
            "self",
            "job",
        ]
        assert list(
            inspect.signature(JobRepository.apply_transition).parameters
        ) == ["self", "job_id", "command"]


#: The one frozen direct-import set of the reclaim application
#: module: the standard library, the public pure predecessor values
#: and codecs, the pure V3-02 job values and transition contract, and
#: the module-private persistence seams of this slice. Any new
#: dependency is a scope change that must fail this guard.
_ALLOWED_APPLICATION_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "datetime",
        "pathlib",
        "typing",
        "trader.application.sidecar_child_binding_evidence",
        "trader.application.sidecar_child_envelope_policy",
        "trader.application.sidecar_child_input_content",
        "trader.application.sidecar_child_job_spec",
        "trader.application.sidecar_child_registration",
        "trader.application.sidecar_spawn_completion",
        "trader.jobs",
        "trader.persistence.sidecar_child_input_publication_read",
        "trader.persistence.sidecar_child_input_staging_store",
        "trader.persistence.sidecar_child_reclaim_store",
        "trader.persistence.sidecar_child_registration_store",
        "trader.persistence.store",
    }
)

#: The one frozen direct-import set of the private reclaim store
#: seam: the standard library, the public pure V3-02 job values and
#: kernel, and the existing predecessor decoders/validators of the
#: persistence layer.
_ALLOWED_STORE_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "datetime",
        "enum",
        "sqlite3",
        "trader.jobs",
        "trader.jobs.job_transitions",
        "trader.persistence.errors",
        "trader.persistence.job_events",
        "trader.persistence.job_repository",
        "trader.persistence.schema",
        "trader.persistence.serialization",
        "trader.persistence.sidecar_checkpoint",
        "trader.persistence.sidecar_child_registration_store",
    }
)

#: Roots the ADR forbids both modules' declared import graphs from
#: depending on: runtime/backend, gateway, Product Control, scheduler,
#: V2/live, CLI/UI, strategy/risk/approval, and trading surfaces.
_FORBIDDEN_IMPORT_ROOTS = (
    "trader.agents.backends",
    "trader.agents.gateway",
    "trader.agents.backend",
    "trader.application.product_control_read",
    "trader.application.product_control_store",
    "trader.cli",
    "trader.automation",
    "trader.execution",
    "trader.dashboard_server",
    "trader.operations",
    "trader.storage",
    "trader.approvals",
    "prefect",
)


@pytest.mark.parametrize(
    "module_name,allowed",
    [
        (
            "trader.application.sidecar_child_reclaim",
            _ALLOWED_APPLICATION_IMPORTS,
        ),
        (
            "trader.persistence.sidecar_child_reclaim_store",
            _ALLOWED_STORE_IMPORTS,
        ),
    ],
)
def test_the_seam_modules_import_only_allowed_dependencies(
    module_name, allowed
):
    """The declared import graph of each new module is frozen."""

    module_path = Path(importlib.util.find_spec(module_name).origin)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported == allowed, (
        imported - allowed,
        allowed - imported,
    )
    for name in sorted(imported):
        for root in _FORBIDDEN_IMPORT_ROOTS:
            assert not (name == root or name.startswith(root + ".")), (
                name,
                root,
            )


#: Call names the two new modules' code must never contain: generic
#: due selection, the predecessor child writers, and every runtime,
#: network, or subprocess surface. AST-based, so prose cannot trip it.
_FORBIDDEN_CALL_NAMES = frozenset(
    {
        "select_due",
        "due_jobs",
        "register_sidecar_child_jobs",
        "claim_sidecar_child_job",
        "start_sidecar_child_job",
        "renew_sidecar_child_job",
        "apply_transition",
        "mint_started_sidecar_child_binding_capability",
        "subprocess",
        "socket",
        "urllib",
        "request",
    }
)


@pytest.mark.parametrize(
    "module_name",
    [
        "trader.application.sidecar_child_reclaim",
        "trader.persistence.sidecar_child_reclaim_store",
    ],
)
def test_the_seam_modules_call_no_forbidden_surface(module_name):
    """No generic selection, predecessor writer, or runtime call."""

    module_path = Path(importlib.util.find_spec(module_name).origin)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if isinstance(function, ast.Attribute):
            name = function.attr
        elif isinstance(function, ast.Name):
            name = function.id
        else:
            continue
        assert name not in _FORBIDDEN_CALL_NAMES, (module_name, name)
        # The persistence seam applies exactly the unchanged V3-02
        # kernel and nothing else that mutates a job.
        if module_name.endswith("sidecar_child_reclaim_store"):
            if name in {"replace"}:
                assert isinstance(function.value, ast.Name) and (
                    function.value.id == "dataclasses"
                ), (module_name, name)


def test_the_reclaim_application_performs_no_persistence_of_its_own():
    """The application module holds no SQL or schema surface."""

    module_path = Path(
        importlib.util.find_spec(
            "trader.application.sidecar_child_reclaim"
        ).origin
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        # AST-based, so the module's contract prose cannot trip it.
        if isinstance(node, ast.Attribute):
            assert node.attr not in {
                "execute",
                "executescript",
                "executemany",
            }, node.attr
        elif isinstance(node, ast.Name):
            assert node.id != "sqlite3", node.id


@windows_only
def test_windows_refuses_before_filesystem_or_sql_access(tmp_path):
    with d4c2._genuine(
        tmp_path,
        "windows.db",
        recorded_at=d4c2.datetime(2026, 10, 23, 3, 0, tzinfo=d4c2.UTC),
        parent_deadline=d4c2._FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        root = tmp_path / "windows-root"
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        candidate = policy.candidates[0]
        span = candidate.deadline_at - candidate.scheduled_at
        command = SidecarChildReclaimCommand(
            child_job_id=candidate.child_job_id,
            idempotency_key="reclaim-k-windows",
            expected_attempt_count=0,
            occurred_at=candidate.scheduled_at + span / 2,
            lease_owner=_CHILD_OWNER,
            claim_token=_ROTATED_TOKEN,
            lease_until=candidate.scheduled_at + span * 3 / 4,
        )
        before = d4c2._counts(scene)
        with pytest.raises(Exception) as caught:
            reclaim_sidecar_child_job(
                scene.store, root, completion, parent, policy, command
            )
        assert d4c2._SENTINEL not in str(caught.value)
        assert d4c2._counts(scene) == before
