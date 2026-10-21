"""Private read-only source-bound child-input publication verifier
seam (V3-04V3d4c2).

This module owns exactly one narrow read-only seam over the frozen
d4b2b2b publication protocol of
``trader.persistence.sidecar_child_input_staging_store``: the
module-private handoff
``_verify_private_sidecar_child_input_publication``, which proves —
strictly through the unchanged frozen record codecs, pinned
no-follow descriptors, and filesystem safety rules — that one exact
source/unit publication is durably committed, and nothing else. It
is the registration transaction's independent file proof: the
d4b1 content bytes alone, a ref, a hash, a prior writer's
``COMMITTED`` disposition, or a caller-supplied enum never satisfy
it. It creates, links, unlinks, writes, flushes, repairs, adopts,
and cleans nothing; it takes no lock, performs no directory
listing, touches no name beyond the exact deterministic protocol
names, executes no database, network, subprocess, environment, or
clock access, and never launches a process.

One invocation revalidates the caller's explicit initialized private
root through the unchanged d4b2b1 seam, reopens the pinned chain
from the selected root through both fixed namespace directories to
the digest-derived shard — the shard must already exist; a missing
shard is a missing publication, never created — and then proves the
complete committed record chain of that one digest by exact
deterministic name only: the ownership intent is reopened
no-follow, strict-decoded through the frozen intent codec, and
cross-checked field by field against the freshly derived
publication identity, source digest, ordinal, canonical reference,
child-input digest, and payload size; the canonical content leaf is
proven a regular private single-linked file carrying the exact
expected bytes, size, and digest at the stable identity the intent
bound — a same-byte foreign inode is a conflict, never adopted; the
commit record is strict-decoded through the frozen commit codec and
every frozen relationship is proven — the exact deterministic
publication identity, the SHA-256 of the exact on-disk intent bytes,
the source digest, the ordinal, the reference, the child-input
digest, the payload size, the intent's nonce, and the proven
target's stable file identity — and both nonce-bound protocol
temporaries are proven absent, exactly the writer's own final
committed-state proof. Any absent, partial, malformed, noncanonical,
wrong-source, wrong-unit, wrong-ref, wrong-hash, wrong-size,
foreign-identity, multi-linked, symlinked, unreadable, or drifted
aspect is the one fixed value-free conflict with every file
preserved and no registration fact derived.

On any platform that cannot provide the required descriptor
operations the d4b2b1 root verification itself fails with its one
fixed durability rejection before the first filesystem access, so a
registration can never cite an unverifiable publication on such a
platform. Failures are one typed fixed value-free rejection with
suppressed cause and context: no path, identity, publication id,
nonce, digest, handle, payload, or hostile exception text is ever
rendered. This module imports only the standard library, the
persistence error contract, and module-private helpers of the
frozen d4b2b1 root-store and d4b2b2b staging seams; it imports no
application module, no scheduler, no Agent, no Product Control, no
CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import hashlib
import os
from typing import NoReturn

from trader.persistence.errors import (
    SidecarChildInputPublicationReadRejection,
)
from trader.persistence.sidecar_child_input_content_root_store import (
    _fstat_or_none,
    _is_private_directory,
    _open_pinned_directory,
    _pinned_ordinary_directory,
    _resolve_selected_root,
    _safe_close,
    _verify_private_sidecar_child_input_content_root,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _COMMIT_NAME_SUFFIX,
    _INTENT_NAME_SUFFIX,
    _MAX_COMMIT_RECORD_BYTES,
    _MAX_INTENT_RECORD_BYTES,
    _MAX_PAYLOAD_BYTES,
    _decode_commit,
    _decode_intent,
    _load_entry,
    _open_pinned_chain,
    _private_file_facts,
)

_VERIFICATION_ARGUMENT_TEXT = (
    "the private child input publication verification requires the "
    "internally derived exact payload, digest, publication identity, "
    "source payload digest, unit ordinal, and canonical reference of one "
    "genuine source"
)

_VERIFICATION_CONFLICT_TEXT = (
    "the child input publication record chain of one unit is absent, "
    "partial, malformed, or in conflict with the durable publication "
    "protocol; nothing is adopted, repaired, or claimed and no "
    "registration fact is derived"
)

_HEX_DIGITS = frozenset("0123456789abcdef")

_MAX_BATCH_UNITS = 64

_REF_PREFIX = "v3://child-inputs/sha256:"

_PUBLICATION_ID_PREFIX = "v3cip_"


def _verify_private_sidecar_child_input_publication(
    root: object,
    payload: bytes,
    payload_sha256: str,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Prove one unit's complete committed publication chain, read-only.

    The registration transaction's independent file proof over the
    caller's revalidated initialized private root: the pinned chain is
    reopened from the just-verified root identity, the digest-derived
    shard must already exist, and the exact canonical intent, the
    single-linked canonical content leaf at the intent's stable
    identity, and the exact matching commit record — with every frozen
    source/unit/ref/digest/size/nonce/target relationship — are proven
    through the unchanged frozen codecs and pinned no-follow
    descriptors. The returned ``None`` states exactly what was proven;
    it is never a writable capability, and any drift is the one fixed
    value-free conflict.
    """

    _fence_verification_arguments(
        payload,
        payload_sha256,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )
    # The full d4b2b1 private-root revalidation runs first and refuses
    # every unsupported platform — Windows above all — with its own
    # fixed value-free durability text before any filesystem access.
    store_id, owner_uid, device, file = (
        _verify_private_sidecar_child_input_content_root(root)
    )
    resolved = _resolve_selected_root(root)
    digest = payload_sha256
    parent_fd = _open_pinned_directory(str(resolved.parent), None)
    if parent_fd is None or not _pinned_ordinary_directory(parent_fd):
        _reject(_VERIFICATION_CONFLICT_TEXT)
    root_fd: int | None = None
    child_fd: int | None = None
    sha_fd: int | None = None
    shard_fd: int | None = None
    try:
        root_fd, child_fd, sha_fd, _root_blob = _open_pinned_chain(
            parent_fd, resolved.name, (device, file, owner_uid, store_id)
        )
        # The shard is opened read-only and pinned; a missing shard is a
        # missing publication, never created or completed here.
        shard_fd = _open_pinned_directory(digest[:2], sha_fd)
        if shard_fd is None or not _is_private_directory(_fstat_or_none(shard_fd)):
            _safe_close(shard_fd)
            shard_fd = None
            _reject(_VERIFICATION_CONFLICT_TEXT)
        _verify_committed_chain(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
        )
    finally:
        _safe_close(shard_fd)
        _safe_close(sha_fd)
        _safe_close(child_fd)
        _safe_close(root_fd)
        _safe_close(parent_fd)


