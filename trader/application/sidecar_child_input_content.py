"""V3-04V3d4b1 canonical child-input content namespace and derivation.

One isolated application module over the frozen contract
``docs/architecture/2026-10-16-v3-04v3d4b1-child-input-content-store-foundation-plan.md``:
it defines the single canonical version-1 child-input content
reference grammar — exactly
``v3://child-inputs/sha256:<64 lowercase ASCII hex>`` — the one fixed
relative store path derived internally from that digest — exactly
``child-inputs/sha256/<first-two-hex>/<full-64-hex>.json`` — and the
one pure derivation of the expected immutable bytes from exactly one
genuine committed V3-04V3c4c2 completion. The derivation reprojects
the complete c4d1 specification set through the unchanged projector
after the existing c4c2 module-private genuine-result handoff,
selects exactly one unit by its exact built-in integer ordinal in
that complete descriptor inventory, and encodes that unit's exact d3b
``encode_sidecar_child_input_payload`` bytes. No caller may supply or
override a specification, handle, source member, hash, byte vector,
or pathname: every public value is derived, and repeating the same
genuine source yields byte-identical values while altering a bound
source or handle changes the digest or fails genuine-source
validation. Alternate spellings — uppercase, truncated or extended
digests, extra separators, queries, fragments, drives, UNC paths,
backslashes, percent encoding, Unicode, NUL or control characters,
dot segments — are rejected, never normalized, and the digest alone
is never an authorization to read bytes.

The module also exposes the one narrow composed read entry
``resolve_sidecar_child_input_content(root, completion,
unit_ordinal, ref)``: it derives everything internally from the
genuine completion, proves the supplied reference is exactly the
derived canonical reference, and delegates every filesystem fact to the
read-only ``trader.persistence.sidecar_child_input_content_read``
module-private seam exported nowhere, which enforces the explicit
isolated root, the pre-existing subtree, the no-follow regular
single-linked file, the bounded read, and the exact byte, size, and
digest comparison. A successful read is
only an instant observation that the exact canonical bytes were
present and verified at that moment: it establishes no durable
``COMMITTED`` publication marker, no persistence replay truth, no
registration, and no enduring immutability against a privileged
external actor, and it never authorizes an envelope, job, or write.
An existing file with matching bytes is verified, never silently
adopted as a committed publication; the writable protocol with its
own pre-publication authority, ownership marker, no-replace
publication, fsync boundary, and crash recovery is a later ADR.

Every derivation function is pure — zero port calls and zero IO of
its own; only the composed read entry performs IO, entirely through
the narrow read-only persistence seam. Every rejection is one typed
fixed value-free failure with suppressed exception chaining: no
handle, digest, path, ref, payload, or hostile exception text is ever
rendered. The module imports only the standard library, the public
pure c4d1 projector and c4c2 committed result with its existing
private validation-only handoff, the public pure d3b input encoder,
and the one read-only persistence filesystem seam. It must not be
imported by any scheduler, Agent, Product Control, CLI, V2, or
trading module.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import NoReturn

from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES,
    encode_sidecar_child_input_payload,
)
from trader.application.sidecar_child_job_spec import (
    SidecarChildJobSpec,
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
    _validate_genuine_spawn_completion_result,
)
from trader.persistence.sidecar_child_input_content_read import (
    _read_verified_sidecar_child_input_content,
)

#: The frozen contract version of this content namespace.
SIDECAR_CHILD_INPUT_CONTENT_NAMESPACE_VERSION = 1

#: The exact version-1 reference grammar text of one canonical ref.
SIDECAR_CHILD_INPUT_REF_SCHEMA = "v3://child-inputs/sha256:<64 lowercase ascii hex>"

#: The one fixed reference prefix; nothing may follow the digest.
SIDECAR_CHILD_INPUT_REF_PREFIX = "v3://child-inputs/sha256:"

#: The one fixed logical store subtree inside an isolated V3 root.
SIDECAR_CHILD_INPUT_STORE_SUBTREE = "child-inputs/sha256"

#: The one fixed store-file suffix.
SIDECAR_CHILD_INPUT_STORE_SUFFIX = ".json"

#: The frozen maximum batch cardinality of one descriptor inventory;
#: restated from the c4-family bound so ordinal arguments are fenced
#: before any projection traversal.
_MAX_BATCH_UNITS = 64

_NOT_GENUINE_COMPLETION_TEXT = (
    "the child input content derivation requires one genuine committed "
    "spawn completion result minted by the completion service over "
    "proven durable facts"
)

_ORDINAL_ARGUMENT_TEXT = (
    "the child input content derivation requires one exact built-in "
    "integer unit ordinal present exactly once in the complete "
    "descriptor inventory of the genuine completion"
)

_REF_ARGUMENT_TEXT = (
    "the supplied child input reference must be exactly the version-1 "
    "canonical reference grammar with a lowercase ascii sha-256 digest"
)

_REF_MISMATCH_TEXT = (
    "the supplied child input reference does not equal the canonical "
    "reference derived from the genuine completion and its selected "
    "unit"
)

_VALUE_TEXT = (
    "the sidecar child input content value requires the canonical "
    "reference, its lowercase sha-256 digest, the derived store path, "
    "and the exact non-empty bounded payload bytes of one canonical "
    "encoding"
)

_HEX_DIGITS = frozenset("0123456789abcdef")


class SidecarChildInputContentRejection(Exception):
    """One typed fixed-secret-safe fail-closed derivation failure.

    The fixed message text names only the failure category — a source
    that is not the one genuine committed completion, an ordinal
    outside the complete inventory, a malformed reference, or a
    reference that is not the derived canonical one. No rejected
    value, handle, digest, path, payload, or source exception text is
    ever echoed, and ``from None`` at every raise site suppresses
    exception chaining.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildInputContent:
    """One immutable canonical child-input content value.

    Pure data with zero authority: the canonical version-1 reference,
    its SHA-256 digest, the one fixed derived store path, and the
    exact canonical bytes. Construction proves only internal
    self-consistency — the digest is the lowercase SHA-256 of exactly
    these non-empty bounded bytes, the reference and store path are
    the one fixed grammar over that digest — and never that any byte
    was published, committed, or durably registered anywhere. Direct
    construction and copying stay legal and prove nothing; the
    resolver and every later consumer rederive everything from a
    genuine source before deriving any decision from a value.
    """

    ref: str
    sha256: str
    store_path: str
    payload: bytes

    _REPR_TEXT = "<sidecar child input content>"

    def __post_init__(self) -> None:
        if not _is_canonical_ref(self.ref, self.sha256):
            raise ValueError(_VALUE_TEXT) from None
        if not _is_hex64(self.sha256):
            raise ValueError(_VALUE_TEXT) from None
        if self.store_path != _canonical_store_path(self.sha256):
            raise ValueError(_VALUE_TEXT) from None
        if (
            type(self.payload) is not bytes
            or not self.payload
            or len(self.payload) > SIDECAR_CHILD_BINDING_MAX_PAYLOAD_BYTES
        ):
            raise ValueError(_VALUE_TEXT) from None
        if hashlib.sha256(self.payload).hexdigest() != self.sha256:
            raise ValueError(_VALUE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


def derive_sidecar_child_input_content(
    completion: SidecarSpawnCompletionResult,
    unit_ordinal: object,
) -> SidecarChildInputContent:
    """Derive one unit's canonical content value from the genuine source.

    Accepts only one genuine original or reconciled c4c2 ``COMMITTED``
    completion — revalidated through the existing c4c2 module-private
    genuine-result handoff — plus one exact built-in integer unit
    ordinal present exactly once in the complete projected descriptor
    inventory. Reprojects every unit through the unchanged c4d1
    projector, encodes exactly the selected unit's d3b child input
    bytes, and returns the frozen value-free-repr content value: the
    canonical reference, digest, derived store path, and immutable
    bytes. The function is pure — zero port calls and zero IO — and
    its result is still only data, never a publication permission.
    """

    spec = _selected_spec(completion, unit_ordinal)
    try:
        encoded = encode_sidecar_child_input_payload(spec)
        return SidecarChildInputContent(
            ref=SIDECAR_CHILD_INPUT_REF_PREFIX + encoded.sha256,
            sha256=encoded.sha256,
            store_path=_canonical_store_path(encoded.sha256),
            payload=encoded.payload,
        )
    except Exception:
        # The genuine projector's spec cannot fail the d3b encoder's
        # constructor recheck; the boundary still converts any nested
        # failure to the one typed fixed value-free rejection so no
        # raw encoder error can escape.
        _reject(_NOT_GENUINE_COMPLETION_TEXT)


def resolve_sidecar_child_input_content(
    root: object,
    completion: SidecarSpawnCompletionResult,
    unit_ordinal: object,
    ref: object,
) -> SidecarChildInputContent:
    """Resolve one verified read of the canonical bytes, or reject.

    The narrow read-only entry over an explicitly selected isolated
    V3 content root. Everything is derived inside: the genuine
    completion and exact ordinal produce the expected canonical
    reference, digest, store path, and bytes, and the supplied
    reference must both satisfy the fixed version-1 grammar and equal
    exactly that derived canonical reference — a grammar-valid
    reference for a different genuine unit, digest, or spelling
    rejects. The filesystem facts are then established by the narrow
    read-only persistence seam: the root must be an explicit absolute
    existing ordinary directory outside the live ``data/`` tree with
    the pre-existing ``child-inputs/sha256`` subtree and shard, the
    file must be a regular single-linked no-follow file, the bounded
    read verifies exact bytes, size, and SHA-256, and nothing is ever
    created, repaired, or written. On success the derived value —
    whose bytes the read just proved byte-for-byte present — is
    returned as one instant observation; it is never a durable
    publication, commitment, or authorization.
    """

    content = derive_sidecar_child_input_content(completion, unit_ordinal)
    supplied = _canonical_ref_digest(ref)
    if supplied != content.sha256:
        _reject(_REF_MISMATCH_TEXT)
    _read_verified_sidecar_child_input_content(
        root, content.store_path, content.payload, content.sha256
    )
    return content


# -- the fixed grammar and the genuine-source selection ----------------


def _selected_spec(completion: object, unit_ordinal: object) -> SidecarChildJobSpec:
    """Select exactly one projected unit spec from the genuine source."""

    if type(completion) is not SidecarSpawnCompletionResult:
        _reject(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        _validate_genuine_spawn_completion_result(completion)
    except Exception:
        _reject(_NOT_GENUINE_COMPLETION_TEXT)
    try:
        specs = project_sidecar_child_job_specs(completion)
    except Exception:
        _reject(_NOT_GENUINE_COMPLETION_TEXT)
    if not specs:
        _reject(_NOT_GENUINE_COMPLETION_TEXT)
    if type(unit_ordinal) is not int or not 1 <= unit_ordinal <= _MAX_BATCH_UNITS:
        _reject(_ORDINAL_ARGUMENT_TEXT)
    matches = [spec for spec in specs if spec.unit.ordinal == unit_ordinal]
    if len(matches) != 1:
        _reject(_ORDINAL_ARGUMENT_TEXT)
    return matches[0]


def _canonical_ref_digest(ref: object) -> str:
    """Validate one reference under the fixed grammar; return its digest.

    Exact ``str`` type, the one fixed prefix, exactly 64 trailing
    characters, and every one of them a lowercase ASCII hex digit:
    uppercase, truncated or extended digests, extra separators,
    queries, fragments, drive or UNC or backslash spellings, percent
    encoding, Unicode, NUL and control characters, dot segments, and
    every alternate spelling reject — never normalize.
    """

    if type(ref) is not str:
        _reject(_REF_ARGUMENT_TEXT)
    prefix_length = len(SIDECAR_CHILD_INPUT_REF_PREFIX)
    if (
        not ref.startswith(SIDECAR_CHILD_INPUT_REF_PREFIX)
        or len(ref) != prefix_length + 64
    ):
        _reject(_REF_ARGUMENT_TEXT)
    digest = ref[prefix_length:]
    if any(char not in _HEX_DIGITS for char in digest):
        _reject(_REF_ARGUMENT_TEXT)
    return digest


def _is_canonical_ref(ref: object, sha256: object) -> bool:
    """Whether one reference is exactly the canonical form of a digest."""

    if type(ref) is not str or type(sha256) is not str:
        return False
    try:
        return _canonical_ref_digest(ref) == sha256
    except Exception:
        return False


def _canonical_store_path(sha256: object) -> str:
    """The one fixed derived store path of one canonical digest."""

    return (
        f"{SIDECAR_CHILD_INPUT_STORE_SUBTREE}"
        f"/{sha256[:2]}/{sha256}{SIDECAR_CHILD_INPUT_STORE_SUFFIX}"
    )


def _is_hex64(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(char in _HEX_DIGITS for char in value)
    )


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe derivation rejection."""

    raise SidecarChildInputContentRejection(message) from None
