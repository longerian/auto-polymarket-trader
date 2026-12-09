"""V3-09A2: two-fact write-once decision evidence store tests.

Frozen synthetic ``tmp_path`` coverage of the reviewed protocol: exact
submit/read roundtrip of the 09A1 canonical payload; idempotent
terminal retries; partial identities (either fact family lost, emptied,
or alone) failing closed forever on read, readiness, and resubmit;
poison-by-claim-rename conflicts that survive the loss of any single
subtree; never copying unverified or damaged bytes anywhere; the
blocking per-root writer lock across threads and processes; staged
fault injection; symlink/junction redirection rejection; strict
trust-boundary decode; and replay readiness assessed only from
verified persisted records. Every literal is fixed and synthetic; no
DB, network, producer, replay execution, or production data
participates.
"""

import ast
import base64
import dataclasses
import errno
import hashlib
import itertools
import json
import os
import shutil
import subprocess
import sys
import textwrap
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import trader.decision_evidence_store as store_module
from trader.agents.contracts import ArtifactRef
from trader.decision_evidence import (
    DECISION_EVIDENCE_CONTRACT_VERSION,
    DecisionEvidenceEnvelope,
    DecisionEvidenceItem,
    DecisionEvidenceRole,
    DecisionIdentity,
    canonical_decision_evidence_payload,
    decode_decision_evidence_payload,
    seal_decision_evidence,
)
from trader.decision_evidence_store import (
    DETERMINISTIC_STRATEGY_MISSING_REQUIREMENTS,
    FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS,
    DecisionEvidenceReference,
    DecisionEvidenceStore,
    DecisionEvidenceStoreError,
    DecisionEvidenceStoreReader,
    DecisionEvidenceSubmitResult,
    EvidenceClaimMissingError,
    EvidenceConflictError,
    EvidenceRecordUnverifiableError,
    IdentityPartialError,
    IdentityQuarantinedError,
    PublishedRecordDamagedError,
    PublishedRecordMissingError,
    ReplayMode,
    ReplayReadiness,
    ReplayReadinessGrade,
    decision_identity_key,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_REVISION = "252030b31d2a56dd23d4e55a68718b5ef7749bee"
REPO_REVISION_64_HEX = "f" * 64

CONSUMED_AT = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
OBSERVED_AT = {
    DecisionEvidenceRole.CONFIGURATION: datetime(2026, 12, 9, 11, 30, tzinfo=UTC),
    DecisionEvidenceRole.PROMPT: datetime(2026, 12, 9, 11, 40, tzinfo=UTC),
    DecisionEvidenceRole.SCHEMA: datetime(2026, 12, 9, 11, 50, tzinfo=UTC),
    DecisionEvidenceRole.PRODUCER_OUTPUT: datetime(2026, 12, 9, 11, 55, tzinfo=UTC),
}
ROLE_BYTES = {
    DecisionEvidenceRole.CONFIGURATION: (
        b'{"mode":"paper","max_stake_usdc": 8,"strategy": "synthetic-09a2"}'
    ),
    DecisionEvidenceRole.PROMPT: "synthetic 09a2 prompt — frozen fixture".encode(),
    DecisionEvidenceRole.SCHEMA: b'{"type":"object","required":["label"]}',
    DecisionEvidenceRole.PRODUCER_OUTPUT: b'{"label":"a","confidence":"low"}',
}

#: Canonical (role-sorted) order, so decode(seal(x)) == x holds exactly.
ALL_ROLES = tuple(sorted(ROLE_BYTES, key=lambda role: role.value))
RESEARCH_CORE_ROLES = (
    DecisionEvidenceRole.PROMPT,
    DecisionEvidenceRole.SCHEMA,
    DecisionEvidenceRole.PRODUCER_OUTPUT,
)


def _item(
    role: DecisionEvidenceRole, content: bytes | None = None
) -> DecisionEvidenceItem:
    raw = ROLE_BYTES[role] if content is None else content
    return DecisionEvidenceItem(
        role=role,
        observed_at=OBSERVED_AT[role],
        artifact=ArtifactRef(
            ref=f"synthetic-{role.value}-1", sha256=hashlib.sha256(raw).hexdigest()
        ),
        content=raw,
    )


def _identity(**overrides: object) -> DecisionIdentity:
    fields: dict[str, object] = {
        "decision_id": "decision-synthetic-09a2-1",
        "code_revision": REPO_REVISION,
        "consumed_at": CONSUMED_AT,
    }
    fields.update(overrides)
    return DecisionIdentity(**fields)


def _sealed(
    roles: tuple[DecisionEvidenceRole, ...] | None = None,
    **identity_overrides: object,
) -> DecisionEvidenceEnvelope:
    selected = ALL_ROLES if roles is None else roles
    return seal_decision_evidence(
        _identity(**identity_overrides),
        tuple(_item(role) for role in selected),
    )


def _reference(
    envelope: DecisionEvidenceEnvelope,
    *,
    identity: DecisionIdentity | None = None,
    digest: str | None = None,
) -> DecisionEvidenceReference:
    return DecisionEvidenceReference(
        identity=identity if identity is not None else envelope.identity,
        digest=digest if digest is not None else envelope.digest,
    )


def _object_dir(root: Path, identity: DecisionIdentity) -> Path:
    return root / "objects" / decision_identity_key(identity)


def _object_path(root: Path, identity: DecisionIdentity, digest: str) -> Path:
    return _object_dir(root, identity) / digest


def _claim_dir(root: Path, identity: DecisionIdentity) -> Path:
    return root / "claims" / decision_identity_key(identity)


def _active_claim(root: Path, identity: DecisionIdentity) -> Path:
    return _claim_dir(root, identity) / "active"


def _poisoned_claim(root: Path, identity: DecisionIdentity) -> Path:
    return _claim_dir(root, identity) / "poisoned"


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _payload_document(envelope: DecisionEvidenceEnvelope) -> dict:
    return {
        "contract_version": DECISION_EVIDENCE_CONTRACT_VERSION,
        "identity": {
            "decision_id": envelope.identity.decision_id,
            "code_revision": envelope.identity.code_revision,
            "consumed_at": envelope.identity.consumed_at.isoformat(),
        },
        "evidence": [
            {
                "role": item.role.value,
                "observed_at": item.observed_at.isoformat(),
                "artifact": {
                    "ref": item.artifact.ref,
                    "sha256": item.artifact.sha256,
                },
                "content_base64": base64.b64encode(item.content).decode("ascii"),
            }
            for item in sorted(envelope.items, key=lambda item: item.role.value)
        ],
    }


def _render(document: dict, **overrides: object) -> bytes:
    kwargs: dict[str, object] = {
        "sort_keys": True,
        "separators": (",", ":"),
        "ensure_ascii": False,
    }
    kwargs.update(overrides)
    return json.dumps(document, **kwargs).encode("utf-8")  # type: ignore[arg-type]


def _render_claim(identity: DecisionIdentity, digest: str) -> bytes:
    return _render(
        {
            "digest": digest,
            "identity": {
                "decision_id": identity.decision_id,
                "code_revision": identity.code_revision,
                "consumed_at": identity.consumed_at.isoformat(),
            },
        }
    )


def _make_symlink(target: Path, link: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlink creation is unsupported here")


def _make_junction(target: Path, link: Path) -> None:
    if sys.platform != "win32":
        pytest.skip("junctions are a Windows reparse point")
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
    )
    if result.returncode != 0:
        pytest.skip("junction creation is unsupported here")


def _assert_non_replayable(
    reader: DecisionEvidenceStoreReader,
    reference: DecisionEvidenceReference,
) -> None:
    with pytest.raises(DecisionEvidenceStoreError):
        reader.read(reference)
    for mode in ReplayMode:
        assessment = reader.assess_replay_readiness(reference, mode)
        assert assessment.grade is ReplayReadinessGrade.NON_REPLAYABLE
        assert assessment.bound_facts == ()
        assert len(assessment.missing_requirements) == 1
        assert assessment.missing_requirements[0].startswith(
            "verified persisted record is required:"
        )


def _run_threads(targets: list) -> None:
    threads = [threading.Thread(target=target) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "dedicated-09a2-evidence-root"


# -- 1. roundtrip and idempotency ---------------------------------------------


def test_submit_then_read_returns_the_exact_verified_envelope(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root).submit(reference, sealed)

    key = decision_identity_key(sealed.identity)
    assert (root / "objects" / key / sealed.digest).read_bytes() == (
        canonical_decision_evidence_payload(sealed)
    )
    assert (
        hashlib.sha256(
            (root / "objects" / key / sealed.digest).read_bytes()
        ).hexdigest()
        == sealed.digest
    )
    assert (root / "claims" / key / "active").read_bytes() == _render_claim(
        sealed.identity, sealed.digest
    )
    assert (root / "writer.lock").is_file()
    read_back = DecisionEvidenceStoreReader(root).read(reference)
    assert read_back == sealed
    assert read_back.items == sealed.items
    assert read_back.digest == sealed.digest


def test_exact_nonnormalized_bytes_roundtrip_and_bind_differently(root: Path) -> None:
    spaced = b'{"b": 2, "a": 1}'
    compact = b'{"a":1,"b":2}'
    assert spaced != compact
    spaced_sealed = seal_decision_evidence(
        _identity(decision_id="spaced"),
        (_item(DecisionEvidenceRole.CONFIGURATION, spaced),),
    )
    compact_sealed = seal_decision_evidence(
        _identity(decision_id="compact"),
        (_item(DecisionEvidenceRole.CONFIGURATION, compact),),
    )
    assert spaced_sealed.digest != compact_sealed.digest

    store = DecisionEvidenceStore(root)
    store.submit(_reference(spaced_sealed), spaced_sealed)
    store.submit(_reference(compact_sealed), compact_sealed)
    reader = DecisionEvidenceStoreReader(root)
    assert reader.read(_reference(spaced_sealed)).items[0].content == spaced
    assert reader.read(_reference(compact_sealed)).items[0].content == compact


def test_resubmit_is_idempotent_and_never_rewrites(root: Path, monkeypatch) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)
    before = _snapshot(root)

    def injected(_staging_dir: Path, _data: bytes) -> Path:
        raise AssertionError("the idempotent path must never stage")

    monkeypatch.setattr(store_module, "_write_staged", injected)
    assert store.submit(reference, sealed).already_committed is True
    fresh = DecisionEvidenceStore(root)
    assert fresh.submit(reference, sealed).already_committed is True
    assert DecisionEvidenceStoreReader(root).read(reference) == sealed
    assert _snapshot(root) == before
    assert not list((root / "staging").iterdir())


# -- 2. preflight enforcement ---------------------------------------------------


def test_submit_preflight_rejects_mismatches_without_writing(root: Path) -> None:
    sealed = _sealed()
    store = DecisionEvidenceStore(root)
    with pytest.raises(DecisionEvidenceStoreError, match="does not seal"):
        store.submit(
            DecisionEvidenceReference(identity=sealed.identity, digest="0" * 64),
            sealed,
        )
    with pytest.raises(DecisionEvidenceStoreError, match="identity does not match"):
        store.submit(
            DecisionEvidenceReference(
                identity=_identity(decision_id="other"), digest=sealed.digest
            ),
            sealed,
        )
    stale = dataclasses.replace(sealed, digest="0" * 64)
    with pytest.raises(DecisionEvidenceStoreError, match="does not seal"):
        store.submit(_reference(stale), stale)
    with pytest.raises(
        DecisionEvidenceStoreError, match="reference must be a DecisionEvidence"
    ):
        store.submit((sealed.identity, sealed.digest), sealed)  # type: ignore[arg-type]
    assert not [
        path for path in root.rglob("*") if path.is_file() and path.suffix != ".lock"
    ]


def test_preflight_failure_on_a_committed_identity_poisons_nothing(
    root: Path,
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)
    before = _snapshot(root)

    with pytest.raises(DecisionEvidenceStoreError, match="does not seal"):
        store.submit(
            DecisionEvidenceReference(identity=sealed.identity, digest="0" * 64),
            sealed,
        )
    assert _poisoned_claim(root, sealed.identity).exists() is False
    assert _snapshot(root) == before


# -- 3. partial identities: either fact lost fails closed forever -----------------

#: How a committed identity's claim-side facts are lost, leaving a partial state.
PARTIAL_DAMAGE_MODES = {
    "active-claim-file": lambda root, sealed: _active_claim(
        root, sealed.identity
    ).unlink(),
    "claim-directory": lambda root, sealed: shutil.rmtree(
        _claim_dir(root, sealed.identity)
    ),
    "claims-namespace": lambda root, sealed: shutil.rmtree(root / "claims"),
}


@pytest.mark.parametrize("mode", sorted(PARTIAL_DAMAGE_MODES))
def test_a_lost_claim_fact_is_partial_and_never_recreated(
    root: Path, mode: str
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    neighbor = _sealed(decision_id="decision-synthetic-09a2-neighbor")
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)
    store.submit(_reference(neighbor), neighbor)
    PARTIAL_DAMAGE_MODES[mode](root, sealed)
    after = _snapshot(root)

    reader = DecisionEvidenceStoreReader(root)
    with pytest.raises(IdentityPartialError, match="can never be completed"):
        reader.read(reference)
    _assert_non_replayable(reader, reference)
    # The independently located objects prohibit recreating the claim: no
    # identical retry and no rival digest may ever publish here again.
    with pytest.raises(IdentityPartialError):
        store.submit(reference, sealed)
    with pytest.raises(IdentityPartialError):
        store.submit(_reference(conflicting), conflicting)
    assert _snapshot(root) == after
    if mode != "claims-namespace":
        # Identity isolation: an untouched neighbor stays fully certified.
        # (Removing the whole claims namespace takes every identity's
        # claim with it — that is the point of the mode.)
        assert reader.read(_reference(neighbor)) == neighbor
        assert (
            DecisionEvidenceStore(root)
            .submit(_reference(neighbor), neighbor)
            .already_committed
            is True
        )


#: How a committed identity's payload-side facts are lost while the claim remains.
MISSING_PAYLOAD_MODES = {
    "payload-file": lambda root, sealed: _object_path(
        root, sealed.identity, sealed.digest
    ).unlink(),
    "object-directory": lambda root, sealed: shutil.rmtree(
        _object_dir(root, sealed.identity)
    ),
    "objects-namespace": lambda root, sealed: shutil.rmtree(root / "objects"),
}


@pytest.mark.parametrize("mode", sorted(MISSING_PAYLOAD_MODES))
def test_a_lost_payload_fact_is_never_recreated_or_replaced(
    root: Path, mode: str
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)
    MISSING_PAYLOAD_MODES[mode](root, sealed)

    reader = DecisionEvidenceStoreReader(root)
    with pytest.raises(PublishedRecordMissingError, match="missing from the store"):
        reader.read(reference)
    _assert_non_replayable(reader, reference)
    # The remaining claim prohibits recreating the payload: the identical
    # retry fails closed instead of repairing.
    with pytest.raises(PublishedRecordMissingError):
        store.submit(reference, sealed)
    # A rival digest is never certified either: it only poisons the claim.
    with pytest.raises(EvidenceConflictError, match="different digest"):
        store.submit(_reference(conflicting), conflicting)
    assert _poisoned_claim(root, sealed.identity).is_file()
    for candidate in (sealed, conflicting):
        with pytest.raises(IdentityQuarantinedError):
            reader.read(_reference(candidate))


def test_empty_per_key_directories_are_partial_not_new(root: Path) -> None:
    sealed = _sealed()
    key = decision_identity_key(sealed.identity)
    store = DecisionEvidenceStore(root)
    (root / "objects" / key).mkdir(parents=True)
    with pytest.raises(IdentityPartialError, match="can never be completed"):
        store.submit(_reference(sealed), sealed)
    shutil.rmtree(root / "objects" / key)

    (root / "claims" / key).mkdir(parents=True)
    with pytest.raises(IdentityPartialError, match="can never be completed"):
        store.submit(_reference(sealed), sealed)
    with pytest.raises(IdentityPartialError):
        DecisionEvidenceStoreReader(root).read(_reference(sealed))


def test_damaged_payload_under_claim_is_never_repaired(
    root: Path,
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)
    reader = DecisionEvidenceStoreReader(root)
    object_path = _object_path(root, sealed.identity, sealed.digest)

    payload = canonical_decision_evidence_payload(sealed)
    damaged = payload[:-3]
    object_path.write_bytes(damaged)
    with pytest.raises(EvidenceRecordUnverifiableError, match="strict canonical"):
        reader.read(reference)
    with pytest.raises(
        PublishedRecordDamagedError, match="not the canonical rendering"
    ):
        store.submit(reference, sealed)
    assert object_path.read_bytes() == damaged
    assert _active_claim(root, sealed.identity).is_file()


# -- 4. conflicts: rename the required claim, keep both payloads -----------------


def test_sequential_conflict_renames_the_claim_and_keeps_both_payloads(
    root: Path,
) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    assert conflicting.identity == original.identity
    store = DecisionEvidenceStore(root)
    store.submit(_reference(original), original)
    claim_bytes = _active_claim(root, original.identity).read_bytes()

    with pytest.raises(EvidenceConflictError, match="different digest"):
        store.submit(_reference(conflicting), conflicting)

    # The canonical claim bytes are renamed, never rewritten; no active remains.
    assert _poisoned_claim(root, original.identity).read_bytes() == claim_bytes
    assert not _active_claim(root, original.identity).exists()
    entries = sorted(
        path.name for path in _object_dir(root, original.identity).iterdir()
    )
    assert entries == sorted([original.digest, conflicting.digest])
    for sealed in (original, conflicting):
        stored = _object_path(root, sealed.identity, sealed.digest).read_bytes()
        assert stored == canonical_decision_evidence_payload(sealed)
        assert decode_decision_evidence_payload(stored) == sealed

    fresh_store = DecisionEvidenceStore(root)
    fresh_reader = DecisionEvidenceStoreReader(root)
    for sealed in (original, conflicting):
        with pytest.raises(IdentityQuarantinedError, match="quarantined"):
            fresh_reader.read(_reference(sealed))
        with pytest.raises(IdentityQuarantinedError, match="quarantined"):
            fresh_store.submit(_reference(sealed), sealed)


#: Which single subtree is lost after a completed conflict, and the read failure.
POISON_LOSS_MODES = {
    "poisoned-marker": (
        lambda root, identity: _poisoned_claim(root, identity).unlink(),
        IdentityPartialError,
    ),
    "claim-directory": (
        lambda root, identity: shutil.rmtree(_claim_dir(root, identity)),
        IdentityPartialError,
    ),
    "claims-namespace": (
        lambda root, identity: shutil.rmtree(root / "claims"),
        IdentityPartialError,
    ),
    "object-directory": (
        lambda root, identity: shutil.rmtree(_object_dir(root, identity)),
        IdentityQuarantinedError,
    ),
    "objects-namespace": (
        lambda root, identity: shutil.rmtree(root / "objects"),
        IdentityQuarantinedError,
    ),
}


@pytest.mark.parametrize("mode", sorted(POISON_LOSS_MODES))
def test_poison_survives_the_loss_of_any_single_subtree(root: Path, mode: str) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    DecisionEvidenceStore(root).submit(_reference(original), original)
    with pytest.raises(EvidenceConflictError):
        DecisionEvidenceStore(root).submit(_reference(conflicting), conflicting)

    loss, expected = POISON_LOSS_MODES[mode]
    loss(root, original.identity)
    after = _snapshot(root)
    reader = DecisionEvidenceStoreReader(root)

    for sealed in (original, conflicting):
        with pytest.raises(expected):
            reader.read(_reference(sealed))
        _assert_non_replayable(reader, _reference(sealed))
        with pytest.raises(expected):
            DecisionEvidenceStore(root).submit(_reference(sealed), sealed)
    assert _snapshot(root) == after


def test_corrupted_incumbent_bytes_are_never_stored_as_verified_history(
    root: Path,
) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    store.submit(_reference(original), original)
    object_path = _object_path(root, original.identity, original.digest)
    damaged = b"damaged incumbent bytes"
    object_path.write_bytes(damaged)

    with pytest.raises(EvidenceConflictError, match="different digest"):
        store.submit(_reference(conflicting), conflicting)

    # The damaged bytes stay exactly where they were; nothing copies them
    # anywhere, and the challenger's verified bytes live under their own digest.
    assert object_path.read_bytes() == damaged
    challenger = _object_path(
        root, conflicting.identity, conflicting.digest
    ).read_bytes()
    assert challenger == canonical_decision_evidence_payload(conflicting)
    assert decode_decision_evidence_payload(challenger) == conflicting
    occurrences = [
        path
        for path in root.rglob("*")
        if path.is_file() and path.read_bytes() == damaged
    ]
    assert occurrences == [object_path]
    with pytest.raises(IdentityQuarantinedError):
        DecisionEvidenceStoreReader(root).read(_reference(original))


def test_conflict_before_the_poison_rename_promises_nothing(
    root: Path, monkeypatch
) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    store.submit(_reference(original), original)
    before = _snapshot(root)

    def broken_rename(_source: Path, _target: Path) -> None:
        raise OSError("injected filesystem failure")

    monkeypatch.setattr(store_module.os, "rename", broken_rename)
    with pytest.raises(DecisionEvidenceStoreError, match="poison transition failed"):
        store.submit(_reference(conflicting), conflicting)
    monkeypatch.undo()

    assert _snapshot(root) == before
    assert DecisionEvidenceStoreReader(root).read(_reference(original)) == original


class _WindowsLikeOSError(OSError):
    """An OSError carrying a ``winerror`` attribute on any platform."""

    def __init__(self, winerror: int) -> None:
        super().__init__(errno.EACCES, f"injected winerror {winerror}")
        self.winerror = winerror


@pytest.mark.parametrize(
    "error",
    [
        OSError("injected filesystem failure"),
        OSError(errno.EIO, "injected I/O failure"),
        OSError(errno.EACCES, "injected access failure"),
        _WindowsLikeOSError(5),  # ERROR_ACCESS_DENIED, not the sharing violation
    ],
)
def test_poison_rename_hard_errors_are_never_retried(
    root: Path, monkeypatch, error: OSError
) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    store.submit(_reference(original), original)
    before = _snapshot(root)
    calls: list[tuple[Path, Path]] = []

    def failing_rename(source: Path, target: Path) -> None:
        calls.append((source, target))
        raise error

    monkeypatch.setattr(store_module.os, "rename", failing_rename)
    with pytest.raises(DecisionEvidenceStoreError, match="poison transition failed"):
        store.submit(_reference(conflicting), conflicting)
    monkeypatch.undo()

    # Precisely one attempt: nothing but the Windows sharing violation
    # is ever retried, so the store still fails closed and promises nothing.
    assert len(calls) == 1
    assert _snapshot(root) == before
    assert DecisionEvidenceStoreReader(root).read(_reference(original)) == original


# -- 5. deterministic fault injection -------------------------------------------


def test_fault_before_any_commit_writes_no_files(root: Path, monkeypatch) -> None:
    def injected(_staging_dir: Path, _data: bytes) -> Path:
        raise DecisionEvidenceStoreError("injected before commit")

    monkeypatch.setattr(store_module, "_write_staged", injected)
    sealed = _sealed()
    store = DecisionEvidenceStore(root)
    with pytest.raises(DecisionEvidenceStoreError, match="injected before commit"):
        store.submit(_reference(sealed), sealed)
    assert not [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name != "writer.lock"
    ]
    # The identity was never reserved: a clean retry starts from scratch.
    monkeypatch.undo()
    assert store.submit(_reference(sealed), sealed).already_committed is False
    assert DecisionEvidenceStoreReader(root).read(_reference(sealed)) == sealed


def test_fault_between_object_and_claim_is_terminal_partial(
    root: Path, monkeypatch
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    original = store_module._link_no_clobber
    calls = {"count": 0}

    def fail_second_link(stage: Path, data: bytes, final: Path) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise DecisionEvidenceStoreError("injected after object commit")
        return original(stage, data, final)

    monkeypatch.setattr(store_module, "_link_no_clobber", fail_second_link)
    with pytest.raises(DecisionEvidenceStoreError, match="injected after object"):
        store.submit(reference, sealed)
    assert _object_path(root, sealed.identity, sealed.digest).is_file()
    assert not _active_claim(root, sealed.identity).exists()

    reader = DecisionEvidenceStoreReader(root)
    with pytest.raises(IdentityPartialError, match="can never be completed"):
        reader.read(reference)
    _assert_non_replayable(reader, reference)
    with pytest.raises(IdentityPartialError):
        store.submit(reference, sealed)
    with pytest.raises(IdentityPartialError):
        store.submit(_reference(conflicting), conflicting)
    assert _object_path(root, sealed.identity, sealed.digest).is_file()
    assert not _active_claim(root, sealed.identity).exists()


@pytest.mark.parametrize("fault", ["staged-write", "link"])
def test_fault_after_the_poison_rename_still_poisons(
    root: Path, monkeypatch, fault: str
) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    store.submit(_reference(original), original)

    def injected(*_args: object) -> object:
        raise DecisionEvidenceStoreError("injected diagnostic failure")

    monkeypatch.setattr(
        store_module,
        "_write_staged" if fault == "staged-write" else "_link_no_clobber",
        injected,
    )
    with pytest.raises(EvidenceConflictError, match="different digest"):
        store.submit(_reference(conflicting), conflicting)
    monkeypatch.undo()

    assert _poisoned_claim(root, original.identity).is_file()
    assert not _active_claim(root, original.identity).exists()
    assert sorted(
        path.name for path in _object_dir(root, original.identity).iterdir()
    ) == [original.digest]
    with pytest.raises(IdentityQuarantinedError):
        DecisionEvidenceStoreReader(root).read(_reference(original))


def test_staging_fsync_failure_is_a_fixed_error_that_echoes_no_paths(
    root: Path, monkeypatch
) -> None:
    sealed = _sealed()
    store = DecisionEvidenceStore(root)

    def failing_fsync(_descriptor: int) -> None:
        raise OSError(errno.EIO, "injected", str(root / "staging"))

    monkeypatch.setattr(store_module.os, "fsync", failing_fsync)
    with pytest.raises(
        DecisionEvidenceStoreError, match="^staged write failed$"
    ) as caught:
        store.submit(_reference(sealed), sealed)
    assert str(root) not in str(caught.value)
    monkeypatch.undo()

    assert not list((root / "staging").iterdir())
    assert store.submit(_reference(sealed), sealed).already_committed is False


# -- 6. concurrency: one writer lock, threads and processes ----------------------


def test_concurrent_identical_submitters_commit_exactly_once(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root)
    barrier = threading.Barrier(8)
    results: list[bool] = []
    failures: list[BaseException] = []

    def worker() -> None:
        store = DecisionEvidenceStore(root)
        barrier.wait()
        try:
            results.append(store.submit(reference, sealed).already_committed)
        except BaseException as error:  # noqa: BLE001
            failures.append(error)

    _run_threads([worker] * 8)
    assert failures == []
    assert sorted(results) == [False] + [True] * 7
    assert DecisionEvidenceStoreReader(root).read(reference) == sealed
    key = decision_identity_key(sealed.identity)
    assert [path for path in (root / "objects" / key).iterdir() if path.is_file()] == [
        root / "objects" / key / sealed.digest
    ]
    assert [path for path in (root / "claims" / key).iterdir() if path.is_file()] == [
        root / "claims" / key / "active"
    ]
    assert not list((root / "staging").iterdir())


def test_concurrent_different_submitters_poison_the_identity(root: Path) -> None:
    variants = [_sealed((role,)) for role in ALL_ROLES]
    DecisionEvidenceStore(root)
    barrier = threading.Barrier(4)
    successes: list[bool] = []
    failures: list[BaseException] = []

    def worker(index: int) -> None:
        store = DecisionEvidenceStore(root)
        sealed = variants[index]
        barrier.wait()
        try:
            store.submit(_reference(sealed), sealed)
            successes.append(True)
        except BaseException as error:  # noqa: BLE001
            failures.append(error)

    _run_threads([lambda index=index: worker(index) for index in range(4)])

    assert len(successes) == 1
    assert len(failures) == 3
    assert all(
        isinstance(error, (EvidenceConflictError, IdentityQuarantinedError))
        for error in failures
    )
    reader = DecisionEvidenceStoreReader(root)
    for sealed in variants:
        with pytest.raises(IdentityQuarantinedError):
            reader.read(_reference(sealed))
    assert _poisoned_claim(root, variants[0].identity).is_file()
    stored = {
        path.name
        for path in _object_dir(root, variants[0].identity).iterdir()
        if path.is_file()
    }
    assert len(stored) >= 2
    assert stored <= {sealed.digest for sealed in variants}


def test_readers_racing_writers_never_see_partial_positives(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root)
    barrier = threading.Barrier(6)
    observed: list = []
    failures: list[BaseException] = []

    def writer() -> None:
        store = DecisionEvidenceStore(root)
        barrier.wait()
        try:
            store.submit(reference, sealed)
        except BaseException as error:  # noqa: BLE001
            failures.append(error)

    def reader() -> None:
        handle = DecisionEvidenceStoreReader(root)
        barrier.wait()
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                observed.append(handle.read(reference))
                return
            except (EvidenceClaimMissingError, IdentityPartialError):
                time.sleep(0.01)
            except BaseException as error:  # noqa: BLE001
                failures.append(error)
                return

    _run_threads([writer, writer, reader, reader, reader, reader])
    assert failures == []
    assert len(observed) == 4
    assert all(envelope == sealed for envelope in observed)


@pytest.mark.skipif(
    sys.platform != "win32", reason="WinError 32 sharing violations are Windows-only"
)
def test_windows_reader_holding_active_is_waited_out_by_the_poison_rename(
    root: Path, monkeypatch
) -> None:
    original = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    store = DecisionEvidenceStore(root)
    store.submit(_reference(original), original)
    claim_bytes = _active_claim(root, original.identity).read_bytes()

    real_rename = store_module.os.rename
    first_sharing_violation = threading.Event()
    winerrors: list[int | None] = []

    def spying_rename(source: Path, target: Path) -> None:
        try:
            real_rename(source, target)
        except OSError as error:
            winerror = getattr(error, "winerror", None)
            winerrors.append(winerror)
            if winerror == 32:
                first_sharing_violation.set()
            raise
        winerrors.append(None)

    failures: list[BaseException] = []

    def writer() -> None:
        try:
            store.submit(_reference(conflicting), conflicting)
        except BaseException as error:  # noqa: BLE001
            failures.append(error)

    monkeypatch.setattr(store_module.os, "rename", spying_rename)
    submitter = threading.Thread(target=writer)
    # One normal short-lived reader: just an open handle on the active
    # claim, exactly as any offline verification read would hold it.
    reader_handle = open(_active_claim(root, original.identity), "rb")
    try:
        submitter.start()
        assert first_sharing_violation.wait(timeout=30.0), (
            "the poison rename never observed a real WinError 32"
        )
    finally:
        reader_handle.close()
        submitter.join(timeout=30.0)
    assert not submitter.is_alive(), "the writer never finished after the reader left"
    monkeypatch.undo()

    assert [type(error) for error in failures] == [EvidenceConflictError]
    assert winerrors[0] == 32  # the very first attempt hit the open reader
    assert winerrors[-1] is None  # the last attempt completed the rename
    assert _poisoned_claim(root, original.identity).read_bytes() == claim_bytes
    assert not _active_claim(root, original.identity).exists()
    assert sorted(
        path.name for path in _object_dir(root, original.identity).iterdir()
    ) == sorted([original.digest, conflicting.digest])

    fresh_reader = DecisionEvidenceStoreReader(root)
    for sealed in (original, conflicting):
        with pytest.raises(IdentityQuarantinedError, match="quarantined"):
            fresh_reader.read(_reference(sealed))
        _assert_non_replayable(fresh_reader, _reference(sealed))


_PROCESS_SCRIPT = textwrap.dedent(
    """
    import hashlib
    import sys
    from datetime import UTC, datetime
    from pathlib import Path

    from trader.agents.contracts import ArtifactRef
    from trader.decision_evidence import (
        DecisionEvidenceItem,
        DecisionEvidenceRole,
        DecisionIdentity,
        seal_decision_evidence,
    )
    from trader.decision_evidence_store import (
        DecisionEvidenceReference,
        DecisionEvidenceStore,
    )

    root = Path(sys.argv[1])
    content = ('{"variant":"' + sys.argv[2] + '"}').encode("ascii")
    identity = DecisionIdentity(
        decision_id="decision-synthetic-09a2-process-race",
        code_revision="252030b31d2a56dd23d4e55a68718b5ef7749bee",
        consumed_at=datetime(2026, 12, 9, 12, 0, tzinfo=UTC),
    )
    item = DecisionEvidenceItem(
        role=DecisionEvidenceRole.CONFIGURATION,
        observed_at=datetime(2026, 12, 9, 11, 0, tzinfo=UTC),
        artifact=ArtifactRef(
            ref="synthetic-configuration-process-race",
            sha256=hashlib.sha256(content).hexdigest(),
        ),
        content=content,
    )
    envelope = seal_decision_evidence(identity, (item,))
    DecisionEvidenceStore(root).submit(
        DecisionEvidenceReference(identity=identity, digest=envelope.digest),
        envelope,
    )
    """
)


def _spawn_submitters(root: Path, variants: tuple[str, ...]) -> list[int]:
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    processes = [
        subprocess.Popen(  # type: ignore[misc]
            [sys.executable, "-c", _PROCESS_SCRIPT, str(root), variant],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for variant in variants
    ]
    try:
        return [process.wait(timeout=120) for process in processes]
    finally:
        for process in processes:
            if process.poll() is None:  # pragma: no cover - defensive
                process.kill()


def test_two_processes_racing_conflicting_variants_end_poisoned(
    root: Path,
) -> None:
    DecisionEvidenceStore(root)
    assert sorted(_spawn_submitters(root, ("alpha", "beta"))) == [0, 1]

    race_identity = _identity(decision_id="decision-synthetic-09a2-process-race")
    claim_entries = sorted(
        path.name for path in _claim_dir(root, race_identity).iterdir()
    )
    assert claim_entries == ["poisoned"]
    payloads = {
        path.name: decode_decision_evidence_payload(path.read_bytes())
        for path in sorted(_object_dir(root, race_identity).iterdir())
        if path.is_file()
    }
    assert len(payloads) == 2
    for digest, envelope in payloads.items():
        assert digest == envelope.digest
        assert envelope.identity == race_identity
    with pytest.raises(IdentityQuarantinedError):
        DecisionEvidenceStoreReader(root).read(
            DecisionEvidenceReference(identity=race_identity, digest="0" * 64)
        )


def test_two_processes_racing_identical_variants_both_succeed(root: Path) -> None:
    DecisionEvidenceStore(root)
    assert _spawn_submitters(root, ("alpha", "alpha")) == [0, 0]

    race_identity = _identity(decision_id="decision-synthetic-09a2-process-race")
    assert sorted(path.name for path in _claim_dir(root, race_identity).iterdir()) == [
        "active"
    ]
    assert len(list(_object_dir(root, race_identity).iterdir())) == 1


_LOCK_HOLDER_SCRIPT = textwrap.dedent(
    """
    import os
    import sys
    import time

    if sys.platform == "win32":
        import msvcrt

        def lock(fd):
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)

        def unlock(fd):
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        def lock(fd):
            fcntl.flock(fd, fcntl.LOCK_EX)

        def unlock(fd):
            fcntl.flock(fd, fcntl.LOCK_UN)

    lock_path, ready_path, release_path = sys.argv[1:4]
    fd = os.open(lock_path, os.O_RDWR)
    lock(fd)
    with open(ready_path, "w"):
        pass
    deadline = time.monotonic() + 60.0
    while not os.path.exists(release_path) and time.monotonic() < deadline:
        time.sleep(0.05)
    unlock(fd)
    os.close(fd)
    """
)


def test_submit_blocks_until_an_external_lock_holder_releases(
    root: Path, tmp_path: Path
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    store = DecisionEvidenceStore(root)
    ready = tmp_path / "lock-ready"
    release = tmp_path / "lock-release"
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            _LOCK_HOLDER_SCRIPT,
            str(root / "writer.lock"),
            str(ready),
            str(release),
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30.0
        while not ready.exists() and time.monotonic() < deadline:
            assert holder.poll() is None, "lock holder exited early"
            time.sleep(0.05)
        outcome: list[DecisionEvidenceSubmitResult] = []
        submitter = threading.Thread(
            target=lambda: outcome.append(store.submit(reference, sealed))
        )
        submitter.start()
        time.sleep(1.0)
        assert submitter.is_alive(), "submit did not block on the writer lock"
        release.write_bytes(b"")
        submitter.join(timeout=30.0)
        assert holder.wait(timeout=30.0) == 0
    finally:
        if holder.poll() is None:  # pragma: no cover - defensive
            holder.kill()
    assert [result.already_committed for result in outcome] == [False]
    assert DecisionEvidenceStoreReader(root).read(reference) == sealed


def test_constructor_and_failed_lock_acquisition_release_their_descriptors(
    root: Path, monkeypatch
) -> None:
    sealed = _sealed()
    opened: list[int] = []
    closed: list[int] = []
    real_open = store_module._open_lock_file
    real_close = os.close

    def spying_open(path: Path) -> int:
        descriptor = real_open(path)
        opened.append(descriptor)
        return descriptor

    def spying_close(descriptor: int) -> None:
        closed.append(descriptor)
        real_close(descriptor)

    monkeypatch.setattr(store_module, "_open_lock_file", spying_open)
    monkeypatch.setattr(os, "close", spying_close)

    # Each construction prepares the lock file and releases it at once.
    DecisionEvidenceStore(root)
    store = DecisionEvidenceStore(root)
    assert len(opened) == 2
    assert opened[0] in closed and opened[1] in closed

    # A non-contention advisory-lock failure fails safely through the
    # fixed error and releases the freshly opened lock descriptor.
    def failing_lock(*_args: object) -> None:
        raise OSError(errno.EIO, "injected advisory lock failure")

    if sys.platform == "win32":
        monkeypatch.setattr(store_module.msvcrt, "locking", failing_lock)
    else:
        monkeypatch.setattr(store_module.fcntl, "flock", failing_lock)
    opened_before_submit = len(opened)
    with pytest.raises(
        DecisionEvidenceStoreError, match="writer lock could not be acquired"
    ):
        store.submit(_reference(sealed), sealed)
    assert len(opened) == opened_before_submit + 1
    assert opened[-1] in closed
    monkeypatch.undo()

    assert store.submit(_reference(sealed), sealed).already_committed is False


# -- 7. strict trust-boundary decode (09A1 adapters) ----------------------------


def test_payload_serializer_and_decoder_roundtrip_exactly() -> None:
    sealed = _sealed()
    payload = canonical_decision_evidence_payload(sealed)
    assert hashlib.sha256(payload).hexdigest() == sealed.digest
    decoded = decode_decision_evidence_payload(payload)
    assert decoded == sealed
    assert decoded.items == sealed.items
    assert decoded.digest == sealed.digest


def test_decoder_rejects_noncanonical_renderings() -> None:
    # A non-ASCII identifier makes the ensure_ascii rendering truly differ.
    sealed = _sealed(decision_id="decision-synthetic-09a2-π")
    document = _payload_document(sealed)
    canonical = _render(document)
    assert decode_decision_evidence_payload(canonical) == sealed
    reversed_document = dict(reversed(list(document.items())))
    noncanonical = {
        "pretty-printed": _render(document, indent=2),
        "unsorted-keys": _render(reversed_document, sort_keys=False),
        "unicode-escaped": _render(document, ensure_ascii=True),
        "trailing-newline": canonical + b"\n",
        "duplicate-key": canonical.replace(
            b'{"contract_version":1,', b'{"contract_version":1,"contract_version":1,'
        ),
    }
    assert noncanonical["unicode-escaped"] != canonical
    for payload in noncanonical.values():
        with pytest.raises(ValueError, match="must be the exact canonical"):
            decode_decision_evidence_payload(payload)


LATE_OBSERVED_AT = (CONSUMED_AT + timedelta(microseconds=1)).isoformat()


@pytest.mark.parametrize(
    ("target", "key", "value"),
    [
        ("evidence", "role", "hindsight"),
        ("evidence", "observed_at", LATE_OBSERVED_AT),
        ("evidence", "content_base64", "not base64 !!"),
        ("artifact", "sha256", hashlib.sha256(b"other").hexdigest()),
        ("identity", "code_revision", "z" * 40),
        ("identity", "consumed_at", "2026-12-09T20:00:00+08:00"),
        ("identity", "consumed_at", "2026-12-09T12:00:00"),
    ],
)
def test_decoder_rejects_semantic_tamper(target: str, key: str, value: str) -> None:
    sealed = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    document = _payload_document(sealed)
    entry = document["evidence"][0]
    holder = (
        document["identity"]
        if target == "identity"
        else entry["artifact"]
        if target == "artifact"
        else entry
    )
    holder[key] = value
    with pytest.raises(ValueError):
        decode_decision_evidence_payload(_render(document))


def _wrong_document_shape_payloads() -> list[bytes]:
    sealed = _sealed((DecisionEvidenceRole.CONFIGURATION,))
    document = _payload_document(sealed)
    missing_key = {k: v for k, v in document.items() if k != "identity"}
    missing_artifact_key = _payload_document(sealed)
    del missing_artifact_key["evidence"][0]["artifact"]["ref"]
    return [
        _render(missing_key),
        _render({**document, "evidence": {}}),
        _render({**document, "evidence": []}),
        _render(missing_artifact_key),
    ]


@pytest.mark.parametrize(
    "payload",
    [
        bytearray(b"{}"),
        b"not json at all",
        b"[]",
        b'{"unexpected": null}',
        b'{"contract_version":1.0}',
        b'{"contract_version":true}',
        b'{"x":' + b"[" * 50000 + b"]" * 50000 + b"}",
        *_wrong_document_shape_payloads(),
    ],
)
def test_decoder_rejects_wrong_payloads(payload: object) -> None:
    with pytest.raises(ValueError):
        decode_decision_evidence_payload(payload)  # type: ignore[arg-type]


# -- 8. out-of-band damage fails closed -----------------------------------------


def test_corrupt_claims_fail_closed(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root).submit(reference, sealed)
    claim_path = _active_claim(root, sealed.identity)
    canonical_claim = _render_claim(sealed.identity, sealed.digest)
    other = _identity(decision_id="decision-synthetic-09a2-other")
    cases = {
        b"\x00 not json": (EvidenceRecordUnverifiableError, "claim is not"),
        _render_claim(sealed.identity, "0" * 64): (
            EvidenceRecordUnverifiableError,
            "claimed digest does not match",
        ),
        b'{"digest":' + b"[" * 50000 + b"]" * 50000 + b"}": (
            EvidenceRecordUnverifiableError,
            "claim is not",
        ),
        json.dumps(json.loads(canonical_claim), indent=2).encode("utf-8"): (
            EvidenceRecordUnverifiableError,
            "canonical rendering",
        ),
        _render_claim(other, sealed.digest): (
            EvidenceRecordUnverifiableError,
            "misbound to its identity address",
        ),
    }
    for damaged, (expected, match) in cases.items():
        claim_path.write_bytes(damaged)
        with pytest.raises(expected, match=match):
            DecisionEvidenceStoreReader(root).read(reference)
    # A second marker beside the active claim is an inconsistent partial state.
    _poisoned_claim(root, sealed.identity).write_bytes(canonical_claim)
    with pytest.raises(IdentityPartialError):
        DecisionEvidenceStoreReader(root).read(reference)


def test_extra_or_nonregular_object_paths_fail_closed(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root).submit(reference, sealed)
    reader = DecisionEvidenceStoreReader(root)
    neighbor = _sealed((DecisionEvidenceRole.PROMPT,), decision_id="extra-object")
    neighbor_payload = canonical_decision_evidence_payload(neighbor)
    assert neighbor.identity != sealed.identity

    object_dir = _object_dir(root, sealed.identity)
    extra = object_dir / neighbor.digest
    extra.write_bytes(neighbor_payload)
    with pytest.raises(
        EvidenceRecordUnverifiableError, match="do not match the active claim"
    ):
        reader.read(reference)
    extra.unlink()

    object_path = _object_path(root, sealed.identity, sealed.digest)
    object_path.unlink()
    object_path.mkdir()
    with pytest.raises(EvidenceRecordUnverifiableError, match="not a regular file"):
        reader.read(reference)


def test_claim_directory_replaced_by_a_file_fails_closed(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root).submit(reference, sealed)
    reader = DecisionEvidenceStoreReader(root)

    claims_address = _claim_dir(root, sealed.identity)
    shutil.rmtree(claims_address)
    claims_address.write_bytes(b"not-a-directory")
    with pytest.raises(EvidenceRecordUnverifiableError, match="not a real directory"):
        reader.read(reference)


# -- 9. static symlink and junction redirection is rejected ----------------------


def test_staging_symlink_rejected_at_construction_without_touching_sentinel(
    root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside-staging"
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_bytes(b"untouched")
    root.mkdir(parents=True)
    _make_symlink(outside, root / "staging")

    with pytest.raises(DecisionEvidenceStoreError, match="not a real directory"):
        DecisionEvidenceStore(root)
    assert sentinel.read_bytes() == b"untouched"
    assert (root / "staging").is_symlink()


@pytest.mark.parametrize("maker", [_make_symlink, _make_junction])
def test_objects_redirect_rejects_write_and_read(
    root: Path, tmp_path: Path, maker
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)

    outside = tmp_path / "outside-objects"
    sentinel = outside / sealed.digest
    outside.mkdir(parents=True)
    sentinel.write_bytes(b"sentinel-payload")
    os.rename(root / "objects", tmp_path / "objects-real")
    maker(outside, root / "objects")

    other = _sealed((DecisionEvidenceRole.PROMPT,), decision_id="redirected")
    with pytest.raises(DecisionEvidenceStoreError, match="not a real directory"):
        store.submit(_reference(other), other)
    assert not list((root / "staging").iterdir())
    with pytest.raises(EvidenceRecordUnverifiableError, match="not a real directory"):
        DecisionEvidenceStoreReader(root).read(reference)
    assert sentinel.read_bytes() == b"sentinel-payload"


def test_claims_redirect_rejects_read_and_assessment(
    root: Path, tmp_path: Path
) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root).submit(reference, sealed)

    outside = tmp_path / "outside-claims"
    key = decision_identity_key(sealed.identity)
    sentinel = outside / key / "active"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"sentinel-claim")
    os.rename(root / "claims", tmp_path / "claims-real")
    _make_symlink(outside, root / "claims")

    reader = DecisionEvidenceStoreReader(root)
    with pytest.raises(EvidenceRecordUnverifiableError, match="not a real directory"):
        reader.read(reference)
    assessment = reader.assess_replay_readiness(
        reference, ReplayMode.DETERMINISTIC_STRATEGY
    )
    assert assessment.grade is ReplayReadinessGrade.NON_REPLAYABLE
    assert assessment.bound_facts == ()
    assert sentinel.read_bytes() == b"sentinel-claim"


@pytest.mark.parametrize("maker", [_make_symlink, _make_junction])
def test_submit_after_the_root_was_replaced_by_a_static_link_writes_nothing_outside(
    root: Path, tmp_path: Path, maker
) -> None:
    sealed = _sealed()
    store = DecisionEvidenceStore(root)  # long-lived writer, already opened

    outside = tmp_path / "outside-replaced-root"
    sentinel = outside / "sentinel"
    outside.mkdir(parents=True)
    sentinel.write_bytes(b"untouched")
    os.rename(root, tmp_path / "replaced-root-real")
    maker(outside, root)

    with pytest.raises(DecisionEvidenceStoreError, match="not a real directory"):
        store.submit(_reference(sealed), sealed)
    assert list(outside.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"untouched"


# -- 10. wrong expected lineage --------------------------------------------------


def test_wrong_expected_lineage_never_reads_or_writes(root: Path) -> None:
    sealed = _sealed()
    DecisionEvidenceStore(root).submit(_reference(sealed), sealed)
    store = DecisionEvidenceStore(root)
    reader = DecisionEvidenceStoreReader(root)
    before = _snapshot(root)

    variants = (
        _identity(decision_id="decision-synthetic-09a2-other"),
        _identity(code_revision=REPO_REVISION_64_HEX),
        _identity(consumed_at=CONSUMED_AT + timedelta(microseconds=1)),
    )
    for variant in variants:
        reference = DecisionEvidenceReference(identity=variant, digest=sealed.digest)
        with pytest.raises(EvidenceClaimMissingError, match="no published claim"):
            reader.read(reference)
        with pytest.raises(
            DecisionEvidenceStoreError, match="envelope identity does not match"
        ):
            store.submit(reference, sealed)
    with pytest.raises(
        EvidenceRecordUnverifiableError, match="claimed digest does not match"
    ):
        reader.read(_reference(sealed, digest="0" * 64))
    assert _snapshot(root) == before


# -- 11. read-only handles never create or repair ---------------------------------


def test_reader_on_missing_root_never_creates_or_falls_back(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere"
    reader = DecisionEvidenceStoreReader(missing)
    reference = _reference(_sealed())

    with pytest.raises(EvidenceClaimMissingError, match="no published claim"):
        reader.read(reference)
    _assert_non_replayable(reader, reference)
    assert not missing.exists()


def test_reads_and_failed_reads_never_mutate_the_store(root: Path) -> None:
    sealed = _sealed()
    DecisionEvidenceStore(root).submit(_reference(sealed), sealed)
    reader = DecisionEvidenceStoreReader(root)
    before = _snapshot(root)

    assert reader.read(_reference(sealed)) == sealed
    with pytest.raises(EvidenceClaimMissingError):
        reader.read(
            _reference(sealed, identity=_identity(decision_id="absent-identity"))
        )
    with pytest.raises(EvidenceRecordUnverifiableError):
        reader.read(_reference(sealed, digest="0" * 64))
    with pytest.raises(
        DecisionEvidenceStoreError, match="reference must be a DecisionEvidence"
    ):
        reader.read(sealed)  # type: ignore[arg-type]
    assert _snapshot(root) == before

    _object_path(root, sealed.identity, sealed.digest).unlink()
    damaged = _snapshot(root)
    with pytest.raises(PublishedRecordMissingError):
        reader.read(_reference(sealed))
    assert _snapshot(root) == damaged


# -- 12. replay readiness: persisted verified records only -----------------------


def test_no_public_in_memory_classifier_bypass_exists() -> None:
    assert not hasattr(store_module, "classify_replay_readiness")
    assert hasattr(DecisionEvidenceStoreReader, "assess_replay_readiness")


@pytest.mark.parametrize("size", [1, 2, 3, 4])
@pytest.mark.parametrize("mode", list(ReplayMode))
def test_readiness_thresholds_via_persisted_records(
    root: Path, size: int, mode: ReplayMode
) -> None:
    store = DecisionEvidenceStore(root)
    reader = DecisionEvidenceStoreReader(root)
    for subset in itertools.combinations(ALL_ROLES, size):
        subset_id = "-".join(role.value for role in subset)
        sealed = _sealed(subset, decision_id=f"subset-{subset_id}")
        reference = _reference(sealed)
        store.submit(reference, sealed)
        assessment = reader.assess_replay_readiness(reference, mode)
        assert assessment.mode is mode
        assert assessment.grade is not ReplayReadinessGrade.FULL
        bound = set(subset)
        expected_partial = (
            DecisionEvidenceRole.CONFIGURATION in bound
            if mode is ReplayMode.DETERMINISTIC_STRATEGY
            else set(RESEARCH_CORE_ROLES) <= bound
        )
        assert (assessment.grade is ReplayReadinessGrade.PARTIAL) is expected_partial
        if expected_partial:
            assert assessment.missing_requirements == (
                DETERMINISTIC_STRATEGY_MISSING_REQUIREMENTS
                if mode is ReplayMode.DETERMINISTIC_STRATEGY
                else FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS
            )


def test_readiness_core_facts_and_gaps_are_explicit(root: Path) -> None:
    store = DecisionEvidenceStore(root)
    reader = DecisionEvidenceStoreReader(root)
    without_configuration = _sealed(
        (DecisionEvidenceRole.PROMPT,), decision_id="no-configuration"
    )
    research = _sealed(RESEARCH_CORE_ROLES, decision_id="research-core")
    for sealed in (without_configuration, research):
        store.submit(_reference(sealed), sealed)

    non_replayable = reader.assess_replay_readiness(
        _reference(without_configuration), ReplayMode.DETERMINISTIC_STRATEGY
    )
    assert non_replayable.grade is ReplayReadinessGrade.NON_REPLAYABLE
    assert non_replayable.bound_facts == (
        "identity.code_revision",
        "identity.consumed_at",
    )
    assert non_replayable.missing_requirements == (
        "roles.configuration",
        *DETERMINISTIC_STRATEGY_MISSING_REQUIREMENTS,
    )
    research_partial = reader.assess_replay_readiness(
        _reference(research), ReplayMode.FROZEN_CONTEXT_RESEARCH
    )
    assert research_partial.grade is ReplayReadinessGrade.PARTIAL
    assert research_partial.bound_facts == (
        "identity.consumed_at",
        "roles.prompt",
        "roles.schema",
        "roles.producer_output",
    )
    assert (
        "strategy configuration when the research consumes one"
        in FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS
    )


def test_failed_verification_is_non_replayable_with_reason(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    store = DecisionEvidenceStore(root)
    store.submit(reference, sealed)
    reader = DecisionEvidenceStoreReader(root)
    check = _assert_non_replayable

    check(reader, _reference(sealed, digest="0" * 64))  # wrong expected digest
    check(reader, _reference(sealed, identity=_identity(decision_id="absent")))
    object_path = _object_path(root, sealed.identity, sealed.digest)
    payload = object_path.read_bytes()
    object_path.write_bytes(b"damaged")  # damaged payload
    check(reader, reference)
    object_path.unlink()  # missing payload
    check(reader, reference)
    object_path.write_bytes(payload)  # restore, then conflict via same identity
    conflicting = _sealed((DecisionEvidenceRole.PROMPT,))
    with pytest.raises(EvidenceConflictError):
        store.submit(_reference(conflicting), conflicting)
    check(reader, reference)


def test_producer_booleans_are_inert_through_persisted_records(root: Path) -> None:
    boastful_bytes = b'{"replay_ready":true,"grade":"FULL","non_replayable":false}'
    neutral = _sealed(
        (DecisionEvidenceRole.CONFIGURATION,), decision_id="neutral-bytes"
    )
    boastful = seal_decision_evidence(
        _identity(decision_id="boastful-bytes"),
        (_item(DecisionEvidenceRole.CONFIGURATION, boastful_bytes),),
    )
    store = DecisionEvidenceStore(root)
    reader = DecisionEvidenceStoreReader(root)
    for sealed in (neutral, boastful):
        store.submit(_reference(sealed), sealed)
    for mode in ReplayMode:
        assert reader.assess_replay_readiness(
            _reference(neutral), mode
        ) == reader.assess_replay_readiness(_reference(boastful), mode)


def test_assessment_and_reference_type_checks_raise(root: Path) -> None:
    sealed = _sealed()
    reference = _reference(sealed)
    DecisionEvidenceStore(root).submit(reference, sealed)
    reader = DecisionEvidenceStoreReader(root)

    with pytest.raises(
        DecisionEvidenceStoreError, match="mode must be a ReplayMode member"
    ):
        reader.assess_replay_readiness(reference, "deterministic_strategy")  # type: ignore[arg-type]
    with pytest.raises(
        DecisionEvidenceStoreError, match="reference must be a DecisionEvidence"
    ):
        reader.read(sealed)  # type: ignore[arg-type]


# -- 13. layout, identity key, and module boundaries ------------------------------


def test_all_paths_are_hash_derived_with_no_raw_caller_ids(root: Path) -> None:
    store = DecisionEvidenceStore(root)
    raw_id = "decision/raw?id;synthetic-09a2"
    for index, role in enumerate(ALL_ROLES[:3]):
        sealed = _sealed((role,), decision_id=f"{raw_id}-{index}")
        store.submit(_reference(sealed), sealed)

    components = {
        part for path in root.rglob("*") for part in path.relative_to(root).parts
    }
    for component in components:
        assert component in {
            "objects",
            "claims",
            "staging",
            "writer.lock",
            "active",
            "poisoned",
        } or (all(char in "0123456789abcdef" for char in component)), component


def test_identity_key_binds_every_identity_field() -> None:
    base = decision_identity_key(_identity())
    assert decision_identity_key(_identity(decision_id="other")) != base
    assert decision_identity_key(_identity(code_revision=REPO_REVISION_64_HEX)) != base
    later = _identity(consumed_at=CONSUMED_AT + timedelta(microseconds=1))
    assert decision_identity_key(later) != base
    with pytest.raises(DecisionEvidenceStoreError, match="identity must be a Decision"):
        decision_identity_key("not-an-identity")  # type: ignore[arg-type]


def test_reference_and_result_types_are_exact() -> None:
    with pytest.raises(
        DecisionEvidenceStoreError, match="identity must be a DecisionIdentity"
    ):
        DecisionEvidenceReference(identity="x", digest="0" * 64)  # type: ignore[arg-type]
    with pytest.raises(DecisionEvidenceStoreError, match="digest must be a lowercase"):
        DecisionEvidenceReference(identity=_identity(), digest="0" * 63)
    with pytest.raises(
        DecisionEvidenceStoreError, match="already_committed must be a bool"
    ):
        DecisionEvidenceSubmitResult(already_committed=1)  # type: ignore[arg-type]
    with pytest.raises(
        DecisionEvidenceStoreError, match="mode must be a ReplayMode member"
    ):
        ReplayReadiness(
            mode="deterministic_strategy",  # type: ignore[arg-type]
            grade=ReplayReadinessGrade.PARTIAL,
            bound_facts=(),
            missing_requirements=(),
        )


def test_root_is_anchored_at_construction_and_must_be_real(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    store = DecisionEvidenceStore(Path("relative-root"))
    assert store.root == tmp_path / "relative-root"
    assert DecisionEvidenceStoreReader(Path("relative-root")).root == (
        tmp_path / "relative-root"
    )

    file_root = tmp_path / "file-root"
    file_root.write_bytes(b"not a directory")
    with pytest.raises(DecisionEvidenceStoreError):
        DecisionEvidenceStore(file_root)
    with pytest.raises(DecisionEvidenceStoreError, match="real directory"):
        DecisionEvidenceStoreReader(file_root)

    target = tmp_path / "symlink-target"
    target.mkdir()
    _make_symlink(target, tmp_path / "symlink-root")
    with pytest.raises(DecisionEvidenceStoreError, match="real directory"):
        DecisionEvidenceStore(tmp_path / "symlink-root")
    with pytest.raises(DecisionEvidenceStoreError, match="real directory"):
        DecisionEvidenceStoreReader(tmp_path / "symlink-root")


STORE_ALLOWED_IMPORTS = {
    "dataclasses",
    "datetime",
    "enum",
    "errno",
    "fcntl",
    "hashlib",
    "json",
    "msvcrt",
    "os",
    "pathlib",
    "stat",
    "sys",
    "time",
    "typing",
    "uuid",
    "trader.decision_evidence",
}


def test_store_module_imports_are_stdlib_plus_09a1_only() -> None:
    module_path = REPO_ROOT / "trader" / "decision_evidence_store.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"), filename=str(module_path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add("<relative>" if node.level else (node.module or ""))
    assert {name for name in names if name not in STORE_ALLOWED_IMPORTS} == set()
    assert "trader.decision_evidence" in names
