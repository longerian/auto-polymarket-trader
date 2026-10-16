"""Private read-only child-input content filesystem resolver
(V3-04V3d4b1).

This module owns exactly one narrow read-only filesystem seam of the
frozen child-input content namespace
``docs/architecture/2026-10-16-v3-04v3d4b1-child-input-content-store-foundation-plan.md``:
:meth:`_read_verified_sidecar_child_input_content` proves that the
one fixed derived store path under one explicitly selected isolated
V3 content root currently holds one exact expected byte vector — and
nothing else. It creates, writes, repairs, adopts, quarantines,
renames, and deletes nothing; there is no publication, commit,
ownership marker, registration, replay, or write surface here, and no
marker file is consulted because none exists: the root is a storage
location, never policy authorization. The seam is a module-private
handoff exported nowhere: direct low-level bytes/hash/path arguments
are never presented as source authority, and the composed application
resolver carrying the genuine committed completion is the only public
entry that can be mistaken for child-input resolution.

The seam's expected values are supplied by the pure application
derivation of the same slice, which derives them exclusively from one
genuine committed c4c2 completion; the seam independently re-fences
every argument and their agreement — the fixed
``child-inputs/sha256/<two-hex>/<64-hex>.json`` store-path shape, the
bounded non-empty payload bytes, and the lowercase digest that must
already be the SHA-256 of exactly those bytes and the digest embedded
in the store path itself — so a path carrying one digest over another
digest's bytes can never verify and no hostile value is ever
traversed. The root must be caller-supplied, absolute, and of one exact
built-in type (a plain ``str`` or one concrete ``pathlib`` flavor),
so a hostile subclass is refused before any of its methods is
invoked; and any
``data`` path component — the production data tree, wherever that
checkout lives, including this worktree's own tree, case aliases
included — is refused conservatively on the caller spelling before
any ``realpath``, ``stat``, or open, so the refused tree is never
read, stat'ed, created, or mutated and need not exist. A malformed
filesystem spelling (an embedded NUL) and every hostile root
method normalize to the one fresh typed root rejection raised in
normal flow with no cause and no context. Every
component of the caller spelling is then lstat-walked before the
resolution follows anything, so a symlink, junction, or reparse-point
alias is rejected before it is ever followed; the strictly resolved
spelling is re-fenced for the same conservative data-component
refusal and re-walked, and ``Path.resolve()`` alone is never trusted.
The exact ``child-inputs/sha256`` subtree and the two-hex shard
directory must already exist as ordinary non-reparse directories; the
resolver creates nothing.

The leaf file is opened through no-follow descriptor operations where
the platform supports them — a pinned ``O_NOFOLLOW|O_DIRECTORY`` shard
descriptor with an ``O_NOFOLLOW`` leaf open resolved relative to it —
and otherwise through the established identity-binding fallback that
proves the same ordinary chain immediately before and after the open;
a platform that cannot establish a safe read this way fails closed.
The opened handle and the path's own no-follow stat must agree as one
regular non-reparse single-linked (``st_nlink == 1``) file — a
directory, special file, symlink, reparse point, or hard-linked
content never opens as content. At most the canonical payload ceiling
plus one byte (1,048,577) is ever consumed from the file: every
``os.read`` request is capped to the remaining allowance including
the one overflow byte, so a growing or hostile file that keeps
feeding data is refused at exactly the bound and never streamed
beyond it; a missing, empty, oversized, truncated, changed, or
unreadable file rejects. Root, shard, and file
identities are pinned before the bounded read and compared after it,
so a same-path replacement inside one read fails closed. Success
requires the exact bytes, the exact size, and the exact SHA-256 of
the freshly expected canonical payload — byte equality is checked
first and a matching digest alone is never success, so even a
simulated digest collision over different bytes rejects. The
verified on-disk bytes are returned; that return is only an instant
observation of this one read, never a durable publication.

Every failure is one typed fixed value-free rejection raised in
normal flow outside every active OS-failure handler — a malformed
argument, a refused root, an absent required subtree, an unreadable
file, or present-but-wrong content — so neither ``__cause__`` nor
``__context__`` can carry a raw filesystem error or its filename,
and no path, ref, digest, content, handle, or hostile exception
text is ever exposed in a message, repr, or chained context. No
retry, repair, cleanup, or write follows any failure.

This module imports only the standard library and the persistence
error contract; it imports no application module (the pure
derivation stays outside persistence), no scheduler, no Agent, no
Product Control, no CLI, no V2, and no trading surface.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import stat
from pathlib import Path
from typing import NoReturn

from trader.persistence.errors import PersistenceError

#: The frozen maximum size of one canonical payload, mirroring the
#: pure codec's payload bound; the value is restated here because a
#: persistence module must not import the application codec.
_MAX_PAYLOAD_BYTES = 1_048_576

#: The one-byte-over ceiling of the bounded read: reading this much
#: without end-of-file proves the file is oversized.
_READ_LIMIT = _MAX_PAYLOAD_BYTES + 1

#: Streaming chunk size of the bounded read; every individual
#: ``os.read`` request is capped to the smaller of this and the
#: remaining read allowance, so the ceiling-plus-one bound bounds the
#: bytes ever consumed from the file, not just the bytes kept.
_READ_CHUNK = 1 << 20

#: The fixed first store-path component of the content namespace.
_STORE_FIRST_COMPONENT = "child-inputs"

#: The fixed second store-path component of the content namespace.
_STORE_SECOND_COMPONENT = "sha256"

#: The fixed store-file suffix of the content namespace.
_STORE_SUFFIX = ".json"

#: The conservatively refused path-component spelling of any
#: production data tree — the integrated primary checkout's real
#: ``data/`` as much as this worktree's own — refused case-folded on
#: both the caller spelling (before any ``realpath``, ``stat``, or
#: open) and the strictly resolved spelling, without ever reading,
#: stat'ing, creating, or mutating the refused tree: it does not even
#: have to exist for the refusal to fire.
_REFUSED_DATA_COMPONENT = "data"

#: The exact concrete ``pathlib`` path flavors accepted as a root
#: alongside the exact built-in ``str``: any subclass — whose
#: ``strip``, ``str``, ``parts``, or ``is_absolute`` behavior could
#: be hostile — is refused before one of its methods is ever invoked,
#: so no caller method call and no caller exception can leak.
_CONCRETE_PATH_TYPES = frozenset(
    flavor
    for flavor in (
        Path,
        getattr(pathlib, "PosixPath", None),
        getattr(pathlib, "WindowsPath", None),
    )
    if isinstance(flavor, type)
)

#: Whether this platform supports the no-follow descriptor read
#: operations the pinned branch requires. Everywhere else the
#: established identity-binding fallback proves the same ordinary
#: chain immediately before and after the open; a platform that can
#: establish neither fails closed.
_READ_DIRFD_OPERATIONS = (
    os.name == "posix"
    and os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
)

_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)

_HEX_DIGITS = frozenset("0123456789abcdef")

_ARGUMENT_TEXT = (
    "the child input content read requires one explicit non-empty root, "
    "the exact fixed child-inputs store path shape, one non-empty "
    "bounded expected byte vector, and its exact lowercase sha-256 digest"
)

_ROOT_REFUSED_TEXT = (
    "the child input content root must be one explicit absolute path of "
    "existing ordinary non-reparse directories whose caller and resolved "
    "spellings carry no production data tree component"
)

_SUBTREE_ABSENT_TEXT = (
    "the exact child-inputs content subtree and shard directory of the "
    "selected root must already exist as ordinary non-reparse "
    "directories; the read creates nothing"
)

_CONTENT_UNREADABLE_TEXT = (
    "the child input content file could not be opened or read; no bytes "
    "are returned and nothing is created or repaired"
)

_CONTENT_MISMATCH_TEXT = (
    "the child input content file is not the exact expected regular "
    "single-linked canonical bytes; no bytes are returned and nothing "
    "is created or repaired"
)


#: Private sentinel marking an OS failure whose typed unreadable
#: rejection must be raised only after the except handler has
#: finished, so neither ``__cause__`` nor ``__context__`` can carry
#: the underlying value-bearing error or its filename.
_UNREADABLE = object()


class SidecarChildInputContentReadRejection(PersistenceError):
    """One typed fixed-secret-safe fail-closed filesystem read failure.

    The fixed message text names only the failure category — a
    malformed argument, a refused root, an absent required subtree, an
    unreadable file, or present-but-wrong content. No rejected path,
    ref, digest, content, handle, or hostile exception text is ever
    echoed, and ``from None`` at every raise site suppresses
    exception chaining. The failure is never a statement about
    durable publication state: absence and presence alike prove
    nothing beyond this one refused read.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


