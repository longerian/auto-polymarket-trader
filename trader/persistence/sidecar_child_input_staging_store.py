"""Private POSIX source-bound child-input staging/publication writer
seam (V3-04V3d4b2b2a/d4b2b2b).

This module owns exactly one narrow filesystem seam of the frozen
owned-staging slice
``docs/architecture/2026-10-20-v3-04v3d4b2b2a-child-input-owned-staging-plan.md``
and the durable publication slice
``docs/architecture/2026-10-20-v3-04v3d4b2b2b-child-input-durable-publication-plan.md``
over the binding d4b2b1 publication protocol
``docs/architecture/2026-10-19-v3-04v3d4b2b1-private-child-input-root-foundation.md``
including its 2026-10-20 bounded-shard-name clarification. It hosts
exactly two module-private handoffs. The d4b2b2a handoff
``_stage_private_sidecar_child_input_content`` keeps its frozen
ceiling unchanged: it stages the exact d3b bytes of one genuine
source/unit beneath one revalidated private root, durably publishes
the exact versioned ownership intent with no-replace semantics, and
nothing else — its one normal outcome is ``None`` to the application
entry, which maps it to the fixed value-only
``OWNED_NOT_PUBLISHED`` disposition, it never creates or links the
canonical content leaf ``<digest>.json``, never creates or reads a
commit record, and never claims a committed publication. The
d4b2b2b handoff ``_publish_private_sidecar_child_input_content`` is
the one complete writer/replay path over the same seam: it requires
a valid durable matching intent and its nonce-bound staged payload,
publishes the canonical content leaf only by atomic same-directory
no-replace hard link from that exact staged inode, removes only the
verified staging link, writes and durably publishes the exact
matching commit record through the already validated intent nonce,
and returns ``None`` — the sole ``COMMITTED`` disposition — only
after the complete exact-byte, identity, source, record-chain,
single-link, and directory-durability verification, replay included.
No other surface of this seam can produce a committed publication
fact, and the staged-intent state alone never becomes one.

Every call independently revalidates the initialized private root
through the unchanged d4b2b1 seam — the typed d4b2b1 root-store
rejections (a refused root, an uninitialized root, a permanently
incomplete initialization, a pending namespace, or a root conflict)
propagate with their fixed value-free texts — and then re-opens and
re-proves the root record, both fixed namespace directories, and the
digest-derived shard through its own pinned no-follow descriptors,
identity-checking every level against the verified root record. The
shard is created exclusively at mode ``0700`` only when absent, its
parent directory flushed before any protocol file; a copied root
identity value is not a capability.

The staged payload is written to one exclusively created nonce-named
``.<digest>.<nonce>.payload.tmp`` at mode ``0600`` from 128 OS-CSPRNG
bits minted only after genuine-source validation in the caller and
only before the first protocol-file creation, flushed, reopened
no-follow, and proven exact by bytes, size, SHA-256, and stable
device/inode identity. The intent record —
``.<digest>.publication-intent.v1.json`` — is canonical JSON of the
frozen key set carrying the deterministic ``v3cip_`` publication
identity (SHA-256 over the canonical UTF-8 JSON array of the frozen
ordered tuple: the identity domain marker, the complete d3b
source-payload digest, the exact unit ordinal, and the exact
child-input digest), written to one
exclusively created nonce-named record temporary, flushed and
reverified, then published by atomic same-directory no-replace hard
link, the record temporary unlinked only after it is proven the same
exact linked inode and record, and the shard directory fsynced. No
``rename``, replace, overwrite, check-then-create, copy fallback,
globbing, cleanup sweep, repair, quarantine, or adoption of an
unowned file ever runs.

Recovery is one bounded inspection and at most the next safe
staging/intent transition: exactly one single-level, name-only
observation of the pinned digest-derived shard — the Codex
clarification of 2026-10-20 recorded in the d4b2b1 ADR — classifies
observed entry names against the fixed protocol grammar, the
mechanism the frozen orphan-temporary and unknown-leaf
classifications require. The observation is capped at 4096 names by
a lazy directory iterator that stops at the cap plus the one
overflow entry — never an unbounded whole-directory materialization
— and an overflow or any observation failure is the one fixed
value-free conflict with no mutation. A fresh staging transition
additionally requires the frozen crash-boundary headroom of three
free entry slots under the cap — the payload temporary, record
temporary, and intent leaf can coexist at a crash boundary — and
refuses before any mutation when it is unavailable, so this writer
can never create a state its own next bounded recovery cannot
inspect. No leaf is ever opened, read,
unlinked, or adopted other than this digest's canonical content,
intent, and commit names (by name) and the nonce-named temporaries
of a strictly validated matching intent; grammar-valid names of
sibling digests sharing the shard are tolerated co-tenants, never
opened or read, and no second observation ever runs — after a
transition the required final state is proven through the exact
deterministic names and their file identities alone. A pre-existing
target or commit leaf of this digest, a foreign intent (any
mismatched schema, identity, source field, ordinal, reference,
digest, or size), a missing or mismatched staged payload, a bad file
identity, a hard link that is not the intent's own record temporary,
a symlink or non-regular entry, a malformed or oversized record, an
unknown leaf, or directory drift is the one fixed value-free
conflict with every file preserved. An orphan temporary without a
valid durable matching intent is the fixed ``UNOWNED_TEMP`` refusal,
preserved and never read as authority or cleaned. An exact valid
matching intent whose nonce-named staged payload proves byte, size,
digest, and identity continuity is the frozen recovery continuation:
any same-inode record temporary is unlinked, the staged file and
shard directory re-fsynced, and every fact rechecked — the
intent-link ambiguity is resolved only when the exact canonical
intent, staged inode, freshly derived source fields, and nonce
relation all validate. A no-replace link collision is the fixed
conflict with every file preserved, including this invocation's own
just-created temporaries; a later invocation ignores foreign-nonce
orphan temporaries whenever the exact matching durable intent
governs.

The d4b2b2b publication handoff runs the same one bounded
name-only observation and then drives the frozen protocol to its
complete proof: from no protocol leaf of this digest it performs the
d4b2b2a fresh staging and continues straight through content
publication, staging unlink, and commit publication; from an
observed mid-state it performs exactly the transitions the frozen
d4b2b1 crash table allows for that state — the intent-link crash
row completes the intent phase first, an intent plus its proven
staged payload performs the no-replace content link, a present
target is proven the intent's own staged inode by identity and
exact bytes with its staging hard link removed only after the
directory is re-flushed and the target re-proven single-linked, and
the commit record is written only over a proven single-link target.
The commit temporary is created exclusively under the already
validated intent nonce; a crash-row temporary at that exact
nonce-bound name is opened only after the intent governs and is
adopted only when it carries the exact complete canonical commit
bytes — a partial or mismatched temporary is preserved without
authority and conflicts. Every publication transition accounts for
the additional names it may create against the same 4096-name
observation cap from the complete observed count — the preserved
same-digest foreign-nonce temporaries are never removed and never
discounted — with the fresh path reserving its full four-name peak
and each continuation reserving the additional names of its own
crash-boundary peak, so content or commit publication is never
started without that headroom and the writer can never create a
state its own next bounded recovery cannot inspect. A commit leaf is
authority only in combination with its exact valid matching intent
and the identity-bound content: a foreign or malformed commit, a
wrong intent hash, source, unit, reference, digest, size, nonce, or
target identity, a staged temporary coexisting with a commit, a
multi-linked leaf without its protocol partner, or any drift is the
one fixed value-free conflict with every file preserved, and no
inference, adoption, cleanup, repair, or retry ever runs.

One exclusive nonblocking advisory lock over the pinned fixed
``sha256`` namespace directory — the Codex R3 amendment — is
acquired after the pinned chain opens and before the first possible
mutation (the shard's creation, the bounded observation, and every
protocol file operation), and is held through the final descriptor
revalidation; closing the pinned descriptor releases it. The lock
serializes concurrent writers sharing one two-hex shard namespace so
two near-cap digests can never both admit and jointly exceed the
observation cap; contention is the fixed value-free conflict with no
mutation, an unavailable or failed lock primitive is the fixed
durability refusal, and the kernel lock adds no protocol leaf.

On any platform that cannot provide the required POSIX descriptor
operations, the ``O_NOFOLLOW``/``O_DIRECTORY``/``O_NONBLOCK`` flags,
relative no-replace hard-link and unlink creation, the exclusive
nonblocking namespace lock, and file and directory fsync — Windows
above all — the seam fails with the one fixed durability rejection
before the first filesystem access, so no mutation is ever
attempted. Root-selection and root-verification failures keep the
d4b2b1 typed categories; every staging failure is one typed fixed
value-free rejection raised in normal flow outside every active
OS-failure handler, so neither ``__cause__`` nor ``__context__`` can
carry a raw filesystem error or its filename, and no path, identity,
nonce, digest, handle, payload, or hostile exception text is ever
exposed in a message, repr, or chained context. No retry, repair,
cleanup, or content write follows any failure.

This module imports only the standard library, the persistence error
contract, and module-private helpers of the frozen d4b2b1 private
root-store seam; it imports no application module, no scheduler, no
Agent, no Product Control, no CLI, no V2, and no trading surface, and
it performs no database, network, subprocess, environment, or clock
access of any kind — the advisory namespace lock is an in-process
kernel call and never launches or signals another process.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from typing import NoReturn

try:  # POSIX-only advisory locking; the platform gate refuses every
    # platform without it before the first filesystem access.
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - Windows and like platforms
    _fcntl = None  # type: ignore[assignment]

from trader.persistence.errors import PersistenceError
from trader.persistence.sidecar_child_input_content_root_store import (
    _BINARY,
    _CREATED,
    _EXISTS,
    _NOFOLLOW,
    _NONBLOCK,
    _PRIVATE_DIRECTORY_MODE,
    _PRIVATE_FILE_MODE,
    _RECORD_NAME,
    _ROOT_STORE_OPERATIONS,
    _STORE_FIRST_COMPONENT,
    _STORE_SECOND_COMPONENT,
    _decode_root_record,
    _exclusive_mkdir,
    _fstat_or_none,
    _is_private_directory,
    _is_reparse,
    _listed_entries,
    _marker_facts_hold,
    _open_pinned_directory,
    _pinned_ordinary_directory,
    _read_marker,
    _resolve_selected_root,
    _safe_close,
    _verify_private_sidecar_child_input_content_root,
    _write_all,
)

#: The frozen identity domain marker of the deterministic publication
#: identity; distinct from every record and root schema.
_PUBLICATION_IDENTITY_SCHEMA = "v3.sidecar-child-input-publication-identity.v1"

#: The one fixed opaque prefix of every publication identity.
_PUBLICATION_ID_PREFIX = "v3cip_"

#: The exact schema marker of the versioned ownership-intent record.
_INTENT_SCHEMA = "v3.sidecar-child-input-publication-intent.v1"

#: The one fixed identity kind binding a record to POSIX file facts.
_IDENTITY_KIND = "posix-dev-ino-v1"

#: The frozen intent-record byte ceiling, before parse and after
#: canonical encoding.
_MAX_INTENT_RECORD_BYTES = 4096

#: The frozen ceiling of the one bounded shard-name observation: a
#: lazy directory iterator reads at most this many names plus the
#: one overflow entry and stops, so classification is bounded by
#: construction and an overflow — more entries than the cap — fails
#: closed as the fixed conflict with no mutation.
_SHARD_NAME_CAP = 4096

#: The frozen fresh-staging headroom under the observation cap: the
#: payload temporary, record temporary, and intent leaf can coexist
#: at a crash boundary, so a fresh transition is admitted only when
#: the observed names leave these three slots free — otherwise the
#: writer could create a state its own next bounded recovery cannot
#: inspect, and the fixed conflict refuses before any mutation.
_STAGE_HEADROOM_NAMES = 3

#: Whether the platform provides the exclusive nonblocking advisory
#: file lock over the pinned ``sha256`` namespace directory that
#: serializes concurrent writers sharing one shard namespace — the
#: Codex R3 amendment to the d4b2b1 protocol. A platform without the
#: primitive fails closed with the fixed durability rejection before
#: the first filesystem access.
_NAMESPACE_LOCK_OPERATIONS = (
    _fcntl is not None
    and hasattr(_fcntl, "flock")
    and hasattr(_fcntl, "LOCK_EX")
    and hasattr(_fcntl, "LOCK_NB")
)

#: The unchanged d3b maximum payload size restated at this seam; the
#: application layer never imports upward, so the write ceiling is
#: frozen here independently.
_MAX_PAYLOAD_BYTES = 1_048_576

#: The frozen maximum batch cardinality restated for ordinal fencing.
_MAX_BATCH_UNITS = 64

#: The fixed canonical reference prefix of the version-1 child-input
#: content namespace, restated from d4b1 for the record cross-check.
_REF_PREFIX = "v3://child-inputs/sha256:"

#: The one fixed ownership-intent leaf name suffix.
_INTENT_NAME_SUFFIX = ".publication-intent.v1.json"

#: The exact schema marker of the versioned commit record — the one
#: record the d4b2b2b publication handoff alone writes, links, and
#: validates; the d4b2b2a staging handoff never touches it.
_COMMIT_SCHEMA = "v3.sidecar-child-input-publication-commit.v1"

#: The frozen commit-record byte ceiling, before parse and after
#: canonical encoding.
_MAX_COMMIT_RECORD_BYTES = 4096

#: The one fixed commit-record leaf name suffix — created, linked,
#: and validated only by the d4b2b2b publication handoff.
_COMMIT_NAME_SUFFIX = ".publication-commit.v1.json"

#: The most protocol names one digest may hold at any publication
#: crash boundary: the durable intent, the canonical content target,
#: the commit leaf, and the one record temporary that coexists with
#: the commit link. Every publication transition accounts for this
#: peak against the observation cap so no step the writer takes can
#: exceed what its own next bounded recovery can inspect.
_PUBLICATION_PEAK_NAMES = 4

#: The fixed payload temporary name suffix.
_PAYLOAD_TEMP_SUFFIX = ".payload.tmp"

#: The fixed record temporary name suffix.
_RECORD_TEMP_SUFFIX = ".record.tmp"

_HEX_DIGITS = frozenset("0123456789abcdef")

#: Whether this platform provides every operation the staging
#: protocol requires: the complete d4b2b1 private-root operation set
#: plus relative no-replace hard-link creation, relative unlink,
#: no-follow link semantics, and the exclusive nonblocking namespace
#: advisory lock. Every other platform — Windows above all — fails
#: closed with the fixed durability rejection before the first
#: filesystem access.
_STAGING_OPERATIONS = (
    _ROOT_STORE_OPERATIONS
    and os.link in os.supports_dir_fd
    and os.link in os.supports_follow_symlinks
    and os.unlink in os.supports_dir_fd
    and _NAMESPACE_LOCK_OPERATIONS
)

_STAGING_ARGUMENT_TEXT = (
    "the private child input staging seam requires the internally "
    "derived exact payload, digest, publication identity, source "
    "payload digest, unit ordinal, and canonical reference of one "
    "genuine source"
)

_DURABILITY_UNSUPPORTED_TEXT = (
    "the child input staging protocol requires a platform and "
    "filesystem providing exclusive no-follow creation, atomic "
    "same-directory no-replace hard links, stable file identity, "
    "exclusive advisory locking, and file and directory fsync; this "
    "platform or filesystem does not, so the operation fails closed"
)

_STAGING_CONFLICT_TEXT = (
    "the child input staging state conflicts with the publication "
    "protocol; nothing is adopted, repaired, removed, published, or "
    "claimed"
)

_UNOWNED_TEMP_TEXT = (
    "an unowned child input staging temporary is present without a "
    "valid durable matching intent; it is preserved and never "
    "adopted, read as authority, or cleaned"
)


class SidecarChildInputStagingStoreRejection(PersistenceError):
    """One typed fixed-secret-safe fail-closed staging failure.

    The fixed message text names only the failure category — a
    refused staging argument, an unsupported durability platform, a
    staging conflict, or an unowned preserved temporary. No rejected
    path, identity, publication id, nonce, digest, payload, or
    hostile exception text is ever echoed, and ``from None`` at every
    raise site suppresses exception chaining. The failure is never a
    statement about content publication: this seam stages and owns
    one payload under a durable intent and claims no content leaf,
    no commit record, and no committed result.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


