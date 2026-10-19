"""V3-04V3d4b2b1 private child-input content root initializer/verifier.

One isolated application module over the frozen private-root
foundation
``docs/architecture/2026-10-19-v3-04v3d4b2b1-private-child-input-root-foundation.md``:
it exposes exactly the two public operations of the d4b2b1 slice —
``initialize_sidecar_child_input_content_root(root)`` and
``verify_sidecar_child_input_content_root(root)`` — over the
module-private POSIX root-record filesystem seam of
``trader.persistence.sidecar_child_input_content_root_store``. Both
accept only one explicit absolute root path and nothing else: no
caller-supplied source, bytes, digest, ref, spec, handle, nonce,
time, or destination leaf exists anywhere on this surface, and the
operations derive every record fact from the selected root's own
live filesystem identity.

Initialization creates only a fresh private root — one exclusive
``0700`` directory owned by the current effective uid — its exact
canonical versioned root record, and the two fixed private namespace
directories, or replays/completes an already initialized root. It
writes no child-input payload, publication intent, or commit record;
it cannot return a publication ``COMMITTED`` disposition, recover a
content publication, or claim ownership of any content leaf — the
per-unit content writer is a later independently reviewed gate.
Verification is strictly read-only and returns only the frozen
value-only root identity, which is pure data with a fixed redacted
``repr`` and no capability or publication meaning: later writers must
reopen and independently revalidate every root fact themselves.

The root selection preserves the established d4b1 lexical and
filesystem refusals — every production ``data`` tree spelling and
every symlink/reparse alias is refused — and the private-root trust
anchor is POSIX-only: on Windows both operations fail with the one
fixed durability rejection before the first filesystem mutation,
while the d4b1 read-only resolver remains available unchanged. Every
failure is the seam's one typed fixed value-free rejection with
suppressed cause and context; no path, identity, store id, handle,
or hostile value is ever rendered.

This module imports only the standard library and the one private
root-store seam; it performs no database, network, process,
environment, or clock access, and it must not be imported by any
scheduler, runtime, Product Control, CLI, UI, V2, or trading module.
"""

from __future__ import annotations

from dataclasses import dataclass

from trader.persistence.sidecar_child_input_content_root_store import (
    _initialize_private_sidecar_child_input_content_root,
    _verify_private_sidecar_child_input_content_root,
)

#: The exact schema marker of the versioned private root record.
SIDECAR_CHILD_INPUT_STORE_ROOT_SCHEMA = "v3.sidecar-child-input-store-root.v1"

#: The one fixed root-record file name inside a private content root.
SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME = ".child-input-store-root.v1.json"

#: The one fixed identity kind binding a record to a POSIX directory.
SIDECAR_CHILD_INPUT_STORE_ROOT_IDENTITY_KIND = "posix-dev-ino-v1"

_HEX_DIGITS = frozenset("0123456789abcdef")

_VALUE_TEXT = (
    "the sidecar child input content root identity requires the "
    "record's store id, owner uid, and device and file identity as "
    "exact lowercase ascii hex of their frozen shapes"
)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildInputContentRootIdentity:
    """One immutable value-only private root identity.

    Pure data with zero authority: the validated root record's store
    id, owner uid, and the device and file identity of the bound
    root directory. Construction proves only internal
    self-consistency — each field is exact lowercase ASCII hex of its
    frozen shape — and never that any content was published,
    committed, or claimed; direct construction and copying stay legal
    and prove nothing, and every consumer revalidates the live root
    through the seam before deriving any decision from a value. The
    fixed redacted ``repr`` carries no identity value.
    """

    store_id: str
    owner_uid: str
    device: str
    file: str

    _REPR_TEXT = "<sidecar child input content root identity>"

    def __post_init__(self) -> None:
        if not _is_hex(self.store_id, 32, 32):
            raise ValueError(_VALUE_TEXT) from None
        if not _is_hex(self.owner_uid, 1, 16):
            raise ValueError(_VALUE_TEXT) from None
        if not _is_hex(self.device, 1, 16):
            raise ValueError(_VALUE_TEXT) from None
        if not _is_hex(self.file, 1, 16):
            raise ValueError(_VALUE_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


def initialize_sidecar_child_input_content_root(
    root: object,
) -> SidecarChildInputContentRootIdentity:
    """Create or complete one private child-input content root.

    The one d4b2b1 initialization entry: it accepts only the explicit
    absolute root path, delegates every filesystem fact to the narrow
    private POSIX root-store seam, and returns the frozen value-only
    identity of the initialized root. A fresh root, its exclusive
    ``0600`` versioned record, and the two fixed ``0700`` namespace
    directories are created exactly once with the frozen durability
    order; an already initialized root replays byte-identically; a
    crashed partial initialization is refused permanently; and no
    child-input payload, publication intent, or commit record is ever
    written — the returned identity is never a publication,
    commitment, or content-ownership fact.
    """

    fields = _initialize_private_sidecar_child_input_content_root(root)
    return SidecarChildInputContentRootIdentity(*fields)


def verify_sidecar_child_input_content_root(
    root: object,
) -> SidecarChildInputContentRootIdentity:
    """Strictly verify one initialized private content root, read-only.

    The one d4b2b1 verification entry: it accepts only the explicit
    absolute root path, delegates every filesystem fact to the same
    narrow seam in its read-only form, and returns the frozen
    value-only identity of the verified root. Nothing is created,
    flushed, repaired, or claimed; the identity is one instant
    observation that the exact private root validated at this moment
    and is not a capability or publication result.
    """

    fields = _verify_private_sidecar_child_input_content_root(root)
    return SidecarChildInputContentRootIdentity(*fields)


def _is_hex(value: object, minimum: int, maximum: int) -> bool:
    """Whether one field is exact lowercase ASCII hex of one bounded
    shape."""

    return (
        type(value) is str
        and minimum <= len(value) <= maximum
        and all(char in _HEX_DIGITS for char in value)
    )