def _read_verified_sidecar_child_input_content(
    root: object, store_path: object, payload: object, sha256: object
) -> bytes:
    """Return the on-disk bytes after proving them exactly expected.

    One bounded read-only verification of the fixed derived store path
    under the explicit isolated root: the root chain is proven
    ordinary and refused against every production data spelling, the
    pre-existing subtree and shard are proven ordinary, the leaf is
    opened no-follow and pinned as one regular single-linked file,
    at most the payload ceiling plus one byte is ever consumed, root,
    shard, and file identities are compared across the read, and the
    exact bytes, size, and SHA-256 must equal the freshly expected
    canonical payload — byte equality first, so a matching digest
    alone is never success. The expected values themselves are
    supplied by the pure application derivation of the same slice and
    must fully agree — the store path's embedded digest, the supplied
    digest, and the SHA-256 of the supplied bytes are one digest — so
    a path carrying one digest over another digest's bytes never
    verifies; this private handoff grants its callers no authority
    and its success proves only an instant observation, never a
    publication or commitment. Nothing is ever created, written,
    repaired, or registered.
    """

    shard, filename, path_digest = _validated_store_path(store_path)
    _validated_payload(payload, sha256)
    if path_digest != sha256:
        _reject(_ARGUMENT_TEXT)
    resolved_root = _resolve_root(root)
    root_identity = _root_identity(resolved_root)
    if root_identity is None:
        _reject(_ROOT_REFUSED_TEXT)
    components = (_STORE_FIRST_COMPONENT, _STORE_SECOND_COMPONENT, shard)
    shard_text = str(resolved_root.joinpath(*components))
    absolute = shard_text + os.sep + filename
    pinned = _pinned_shard_descriptor(resolved_root, components)
    if pinned is None:
        _reject(_SUBTREE_ABSENT_TEXT)
    shard_fd, shard_identity = pinned
    try:
        handle = _open_leaf(absolute, filename, shard_fd)
        if handle is None:
            # The typed unreadable rejection is raised here in normal
            # flow, after the open's except handler has finished, so
            # neither __cause__ nor __context__ can carry the
            # underlying FileNotFoundError/PermissionError and its
            # filename.
            _reject(_CONTENT_UNREADABLE_TEXT)
        try:
            verified = _verified_read(handle, absolute, payload, sha256)
        finally:
            _safe_close(handle)
        # The bound identities are compared again after the bounded
        # read — through the pinned descriptor where supported,
        # revalidated from the path otherwise — so a root or shard
        # swapped across the read fails closed even when the bytes
        # verified.
        if not _shard_identity_holds(shard_text, shard_fd, shard_identity):
            _reject(_SUBTREE_ABSENT_TEXT)
        if _root_identity(resolved_root) != root_identity:
            _reject(_ROOT_REFUSED_TEXT)
        return verified
    finally:
        if shard_fd is not None:
            _safe_close(shard_fd)