def _stage_private_sidecar_child_input_content(
    root: object,
    payload: bytes,
    payload_sha256: str,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Stage one genuine unit's exact bytes and own them durably.

    One bounded invocation over the caller's revalidated private
    root: the pinned chain from the selected root through both fixed
    namespace directories to the digest-derived shard is re-proven,
    the shard listing classified against the fixed grammar, and —
    when no protocol leaf of this digest exists — the exact d3b
    bytes are staged under one fresh OS-CSPRNG nonce and the exact
    ownership intent published by no-replace hard link with the
    frozen fsync order. When an exact valid matching intent already
    governs, only the frozen recovery continuation runs. Every other
    observable state is the one fixed value-free refusal with every
    file preserved. The returned ``None`` is only the staging
    success; it is never a content publication fact.
    """

    _fence_staging_arguments(
        payload,
        payload_sha256,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )
    if not _STAGING_OPERATIONS:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    # The full d4b2b1 private-root revalidation runs first: its own
    # typed fixed value-free rejections — a refused root, an
    # uninitialized root, a permanently incomplete initialization, a
    # pending namespace, or a root conflict — propagate unchanged.
    store_id, owner_uid, device, file = (
        _verify_private_sidecar_child_input_content_root(root)
    )
    resolved = _resolve_selected_root(root)
    digest = payload_sha256
    parent_fd = _open_pinned_directory(str(resolved.parent), None)
    if parent_fd is None or not _pinned_ordinary_directory(parent_fd):
        _reject(_STAGING_CONFLICT_TEXT)
    root_fd: int | None = None
    child_fd: int | None = None
    sha_fd: int | None = None
    shard_fd: int | None = None
    try:
        root_fd, child_fd, sha_fd, root_blob = _open_pinned_chain(
            parent_fd, resolved.name, (device, file, owner_uid, store_id)
        )
        # The exclusive namespace lock is held from before the first
        # possible mutation — the shard's creation — through the final
        # descriptor revalidation, and is released only by the close
        # of the pinned ``sha256`` descriptor in the ``finally``
        # below: two concurrent writers sharing one shard namespace
        # can never both admit against the same near-cap observation.
        _lock_namespace_or_refuse(sha_fd)
        root_identity = _identity_of(root_fd)
        child_identity = _identity_of(child_fd)
        sha_identity = _identity_of(sha_fd)
        shard_fd = _ensure_shard(sha_fd, digest[:2])
        shard_identity = _identity_of(shard_fd)
        _protocol_transition(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
        )
        _chain_revalidation(
            parent_fd,
            resolved.name,
            root_fd,
            child_fd,
            sha_fd,
            shard_fd,
            root_blob,
            root_identity,
            child_identity,
            sha_identity,
            shard_identity,
        )
    finally:
        _safe_close_fd(shard_fd)
        _safe_close_fd(sha_fd)
        _safe_close_fd(child_fd)
        _safe_close_fd(root_fd)
        _safe_close(parent_fd)


def _publish_private_sidecar_child_input_content(
    root: object,
    payload: bytes,
    payload_sha256: str,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Publish one genuine unit's canonical content and commit record.

    The one d4b2b2b writer/replay handoff over the same revalidated
    private root and pinned chain as staging: the full d4b2b1 root
    revalidation, the exclusive namespace lock, the exclusive or
    revalidated shard, then one bounded name-only observation and the
    frozen publication state machine. The returned ``None`` is the
    sole committed observation — it is returned only after the
    complete exact-byte, identity, source, record-chain, single-link,
    and directory-durability verification with a fresh final shard
    fsync, on fresh publication and replay alike. Every failure is
    the one typed fixed value-free refusal with every file preserved.
    """

    _fence_staging_arguments(
        payload,
        payload_sha256,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )
    if not _STAGING_OPERATIONS:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    # The same full d4b2b1 private-root revalidation as staging: its
    # typed fixed value-free rejections propagate unchanged, and the
    # platform gate above keeps every unsupported platform — Windows
    # above all — from touching the filesystem at all.
    store_id, owner_uid, device, file = (
        _verify_private_sidecar_child_input_content_root(root)
    )
    resolved = _resolve_selected_root(root)
    digest = payload_sha256
    parent_fd = _open_pinned_directory(str(resolved.parent), None)
    if parent_fd is None or not _pinned_ordinary_directory(parent_fd):
        _reject(_STAGING_CONFLICT_TEXT)
    root_fd: int | None = None
    child_fd: int | None = None
    sha_fd: int | None = None
    shard_fd: int | None = None
    try:
        root_fd, child_fd, sha_fd, root_blob = _open_pinned_chain(
            parent_fd, resolved.name, (device, file, owner_uid, store_id)
        )
        # The same exclusive namespace lock as staging, held from the
        # first possible mutation through the final descriptor
        # revalidation and released by the pinned descriptor's close.
        _lock_namespace_or_refuse(sha_fd)
        root_identity = _identity_of(root_fd)
        child_identity = _identity_of(child_fd)
        sha_identity = _identity_of(sha_fd)
        shard_fd = _ensure_shard(sha_fd, digest[:2])
        shard_identity = _identity_of(shard_fd)
        _publication_transition(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
        )
        _chain_revalidation(
            parent_fd,
            resolved.name,
            root_fd,
            child_fd,
            sha_fd,
            shard_fd,
            root_blob,
            root_identity,
            child_identity,
            sha_identity,
            shard_identity,
        )
    finally:
        _safe_close_fd(shard_fd)
        _safe_close_fd(sha_fd)
        _safe_close_fd(child_fd)
        _safe_close_fd(root_fd)
        _safe_close(parent_fd)


# -- the strict staging-argument fence ------------------------------------


def _fence_staging_arguments(
    payload: object,
    payload_sha256: object,
    publication_id: object,
    source_payload_sha256: object,
    unit_ordinal: object,
    child_input_ref: object,
) -> None:
    """Fence every seam argument as one internally derived fact.

    Exact built-in types, the frozen shapes, the digest of exactly
    these bytes, the canonical reference of exactly this digest, and
    the recomputed deterministic publication identity: no
    caller-supplied spelling survives as protocol authority.
    """

    if (
        type(payload) is not bytes
        or not 1 <= len(payload) <= _MAX_PAYLOAD_BYTES
        or type(payload_sha256) is not str
        or not _is_lower_hex(payload_sha256, 64, 64)
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    if hashlib.sha256(payload).hexdigest() != payload_sha256:
        _reject(_STAGING_ARGUMENT_TEXT)
    if (
        type(source_payload_sha256) is not str
        or not _is_lower_hex(source_payload_sha256, 64, 64)
        or type(unit_ordinal) is not int
        or not 1 <= unit_ordinal <= _MAX_BATCH_UNITS
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    if (
        type(publication_id) is not str
        or not publication_id.startswith(_PUBLICATION_ID_PREFIX)
        or not _is_lower_hex(publication_id[len(_PUBLICATION_ID_PREFIX) :], 64, 64)
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    if (
        type(child_input_ref) is not str
        or child_input_ref != _REF_PREFIX + payload_sha256
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    if (
        _derive_publication_id(source_payload_sha256, unit_ordinal, payload_sha256)
        != publication_id
    ):
        _reject(_STAGING_ARGUMENT_TEXT)


def _derive_publication_id(
    source_payload_sha256: str, unit_ordinal: int, child_input_sha256: str
) -> str:
    """The deterministic publication identity of one source/unit.

    The frozen d4b2b1 tuple identity: SHA-256 over the canonical
    UTF-8 JSON encoding of the ordered tuple — compact separators,
    non-escaped Unicode, no NaN or infinities, never delimiter
    concatenation — of the fixed identity domain marker, the complete
    d3b source-payload digest, the exact unit ordinal, and the exact
    child-input digest, in exactly that order, prefixed by the one
    fixed opaque prefix.
    """

    if (
        type(source_payload_sha256) is not str
        or not _is_lower_hex(source_payload_sha256, 64, 64)
        or type(child_input_sha256) is not str
        or not _is_lower_hex(child_input_sha256, 64, 64)
        or type(unit_ordinal) is not int
        or not 1 <= unit_ordinal <= _MAX_BATCH_UNITS
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    identity_tuple = [
        _PUBLICATION_IDENTITY_SCHEMA,
        source_payload_sha256,
        unit_ordinal,
        child_input_sha256,
    ]
    try:
        text = json.dumps(
            identity_tuple,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except Exception:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    return _PUBLICATION_ID_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- the pinned private-root chain and the derived shard ------------------


def _open_pinned_chain(
    parent_fd: int, name: str, bound: tuple[str, str, str, str]
) -> tuple[int, int, int, bytes]:
    """Reopen and re-prove the verified root through pinned handles.

    The root directory is opened no-follow beneath the pinned parent
    and proven the exact private ``0700`` uid-owned directory bound
    to the just-verified record identity; the root record is reread
    through this seam's own descriptor, strict-decoded, and
    cross-checked field by field; both fixed namespace directories
    are opened no-follow, proven private, and their checked levels
    proven drift-free. Any drift between the verification and this
    chain — or any foreign fact — is the one fixed conflict.
    """

    device, file, owner_uid, store_id = bound
    root_fd = _open_pinned_directory(name, parent_fd)
    if root_fd is None or not _is_private_directory(_fstat_or_none(root_fd)):
        _safe_close_fd(root_fd)
        _reject(_STAGING_CONFLICT_TEXT)
    info = _fstat_or_none(root_fd)
    if (format(info.st_dev, "x"), format(info.st_ino, "x")) != (device, file):
        _reject(_STAGING_CONFLICT_TEXT)
    loaded = _read_marker(root_fd)
    if loaded is None or not _marker_facts_hold(loaded[0]):
        _reject(_STAGING_CONFLICT_TEXT)
    root_blob = loaded[1]
    decoded = _decode_root_record(root_blob)
    if decoded is None or decoded != (store_id, owner_uid, device, file):
        _reject(_STAGING_CONFLICT_TEXT)
    root_entries = _listed_entries(root_fd)
    if root_entries is None or set(root_entries) != {
        _RECORD_NAME,
        _STORE_FIRST_COMPONENT,
    }:
        _reject(_STAGING_CONFLICT_TEXT)
    child_fd = _open_pinned_directory(_STORE_FIRST_COMPONENT, root_fd)
    if child_fd is None or not _is_private_directory(_fstat_or_none(child_fd)):
        _safe_close_fd(child_fd)
        _reject(_STAGING_CONFLICT_TEXT)
    child_entries = _listed_entries(child_fd)
    if child_entries is None or set(child_entries) != {_STORE_SECOND_COMPONENT}:
        _reject(_STAGING_CONFLICT_TEXT)
    sha_fd = _open_pinned_directory(_STORE_SECOND_COMPONENT, child_fd)
    if sha_fd is None or not _is_private_directory(_fstat_or_none(sha_fd)):
        _safe_close_fd(sha_fd)
        _reject(_STAGING_CONFLICT_TEXT)
    return root_fd, child_fd, sha_fd, root_blob


def _ensure_shard(sha_fd: int, shard_name: str) -> int:
    """Create the digest-derived shard exclusively, or open it pinned.

    A missing shard is created with one exclusive ``mkdir(0700)``
    and its containing ``sha256`` directory is flushed before any
    protocol file may be created inside it. An existing shard is
    opened no-follow, proven the exact private directory, and its
    parent re-flushed — the crash-row revalidation of a shard whose
    creation may not have reached its parent's flush. Anything else
    is the fixed conflict.
    """

    outcome = _exclusive_mkdir(shard_name, _PRIVATE_DIRECTORY_MODE, sha_fd)
    if outcome is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    if outcome is _CREATED:
        _flush_or_refuse(sha_fd)
    shard_fd = _open_pinned_directory(shard_name, sha_fd)
    if shard_fd is None or not _is_private_directory(_fstat_or_none(shard_fd)):
        _safe_close_fd(shard_fd)
        _reject(_STAGING_CONFLICT_TEXT)
    if outcome is _EXISTS:
        _flush_or_refuse(sha_fd)
    return shard_fd


def _identity_of(fd: int) -> tuple[int, int]:
    """The pinned descriptor's private directory identity."""

    info = _fstat_or_none(fd)
    if not _is_private_directory(info):
        _reject(_STAGING_CONFLICT_TEXT)
    return (info.st_dev, info.st_ino)


def _lock_namespace_or_refuse(sha_fd: int) -> None:
    """Take the exclusive nonblocking namespace lock, or refuse.

    One exclusive advisory lock over the pinned fixed ``sha256``
    namespace directory — the Codex R3 amendment to the d4b2b1
    protocol — serializes every concurrent writer that shares the
    two-hex shard namespace, so two digests near the observation cap
    can never both admit and jointly strand writer-created intents.
    Contention is the one fixed value-free conflict before any
    mutation; a missing or failed lock primitive is the fixed
    durability refusal. The kernel lock adds no protocol leaf and
    lives and dies with the pinned descriptor: its close releases it,
    after the final descriptor revalidation has completed.
    """

    if not _NAMESPACE_LOCK_OPERATIONS:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    contended = False
    failed = False
    try:
        _fcntl.flock(sha_fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
    except BlockingIOError:
        contended = True
    except (OSError, ValueError):
        failed = True
    if contended:
        _reject(_STAGING_CONFLICT_TEXT)
    if failed:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)


def _flush_or_refuse(fd: int) -> None:
    """Flush one pinned descriptor or fail closed on the staging
    durability category; success is never claimed for an unflushed
    fact.

    The staging seam keeps its own flush refusal so a failed protocol
    flush surfaces as this seam's typed fixed value-free rejection —
    never as a root-store failure category — with the outcome
    normalized and the rejection raised only after the except handler
    has finished, so neither ``__cause__`` nor ``__context__`` can
    carry the raw OS error.
    """

    flushed = False
    try:
        os.fsync(fd)
        flushed = True
    except OSError:
        flushed = False
    if not flushed:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)


def _chain_revalidation(
    parent_fd: int,
    name: str,
    root_fd: int,
    child_fd: int,
    sha_fd: int,
    shard_fd: int,
    root_blob: bytes,
    root_identity: tuple[int, int],
    child_identity: tuple[int, int],
    sha_identity: tuple[int, int],
    shard_identity: tuple[int, int],
) -> None:
    """Recheck every pinned fact before staging success is returned."""

    for fd, identity in (
        (root_fd, root_identity),
        (child_fd, child_identity),
        (sha_fd, sha_identity),
        (shard_fd, shard_identity),
    ):
        info = _fstat_or_none(fd)
        if (
            not _is_private_directory(info)
            or (
                info.st_dev,
                info.st_ino,
            )
            != identity
        ):
            _reject(_STAGING_CONFLICT_TEXT)
    reopened = _open_pinned_directory(name, parent_fd)
    info = _fstat_or_none(reopened) if reopened is not None else None
    if reopened is not None:
        _safe_close(reopened)
    if not _is_private_directory(info) or (info.st_dev, info.st_ino) != (root_identity):
        _reject(_STAGING_CONFLICT_TEXT)
    loaded = _read_marker(root_fd)
    if loaded is None or loaded[1] != root_blob or not _marker_facts_hold(loaded[0]):
        _reject(_STAGING_CONFLICT_TEXT)


# -- the one bounded protocol transition ----------------------------------


def _protocol_transition(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Classify the shard once, then perform at most one transition.

    The single bounded name-only observation of the pinned shard is
    the one mechanism the frozen orphan-temporary and unknown-leaf
    classifications require; from its classification the invocation
    takes at most the next safe transition, and no second observation
    ever runs. A fresh transition is admitted only with the frozen
    crash-boundary headroom — three free entry slots under the
    observation cap — so the writer can never create a state its own
    next bounded recovery cannot inspect.
    """

    names = _bounded_shard_names(shard_fd)
    if names is None:
        _reject(_STAGING_CONFLICT_TEXT)
    state = _classify_shard(names, digest)
    if state["commit"] or state["target"]:
        _reject(_STAGING_CONFLICT_TEXT)
    if state["intent"]:
        _recover_owned_intent(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
        )
        return
    if state["temps"]:
        _reject(_UNOWNED_TEMP_TEXT)
    if len(names) + _STAGE_HEADROOM_NAMES > _SHARD_NAME_CAP:
        # The frozen fresh-staging admission: without three free
        # slots under the observation cap for the payload temporary,
        # record temporary, and intent leaf that can coexist at a
        # crash boundary, this writer could create a state its own
        # next bounded recovery cannot inspect — refuse before any
        # mutation.
        _reject(_STAGING_CONFLICT_TEXT)
    _stage_fresh(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )


def _parse_protocol_entry(name: object) -> tuple[str, str, str] | None:
    """Classify one shard entry name against the fixed grammar.

    Returns the entry kind, its digest, and its nonce (empty for the
    non-temporary kinds), or ``None`` for any foreign spelling. The
    grammar covers the protocol leaves of every digest sharing the
    shard — sibling publications are legitimate co-tenants — while
    anything else is an unknown leaf.
    """

    if type(name) is not str or not 69 <= len(name) <= 160:
        return None
    if not name.startswith("."):
        if len(name) != 69 or not name.endswith(".json"):
            return None
        return ("content", name[:64], "") if _is_hex64(name[:64]) else None
    rest = name[1:]
    if rest.endswith(_INTENT_NAME_SUFFIX):
        digest = rest[: -len(_INTENT_NAME_SUFFIX)]
        return ("intent", digest, "") if _is_hex64(digest) else None
    if rest.endswith(_COMMIT_NAME_SUFFIX):
        digest = rest[: -len(_COMMIT_NAME_SUFFIX)]
        return ("commit", digest, "") if _is_hex64(digest) else None
    if not rest.endswith(".tmp"):
        return None
    # The temporary grammar is exactly ``<digest>.<nonce>.<kind>.tmp``:
    # strip only the ``.tmp`` tail so the kind segment stays visible.
    parts = rest[: -len(".tmp")].split(".")
    if len(parts) != 3:
        return None
    digest, nonce, kind = parts
    if not _is_hex64(digest) or not _is_lower_hex(nonce, 32, 32):
        return None
    if kind == "payload":
        return ("payload-temp", digest, nonce)
    if kind == "record":
        return ("record-temp", digest, nonce)
    return None


def _bounded_shard_names(shard_fd: int) -> list[str] | None:
    """The one bounded single-level name-only observation of a shard.

    A lazy directory iterator observes entry names and stops at the
    frozen cap plus the one overflow entry — never an unbounded
    whole-directory materialization, and never one leaf opened. Any
    observation failure or overflow normalizes to ``None`` so the
    caller refuses with the fixed conflict before any mutation; the
    pinned descriptor itself stays valid and open.
    """

    names: list[str] = []
    try:
        with os.scandir(shard_fd) as iterator:
            for entry in iterator:
                names.append(entry.name)
                if len(names) > _SHARD_NAME_CAP:
                    return None
    except (OSError, ValueError):
        return None
    return names


def _classify_shard(entries: list[str], digest: str) -> dict:
    """The bounded classification of the observed shard names.

    Every observed name is parsed against the fixed protocol grammar
    — constant work per name, bounded by the observation cap — and no
    leaf is opened: grammar-valid names of other digests are
    tolerated co-tenants, any other spelling is an unknown leaf that
    can never prove writer ownership or durability and is preserved
    and refused, and only this digest's own protocol names inform the
    transition decision.
    """

    state = {"target": False, "intent": False, "commit": False, "temps": False}
    for name in entries:
        parsed = _parse_protocol_entry(name)
        if parsed is None:
            # An unknown leaf can never prove writer ownership or
            # durability; it is preserved and refused.
            _reject(_STAGING_CONFLICT_TEXT)
        kind, entry_digest, _ = parsed
        if entry_digest != digest:
            continue
        if kind == "content":
            state["target"] = True
        elif kind == "intent":
            state["intent"] = True
        elif kind == "commit":
            state["commit"] = True
        else:
            state["temps"] = True
    return state


# -- the one bounded publication transition -------------------------------


def _classify_publication_state(entries: list[str], digest: str) -> dict:
    """The bounded publication classification of the observed names.

    The same single name-only observation and fixed grammar as
    staging, refined to the publication question: which protocol
    leaves of this exact digest exist, and under which nonces its
    temporaries sit. No leaf is opened here; grammar-valid names of
    other digests remain tolerated co-tenants and any unrecognized
    name is the fixed preserved conflict. The nonce sets drive the
    frozen rule that only a strictly validated matching intent ever
    binds a temporary name: foreign-nonce temporaries are preserved
    and ignored whenever the intent governs, and an orphan temporary
    without one is the preserved ``UNOWNED_TEMP`` refusal.
    """

    state: dict = {
        "target": False,
        "intent": False,
        "commit": False,
        "payload_nonces": set(),
        "record_nonces": set(),
        "count": 0,
    }
    for name in entries:
        parsed = _parse_protocol_entry(name)
        if parsed is None:
            _reject(_STAGING_CONFLICT_TEXT)
        kind, entry_digest, nonce = parsed
        if entry_digest != digest:
            continue
        state["count"] += 1
        if kind == "content":
            state["target"] = True
        elif kind == "intent":
            state["intent"] = True
        elif kind == "commit":
            state["commit"] = True
        elif kind == "payload-temp":
            state["payload_nonces"].add(nonce)
        else:
            state["record_nonces"].add(nonce)
    return state


def _publication_transition(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Classify the shard once, then drive the publication to proof.

    The one bounded observation of this invocation feeds the frozen
    d4b2b2b state machine, and no second observation ever runs: a
    present commit replays the complete committed proof; a governing
    intent continues through the crash-table transitions its exact
    on-disk state allows; and a digest owning nothing runs the fresh
    staging phase straight through content and commit publication.
    Every adding transition is admitted only with the frozen peak
    headroom under the observation cap, refused before any mutation
    when unavailable.
    """

    names = _bounded_shard_names(shard_fd)
    if names is None:
        _reject(_STAGING_CONFLICT_TEXT)
    state = _classify_publication_state(names, digest)
    if state["commit"]:
        # A commit leaf is authority only together with its exact
        # valid matching intent and identity-bound content target.
        _replay_committed(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
            state,
        )
        return
    if not state["intent"]:
        if state["target"] or state["payload_nonces"] or state["record_nonces"]:
            if state["target"]:
                # Pre-existing content without a governing intent is
                # foreign, exact bytes included; never adopted.
                _reject(_STAGING_CONFLICT_TEXT)
            _reject(_UNOWNED_TEMP_TEXT)
        # The fresh publication peak — intent, target, commit leaf,
        # and one record temporary — must fit the observation cap
        # this writer's own next bounded recovery inspects under.
        if len(names) + _PUBLICATION_PEAK_NAMES > _SHARD_NAME_CAP:
            _reject(_STAGING_CONFLICT_TEXT)
        nonce, intent_blob, staged_identity, payload_name = _stage_fresh_owned(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
        )
        target_identity = _publish_content_leaf(
            shard_fd, digest, payload, payload_name, staged_identity
        )
        _publish_commit_record(
            shard_fd,
            digest,
            payload,
            publication_id,
            source_payload_sha256,
            unit_ordinal,
            child_input_ref,
            nonce,
            intent_blob,
            target_identity,
        )
        return
    # A durable intent governs and no commit exists: validate it
    # against the freshly derived source facts first, then refuse
    # before any mutation when the remaining transitions lack the
    # frozen headroom. The admission is computed from the complete
    # observed count — the preserved same-digest foreign-nonce
    # temporaries are never removed and are never discounted — plus
    # the additional names this exact continuation may create at its
    # crash-boundary peak: from the two governing names of an owned
    # staging or a claimed single-link target the peak of four adds
    # two, and from the three names of the linked staging row it
    # adds only the one commit-record temporary.
    nonce, intent_blob, staged_identity, intent_info = _validate_governing_intent(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )
    additional = (
        _PUBLICATION_PEAK_NAMES - 3
        if state["target"] and nonce in state["payload_nonces"]
        else _PUBLICATION_PEAK_NAMES - 2
    )
    if len(names) + additional > _SHARD_NAME_CAP:
        _reject(_STAGING_CONFLICT_TEXT)
    payload_name = f".{digest}.{nonce}{_PAYLOAD_TEMP_SUFFIX}"
    if state["target"]:
        if intent_info.st_nlink != 1:
            # The intent's own record phase is complete here; any
            # remaining link to its inode is foreign and never
            # claimed.
            _reject(_STAGING_CONFLICT_TEXT)
        target_identity = _claim_linked_target(
            shard_fd, digest, payload, staged_identity, nonce, state
        )
    else:
        if nonce not in state["payload_nonces"]:
            # An intent without its nonce-bound staged payload cannot
            # prove staging continuity and is never continued.
            _reject(_STAGING_CONFLICT_TEXT)
        if nonce in state["record_nonces"]:
            _complete_intent_record_unlink(
                shard_fd,
                digest,
                nonce,
                intent_blob,
                intent_info,
                staged_identity,
            )
        elif intent_info.st_nlink != 1:
            # No protocol second link exists, so any extra link to the
            # intent inode is foreign and the leaf is never claimed.
            _reject(_STAGING_CONFLICT_TEXT)
        _prove_staged_payload(shard_fd, payload_name, payload, staged_identity)
        target_identity = _publish_content_leaf(
            shard_fd, digest, payload, payload_name, staged_identity
        )
    _publish_commit_record(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
        nonce,
        intent_blob,
        target_identity,
    )


# -- the fresh staging path -----------------------------------------------


def _stage_fresh(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Stage the exact bytes and publish the exact intent, once."""

    nonce, intent_blob, staged_identity, payload_name = _stage_fresh_owned(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )
    _final_owned_revalidation(
        shard_fd,
        digest,
        payload,
        intent_blob,
        staged_identity,
        payload_name,
    )


def _stage_fresh_owned(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> tuple[str, bytes, tuple[int, int], str]:
    """Run the fresh staging phase; return the durable owned facts.

    The complete d4b2b2a fresh-staging sequence unchanged — exclusive
    nonce-named payload and record temporaries, the exact canonical
    intent published by same-directory no-replace hard link, the
    record temporary unlinked only after it is proven the intent's
    own inode, and the shard directory flushed — returning the nonce,
    the exact canonical intent bytes, the staged inode identity, and
    the nonce-bound staged payload name the caller needs to continue
    into content and commit publication.
    """

    nonce = secrets.token_hex(16)
    payload_name = f".{digest}.{nonce}{_PAYLOAD_TEMP_SUFFIX}"
    staged_identity = _create_exclusive_verified_file(shard_fd, payload_name, payload)
    intent_blob = _encode_intent(
        publication_id=publication_id,
        source_payload_sha256=source_payload_sha256,
        unit_ordinal=unit_ordinal,
        child_input_ref=child_input_ref,
        child_input_sha256=digest,
        payload_size=len(payload),
        nonce=nonce,
        device=format(staged_identity[0], "x"),
        file=format(staged_identity[1], "x"),
    )
    record_name = f".{digest}.{nonce}{_RECORD_TEMP_SUFFIX}"
    record_identity = _create_exclusive_verified_file(
        shard_fd, record_name, intent_blob
    )
    intent_name = f".{digest}{_INTENT_NAME_SUFFIX}"
    _link_no_replace(shard_fd, record_name, intent_name)
    linked = _load_entry(shard_fd, intent_name, _MAX_INTENT_RECORD_BYTES)
    if linked is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = linked
    if (
        blob != intent_blob
        or (info.st_dev, info.st_ino) != record_identity
        or info.st_nlink != 2
        or not _private_file_facts(info)
    ):
        # The authoritative name must be exactly the verified record
        # temporary's own inode — two links and no other — or nothing
        # is claimed.
        _reject(_STAGING_CONFLICT_TEXT)
    _unlink_or_refuse(shard_fd, record_name)
    _flush_or_refuse(shard_fd)
    return nonce, intent_blob, staged_identity, payload_name


def _create_exclusive_verified_file(
    shard_fd: int, name: str, blob: bytes
) -> tuple[int, int]:
    """Create one exclusive ``0600`` protocol file and prove it exact.

    One exclusive no-follow creation, every byte written without
    decoding or re-encoding, the file flushed, then reopened
    no-follow and proven the exact private single-linked regular
    file carrying exactly these bytes — returning its stable
    device/inode identity.
    """

    fd: int | None = None
    try:
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY | _NOFOLLOW | _NONBLOCK,
            _PRIVATE_FILE_MODE,
            dir_fd=shard_fd,
        )
    except FileExistsError:
        fd = None
        existed = True
    except (OSError, ValueError):
        fd = None
        existed = False
    else:
        existed = False
    if fd is None:
        _reject(_STAGING_CONFLICT_TEXT if existed else _DURABILITY_UNSUPPORTED_TEXT)
    durable = False
    try:
        if _write_all(fd, blob):
            try:
                os.fsync(fd)
                durable = True
            except OSError:
                durable = False
    finally:
        _safe_close(fd)
    if not durable:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    loaded = _load_entry(shard_fd, name, len(blob))
    if loaded is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    info, actual = loaded
    if (
        actual != blob
        or info.st_size != len(blob)
        or info.st_nlink != 1
        or not _private_file_facts(info)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    return (info.st_dev, info.st_ino)


def _link_no_replace(shard_fd: int, source_name: str, target_name: str) -> None:
    """One atomic same-directory no-replace hard link, or refusal.

    An existing leaf at the authoritative name is the fixed conflict
    — nothing is overwritten, replaced, or claimed, and every file
    including this invocation's own temporaries is preserved. Any
    other failure is the fixed durability refusal.
    """

    collided = False
    failed = False
    try:
        os.link(
            source_name,
            target_name,
            src_dir_fd=shard_fd,
            dst_dir_fd=shard_fd,
            follow_symlinks=False,
        )
    except FileExistsError:
        collided = True
    except (OSError, ValueError, NotImplementedError):
        failed = True
    if collided:
        _reject(_STAGING_CONFLICT_TEXT)
    if failed:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)


def _unlink_or_refuse(shard_fd: int, name: str) -> None:
    """Unlink one proven protocol temporary name; never another."""

    removed = False
    try:
        os.unlink(name, dir_fd=shard_fd)
        removed = True
    except (OSError, ValueError):
        removed = False
    if not removed:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)


# -- the bounded recovery continuation ------------------------------------


def _recover_owned_intent(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> None:
    """Prove one durable intent's continuity, then finish its phase.

    The frozen d4b2b2a recovery ceiling: the exact canonical intent,
    its nonce-named staged inode, the freshly derived source fields,
    and the nonce relation must all validate. The one allowed
    transition completes the intent publication — unlinking only a
    record temporary proven to be the intent's own second link —
    after which the staged file and shard directory are re-fsynced
    and every fact rechecked by exact name. Orphan temporaries of
    other nonces are preserved and never read as authority; a foreign
    or malformed intent, a missing or mismatched staged payload, or
    any drift is the fixed conflict. No content leaf is linked and no
    commit record exists on this path.
    """

    intent_name = f".{digest}{_INTENT_NAME_SUFFIX}"
    loaded = _load_entry(shard_fd, intent_name, _MAX_INTENT_RECORD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = loaded
    if not _private_file_facts(info):
        _reject(_STAGING_CONFLICT_TEXT)
    decoded = _decode_intent(blob)
    if decoded is None:
        _reject(_STAGING_CONFLICT_TEXT)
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
        _reject(_STAGING_CONFLICT_TEXT)
    staged_identity = (int(staged_device, 16), int(staged_file, 16))
    payload_name = f".{digest}.{nonce}{_PAYLOAD_TEMP_SUFFIX}"
    record_name = f".{digest}.{nonce}{_RECORD_TEMP_SUFFIX}"
    _prove_staged_payload(shard_fd, payload_name, payload, staged_identity)
    if _entry_present(shard_fd, record_name):
        # The intent-link-before-unlink crash row: the record
        # temporary is unlinked only because it is proven the intent
        # leaf's own exact second link.
        record = _load_entry(shard_fd, record_name, _MAX_INTENT_RECORD_BYTES)
        if record is None:
            _reject(_STAGING_CONFLICT_TEXT)
        rinfo, rblob = record
        if (
            not _private_file_facts(rinfo)
            or rblob != blob
            or (rinfo.st_dev, rinfo.st_ino) != (info.st_dev, info.st_ino)
        ):
            _reject(_STAGING_CONFLICT_TEXT)
        _unlink_or_refuse(shard_fd, record_name)
        _flush_or_refuse(shard_fd)
    elif info.st_nlink != 1:
        # No protocol second link exists, so any extra link is
        # foreign and the leaf is never claimed.
        _reject(_STAGING_CONFLICT_TEXT)
    _fsync_entry(shard_fd, payload_name, staged_identity)
    _flush_or_refuse(shard_fd)
    _final_owned_revalidation(
        shard_fd, digest, payload, blob, staged_identity, payload_name
    )


def _prove_staged_payload(
    shard_fd: int,
    payload_name: str,
    payload: bytes,
    staged_identity: tuple[int, int],
) -> None:
    """Prove the nonce-named staged payload is the intent's own file."""

    loaded = _load_entry(shard_fd, payload_name, _MAX_PAYLOAD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, actual = loaded
    if (
        not _private_file_facts(info)
        or info.st_nlink != 1
        or info.st_size != len(payload)
        or actual != payload
        or (info.st_dev, info.st_ino) != staged_identity
    ):
        _reject(_STAGING_CONFLICT_TEXT)


def _fsync_entry(shard_fd: int, name: str, identity: tuple[int, int]) -> None:
    """Re-fsync one proven staged file through a fresh no-follow handle."""

    fd: int | None = None
    try:
        fd = os.open(
            name, os.O_RDONLY | _BINARY | _NOFOLLOW | _NONBLOCK, dir_fd=shard_fd
        )
    except (OSError, ValueError):
        fd = None
    if fd is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    try:
        info = _fstat_or_none(fd)
        if (
            not _private_file_facts(info)
            or info.st_nlink != 1
            or (info.st_dev, info.st_ino) != identity
        ):
            _reject(_STAGING_CONFLICT_TEXT)
        flushed = False
        try:
            os.fsync(fd)
            flushed = True
        except OSError:
            flushed = False
        if not flushed:
            _reject(_DURABILITY_UNSUPPORTED_TEXT)
    finally:
        _safe_close(fd)


def _final_owned_revalidation(
    shard_fd: int,
    digest: str,
    payload: bytes,
    intent_blob: bytes,
    staged_identity: tuple[int, int],
    payload_name: str,
) -> None:
    """Re-prove the complete owned-staging state before success.

    The recheck is by exact deterministic name only, never a second
    listing: the durable intent is reopened no-follow and proven the
    exact single-linked canonical bytes; the nonce-bound staged
    payload is reopened and proven exact by bytes, size, and stable
    identity; and the canonical content leaf and commit record of
    this digest are proven absent by no-follow stat of exactly those
    two names. Only then is the owned-staging observation — never a
    publication fact — returned.
    """

    intent_name = f".{digest}{_INTENT_NAME_SUFFIX}"
    intent = _load_entry(shard_fd, intent_name, _MAX_INTENT_RECORD_BYTES)
    if intent is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = intent
    if blob != intent_blob or info.st_nlink != 1 or not _private_file_facts(info):
        _reject(_STAGING_CONFLICT_TEXT)
    _prove_staged_payload(shard_fd, payload_name, payload, staged_identity)
    _require_absent(shard_fd, f"{digest}.json")
    _require_absent(shard_fd, f".{digest}{_COMMIT_NAME_SUFFIX}")


# -- the durable publication transitions ----------------------------------


def _validate_governing_intent(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
) -> tuple[str, bytes, tuple[int, int], os.stat_result]:
    """Prove the durable intent governs exactly this fresh source.

    The exact canonical intent bytes are reopened no-follow,
    strict-decoded, and cross-checked field by field against the
    freshly derived publication identity, source digest, ordinal,
    canonical reference, digest, and payload size. Any drift — a
    foreign schema, identity, source field, ordinal, reference,
    digest, size, or a noncanonical byte — is the one fixed
    conflict; the caller binds the returned nonce and staged inode
    identity to every later transition.
    """

    intent_name = f".{digest}{_INTENT_NAME_SUFFIX}"
    loaded = _load_entry(shard_fd, intent_name, _MAX_INTENT_RECORD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = loaded
    if not _private_file_facts(info):
        _reject(_STAGING_CONFLICT_TEXT)
    decoded = _decode_intent(blob)
    if decoded is None:
        _reject(_STAGING_CONFLICT_TEXT)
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
        _reject(_STAGING_CONFLICT_TEXT)
    staged_identity = (int(staged_device, 16), int(staged_file, 16))
    return nonce, blob, staged_identity, info


def _complete_intent_record_unlink(
    shard_fd: int,
    digest: str,
    nonce: str,
    intent_blob: bytes,
    intent_info: os.stat_result,
    staged_identity: tuple[int, int],
) -> None:
    """Finish the intent-link crash row, then re-flush and continue.

    The one d4b2b2a continuation the publication state machine may
    still owe: the record temporary is unlinked only because it is
    proven the intent leaf's own exact second link, the intent-bound
    staged payload and the shard directory are re-fsynced, and every
    other fact is preserved untouched.
    """

    record_name = f".{digest}.{nonce}{_RECORD_TEMP_SUFFIX}"
    record = _load_entry(shard_fd, record_name, _MAX_INTENT_RECORD_BYTES)
    if record is None:
        _reject(_STAGING_CONFLICT_TEXT)
    rinfo, rblob = record
    if (
        not _private_file_facts(rinfo)
        or rblob != intent_blob
        or (rinfo.st_dev, rinfo.st_ino) != (intent_info.st_dev, intent_info.st_ino)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    _unlink_or_refuse(shard_fd, record_name)
    _flush_or_refuse(shard_fd)
    _fsync_entry(
        shard_fd,
        f".{digest}.{nonce}{_PAYLOAD_TEMP_SUFFIX}",
        staged_identity,
    )
    _flush_or_refuse(shard_fd)


def _publish_content_leaf(
    shard_fd: int,
    digest: str,
    payload: bytes,
    payload_name: str,
    staged_identity: tuple[int, int],
) -> tuple[int, int]:
    """Link the staged inode to the canonical leaf, then retire staging.

    The canonical content path is published only by one atomic
    same-directory no-replace hard link from the exact staged inode;
    the target is reopened no-follow and proven the intent's staged
    identity carrying the freshly derived source bytes, the staging
    name is unlinked only after it is proven to still identify that
    same inode, the shard directory is flushed, and the retired
    target is proven single-linked. Any mismatch or collision is the
    one fixed conflict with every file preserved.
    """

    target_name = f"{digest}.json"
    _link_no_replace(shard_fd, payload_name, target_name)
    loaded = _load_entry(shard_fd, target_name, _MAX_PAYLOAD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, actual = loaded
    if (
        actual != payload
        or info.st_size != len(payload)
        or (info.st_dev, info.st_ino) != staged_identity
        or info.st_nlink != 2
        or not _private_file_facts(info)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    staged = _load_entry(shard_fd, payload_name, _MAX_PAYLOAD_BYTES)
    if staged is None:
        _reject(_STAGING_CONFLICT_TEXT)
    sinfo, sblob = staged
    if (
        sblob != payload
        or sinfo.st_size != len(payload)
        or (sinfo.st_dev, sinfo.st_ino) != staged_identity
        or sinfo.st_nlink != 2
        or not _private_file_facts(sinfo)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    _unlink_or_refuse(shard_fd, payload_name)
    _flush_or_refuse(shard_fd)
    return _prove_single_linked_target(shard_fd, digest, payload, staged_identity)


def _claim_linked_target(
    shard_fd: int,
    digest: str,
    payload: bytes,
    staged_identity: tuple[int, int],
    nonce: str,
    state: dict,
) -> tuple[int, int]:
    """Claim a present target, retiring its staging link if it remains.

    The content-link and staging-unlink crash rows over one
    observable tree: the target is proven the intent's own staged
    inode by identity and exact bytes. With the nonce-bound staging
    name still present, both links must identify that same inode —
    the directory is re-flushed, only that verified staging name is
    unlinked, and the directory is flushed again. Without it, the
    target must already be single-linked and the directory is
    re-flushed to resolve the unlink uncertainty. A foreign identity
    — exact bytes included — or any unaccounted link is the one
    fixed conflict with every file preserved.
    """

    target_name = f"{digest}.json"
    loaded = _load_entry(shard_fd, target_name, _MAX_PAYLOAD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, actual = loaded
    if (
        actual != payload
        or info.st_size != len(payload)
        or (info.st_dev, info.st_ino) != staged_identity
        or not _private_file_facts(info)
    ):
        # A target that is not the intent's staged inode is foreign,
        # matching bytes included: never adopted or completed.
        _reject(_STAGING_CONFLICT_TEXT)
    payload_name = f".{digest}.{nonce}{_PAYLOAD_TEMP_SUFFIX}"
    if nonce in state["payload_nonces"]:
        staged = _load_entry(shard_fd, payload_name, _MAX_PAYLOAD_BYTES)
        if staged is None:
            _reject(_STAGING_CONFLICT_TEXT)
        sinfo, sblob = staged
        if (
            sblob != payload
            or sinfo.st_size != len(payload)
            or (sinfo.st_dev, sinfo.st_ino) != staged_identity
            or sinfo.st_nlink != 2
            or info.st_nlink != 2
            or not _private_file_facts(sinfo)
        ):
            # Both fresh facts must show exactly the two protocol
            # links — target and staging name — identifying the same
            # staged inode, or nothing is claimed or unlinked.
            _reject(_STAGING_CONFLICT_TEXT)
        _flush_or_refuse(shard_fd)
        _unlink_or_refuse(shard_fd, payload_name)
        _flush_or_refuse(shard_fd)
    else:
        if info.st_nlink != 1:
            # No protocol staging link exists, so any extra link is
            # foreign and the target is never claimed.
            _reject(_STAGING_CONFLICT_TEXT)
        _flush_or_refuse(shard_fd)
    return _prove_single_linked_target(shard_fd, digest, payload, staged_identity)


def _prove_single_linked_target(
    shard_fd: int,
    digest: str,
    payload: bytes,
    staged_identity: tuple[int, int],
) -> tuple[int, int]:
    """Reopen the canonical target and prove it exact and single-linked."""

    loaded = _load_entry(shard_fd, f"{digest}.json", _MAX_PAYLOAD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, actual = loaded
    if (
        actual != payload
        or info.st_size != len(payload)
        or (info.st_dev, info.st_ino) != staged_identity
        or info.st_nlink != 1
        or not _private_file_facts(info)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    return (info.st_dev, info.st_ino)


def _commit_record_temp(shard_fd: int, name: str, blob: bytes) -> tuple[int, int]:
    """Create — or adopt the exact complete — commit record temporary.

    One exclusive ``0600`` no-follow creation, every canonical byte
    written, the file flushed, and the exact bytes, size, identity,
    and single link proven through a fresh handle. A crash-row
    temporary already sitting at this exact nonce-bound name is
    adopted only when it carries the exact complete canonical commit
    record — then re-fsynced through a fresh handle so its durability
    is proven now — while a partial, oversized, multi-linked, or
    otherwise mismatched temporary is preserved without authority
    and conflicts; nothing is ever overwritten or cleaned.
    """

    fd: int | None = None
    existed = False
    try:
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY | _NOFOLLOW | _NONBLOCK,
            _PRIVATE_FILE_MODE,
            dir_fd=shard_fd,
        )
    except FileExistsError:
        existed = True
    except (OSError, ValueError):
        fd = None
    if existed:
        loaded = _load_entry(shard_fd, name, _MAX_COMMIT_RECORD_BYTES)
        if loaded is None:
            _reject(_STAGING_CONFLICT_TEXT)
        info, actual = loaded
        if (
            actual != blob
            or info.st_size != len(blob)
            or info.st_nlink != 1
            or not _private_file_facts(info)
        ):
            _reject(_STAGING_CONFLICT_TEXT)
        _fsync_entry(shard_fd, name, (info.st_dev, info.st_ino))
        return (info.st_dev, info.st_ino)
    if fd is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    durable = False
    try:
        if _write_all(fd, blob):
            try:
                os.fsync(fd)
                durable = True
            except OSError:
                durable = False
    finally:
        _safe_close(fd)
    if not durable:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    loaded = _load_entry(shard_fd, name, len(blob))
    if loaded is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    info, actual = loaded
    if (
        actual != blob
        or info.st_size != len(blob)
        or info.st_nlink != 1
        or not _private_file_facts(info)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    return (info.st_dev, info.st_ino)


def _publish_commit_record(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
    nonce: str,
    intent_blob: bytes,
    target_identity: tuple[int, int],
) -> None:
    """Write, durably publish, and fully verify the commit record.

    Only over a proven single-link target: the exact canonical commit
    record — carrying the SHA-256 of the exact on-disk intent bytes,
    the validated intent nonce, and the target's stable identity — is
    created as the nonce-named record temporary, flushed, and proven
    exact, then published to the fixed commit leaf by one
    same-directory no-replace hard link, the temporary unlinked only
    after the leaf is proven its own inode carrying the exact bytes,
    and the shard directory flushed. The complete final proof — with
    its fresh directory fsync — follows before any committed
    observation is returned.
    """

    commit_blob = _encode_commit(
        publication_id=publication_id,
        intent_sha256=hashlib.sha256(intent_blob).hexdigest(),
        source_payload_sha256=source_payload_sha256,
        unit_ordinal=unit_ordinal,
        child_input_ref=child_input_ref,
        child_input_sha256=digest,
        payload_size=len(payload),
        nonce=nonce,
        device=format(target_identity[0], "x"),
        file=format(target_identity[1], "x"),
    )
    record_name = f".{digest}.{nonce}{_RECORD_TEMP_SUFFIX}"
    record_identity = _commit_record_temp(shard_fd, record_name, commit_blob)
    commit_name = f".{digest}{_COMMIT_NAME_SUFFIX}"
    _link_no_replace(shard_fd, record_name, commit_name)
    linked = _load_entry(shard_fd, commit_name, _MAX_COMMIT_RECORD_BYTES)
    if linked is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = linked
    if (
        blob != commit_blob
        or (info.st_dev, info.st_ino) != record_identity
        or info.st_nlink != 2
        or not _private_file_facts(info)
    ):
        # The authoritative commit leaf must be exactly the verified
        # record temporary's own inode — two links and no other — or
        # nothing is claimed.
        _reject(_STAGING_CONFLICT_TEXT)
    _unlink_or_refuse(shard_fd, record_name)
    _flush_or_refuse(shard_fd)
    _final_committed_revalidation(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
        nonce,
        intent_blob,
        target_identity,
    )


def _replay_committed(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
    state: dict,
) -> None:
    """Replay the complete committed proof over the exact record chain.

    A present commit leaf is authority only in combination: the
    durable intent is revalidated against the freshly derived source
    facts and proven single-linked, the target is proven the
    intent's staged inode with the exact bytes and single link, and
    the commit record is strict-decoded and cross-checked in full —
    the exact intent hash and every source/unit/ref/digest/size/
    nonce/target-identity relationship. A surviving nonce-bound
    record temporary is removed only after it is proven the commit
    leaf's own exact second link, and the shard directory re-flushed;
    the staged payload temporary must be absent. The full final
    proof and a fresh directory fsync complete the replay; any
    mismatch is the one fixed conflict with every file preserved.
    """

    if not (state["intent"] and state["target"]):
        _reject(_STAGING_CONFLICT_TEXT)
    nonce, intent_blob, staged_identity, intent_info = _validate_governing_intent(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
    )
    if intent_info.st_nlink != 1:
        _reject(_STAGING_CONFLICT_TEXT)
    record_name = f".{digest}.{nonce}{_RECORD_TEMP_SUFFIX}"
    if nonce in state["payload_nonces"]:
        # The staged payload is retired before any commit exists; a
        # surviving one next to a commit leaf is a foreign fact.
        _reject(_STAGING_CONFLICT_TEXT)
    target_identity = _prove_single_linked_target(
        shard_fd, digest, payload, staged_identity
    )
    commit_name = f".{digest}{_COMMIT_NAME_SUFFIX}"
    loaded = _load_entry(shard_fd, commit_name, _MAX_COMMIT_RECORD_BYTES)
    if loaded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = loaded
    if not _private_file_facts(info):
        _reject(_STAGING_CONFLICT_TEXT)
    decoded = _decode_commit(blob)
    if decoded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    if not _commit_record_holds(
        decoded,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
        nonce,
        intent_blob,
        target_identity,
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    commit_identity = (info.st_dev, info.st_ino)
    if nonce in state["record_nonces"]:
        if info.st_nlink != 2:
            _reject(_STAGING_CONFLICT_TEXT)
        record = _load_entry(shard_fd, record_name, _MAX_COMMIT_RECORD_BYTES)
        if record is None:
            _reject(_STAGING_CONFLICT_TEXT)
        rinfo, rblob = record
        if (
            not _private_file_facts(rinfo)
            or rblob != blob
            or (rinfo.st_dev, rinfo.st_ino) != commit_identity
        ):
            _reject(_STAGING_CONFLICT_TEXT)
        _unlink_or_refuse(shard_fd, record_name)
        _flush_or_refuse(shard_fd)
    elif info.st_nlink != 1:
        # No protocol second link exists, so any extra link is
        # foreign and the commit leaf is never claimed.
        _reject(_STAGING_CONFLICT_TEXT)
    _final_committed_revalidation(
        shard_fd,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
        nonce,
        intent_blob,
        target_identity,
    )


def _final_committed_revalidation(
    shard_fd: int,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
    nonce: str,
    intent_blob: bytes,
    target_identity: tuple[int, int],
) -> None:
    """Re-prove the complete committed state through exact names.

    By exact deterministic name only, never a second observation: the
    durable intent is reopened and proven the exact single-linked
    canonical bytes, the target the exact single-linked source bytes
    at the stable identity, the commit leaf the strict-decoded
    canonical record holding every frozen relationship, and both
    nonce-bound temporaries absent. The pinned shard directory is
    then freshly flushed — the one final durability proof — after
    which, and only after which, the caller may report the committed
    observation.
    """

    intent_name = f".{digest}{_INTENT_NAME_SUFFIX}"
    intent = _load_entry(shard_fd, intent_name, _MAX_INTENT_RECORD_BYTES)
    if intent is None:
        _reject(_STAGING_CONFLICT_TEXT)
    info, blob = intent
    if blob != intent_blob or info.st_nlink != 1 or not _private_file_facts(info):
        _reject(_STAGING_CONFLICT_TEXT)
    target = _load_entry(shard_fd, f"{digest}.json", _MAX_PAYLOAD_BYTES)
    if target is None:
        _reject(_STAGING_CONFLICT_TEXT)
    tinfo, tblob = target
    if (
        tblob != payload
        or tinfo.st_size != len(payload)
        or tinfo.st_nlink != 1
        or (tinfo.st_dev, tinfo.st_ino) != target_identity
        or not _private_file_facts(tinfo)
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    commit_name = f".{digest}{_COMMIT_NAME_SUFFIX}"
    commit = _load_entry(shard_fd, commit_name, _MAX_COMMIT_RECORD_BYTES)
    if commit is None:
        _reject(_STAGING_CONFLICT_TEXT)
    cinfo, cblob = commit
    if cinfo.st_nlink != 1 or not _private_file_facts(cinfo):
        _reject(_STAGING_CONFLICT_TEXT)
    decoded = _decode_commit(cblob)
    if decoded is None:
        _reject(_STAGING_CONFLICT_TEXT)
    if not _commit_record_holds(
        decoded,
        digest,
        payload,
        publication_id,
        source_payload_sha256,
        unit_ordinal,
        child_input_ref,
        nonce,
        intent_blob,
        target_identity,
    ):
        _reject(_STAGING_CONFLICT_TEXT)
    _require_absent(shard_fd, f".{digest}.{nonce}{_PAYLOAD_TEMP_SUFFIX}")
    _require_absent(shard_fd, f".{digest}.{nonce}{_RECORD_TEMP_SUFFIX}")
    _flush_or_refuse(shard_fd)


def _commit_record_holds(
    decoded: tuple,
    digest: str,
    payload: bytes,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
    nonce: str,
    intent_blob: bytes,
    target_identity: tuple[int, int],
) -> bool:
    """Whether one decoded commit record holds every frozen relation.

    The exact intent hash over the on-disk intent bytes, the exact
    deterministic publication identity, the complete source digest,
    ordinal, canonical reference, child-input digest, and payload
    size, the validated intent nonce, and the stable target file
    identity — every field of the frozen key set against the freshly
    derived facts and the proven target.
    """

    (
        recorded_id,
        recorded_intent_sha,
        recorded_source,
        recorded_ordinal,
        recorded_ref,
        recorded_digest,
        recorded_size,
        recorded_nonce,
        recorded_device,
        recorded_file,
    ) = decoded
    return (
        recorded_id == publication_id
        and recorded_intent_sha == hashlib.sha256(intent_blob).hexdigest()
        and recorded_source == source_payload_sha256
        and recorded_ordinal == unit_ordinal
        and recorded_ref == child_input_ref
        and recorded_digest == digest
        and recorded_size == len(payload)
        and recorded_nonce == nonce
        and (recorded_device, recorded_file)
        == (format(target_identity[0], "x"), format(target_identity[1], "x"))
    )


def _entry_present(dir_fd: int, name: str) -> bool:
    """Whether one exact name is present, by no-follow stat alone.

    Presence is proven without opening the leaf and without a
    listing: a symlink or any other entry kind at the exact name
    counts as present; an unstatable-but-not-absent outcome fails
    closed on the durability category rather than guessing.
    """

    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    return True


def _require_absent(dir_fd: int, name: str) -> None:
    """Require one exact protocol name to be absent.

    Any present entry at the exact name — whatever its kind,
    including a symlink — is the fixed conflict; this slice creates,
    links, and claims nothing at that name.
    """

    if _entry_present(dir_fd, name):
        _reject(_STAGING_CONFLICT_TEXT)


# -- the strict intent-record codec ----------------------------------------


def _encode_intent(
    *,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
    child_input_sha256: str,
    payload_size: int,
    nonce: str,
    device: str,
    file: str,
) -> bytes:
    """The exact canonical bytes of one ownership-intent record.

    Sorted keys, compact separators, non-escaped Unicode, and no NaN
    or infinities — the established strict codec profile — over
    exactly the frozen key set and capped at the record ceiling
    before and after encoding. The internally derived field values
    are fenced first, so no hostile value reaches the encoder.
    """

    if not (
        type(publication_id) is str
        and publication_id.startswith(_PUBLICATION_ID_PREFIX)
        and _is_lower_hex(publication_id[len(_PUBLICATION_ID_PREFIX) :], 64, 64)
        and _is_lower_hex(source_payload_sha256, 64, 64)
        and type(unit_ordinal) is int
        and 1 <= unit_ordinal <= _MAX_BATCH_UNITS
        and type(child_input_ref) is str
        and child_input_ref == _REF_PREFIX + child_input_sha256
        and _is_lower_hex(child_input_sha256, 64, 64)
        and type(payload_size) is int
        and 1 <= payload_size <= _MAX_PAYLOAD_BYTES
        and _is_lower_hex(nonce, 32, 32)
        and _is_lower_hex(device, 1, 16)
        and _is_lower_hex(file, 1, 16)
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    payload = {
        "$schema": _INTENT_SCHEMA,
        "child_input_ref": child_input_ref,
        "child_input_sha256": child_input_sha256,
        "nonce": nonce,
        "payload_size": payload_size,
        "publication_id": publication_id,
        "source_payload_sha256": source_payload_sha256,
        "staged_file_identity": {
            "device": device,
            "file": file,
            "kind": _IDENTITY_KIND,
        },
        "unit_ordinal": unit_ordinal,
    }
    try:
        blob = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except Exception:
        blob = None
    if blob is None or not 1 <= len(blob) <= _MAX_INTENT_RECORD_BYTES:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    return blob


def _reject_duplicate_object_keys(pairs: list[tuple[str, object]]) -> dict:
    """``json.loads`` hook refusing duplicate object keys."""

    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object key") from None
        result[key] = value
    return result


def _reject_json_constant(name: str) -> None:
    """``json.loads`` hook refusing NaN and the two infinities."""

    raise ValueError(name) from None


def _decode_intent(blob: object) -> tuple | None:
    """Strictly decode one ownership-intent record, or ``None``.

    Every noncanonical aspect of untrusted bytes rejects to ``None``:
    wrong or empty or oversized type, BOM, malformed UTF-8, unpaired
    surrogates, duplicate object keys, NaN or infinities, leading or
    trailing or insignificant whitespace, any differently ordered or
    spaced re-encoding, a wrong record type, a wrong schema or
    identity kind, an inexact key set, non-exact built-in field
    types, and every wrong-shape hex or grammar value. The result —
    when not ``None`` — is the exact decoded record of byte-canonical
    input.
    """

    if type(blob) is not bytes or not blob or len(blob) > _MAX_INTENT_RECORD_BYTES:
        return None
    if blob.startswith(b"\xef\xbb\xbf"):
        return None
    try:
        decoded = json.loads(
            blob.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_object_keys,
            parse_constant=_reject_json_constant,
        )
    except Exception:
        return None
    if type(decoded) is not dict or set(decoded) != {
        "$schema",
        "child_input_ref",
        "child_input_sha256",
        "nonce",
        "payload_size",
        "publication_id",
        "source_payload_sha256",
        "staged_file_identity",
        "unit_ordinal",
    }:
        return None
    identity = decoded["staged_file_identity"]
    if type(identity) is not dict or set(identity) != {
        "kind",
        "device",
        "file",
    }:
        return None
    publication_id = decoded["publication_id"]
    nonce = decoded["nonce"]
    ref = decoded["child_input_ref"]
    child_sha = decoded["child_input_sha256"]
    if decoded["$schema"] != _INTENT_SCHEMA or identity["kind"] != (_IDENTITY_KIND):
        return None
    if not (
        type(publication_id) is str
        and publication_id.startswith(_PUBLICATION_ID_PREFIX)
        and _is_lower_hex(publication_id[len(_PUBLICATION_ID_PREFIX) :], 64, 64)
        and _is_lower_hex(decoded["source_payload_sha256"], 64, 64)
        and type(decoded["unit_ordinal"]) is int
        and 1 <= decoded["unit_ordinal"] <= _MAX_BATCH_UNITS
        and type(ref) is str
        and ref == _REF_PREFIX + child_sha
        and _is_lower_hex(child_sha, 64, 64)
        and type(decoded["payload_size"]) is int
        and 1 <= decoded["payload_size"] <= _MAX_PAYLOAD_BYTES
        and _is_lower_hex(nonce, 32, 32)
        and _is_lower_hex(identity["device"], 1, 16)
        and _is_lower_hex(identity["file"], 1, 16)
    ):
        return None
    try:
        recanonical = json.dumps(
            decoded,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except Exception:
        return None
    if recanonical != blob:
        return None
    return (
        publication_id,
        decoded["source_payload_sha256"],
        decoded["unit_ordinal"],
        ref,
        child_sha,
        decoded["payload_size"],
        nonce,
        identity["device"],
        identity["file"],
    )


# -- the strict commit-record codec ----------------------------------------


def _encode_commit(
    *,
    publication_id: str,
    intent_sha256: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_ref: str,
    child_input_sha256: str,
    payload_size: int,
    nonce: str,
    device: str,
    file: str,
) -> bytes:
    """The exact canonical bytes of one commit record.

    Sorted keys, compact separators, non-escaped Unicode, and no NaN
    or infinities — the established strict codec profile — over
    exactly the frozen key set and capped at the record ceiling
    before and after encoding. The internally derived field values
    are fenced first, so no hostile value reaches the encoder; the
    intent hash is always the SHA-256 of the exact on-disk intent
    bytes and the file identity always the proven target's.
    """

    if not (
        type(publication_id) is str
        and publication_id.startswith(_PUBLICATION_ID_PREFIX)
        and _is_lower_hex(publication_id[len(_PUBLICATION_ID_PREFIX) :], 64, 64)
        and _is_lower_hex(intent_sha256, 64, 64)
        and _is_lower_hex(source_payload_sha256, 64, 64)
        and type(unit_ordinal) is int
        and 1 <= unit_ordinal <= _MAX_BATCH_UNITS
        and type(child_input_ref) is str
        and child_input_ref == _REF_PREFIX + child_input_sha256
        and _is_lower_hex(child_input_sha256, 64, 64)
        and type(payload_size) is int
        and 1 <= payload_size <= _MAX_PAYLOAD_BYTES
        and _is_lower_hex(nonce, 32, 32)
        and _is_lower_hex(device, 1, 16)
        and _is_lower_hex(file, 1, 16)
    ):
        _reject(_STAGING_ARGUMENT_TEXT)
    record = {
        "$schema": _COMMIT_SCHEMA,
        "child_input_ref": child_input_ref,
        "child_input_sha256": child_input_sha256,
        "intent_sha256": intent_sha256,
        "nonce": nonce,
        "payload_size": payload_size,
        "publication_id": publication_id,
        "source_payload_sha256": source_payload_sha256,
        "target_file_identity": {
            "device": device,
            "file": file,
            "kind": _IDENTITY_KIND,
        },
        "unit_ordinal": unit_ordinal,
    }
    try:
        blob = json.dumps(
            record,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except Exception:
        blob = None
    if blob is None or not 1 <= len(blob) <= _MAX_COMMIT_RECORD_BYTES:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    return blob


def _decode_commit(blob: object) -> tuple | None:
    """Strictly decode one commit record, or ``None``.

    Every noncanonical aspect of untrusted bytes rejects to ``None``
    under the same strict profile as the intent codec: wrong or
    empty or oversized type, BOM, malformed UTF-8, unpaired
    surrogates, duplicate object keys, NaN or infinities, leading or
    trailing or insignificant whitespace, any differently ordered or
    spaced re-encoding, a wrong record type, a wrong schema or
    identity kind, an inexact key set, non-exact built-in field
    types, and every wrong-shape hex or grammar value. The result —
    when not ``None`` — is the exact decoded record of
    byte-canonical input.
    """

    if type(blob) is not bytes or not blob or len(blob) > _MAX_COMMIT_RECORD_BYTES:
        return None
    if blob.startswith(b"\xef\xbb\xbf"):
        return None
    try:
        decoded = json.loads(
            blob.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_object_keys,
            parse_constant=_reject_json_constant,
        )
    except Exception:
        return None
    if type(decoded) is not dict or set(decoded) != {
        "$schema",
        "child_input_ref",
        "child_input_sha256",
        "intent_sha256",
        "nonce",
        "payload_size",
        "publication_id",
        "source_payload_sha256",
        "target_file_identity",
        "unit_ordinal",
    }:
        return None
    identity = decoded["target_file_identity"]
    if type(identity) is not dict or set(identity) != {
        "kind",
        "device",
        "file",
    }:
        return None
    publication_id = decoded["publication_id"]
    nonce = decoded["nonce"]
    ref = decoded["child_input_ref"]
    child_sha = decoded["child_input_sha256"]
    if decoded["$schema"] != _COMMIT_SCHEMA or identity["kind"] != (_IDENTITY_KIND):
        return None
    if not (
        type(publication_id) is str
        and publication_id.startswith(_PUBLICATION_ID_PREFIX)
        and _is_lower_hex(publication_id[len(_PUBLICATION_ID_PREFIX) :], 64, 64)
        and _is_lower_hex(decoded["source_payload_sha256"], 64, 64)
        and _is_lower_hex(decoded["intent_sha256"], 64, 64)
        and type(decoded["unit_ordinal"]) is int
        and 1 <= decoded["unit_ordinal"] <= _MAX_BATCH_UNITS
        and type(ref) is str
        and ref == _REF_PREFIX + child_sha
        and _is_lower_hex(child_sha, 64, 64)
        and type(decoded["payload_size"]) is int
        and 1 <= decoded["payload_size"] <= _MAX_PAYLOAD_BYTES
        and _is_lower_hex(nonce, 32, 32)
        and _is_lower_hex(identity["device"], 1, 16)
        and _is_lower_hex(identity["file"], 1, 16)
    ):
        return None
    try:
        recanonical = json.dumps(
            decoded,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except Exception:
        return None
    if recanonical != blob:
        return None
    return (
        publication_id,
        decoded["intent_sha256"],
        decoded["source_payload_sha256"],
        decoded["unit_ordinal"],
        ref,
        child_sha,
        decoded["payload_size"],
        nonce,
        identity["device"],
        identity["file"],
    )


# -- pinned protocol-file primitives --------------------------------------


def _load_entry(
    dir_fd: int, name: str, ceiling: int
) -> tuple[os.stat_result, bytes] | None:
    """One protocol leaf's no-follow facts and bounded bytes, or ``None``.

    The leaf is opened no-follow and non-blocking relative to the
    pinned shard descriptor, so a planted FIFO or device entry can
    never block the open or the read — the open returns immediately
    and the caller's regular-file fact check rejects the entry as the
    fixed conflict. At most the ceiling plus one overflow byte is
    read through the one handle; any failure normalizes to ``None``
    so the caller rejects freshly in normal flow.
    """

    try:
        fd = os.open(
            name,
            os.O_RDONLY | _BINARY | _NOFOLLOW | _NONBLOCK,
            dir_fd=dir_fd,
        )
    except (OSError, ValueError):
        return None
    try:
        info = _fstat_or_none(fd)
        blob = _read_bounded(fd, ceiling)
    except OSError:
        return None
    finally:
        _safe_close(fd)
    if info is None:
        return None
    return info, blob


def _read_bounded(fd: int, ceiling: int) -> bytes:
    """At most the ceiling plus one byte, never more."""

    chunks: list[bytes] = []
    total = 0
    while True:
        allowance = ceiling + 1 - total
        chunk = os.read(fd, min(4096, allowance))
        if not chunk:
            break
        total += len(chunk)
        chunks.append(chunk)
        if total > ceiling:
            break
    return b"".join(chunks)


def _private_file_facts(info: os.stat_result | None) -> bool:
    """Whether one stat result is the exact private protocol-file fact."""

    return (
        info is not None
        and stat.S_ISREG(info.st_mode)
        and not _is_reparse(info)
        and stat.S_IMODE(info.st_mode) == _PRIVATE_FILE_MODE
        and info.st_uid == os.geteuid()
    )


def _safe_close_fd(fd: int | None) -> None:
    """Close one optional handle without replacing an outcome."""

    if fd is not None:
        _safe_close(fd)


def _is_lower_hex(value: object, minimum: int, maximum: int) -> bool:
    """Whether one value is exact lowercase ASCII hex of bounded length."""

    return (
        type(value) is str
        and minimum <= len(value) <= maximum
        and all(char in _HEX_DIGITS for char in value)
    )


def _is_hex64(value: object) -> bool:
    """Whether one value is exactly 64 lowercase ASCII hex digits."""

    return _is_lower_hex(value, 64, 64)


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe staging rejection."""

    raise SidecarChildInputStagingStoreRejection(message) from None
