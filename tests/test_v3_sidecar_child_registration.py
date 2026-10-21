"""Hermetic V3-04V3d4c2 atomic all-unit child-registration tests.

Every test runs against explicit isolated temporary roots and V3
stores under ``tmp_path`` (never the live DB or the live ``data/``
tree) and proves the frozen registration boundary over genuine
multi-unit original and reconciled V3-04V3c4c2 completions minted by
the unchanged predecessor chain and loaded file-direct from the
focused c4c2 suite: the one entry re-derives the d4c1 policy from the
genuine source and rejects any caller-constructed, modified, or
foreign candidate before any verification or write; every unit's
source-bound d4b2b2b intent/commit/content chain is independently
verified read-only from the explicit initialized root before any SQL;
one ``BEGIN IMMEDIATE`` transaction strictly reloads the durable
parent/event/checkpoint chains, resolves a complete exact batch
read-only (after parent lease, reclaim, terminal, or checkpoint-head
advancement, without current claim credentials), enforces the frozen
d3d2 fresh-registration fence (running parent, exact current token
and attempt, the command window, and the exact sequence-4 head), and
inserts every child job and immutable v14 binding row before one
commit — with the injected insert/commit failure proofs that a
confirmed rollback leaves no prefix, an uncertain outcome is the one
fixed unknown failure resolvable only by strict reread or replay, and
no partial, divergent, extra, or corrupt persisted set is ever
repaired, completed, or adopted. Fixed value-free typed failures and
redacted receipt/authorization reprs never leak a source value,
handle, token, payload, ref, hash, or path. On Windows the entry
refuses with the fixed durability rejection before the first
filesystem or SQL access; the POSIX protocol proofs are skipped
there.
"""

import contextlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.persistence.sidecar_repository as sidecar_repository_module
from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_binding_source_payload,
)
from trader.application.sidecar_child_envelope_policy import (
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_input_content_root import (
    initialize_sidecar_child_input_content_root,
)
from trader.application.sidecar_child_input_publication import (
    SidecarChildInputPublicationDisposition,
    publish_sidecar_child_input_content,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_child_registration import (
    _ENTRY_ARGUMENT_TEXT,
    _POLICY_MISMATCH_TEXT,
    SidecarChildRegistrationAuthorization,
    SidecarChildRegistrationRejection,
    register_sidecar_child_jobs,
)
from trader.jobs import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarEvidenceRef,
    SidecarPhase,
)
from trader.persistence.errors import (
    SidecarChildRegistrationStoreConflict,
    SidecarChildRegistrationStoreRejection,
    SidecarChildRegistrationStoreUnknown,
)
from trader.persistence.sidecar_child_input_publication_read import (
    _VERIFICATION_CONFLICT_TEXT,
    SidecarChildInputPublicationReadRejection,
)
from trader.persistence.sidecar_child_registration_store import (
    _ATTEMPT_MISMATCH_TEXT,
    _BEFORE_SCHEDULE_TEXT,
    _COLLISION_TEXT,
    _DEADLINE_TEXT,
    _HEAD_NOT_SOURCE_TEXT,
    _INSERT_FAILED_TEXT,
    _LEASE_EXPIRED_TEXT,
    _MISSING_AUTHORIZATION_TEXT,
    _PARENT_NOT_RUNNING_TEXT,
    _REPLAY_CONFLICT_TEXT,
    _SCENE_CORRUPT_TEXT,
    _TOKEN_MISMATCH_TEXT,
    _UNKNOWN_TEXT,
    SidecarChildRegistrationBatch,
    SidecarChildRegistrationDisposition,
    SidecarChildRegistrationRepository,
    _derive_binding_id,
)
from trader.persistence.store import CandidateStore

# The focused c4c2 suite is the single source of the genuine completion
# scene harness (which itself loads the c4c1, c4b3b, c4b2, and c4b1
# suites); loading it file-direct keeps this suite synchronized with
# the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_registration_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4b1

_POSIX = os.name == "posix"
posix_only = pytest.mark.skipif(not _POSIX, reason="posix-only protocol")
windows_only = pytest.mark.skipif(_POSIX, reason="windows durability refusal")

#: One far-future parent deadline under which the policy's lifetime
#: check always holds and the fence's deadline edge never binds.
_FAR_PARENT_DEADLINE = datetime(2027, 1, 5, 0, 0, tzinfo=UTC)

#: The genuine scene's fixed parent claim facts: the c4b1 harness
#: claims the running parent at attempt 1 under this token with the
#: lease ending one hour after its fixed NOW.
_PARENT_TOKEN = c4b1.OWNER_A[1]
_MID_LEASE = c4b1.MID_LEASE
_LEASE_END = c4b1.NOW + timedelta(hours=1)
_SCHEDULED_AT = c4b1.SCHEDULED_AT

_SENTINEL = "s3cr3t-SENTINEL-zzz"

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

_REJECTION_TEXTS = frozenset(
    {
        _ENTRY_ARGUMENT_TEXT,
        _POLICY_MISMATCH_TEXT,
        _VERIFICATION_CONFLICT_TEXT,
        _MISSING_AUTHORIZATION_TEXT,
        _PARENT_NOT_RUNNING_TEXT,
        _ATTEMPT_MISMATCH_TEXT,
        _TOKEN_MISMATCH_TEXT,
        _BEFORE_SCHEDULE_TEXT,
        _LEASE_EXPIRED_TEXT,
        _DEADLINE_TEXT,
        _HEAD_NOT_SOURCE_TEXT,
        _COLLISION_TEXT,
        _REPLAY_CONFLICT_TEXT,
        _SCENE_CORRUPT_TEXT,
        _INSERT_FAILED_TEXT,
        _UNKNOWN_TEXT,
    }
)


# -- deterministic scene plumbing ------------------------------------------------


class _FrozenClock:
    """One facade clock returning one exact ``datetime`` instant."""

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

    The same frozen-clock scene harness as the focused d4c1 suite: the
    sidecar repository's store clock freezes at ``recorded_at`` so the
    appended sequence-4 completion checkpoint carries exactly that
    store-observed UTC time, the fixture-chain clocks freeze one
    second earlier, and the parent deadline extends to
    ``parent_deadline`` so the genuine scene sits inside the parent's
    remaining lifetime.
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


def _init_root(tmp_path, name: str = "child-input-root") -> Path:
    root = tmp_path / name
    initialize_sidecar_child_input_content_root(root)
    return root


def _publish_all(root, completion, count: int = 4) -> None:
    for ordinal in range(1, count + 1):
        assert (
            publish_sidecar_child_input_content(root, completion, ordinal)
            is SidecarChildInputPublicationDisposition.COMMITTED
        )


def _authorization(
    *,
    token: str = _PARENT_TOKEN,
    attempt: int = 1,
    occurred_at: datetime = _MID_LEASE,
) -> SidecarChildRegistrationAuthorization:
    return SidecarChildRegistrationAuthorization(
        claim_token=token,
        expected_attempt_count=attempt,
        occurred_at=occurred_at,
    )


@contextlib.contextmanager
def _prepared(
    tmp_path,
    name: str,
    *,
    recorded_at: datetime | None = None,
    parent_deadline: datetime = _FAR_PARENT_DEADLINE,
    reconciled: bool = False,
):
    """One fully prepared registration scene: inputs published."""

    with _genuine(
        tmp_path,
        name,
        recorded_at=recorded_at
        or datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=parent_deadline,
        reconciled=reconciled,
    ) as (completion, parent, scene):
        root = _init_root(tmp_path, f"{name}-root")
        _publish_all(root, completion)
        yield completion, parent, scene, root


def _register(scene, root, completion, parent, *, authorization=None):
    policy = derive_sidecar_child_envelope_policy(completion, parent)
    return register_sidecar_child_jobs(
        scene.store,
        root,
        completion,
        parent,
        policy,
        authorization=authorization,
    )


def _counts(scene) -> dict:
    path = scene.store.path
    return {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}


def _bindings(store: CandidateStore) -> list[sqlite3.Row]:
    return store.conn.execute(
        "SELECT * FROM daily_review_sidecar_child_job_bindings "
        "ORDER BY unit_ordinal"
    ).fetchall()


def _assert_value_free(error: BaseException) -> None:
    assert str(error) in _REJECTION_TEXTS, str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True


# -- filesystem path helpers over one published root -----------------------------


def _shard(root: Path, digest: str) -> Path:
    return root / "child-inputs" / "sha256" / digest[:2]


def _target(root: Path, digest: str) -> Path:
    return _shard(root, digest) / f"{digest}.json"


def _intent_path(root: Path, digest: str) -> Path:
    return _shard(root, digest) / f".{digest}.publication-intent.v1.json"


def _commit_path(root: Path, digest: str) -> Path:
    return _shard(root, digest) / f".{digest}.publication-commit.v1.json"


def _digest_of(completion, ordinal: int) -> str:
    return derive_sidecar_child_input_content(completion, ordinal).sha256


def _rewrite_record(path: Path, **changes) -> None:
    """Codec-canonically rewrite one published record's fields."""

    record = json.loads(path.read_bytes().decode("utf-8"))
    record.update(changes)
    path.write_bytes(
        json.dumps(
            record,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    )


def _nonce_of(root: Path, digest: str) -> str:
    return json.loads(
        _intent_path(root, digest).read_bytes().decode("utf-8")
    )["nonce"]


# -- 1. the policy authority gate -------------------------------------------------


@posix_only
def test_foreign_or_modified_policy_rejects_before_any_write(tmp_path):
    with _prepared(tmp_path, "policy-authority.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        before = _counts(scene)
        # A policy result derived from a different genuine scene is a
        # foreign candidate: it never equals this source's fresh
        # derivation and rejects before any publication verification
        # or SQL.
        with _genuine(
            tmp_path,
            "policy-other.db",
            recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
            parent_deadline=_FAR_PARENT_DEADLINE,
            reconciled=True,
        ) as (other_completion, other_parent, _other_scene):
            foreign = derive_sidecar_child_envelope_policy(
                other_completion, other_parent
            )
        with pytest.raises(
            SidecarChildRegistrationRejection, match=_POLICY_MISMATCH_TEXT
        ) as caught:
            register_sidecar_child_jobs(
                scene.store, root, completion, parent, foreign
            )
        _assert_value_free(caught.value)
        # A stale-version or drifted copy of a result cannot even
        # construct: the frozen value matrix rejects it before the
        # entry is reached.
        import dataclasses

        policy = derive_sidecar_child_envelope_policy(completion, parent)
        for replace in (
            {"policy_version": 2},
            {"batch_unit_count": 3},
        ):
            with pytest.raises((ValueError, TypeError)):
                dataclasses.replace(policy, **replace)
        assert _counts(scene) == before


# -- 2. the publication verification matrix ---------------------------------------


@posix_only
@pytest.mark.parametrize(
    "mutate",
    [
        "absent",
        "no-intent",
        "no-commit",
        "no-target",
        "malformed-intent",
        "noncanonical-commit",
        "wrong-ordinal",
        "mismatched-intent-hash",
        "content-drift",
        "symlink-target",
        "hardlink-target",
        "foreign-records",
        "permission-drift",
        "surviving-temp",
        "wrong-source",
        "wrong-ref-hash",
        "wrong-size",
        "identity-swap",
        "path-swap",
    ],
)
def test_every_unit_publication_is_proven_from_the_explicit_root(
    tmp_path, mutate
):
    with _genuine(
        tmp_path,
        f"verify-{mutate}.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        root = _init_root(tmp_path, f"verify-{mutate}-root")
        _publish_all(root, completion)
        digest = _digest_of(completion, 2)
        shard = _shard(root, digest)
        intent_path = _intent_path(root, digest)
        commit_path = _commit_path(root, digest)
        target_path = _target(root, digest)
        nonce = _nonce_of(root, digest)
        if mutate == "absent":
            shard.mkdir(parents=True, exist_ok=True)
            for path in (
                intent_path,
                commit_path,
                target_path,
                shard / f".{digest}.{nonce}.payload.tmp",
            ):
                path.unlink(missing_ok=True)
        elif mutate == "no-intent":
            intent_path.unlink()
        elif mutate == "no-commit":
            commit_path.unlink()
        elif mutate == "no-target":
            target_path.unlink()
        elif mutate == "malformed-intent":
            blob = intent_path.read_bytes()
            intent_path.write_bytes(b" " + blob)
        elif mutate == "noncanonical-commit":
            record = json.loads(commit_path.read_bytes().decode("utf-8"))
            commit_path.write_bytes(
                json.dumps(record, indent=1).encode("utf-8")
            )
        elif mutate == "wrong-ordinal":
            record = json.loads(intent_path.read_bytes().decode("utf-8"))
            record["unit_ordinal"] = 3
            intent_path.write_bytes(
                json.dumps(
                    record,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            )
        elif mutate == "mismatched-intent-hash":
            record = json.loads(commit_path.read_bytes().decode("utf-8"))
            record["intent_sha256"] = "0" * 64
            commit_path.write_bytes(
                json.dumps(
                    record,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            )
        elif mutate == "content-drift":
            target_path.write_bytes(target_path.read_bytes()[:-1])
        elif mutate == "symlink-target":
            payload = target_path.read_bytes()
            staged = shard / "staged-copy.json"
            staged.write_bytes(payload)
            target_path.unlink()
            target_path.symlink_to(staged)
        elif mutate == "hardlink-target":
            os.link(target_path, shard / "extra-link.json")
        elif mutate == "foreign-records":
            other = _digest_of(completion, 3)
            shard.mkdir(parents=True, exist_ok=True)
            for name in (
                f".{digest}.publication-intent.v1.json",
                f".{digest}.publication-commit.v1.json",
                f"{digest}.json",
            ):
                (shard / name).unlink(missing_ok=True)
            intent_path.write_bytes(_intent_path(root, other).read_bytes())
            commit_path.write_bytes(_commit_path(root, other).read_bytes())
            target_path.write_bytes(_target(root, other).read_bytes())
        elif mutate == "permission-drift":
            os.chmod(target_path, 0o644)
        elif mutate == "surviving-temp":
            temp = shard / f".{digest}.{nonce}.payload.tmp"
            temp.write_bytes(_target(root, digest).read_bytes())
        elif mutate == "wrong-source":
            # A codec-canonical rewrite of both records under a real
            # digest derived from a different unit's content: every
            # shape decodes, only the source binding is foreign.
            foreign_source = _digest_of(completion, 3)
            _rewrite_record(intent_path, source_payload_sha256=foreign_source)
            _rewrite_record(commit_path, source_payload_sha256=foreign_source)
        elif mutate == "wrong-ref-hash":
            # Codec-consistent records whose reference and child-input
            # digest point at another unit's canonical content.
            other = _digest_of(completion, 3)
            _rewrite_record(
                intent_path,
                child_input_sha256=other,
                child_input_ref=f"v3://child-inputs/sha256:{other}",
            )
            _rewrite_record(
                commit_path,
                child_input_sha256=other,
                child_input_ref=f"v3://child-inputs/sha256:{other}",
            )
        elif mutate == "wrong-size":
            size = os.stat(target_path).st_size
            _rewrite_record(intent_path, payload_size=size + 1)
            _rewrite_record(commit_path, payload_size=size + 1)
        elif mutate == "identity-swap":
            # The exact expected bytes restaged at a fresh inode under
            # the canonical name: a same-byte foreign target whose
            # identity the durable intent never bound.
            payload = target_path.read_bytes()
            staged = shard / "identity-swap.tmp"
            staged.write_bytes(payload)
            os.chmod(staged, 0o600)
            target_path.unlink()
            os.link(staged, target_path)
            staged.unlink()
        elif mutate == "path-swap":
            # Two units' canonical leaves swapped across their
            # digest-derived paths: every record is intact, each path
            # now carries foreign bytes.
            other = _digest_of(completion, 3)
            other_target = _target(root, other)
            mine = target_path.read_bytes()
            theirs = other_target.read_bytes()
            target_path.write_bytes(theirs)
            other_target.write_bytes(mine)
        before = _counts(scene)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert str(caught.value) == _VERIFICATION_CONFLICT_TEXT
        assert _counts(scene) == before


@posix_only
def test_unpublished_unit_rejects_the_whole_batch_before_sql(tmp_path):
    with _genuine(
        tmp_path,
        "verify-unpublished.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        root = _init_root(tmp_path, "verify-unpublished-root")
        # Only the first three units are published; unit 4 is absent.
        _publish_all(root, completion, count=3)
        before = _counts(scene)
        with pytest.raises(SidecarChildInputPublicationReadRejection) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert _counts(scene) == before


# -- 3. the fresh all-unit registration -------------------------------------------


@posix_only
def test_fresh_registration_persists_the_complete_batch_in_one_transaction(
    tmp_path,
):
    with _prepared(tmp_path, "fresh.db") as (completion, parent, scene, root):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        receipt = register_sidecar_child_jobs(
            scene.store,
            root,
            completion,
            parent,
            policy,
            authorization=_authorization(),
        )
        assert receipt.disposition is (
            SidecarChildRegistrationDisposition.REGISTERED
        )
        assert receipt.occurrence_id == policy.occurrence_id
        assert len(receipt.children) == len(receipt.rows) == 4
        # The strict one-to-one agreement among source order, policy
        # candidate, stored snapshot, and binding row.
        for candidate, child, row in zip(
            policy.candidates, receipt.children, receipt.rows
        ):
            assert child.identity.job_id == candidate.child_job_id
            assert child.status.value == "scheduled"
            assert child.attempt_count == 0
            assert child.max_attempts == 3
            assert child.input_ref == candidate.input_ref
            assert child.input_hash == candidate.input_hash
            assert row["child_job_snapshot"] == (
                candidate.snapshot_payload.payload
            )
            assert row["child_job_fingerprint"] == (
                candidate.snapshot_payload.sha256
            )
            assert row["envelope_payload"] == candidate.envelope_payload.payload
            assert row["envelope_fingerprint"] == (
                candidate.envelope_payload.sha256
            )
            assert row["child_input_payload"] == (
                candidate.input_payload.payload
            )
            assert row["child_input_payload_sha256"] == candidate.input_hash
            assert row["registered_at"] == receipt.registered_at
        # A rival connection sees the complete set at once, and the
        # exact persisted BLOBs and fingerprints survive reopen.
        source = encode_sidecar_child_binding_source_payload(completion)
        with CandidateStore.open(scene.store.path) as rival:
            rows = _bindings(rival)
            assert len(rows) == 4
            assert [
                row["unit_ordinal"] for row in rows
            ] == [1, 2, 3, 4]
            for row, candidate in zip(rows, policy.candidates):
                assert row["source_payload"] == source.payload
                assert row["source_payload_sha256"] == source.sha256
                assert row["child_input_hash"] == candidate.input_hash
                assert row["child_job_snapshot"] == (
                    candidate.snapshot_payload.payload
                )
                assert row["binding_id"].startswith("v3cjb_")
            assert rival.job_repository().get(
                policy.candidates[0].child_job_id
            ) == receipt.children[0]
        assert (
            c4c2._row_count(scene.store.path, "jobs") == 5
        )  # the parent plus four children


@posix_only
def test_reconciled_source_registers_its_own_complete_batch(tmp_path):
    with _prepared(
        tmp_path, "reconciled.db", reconciled=True
    ) as (completion, parent, scene, root):
        receipt = _register(
            scene, root, completion, parent, authorization=_authorization()
        )
        assert receipt.disposition is (
            SidecarChildRegistrationDisposition.REGISTERED
        )
        assert len(receipt.rows) == 4
        for row in receipt.rows:
            assert row["accepted_external_handle"].startswith("reconciled-")


# -- 4. exact replay ---------------------------------------------------------------


@posix_only
def test_exact_replay_returns_the_original_set_with_zero_writes(tmp_path):
    with _prepared(tmp_path, "replay.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        first = _register(
            scene, root, completion, parent, authorization=_authorization()
        )
        before = _counts(scene)
        # Replay needs no current claim credentials.
        second = _register(scene, root, completion, parent)
        assert second.disposition is (
            SidecarChildRegistrationDisposition.EXACT_REPLAY
        )
        assert second.registered_at == first.registered_at
        assert second.children == first.children
        assert second.rows == first.rows
        # Even a stale authorization tuple cannot disturb the replay.
        third = _register(
            scene,
            root,
            completion,
            parent,
            authorization=_authorization(token="wrong-SENTINEL"),
        )
        assert third.registered_at == first.registered_at
        assert _counts(scene) == before


@posix_only
def test_replay_survives_parent_reclaim_terminal_and_head_advancement(tmp_path):
    with _prepared(tmp_path, "replay-advanced.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        first = _register(
            scene, root, completion, parent, authorization=_authorization()
        )
        # Parent reclaim under a new owner and attempt, a terminal
        # completion, and a sequence-5 checkpoint head all advance the
        # durable scene past the fresh-write fence.
        c4b1._reclaim(scene.store, c4b1.OWNER_B)
        head = scene.repository.get("occ-dr-1").checkpoints[-1]
        scene.repository.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=SidecarPhase.COLLECT,
                kind=SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-5",
                operation_key="fx-op-collect",
                expected_attempt_count=2,
                occurred_at=c4b1.NOW + timedelta(minutes=45),
                claim_token=c4b1.OWNER_B[1],
                predecessor_checkpoint_id=head.checkpoint_id,
                evidence=(
                    SidecarEvidenceRef(ref="evidence://fx-5", sha256="a" * 64),
                ),
            )
        )
        # Terminal completion under the reclaimed owner's credentials;
        # the fixed helper hardcodes the pre-reclaim attempt.
        scene.store.job_repository().apply_transition(
            "job-dr-1",
            c4b1.JobTransition(
                kind=c4b1.JobTransitionKind.COMPLETE,
                idempotency_key="complete-after-reclaim",
                expected_attempt_count=2,
                occurred_at=c4b1.NOW + timedelta(minutes=90),
                claim_token=c4b1.OWNER_B[1],
                output_ref="runs/run-1/outputs.json",
                output_hash="b" * 64,
            ),
        )
        replay = _register(scene, root, completion, parent)
        assert replay.disposition is (
            SidecarChildRegistrationDisposition.EXACT_REPLAY
        )
        assert replay.registered_at == first.registered_at
        assert replay.rows == first.rows
        # The original immutable snapshots are byte-identical.
        assert [row["child_job_snapshot"] for row in replay.rows] == [
            row["child_job_snapshot"] for row in first.rows
        ]


# -- 5. the frozen fresh-registration fence ----------------------------------------


@posix_only
def test_the_fresh_fence_rejects_without_writes(tmp_path):
    with _prepared(tmp_path, "fence.db") as (completion, parent, scene, root):
        cases = [
            (
                _authorization(token="wrong-" + _SENTINEL),
                _TOKEN_MISMATCH_TEXT,
            ),
            (_authorization(attempt=2), _ATTEMPT_MISMATCH_TEXT),
            (
                _authorization(occurred_at=_SCHEDULED_AT - timedelta(minutes=1)),
                _BEFORE_SCHEDULE_TEXT,
            ),
            (
                _authorization(occurred_at=_LEASE_END),
                _LEASE_EXPIRED_TEXT,
            ),
            (None, _MISSING_AUTHORIZATION_TEXT),
        ]
        for authorization, text in cases:
            before = _counts(scene)
            with pytest.raises(
                SidecarChildRegistrationStoreRejection, match=text
            ) as caught:
                _register(
                    scene, root, completion, parent, authorization=authorization
                )
            _assert_value_free(caught.value)
            assert _counts(scene) == before


@posix_only
def test_the_fence_rejects_a_terminal_parent(tmp_path):
    with _prepared(tmp_path, "fence-terminal.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        c4b1._complete_parent(scene.store)
        with pytest.raises(
            SidecarChildRegistrationStoreRejection, match=_PARENT_NOT_RUNNING_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)


@posix_only
def test_the_fence_rejects_an_advanced_checkpoint_head(tmp_path):
    with _prepared(tmp_path, "fence-head.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        head = scene.repository.get("occ-dr-1").checkpoints[-1]
        scene.repository.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-1",
                phase=SidecarPhase.COLLECT,
                kind=SidecarCheckpointKind.INTENT,
                idempotency_key="fx-k-5",
                operation_key="fx-op-collect",
                expected_attempt_count=1,
                occurred_at=_MID_LEASE + timedelta(minutes=10),
                claim_token=_PARENT_TOKEN,
                predecessor_checkpoint_id=head.checkpoint_id,
                evidence=(
                    SidecarEvidenceRef(ref="evidence://fx-5", sha256="a" * 64),
                ),
            )
        )
        with pytest.raises(
            SidecarChildRegistrationStoreRejection, match=_HEAD_NOT_SOURCE_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)


@posix_only
def test_the_fence_rejects_at_the_parent_deadline_boundary(tmp_path):
    # The harness parent's fixed one-hour lease cannot legitimately be
    # created past a close deadline, so the deadline edge — equality
    # at the deadline rejects exactly as at lease expiry — is proven
    # directly against the frozen fence over the genuine scene's
    # parent shape with one earlier deadline.
    import dataclasses

    from trader.application.sidecar_child_binding_evidence import (
        encode_sidecar_child_binding_source_payload as encode_source,
    )
    from trader.application.sidecar_child_registration import (
        _derived_unit as build_unit,
    )

    with _prepared(tmp_path, "fence-deadline.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        specs = project_sidecar_child_job_specs(completion)
        source = encode_source(completion)
        units = tuple(
            build_unit(spec, candidate, source, len(specs))
            for spec, candidate in zip(specs, policy.candidates)
        )
        checkpoints = scene.repository.get("occ-dr-1").checkpoints
        deadline = datetime(2026, 10, 5, 10, 40, tzinfo=UTC)
        fenced_parent = dataclasses.replace(parent, deadline_at=deadline)
        repository = scene.store.child_registration_repository()
        base = dict(
            occurrence_id=policy.occurrence_id,
            parent_job_id=specs[0].parent_job_identity.job_id,
            parent_job_fingerprint=specs[0].parent_job_fingerprint,
            source_checkpoint=completion.checkpoint,
            units=units,
        )
        # One minute before the deadline passes the time edges; at the
        # deadline and after it the fence rejects without writes.
        at_window = SidecarChildRegistrationBatch(
            authorization=(_PARENT_TOKEN, 1, deadline - timedelta(minutes=1)),
            **base,
        )
        repository._enforce_fresh_fence(
            at_window, (fenced_parent, base["parent_job_fingerprint"], checkpoints)
        )
        for occurred_at in (deadline, deadline + timedelta(minutes=5)):
            batch = SidecarChildRegistrationBatch(
                authorization=(_PARENT_TOKEN, 1, occurred_at), **base
            )
            with pytest.raises(
                SidecarChildRegistrationStoreRejection, match=_DEADLINE_TEXT
            ) as caught:
                repository._enforce_fresh_fence(
                    batch,
                    (fenced_parent, base["parent_job_fingerprint"], checkpoints),
                )
            _assert_value_free(caught.value)
        assert c4c2._row_count(
            scene.store.path, "daily_review_sidecar_child_job_bindings"
        ) == 0


# -- 6. injected insert/commit failures --------------------------------------------


def _rival(scene) -> CandidateStore:
    """One rival connection over the same isolated store file."""

    return CandidateStore.open(scene.store.path)


@posix_only
def test_a_mid_batch_insert_failure_rolls_back_every_row(tmp_path, monkeypatch):
    with _prepared(tmp_path, "inject-insert.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        original = SidecarChildRegistrationRepository._insert_binding_row
        calls = {"n": 0}

        def failing(self, batch, unit, binding_id, registered_at):
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("injected-" + _SENTINEL)
            return original(self, batch, unit, binding_id, registered_at)

        monkeypatch.setattr(
            SidecarChildRegistrationRepository, "_insert_binding_row", failing
        )
        with pytest.raises(
            SidecarChildRegistrationStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert _SENTINEL not in str(caught.value)
        # No observer can see a prefix: a rival connection sees the
        # untouched pre-registration state — parent only, no bindings.
        with _rival(scene) as rival:
            assert c4c2._row_count(scene.store.path, "jobs") == 1
            assert _bindings(rival) == []


@posix_only
def test_a_job_insert_failure_rolls_back_every_row(tmp_path, monkeypatch):
    with _prepared(tmp_path, "inject-job.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        original = SidecarChildRegistrationRepository._insert_job_row
        calls = {"n": 0}

        def failing(self, job):
            calls["n"] += 1
            if calls["n"] == 2:
                raise sqlite3.OperationalError("injected-" + _SENTINEL)
            return original(self, job)

        monkeypatch.setattr(
            SidecarChildRegistrationRepository, "_insert_job_row", failing
        )
        with pytest.raises(
            SidecarChildRegistrationStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert c4c2._row_count(scene.store.path, "jobs") == 1
        assert c4c2._row_count(
            scene.store.path, "daily_review_sidecar_child_job_bindings"
        ) == 0


@posix_only
def test_a_commit_failure_with_proven_rollback_is_a_non_commit_rejection(
    tmp_path, monkeypatch
):
    with _prepared(tmp_path, "inject-commit.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        def failing(self):
            raise sqlite3.OperationalError("commit-" + _SENTINEL)

        monkeypatch.setattr(SidecarChildRegistrationRepository, "_commit", failing)
        with pytest.raises(
            SidecarChildRegistrationStoreRejection, match=_INSERT_FAILED_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert _SENTINEL not in str(caught.value)
        with _rival(scene) as rival:
            assert _bindings(rival) == []
            assert c4c2._row_count(scene.store.path, "jobs") == 1


@posix_only
def test_a_lost_response_after_commit_resolves_by_exact_replay(
    tmp_path, monkeypatch
):
    with _prepared(tmp_path, "inject-lost.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        def committing(self):
            self._conn.execute("COMMIT")
            raise sqlite3.OperationalError("lost-" + _SENTINEL)

        monkeypatch.setattr(SidecarChildRegistrationRepository, "_commit", committing)
        with pytest.raises(
            SidecarChildRegistrationStoreUnknown, match=_UNKNOWN_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert _SENTINEL not in str(caught.value)
        monkeypatch.undo()
        # SQLite committed but the response was lost: the next exact
        # replay call returns the original complete batch.
        replay = _register(scene, root, completion, parent)
        assert replay.disposition is (
            SidecarChildRegistrationDisposition.EXACT_REPLAY
        )


@posix_only
def test_an_unprovable_outcome_is_resolved_only_by_strict_reread(
    tmp_path, monkeypatch
):
    with _prepared(tmp_path, "inject-unknown.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        def failing(self):
            raise sqlite3.OperationalError("commit-" + _SENTINEL)

        monkeypatch.setattr(SidecarChildRegistrationRepository, "_commit", failing)
        monkeypatch.setattr(
            SidecarChildRegistrationRepository,
            "_rollback_proven",
            lambda self, begun: False,
        )
        with pytest.raises(
            SidecarChildRegistrationStoreUnknown, match=_UNKNOWN_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        monkeypatch.undo()
        # Nothing had committed: a rival strict reread proves absence,
        # and the abandoned open transaction on the poisoned
        # connection is resolved by recovery through a fresh store.
        with _rival(scene) as rival:
            assert _bindings(rival) == []
            assert c4c2._row_count(scene.store.path, "jobs") == 1
        scene.store.close()
        with CandidateStore.open(scene.store.path) as recovered:
            policy = derive_sidecar_child_envelope_policy(completion, parent)
            receipt = register_sidecar_child_jobs(
                recovered,
                root,
                completion,
                parent,
                policy,
                authorization=_authorization(),
            )
            assert receipt.disposition is (
                SidecarChildRegistrationDisposition.REGISTERED
            )


# -- 7. persisted corruption and collisions ----------------------------------------


@posix_only
@pytest.mark.parametrize(
    "corrupt",
    ["partial-set", "divergent-sibling", "extra-row", "child-drift"],
)
def test_persisted_corruption_never_becomes_a_repair_or_replay(
    tmp_path, corrupt
):
    with _prepared(tmp_path, f"corrupt-{corrupt}.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        _register(scene, root, completion, parent, authorization=_authorization())
        conn = scene.store.conn
        if corrupt == "partial-set":
            conn.execute(
                "DELETE FROM daily_review_sidecar_child_job_bindings "
                "WHERE unit_ordinal = 4"
            )
        elif corrupt == "divergent-sibling":
            conn.execute(
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET accepted_external_handle = 'drifted-' || accepted_external_handle "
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
                f"INSERT INTO daily_review_sidecar_child_job_bindings ({columns}) "
                f"VALUES ({', '.join('?' for _ in row)})",
                tuple(row.values()),
            )
        elif corrupt == "child-drift":
            conn.execute(
                "UPDATE jobs SET attempt_count = 1 WHERE job_id = "
                "(SELECT child_job_id FROM "
                "daily_review_sidecar_child_job_bindings WHERE unit_ordinal = 3)"
            )
        # The planted corruption and every preexisting fact stay
        # byte-identical: the failed replay neither repairs, mutates,
        # nor rewrites one persisted value.
        binding_snapshot = [
            tuple(row)
            for row in scene.store.conn.execute(
                "SELECT * FROM daily_review_sidecar_child_job_bindings "
                "ORDER BY unit_ordinal"
            )
        ]
        jobs_snapshot = [
            tuple(row)
            for row in scene.store.conn.execute(
                "SELECT * FROM jobs ORDER BY job_id"
            )
        ]
        with pytest.raises(
            SidecarChildRegistrationStoreConflict, match=_REPLAY_CONFLICT_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert [
            tuple(row)
            for row in scene.store.conn.execute(
                "SELECT * FROM daily_review_sidecar_child_job_bindings "
                "ORDER BY unit_ordinal"
            )
        ] == binding_snapshot
        assert [
            tuple(row)
            for row in scene.store.conn.execute(
                "SELECT * FROM jobs ORDER BY job_id"
            )
        ] == jobs_snapshot


@posix_only
def test_a_corrupt_parent_event_chain_fails_closed(tmp_path):
    with _prepared(tmp_path, "corrupt-events.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        _register(scene, root, completion, parent, authorization=_authorization())
        scene.store.conn.execute(
            "DELETE FROM job_transition_events WHERE job_id = 'job-dr-1' "
            "AND sequence = 1"
        )
        with pytest.raises(
            SidecarChildRegistrationStoreConflict, match=_SCENE_CORRUPT_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)


@posix_only
def test_a_preexisting_identity_collision_rolls_the_batch_back(tmp_path):
    with _prepared(tmp_path, "collide.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        specs = project_sidecar_child_job_specs(completion)
        # One generic foreign job already occupies a projected child's
        # globally unique job-level idempotency key: the whole
        # attempted registration rolls back with nothing adopted.
        scene.store.job_repository().create(
            DomainJob(
                identity=JobIdentity(
                    job_id="job-foreign-1",
                    job_type="t2.research",
                    subject_type=JobSubjectType.CANDIDATE,
                    subject_id="candidate-foreign-1",
                    idempotency_key=specs[0].job_identity.idempotency_key,
                ),
                status=JobStatus.SCHEDULED,
                scheduled_at=_SCHEDULED_AT,
                deadline_at=_FAR_PARENT_DEADLINE,
                attempt_count=0,
                max_attempts=3,
                input_ref="runs/run-x/in.json",
                input_hash="a" * 64,
                created_at=c4b1.NOW,
            )
        )
        with pytest.raises(
            SidecarChildRegistrationStoreConflict, match=_COLLISION_TEXT
        ) as caught:
            _register(
                scene,
                root,
                completion,
                parent,
                authorization=_authorization(),
            )
        _assert_value_free(caught.value)
        assert c4c2._row_count(
            scene.store.path, "daily_review_sidecar_child_job_bindings"
        ) == 0
        assert c4c2._row_count(scene.store.path, "jobs") == 2  # parent + foreign
        assert (
            scene.store.job_repository().get("job-foreign-1") is not None
        )


@posix_only
@pytest.mark.parametrize(
    "invalid",
    [
        object(),
        "token-SENTINEL",
        3,
        type("Forged", (SidecarChildRegistrationAuthorization,), {}),
    ],
)
def test_invalid_authorization_rejects_before_any_filesystem_or_sql(
    tmp_path, invalid
):
    with _genuine(
        tmp_path,
        "authorization-fence.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        # A root that was never initialized: any filesystem read would
        # surface the root refusal instead of the entry's fixed text,
        # so passing it proves the credential fence ran first.
        root = tmp_path / "never-created-root"
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        before = _counts(scene)
        with pytest.raises(
            SidecarChildRegistrationRejection, match=_ENTRY_ARGUMENT_TEXT
        ) as caught:
            register_sidecar_child_jobs(
                scene.store,
                root,
                completion,
                parent,
                policy,
                authorization=invalid,
            )
        _assert_value_free(caught.value)
        assert not root.exists()
        assert _counts(scene) == before


@posix_only
def test_stale_credentials_after_a_real_reclaim_rejects_fresh_writes(tmp_path):
    with _prepared(tmp_path, "reclaim-stale.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        # The parent is genuinely reclaimed and RUNNING again under a
        # new owner, attempt, and lease; the occurrence still has no
        # binding rows.
        c4b1._reclaim(scene.store, c4b1.OWNER_B)
        after = scene.repository.get("occ-dr-1").parent_job
        assert after.status.value == "running"
        for authorization, text in (
            (
                _authorization(token=_PARENT_TOKEN, attempt=2),
                _TOKEN_MISMATCH_TEXT,
            ),
            (
                _authorization(token=c4b1.OWNER_B[1], attempt=1),
                _ATTEMPT_MISMATCH_TEXT,
            ),
        ):
            before = _counts(scene)
            with pytest.raises(
                SidecarChildRegistrationStoreRejection, match=text
            ) as caught:
                _register(
                    scene,
                    root,
                    completion,
                    parent,
                    authorization=authorization,
                )
            _assert_value_free(caught.value)
            assert _counts(scene) == before
        # The current claim's exact credentials still register the
        # complete batch after the reclaim: the fence checks the
        # current claim, never the history.
        receipt = _register(
            scene,
            root,
            completion,
            parent,
            authorization=_authorization(
                token=c4b1.OWNER_B[1],
                attempt=2,
                occurred_at=c4b1.NOW + timedelta(minutes=90),
            ),
        )
        assert receipt.disposition is (
            SidecarChildRegistrationDisposition.REGISTERED
        )


@posix_only
@pytest.mark.parametrize(
    "malformed",
    [
        "not-a-timestamp",
        "2026-10-21T03:00:00",
        "2026-10-21T03:00:00+00:00",
        "2026-10-21 03:00:00Z",
    ],
)
def test_a_noncanonical_registered_at_is_typed_corruption(tmp_path, malformed):
    with _prepared(tmp_path, "timestamp-corrupt.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        _register(
            scene, root, completion, parent, authorization=_authorization()
        )
        conn = scene.store.conn
        conn.execute(
            "UPDATE daily_review_sidecar_child_job_bindings "
            "SET registered_at = ?",
            (malformed,),
        )
        binding_snapshot = [
            tuple(row)
            for row in conn.execute(
                "SELECT * FROM daily_review_sidecar_child_job_bindings "
                "ORDER BY unit_ordinal"
            )
        ]
        with pytest.raises(
            SidecarChildRegistrationStoreConflict, match=_REPLAY_CONFLICT_TEXT
        ) as caught:
            _register(scene, root, completion, parent)
        _assert_value_free(caught.value)
        # The malformed value is preserved exactly, never normalized
        # or refreshed into a replayable spelling.
        assert [
            tuple(row)
            for row in conn.execute(
                "SELECT * FROM daily_review_sidecar_child_job_bindings "
                "ORDER BY unit_ordinal"
            )
        ] == binding_snapshot


@posix_only
def test_a_binding_id_uniqueness_collision_is_a_typed_conflict(tmp_path):
    from trader.application.sidecar_child_registration import (
        _derived_unit as build_unit,
    )

    with _prepared(tmp_path, "binding-id-collision.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        specs = project_sidecar_child_job_specs(completion)
        source = encode_sidecar_child_binding_source_payload(completion)
        unit = build_unit(specs[0], policy.candidates[0], source, len(specs))
        foreign_binding_id = _derive_binding_id(
            policy.occurrence_id,
            completion.checkpoint.checkpoint_id,
            1,
            specs[0].job_identity.job_id,
        )
        # One foreign row — planted with foreign keys off, so the
        # dangling occurrence target survives — already occupies the
        # deterministic binding id of the first unit.
        row = dict(unit.row)
        row["binding_id"] = foreign_binding_id
        row["occurrence_id"] = "occ-fx-foreign"
        row["registered_at"] = "2026-10-21T03:00:00Z"
        columns = ", ".join(row)
        plant = sqlite3.connect(str(scene.store.path), isolation_level=None)
        try:
            plant.execute("PRAGMA foreign_keys = OFF")
            plant.execute("BEGIN IMMEDIATE")
            plant.execute(
                f"INSERT INTO daily_review_sidecar_child_job_bindings "
                f"({columns}) VALUES ({', '.join('?' for _ in row)})",
                tuple(row.values()),
            )
            plant.execute("COMMIT")
        finally:
            plant.close()
        with pytest.raises(
            SidecarChildRegistrationStoreConflict, match=_COLLISION_TEXT
        ) as caught:
            _register(
                scene, root, completion, parent, authorization=_authorization()
            )
        _assert_value_free(caught.value)
        # The attempted batch rolled back completely; the foreign row
        # is preserved exactly as planted.
        with _rival(scene) as rival:
            rows = _bindings(rival)
            assert len(rows) == 1
            assert rows[0]["binding_id"] == foreign_binding_id
        assert c4c2._row_count(scene.store.path, "jobs") == 1


@posix_only
def test_receipt_rows_are_deeply_immutable(tmp_path):
    import dataclasses

    with _prepared(tmp_path, "immutable.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        receipt = _register(
            scene, root, completion, parent, authorization=_authorization()
        )
        original = dict(receipt.rows[0])
        with pytest.raises(TypeError):
            receipt.rows[0]["unit_id"] = "mutated-" + _SENTINEL
        with pytest.raises(TypeError):
            receipt.rows[0]["registered_at"] = "mutated"
        with pytest.raises(AttributeError):
            receipt.rows[0].update({})
        with pytest.raises(AttributeError):
            receipt.rows[0].pop("unit_id")
        with pytest.raises(dataclasses.FrozenInstanceError):
            receipt.registered_at = "mutated"
        # Read access still exposes the exact persisted values.
        assert dict(receipt.rows[0]) == original
        assert receipt.rows[0]["unit_id"] == original["unit_id"]


# -- 8. redaction and the fresh-process import guards ------------------------------


@posix_only
def test_reprs_and_failures_never_leak_values(tmp_path):
    with _prepared(tmp_path, "redact.db") as (
        completion,
        parent,
        scene,
        root,
    ):
        authorization = _authorization(token=_SENTINEL)
        assert repr(authorization) == (
            "<sidecar child registration authorization>"
        )
        with pytest.raises(
            SidecarChildRegistrationStoreRejection, match=_TOKEN_MISMATCH_TEXT
        ) as caught:
            _register(
                scene, root, completion, parent, authorization=authorization
            )
        assert _SENTINEL not in str(caught.value)
        assert _SENTINEL not in repr(caught.value)
        receipt = _register(
            scene,
            root,
            completion,
            parent,
            authorization=_authorization(),
        )
        assert repr(receipt) == "<sidecar child registration receipt>"
        assert _SENTINEL not in repr(receipt)


def test_package_import_never_loads_the_registration_module():
    """The application package import stays free of the authority."""

    code = (
        "import sys, trader.application, trader.persistence; "
        "assert 'trader.application.sidecar_child_registration' "
        "not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_no_runtime_surface_imports_the_registration_module():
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
            "assert 'trader.application.sidecar_child_registration' "
            "not in sys.modules"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, (surface, completed.stderr)


@windows_only
def test_windows_refuses_before_filesystem_or_sql_access(tmp_path):
    with _genuine(
        tmp_path,
        "windows.db",
        recorded_at=datetime(2026, 10, 21, 3, 0, tzinfo=UTC),
        parent_deadline=_FAR_PARENT_DEADLINE,
    ) as (completion, parent, scene):
        root = tmp_path / "windows-root"
        policy = derive_sidecar_child_envelope_policy(completion, parent)
        before = _counts(scene)
        with pytest.raises(Exception) as caught:
            register_sidecar_child_jobs(
                scene.store, root, completion, parent, policy
            )
        assert _SENTINEL not in str(caught.value)
        assert _counts(scene) == before