# -- argument fences ----------------------------------------------------


def _validated_store_path(store_path: object) -> tuple[str, str, str]:
    """Fence the one fixed store-path shape.

    Exactly ``child-inputs/sha256/<two lowercase hex>/<64 lowercase
    hex>.json``: four forward-slash components, the two fixed leading
    names, the shard equal to the first two digest characters, and
    nothing else — no backslash, drive, UNC, dot segment, percent
    encoding, Unicode, alternate depth, or extra suffix survives.
    Returns the shard, the filename, and the digest the path itself
    embeds, so the caller can prove it equals the expected digest.
    """

    if type(store_path) is not str:
        _reject(_ARGUMENT_TEXT)
    parts = store_path.split("/")
    if len(parts) != 4:
        _reject(_ARGUMENT_TEXT)
    if parts[0] != _STORE_FIRST_COMPONENT or parts[1] != _STORE_SECOND_COMPONENT:
        _reject(_ARGUMENT_TEXT)
    shard, filename = parts[2], parts[3]
    if len(shard) != 2 or any(char not in _HEX_DIGITS for char in shard):
        _reject(_ARGUMENT_TEXT)
    if not filename.endswith(_STORE_SUFFIX):
        _reject(_ARGUMENT_TEXT)
    digest = filename[: -len(_STORE_SUFFIX)]
    if len(digest) != 64 or any(char not in _HEX_DIGITS for char in digest):
        _reject(_ARGUMENT_TEXT)
    if shard != digest[:2]:
        _reject(_ARGUMENT_TEXT)
    return shard, filename, digest