# -- the strict verification-argument fence ---------------------------------


def _fence_verification_arguments(
    payload: object,
    payload_sha256: object,
    publication_id: object,
    source_payload_sha256: object,
    unit_ordinal: object,
    child_input_ref: object,
) -> None:
    """Fence every seam argument as one internally derived fact.

    The exact fence of the frozen writer seam: exact built-in types,
    the frozen shapes, the digest of exactly these bytes, the canonical
    reference of exactly this digest. No caller-supplied spelling
    survives as verification authority.
    """

    if (
        type(payload) is not bytes
        or not 1 <= len(payload) <= _MAX_PAYLOAD_BYTES
        or type(payload_sha256) is not str
        or not _is_lower_hex(payload_sha256, 64, 64)
    ):
        _reject(_VERIFICATION_ARGUMENT_TEXT)
    if hashlib.sha256(payload).hexdigest() != payload_sha256:
        _reject(_VERIFICATION_ARGUMENT_TEXT)
    if (
        type(source_payload_sha256) is not str
        or not _is_lower_hex(source_payload_sha256, 64, 64)
        or type(unit_ordinal) is not int
        or not 1 <= unit_ordinal <= _MAX_BATCH_UNITS
    ):
        _reject(_VERIFICATION_ARGUMENT_TEXT)
    if (
        type(publication_id) is not str
        or not publication_id.startswith(_PUBLICATION_ID_PREFIX)
        or not _is_lower_hex(publication_id[len(_PUBLICATION_ID_PREFIX) :], 64, 64)
    ):
        _reject(_VERIFICATION_ARGUMENT_TEXT)
    if (
        type(child_input_ref) is not str
        or child_input_ref != _REF_PREFIX + payload_sha256
    ):
        _reject(_VERIFICATION_ARGUMENT_TEXT)


# -- the one committed record-chain proof ------------------------------------