def _validated_payload(payload: object, sha256: object) -> None:
    """Fence the expected bytes and digest, including their agreement."""

    if type(payload) is not bytes or not payload or len(payload) > _MAX_PAYLOAD_BYTES:
        _reject(_ARGUMENT_TEXT)
    if (
        type(sha256) is not str
        or len(sha256) != 64
        or any(char not in _HEX_DIGITS for char in sha256)
    ):
        _reject(_ARGUMENT_TEXT)
    if hashlib.sha256(payload).hexdigest() != sha256:
        _reject(_ARGUMENT_TEXT)


# -- the root boundary --------------------------------------------------


def _resolve_root(root: object) -> Path:
    """Resolve the explicit root; refuse every uncontrolled spelling.

    The root must be caller-supplied, absolute, and of one exact
    built-in type — a plain ``str`` or one concrete ``pathlib`` flavor
    — so a hostile subclass is refused before any of its methods is
    invoked and no caller exception can leak. The conservative
    production-data refusal runs next, purely lexically on the caller
    spelling — before any ``realpath``, ``stat``, or open — so no
    ``data`` component anywhere in the spelling, case aliases
    included, is ever followed into, and the refused tree need not
    exist. The caller spelling is then lstat-walked component by
    component, so a symlink, junction, or reparse-point alias is
    rejected before the resolution follows anything; only then is the
    path strictly resolved, and the resolved spelling is re-fenced
    for the same data-component refusal and re-walked.
    ``Path.resolve()`` alone is never trusted. Every refusal —
    including a malformed filesystem spelling such as an embedded NUL
    that makes ``lstat`` or ``realpath`` raise ``ValueError`` — is
    normalized to the one fresh fixed value-free typed root rejection
    raised in normal flow, carrying no cause and no context.
    """

    if type(root) is str:
        if not root.strip():
            _reject(_ROOT_REFUSED_TEXT)
        candidate = Path(root)
    elif type(root) in _CONCRETE_PATH_TYPES:
        candidate = Path(str(root))
    else:
        _reject(_ROOT_REFUSED_TEXT)
    if not candidate.is_absolute():
        _reject(_ROOT_REFUSED_TEXT)
    # The data-component refusal is purely lexical on the caller
    # spelling and precedes every resolution, existence check, and
    # open: the refused tree is never read or mutated by the refusal.
    _refuse_data_components(candidate)
    if not _require_ordinary_directory_chain(candidate):
        _reject(_ROOT_REFUSED_TEXT)
    resolved = _strictly_resolved(candidate)
    if resolved is None or not resolved.is_absolute():
        _reject(_ROOT_REFUSED_TEXT)
    _refuse_data_components(resolved)
    if not _require_ordinary_directory_chain(resolved):
        _reject(_ROOT_REFUSED_TEXT)
    return resolved


def _strictly_resolved(candidate: Path) -> Path | None:
    """The strictly resolved spelling, or ``None`` when malformed.

    A filesystem resolution failure — including the ``ValueError`` a
    malformed spelling with an embedded NUL raises — normalizes to
    ``None`` so the caller raises the one fresh typed root rejection
    in normal flow, never a raw error and never a hidden context.
    """

    try:
        return Path(os.path.realpath(str(candidate)))
    except (OSError, ValueError):
        return None


def _refuse_data_components(path: Path) -> None:
    """Refuse any production-data component of one absolute spelling.

    Conservative and purely lexical: any component of the root or any
    ancestor whose case-folded spelling equals the refused ``data``
    component refuses the whole root, wherever that tree lives and
    whether or not it exists, without ever stat'ing or opening it. A
    root spelled through dot segments still exposes its literal
    components, and the resolved-spelling recheck catches any platform
    normalization a resolution could introduce.
    """

    for component in path.parts[1:]:
        if component.casefold() == _REFUSED_DATA_COMPONENT:
            _reject(_ROOT_REFUSED_TEXT)


def _require_ordinary_directory_chain(path: Path) -> bool:
    """Whether every component from the anchor is an ordinary directory.

    Purely a fact question: an unstat'able component — including the
    ``ValueError`` a malformed spelling with an embedded NUL raises
    from ``lstat`` — a non-directory, or a symlink, junction, or
    reparse-point alias normalizes to a plain ``False`` so the caller
    raises the one fresh typed root rejection in normal flow.
    """

    current = path.anchor
    for component in path.parts[1:]:
        current = os.path.join(current, component)
        try:
            info = os.lstat(current)
        except (OSError, ValueError):
            return False
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
            return False
    return True


def _root_identity(resolved_root: Path) -> tuple[int, int] | None:
    """The root's current filesystem identity, or ``None`` unproven.

    Derived from an ordinary no-reparse root handle where the platform
    supports directory handles (an ``O_NOFOLLOW|O_DIRECTORY`` open
    whose ``fstat`` must prove the same ordinary directory the chain
    walk just proved), otherwise from the root's own just-proven
    lstat — then compared again after the bounded read so a same-path
    replacement root can never silently stand in for the selected one.
    Any failure normalizes to ``None`` so the caller raises the one
    fresh typed root rejection in normal flow, with no cause and no
    context ever carrying a raw filesystem error.
    """

    if _READ_DIRFD_OPERATIONS:
        handle: int | None = None
        try:
            handle = os.open(
                str(resolved_root), os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY
            )
            info = os.fstat(handle)
        except (OSError, ValueError):
            if handle is not None:
                _safe_close(handle)
            return None
        except BaseException:
            if handle is not None:
                _safe_close(handle)
            raise
        _safe_close(handle)
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
            return None
        return (info.st_dev, info.st_ino)
    try:
        info = os.lstat(resolved_root)
    except (OSError, ValueError):
        return None
    if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
        return None
    return (info.st_dev, info.st_ino)


# -- the pre-existing subtree and the pinned shard ----------------------