def _verify_committed_chain(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Prove the exact intent/target/commit chain of one digest.

    By exact deterministic name only, never a listing: the durable
    intent is reopened no-follow, strict-decoded through the frozen
    intent codec, and cross-checked field by field against the freshly
    derived facts; the canonical content target is proven the intent's
    own staged inode — a same-byte foreign inode is a conflict — with
    the exact bytes, size, and single link; the commit record is
    strict-decoded through the frozen commit codec with every frozen
    relationship, including the exact intent hash and the proven
    target's stable identity; and both nonce-bound protocol
    temporaries are proven absent. This is exactly the writer's own
    final committed-state proof, replayed read-only.
    """

    intent_name = f".{digest}{_INTENT_NAME_SUFFIX}"
    loaded = _load_entry(shard_fd, intent_name, _MAX_INTENT_RECORD_BYTES)
    if loaded is None:
        _reject(_VERIFICATION_CONFLICT_TEXT)
    info, intent_blob = loaded
    if not _private_file_facts(info):
        _reject(_VERIFICATION_CONFLICT_TEXT)
    decoded = _decode_intent(intent_blob)
    if decoded is None:
        _reject(_VERIFICATION_CONFLICT_TEXT)
    (
        recorded_id,
        recorded_source,
        recorded_ordinal,
        recorded_ref,
        recorded_digest,
        recorded_size,
        nonce,
        staged_device,
        staged_file,
    ) = decoded
    if (
        recorded_id != publication_id
        or recorded_source != source_payload_sha256
        or recorded_ordinal != unit_ordinal
        or recorded_ref != child_input_ref
        or recorded_digest != digest
        or recorded_size != len(payload)
    ):
        _reject(_VERIFICATION_CONFLICT_TEXT)
    staged_identity = (int(staged_device, 16), int(staged_file, 16))

    target_name = f"{digest}.json"
    target = _load_entry(shard_fd, target_name, _MAX_PAYLOAD_BYTES)
    if target is None:
        _reject(_VERIFICATION_CONFLICT_TEXT)
    tinfo, actual = target
    if (
        not _private_file_facts(tinfo)
        or tinfo.st_nlink != 1
        or tinfo.st_size != len(payload)
        or actual != payload
        or (tinfo.st_dev, tinfo.st_ino) != staged_identity
    ):
        # A target that is not the intent's staged inode is foreign,
        # matching bytes included: never adopted as committed.
        _reject(_VERIFICATION_CONFLICT_TEXT)
    target_identity = (tinfo.st_dev, tinfo.st_ino)

    commit_name = f".{digest}{_COMMIT_NAME_SUFFIX}"
    commit = _load_entry(shard_fd, commit_name, _MAX_COMMIT_RECORD_BYTES)
    if commit is None:
        _reject(_VERIFICATION_CONFLICT_TEXT)
    cinfo, commit_blob = commit
    if not _private_file_facts(cinfo) or cinfo.st_nlink != 1:
        _reject(_VERIFICATION_CONFLICT_TEXT)
    decoded_commit = _decode_commit(commit_blob)
    if decoded_commit is None:
        _reject(_VERIFICATION_CONFLICT_TEXT)
    (
        commit_id,
        commit_intent_sha,
        commit_source,
        commit_ordinal,
        commit_ref,
        commit_digest,
        commit_size,
        commit_nonce,
        commit_device,
        commit_file,
    ) = decoded_commit
    if (
        commit_id != publication_id
        or commit_intent_sha != hashlib.sha256(intent_blob).hexdigest()
        or commit_source != source_payload_sha256
        or commit_ordinal != unit_ordinal
        or commit_ref != child_input_ref
        or commit_digest != digest
        or commit_size != len(payload)
        or commit_nonce != nonce
        or (commit_device, commit_file)
        != (format(target_identity[0], "x"), format(target_identity[1], "x"))
    ):
        _reject(_VERIFICATION_CONFLICT_TEXT)

    _require_name_absent(shard_fd, f".{digest}.{nonce}.payload.tmp")
    _require_name_absent(shard_fd, f".{digest}.{nonce}.record.tmp")


def _require_name_absent(dir_fd: int, name: str) -> None:
    """Require one exact protocol name to be absent, read-only.

    Presence is proven by no-follow stat of exactly that name — a
    symlink or any other entry kind counts as present — and any
    unstatable-but-not-absent outcome fails closed on the one fixed
    conflict rather than guessing, so an unverifiable absence can
    never become publication truth.
    """

    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        pass
    _reject(_VERIFICATION_CONFLICT_TEXT)


# -- fixed helpers -----------------------------------------------------------


def _is_lower_hex(value: object, minimum: int, maximum: int) -> bool:
    """Whether one value is exact lowercase ASCII hex of bounded length."""

    return (
        type(value) is str
        and minimum <= len(value) <= maximum
        and all(char in _HEX_DIGITS for char in value)
    )


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe verification rejection."""

    raise SidecarChildInputPublicationReadRejection(message) from None