def _pinned_shard_descriptor(
    resolved_root: Path, components: tuple[str, ...]
) -> tuple[int | None, tuple[int, int]] | None:
    """Bind the shard directory; return the pinned descriptor and identity.

    The fixed under-root chain — the subtree pair plus the shard —
    must already exist as ordinary non-reparse directories; the read
    creates nothing, and an absent, aliased, or unprovable component
    normalizes to ``None`` so the caller raises the one fresh typed
    subtree rejection in normal flow, with no cause and no context
    carrying a raw filesystem error. Where no-follow descriptor
    operations are supported, the shard is additionally pinned by an
    ``O_NOFOLLOW|O_DIRECTORY`` descriptor whose ``fstat`` identity
    must equal the chain's just-proven identity, and the leaf open
    resolves relative to that pinned descriptor; otherwise the
    descriptor is ``None`` and the leaf is opened by its absolute
    path with immediate before/after identity revalidation.
    """

    shard_text = str(resolved_root.joinpath(*components))
    identity = _ordinary_shard_identity(resolved_root, components)
    if identity is None:
        return None
    if not _READ_DIRFD_OPERATIONS:
        return None, identity
    descriptor: int | None = None
    proven = False
    try:
        descriptor = os.open(shard_text, os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY)
        pinned = os.fstat(descriptor)
        proven = (
            stat.S_ISDIR(pinned.st_mode)
            and not _is_reparse(pinned)
            and (pinned.st_dev, pinned.st_ino) == identity
        )
    except (OSError, ValueError):
        proven = False
    except BaseException:
        if descriptor is not None:
            _safe_close(descriptor)
        raise
    if not proven:
        if descriptor is not None:
            _safe_close(descriptor)
        return None
    return descriptor, identity


def _ordinary_shard_identity(
    resolved_root: Path, components: tuple[str, ...]
) -> tuple[int, int] | None:
    """lstat the fixed under-root chain; return the shard's identity
    or ``None`` unproven.

    Only the validated fixed components beneath the already-proven
    root are walked, so no caller spelling can redirect the chain;
    the subtree pair and shard must each be an ordinary non-reparse
    directory that exists right now. Any symlink, junction, reparse
    point, file, missing component, or failed stat normalizes to
    ``None`` — the caller's fresh typed subtree rejection — and
    nothing is ever created.
    """

    current = str(resolved_root)
    info: os.stat_result | None = None
    for component in components:
        current = os.path.join(current, component)
        try:
            info = os.lstat(current)
        except (OSError, ValueError):
            return None
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
            return None
    if info is None:
        return None
    return (info.st_dev, info.st_ino)


def _open_leaf(absolute: str, filename: str, shard_fd: int | None) -> int | None:
    """Open the leaf no-follow; return the handle or ``None``.

    A missing, permission-denied, or otherwise unreadable leaf — or a
    malformed spelling raising ``ValueError`` — normalizes to ``None``
    so the caller raises the one fresh typed unreadable rejection in
    normal flow, never a raw error and never a hidden context.
    """

    try:
        if shard_fd is not None:
            return os.open(filename, os.O_RDONLY | _BINARY | _NOFOLLOW, dir_fd=shard_fd)
        return os.open(absolute, os.O_RDONLY | _BINARY)
    except (OSError, ValueError):
        return None


def _shard_identity_holds(
    shard_text: str, shard_fd: int | None, bound: tuple[int, int]
) -> bool:
    """Whether the bound shard identity still holds after the read."""

    try:
        if shard_fd is not None:
            info = os.fstat(shard_fd)
        else:
            info = os.lstat(shard_text)
    except OSError:
        return False
    return (
        stat.S_ISDIR(info.st_mode)
        and not _is_reparse(info)
        and (info.st_dev, info.st_ino) == bound
    )


# -- the one bounded verified read --------------------------------------


def _verified_read(handle: int, absolute: str, payload: bytes, sha256: str) -> bytes:
    """One bounded read proven stable and exactly expected.

    The opened handle and the path's own no-follow stat must agree as
    one regular non-reparse single-linked file of a bounded non-empty
    size; at most the payload ceiling plus one byte is ever consumed
    from the file because every request is capped to the remaining
    allowance; the
    handle's identity, size, mtime, and ctime and the path's own
    identity are compared again after the read; and the exact bytes,
    size, and SHA-256 must equal the freshly expected canonical
    payload — byte equality first, so a matching digest alone (or a
    simulated digest collision over different bytes) is never
    success. Any filesystem failure is the typed fixed-text
    unreadable rejection raised outside the active OS-failure
    handler, so neither ``__cause__`` nor ``__context__`` carries the
    raw error or its filename; any present-but-wrong fact is the
    typed fixed-text mismatch rejection.
    """

    outcome: object = _UNREADABLE
    try:
        outcome = _read_stable_bytes(handle, absolute)
    except OSError:
        # The typed unreadable rejection is raised only after this
        # handler has finished, so neither __cause__ nor __context__
        # can carry the underlying value-bearing OS error or its
        # filename; every present-but-wrong fact already rejected
        # freshly inside the helper.
        outcome = _UNREADABLE
    if outcome is _UNREADABLE:
        _reject(_CONTENT_UNREADABLE_TEXT)
    actual = outcome
    # Byte equality is checked first and is authoritative: a matching
    # digest alone — or a simulated collision — never succeeds.
    if actual != payload:
        _reject(_CONTENT_MISMATCH_TEXT)
    if hashlib.sha256(actual).hexdigest() != sha256:
        _reject(_CONTENT_MISMATCH_TEXT)
    return actual


def _read_stable_bytes(handle: int, absolute: str) -> bytes:
    """Read the bounded bytes and prove their stability, or raise.

    Every OS interaction of the verified read — the before/after
    handle stats, the path's own no-follow stats, and the
    allowance-capped reads — lives here, with each present-but-wrong
    fact rejecting freshly in normal flow and any ``OSError``
    propagating to the caller, whose typed unreadable rejection is
    also raised outside the active handler.
    """

    opened = os.fstat(handle)
    listed = os.lstat(absolute)
    if (
        not stat.S_ISREG(opened.st_mode)
        or not stat.S_ISREG(listed.st_mode)
        or stat.S_ISLNK(listed.st_mode)
        or _is_reparse(opened)
        or _is_reparse(listed)
        or opened.st_nlink != 1
        or (opened.st_dev, opened.st_ino) != (listed.st_dev, listed.st_ino)
        or opened.st_size != listed.st_size
    ):
        _reject(_CONTENT_MISMATCH_TEXT)
    if opened.st_size == 0 or opened.st_size > _MAX_PAYLOAD_BYTES:
        _reject(_CONTENT_MISMATCH_TEXT)
    chunks: list[bytes] = []
    total = 0
    while True:
        # Every request is capped to the remaining allowance, the
        # ceiling plus exactly one overflow byte, so a growing or
        # hostile file that keeps feeding data is refused at
        # exactly the bound and never consumed beyond it.
        allowance = _READ_LIMIT - total
        chunk = os.read(handle, min(_READ_CHUNK, allowance))
        if not chunk:
            break
        total += len(chunk)
        # Reading the ceiling plus one byte proves the file is
        # oversized: the one excess byte is read and then refused,
        # never streamed.
        if total >= _READ_LIMIT:
            _reject(_CONTENT_MISMATCH_TEXT)
        chunks.append(chunk)
    actual = b"".join(chunks)
    if len(actual) != opened.st_size:
        _reject(_CONTENT_MISMATCH_TEXT)
    after = os.fstat(handle)
    if (
        (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
        or after.st_size != opened.st_size
        or after.st_mtime_ns != opened.st_mtime_ns
        or after.st_ctime_ns != opened.st_ctime_ns
        or after.st_nlink != 1
    ):
        _reject(_CONTENT_MISMATCH_TEXT)
    relisted = os.lstat(absolute)
    if (
        not stat.S_ISREG(relisted.st_mode)
        or _is_reparse(relisted)
        or (relisted.st_dev, relisted.st_ino) != (opened.st_dev, opened.st_ino)
        or relisted.st_size != opened.st_size
        or relisted.st_nlink != 1
    ):
        _reject(_CONTENT_MISMATCH_TEXT)
    return actual


# -- fixed helpers -------------------------------------------------------


def _is_reparse(info: os.stat_result) -> bool:
    """Whether one lstat/fstat result is a reparse point or symlink."""

    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT) or (
        stat.S_ISLNK(info.st_mode)
    )


def _safe_close(handle: int) -> None:
    """Close one handle without ever replacing an established outcome."""

    try:
        os.close(handle)
    except BaseException:
        pass


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe read rejection."""

    raise SidecarChildInputContentReadRejection(message) from None
