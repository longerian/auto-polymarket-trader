"""Private POSIX child-input content root initializer/verifier seam
(V3-04V3d4b2b1).

This module owns exactly one narrow filesystem seam of the frozen
private-root foundation
``docs/architecture/2026-10-19-v3-04v3d4b2b1-private-child-input-root-foundation.md``:
the module-private handoffs
``_initialize_private_sidecar_child_input_content_root`` and
``_verify_private_sidecar_child_input_content_root`` create — or
strictly revalidate — one private content root and nothing else. The
root is a newly created POSIX directory owned by the current
effective uid at mode ``0700``, holding exactly one versioned root
record bound to the directory's own device/inode identity and the two
fixed private ``0700`` namespace directories
``child-inputs/sha256``. The seam writes no child-input payload,
publication intent, or commit record; it can never return a
publication ``COMMITTED`` fact, recover a content publication, or
claim a content leaf — the per-unit content writer is a later
independently reviewed gate.

An absent root is created with one exclusive ``mkdir(0700)`` relative
to a pinned no-follow parent descriptor; the parent and every
ancestor must already exist as ordinary non-reparse directories, and
every ancestor must be non-writable by group/other or carry the
sticky bit (the ``/tmp`` trust model). The root record —
``.child-input-store-root.v1.json`` — is created exclusively at mode
``0600`` from 128 OS-CSPRNG bits plus the live owner and directory
identity, flushed, reopened no-follow, and proven byte-identical
before the root directory itself is flushed; each fixed subtree is
created at ``0700`` by exclusive ``mkdir`` followed by its parent
directory flush. Initialization is idempotent only for an already
valid private root record: a crashed partial initialization — an
empty private root or a partial, malformed, or oversized marker — is
``ROOT_INITIALIZATION_INCOMPLETE`` and is refused permanently with no
repair, removal, or adoption, while a valid record with absent fixed
subtrees is completed by creating only the exact missing subtrees. An
existing unmarked root, a foreign entry at the checked root and
``child-inputs`` directory levels, a wrong directory or file mode, a
hard-linked marker, a replaced root or marker identity, or a foreign
owner-uid record is a fixed conflict, and nothing is ever adopted,
repaired, or cleaned. A non-regular FIFO or device entry planted at
the marker name is opened non-blocking and rejected by the same
regular-file fact check, so no hostile entry can ever block the
bounded verification. Every call rechecks ownership, modes,
identities, file types, and no-follow status through pinned
descriptors, and the verified identity of the root, the record bytes,
and both namespace directories are compared again before any result
is returned. The shard level beneath ``sha256`` is deliberately not a
checked level of this slice: it belongs to the later content-writer
gate.

The root selection reuses the established d4b1 fences: the caller root
must be an explicit absolute path of one exact built-in type — a
plain ``str`` or one concrete ``pathlib`` flavor, never a subclass —
whose caller and strictly resolved spellings carry no production
``data`` tree component (case-folded, whether or not the tree exists)
and are lstat-walked so no symlink, junction, or reparse-point alias
is ever followed. On any platform that cannot provide the required
POSIX no-follow descriptor operations and the ``O_NOFOLLOW``,
``O_DIRECTORY``, and ``O_NONBLOCK`` flags themselves — Windows above
all, and any POSIX platform without the non-standard no-follow flags
— both operations fail with the one fixed durability rejection
before the first filesystem access, so no mutation is ever attempted
and no weaker open, follow, or blocking semantics are silently
substituted; the d4b1 read-only resolver remains available unchanged.

Every failure is one typed fixed value-free rejection raised in
normal flow outside every active OS-failure handler — a refused root,
an unsupported durability platform, an uninitialized root, a
permanently incomplete initialization, a pending namespace, or a
conflict — so neither ``__cause__`` nor ``__context__`` can carry a
raw filesystem error or its filename, and no path, identity, store
id, handle, or hostile exception text is ever exposed in a message,
repr, or chained context. No retry, repair, cleanup, or content
write follows any failure.

This module imports only the standard library and the persistence
error contract; it imports no application module, no scheduler, no
Agent, no Product Control, no CLI, no V2, and no trading surface, and
it performs no database, network, process, environment, or clock
access of any kind.
"""

from __future__ import annotations

import json
import os
import pathlib
import secrets
import stat
from pathlib import Path
from typing import NoReturn

from trader.persistence.errors import PersistenceError

#: The one fixed root-record file name of the private content root.
_RECORD_NAME = ".child-input-store-root.v1.json"

#: The exact schema marker of the versioned root record.
_ROOT_SCHEMA = "v3.sidecar-child-input-store-root.v1"

#: The one fixed identity kind binding a record to a POSIX directory.
_IDENTITY_KIND = "posix-dev-ino-v1"

#: The frozen root-record byte ceiling, before parse and after encode.
_MAX_ROOT_RECORD_BYTES = 1024

#: The private mode of the root and every fixed namespace directory.
_PRIVATE_DIRECTORY_MODE = 0o700

#: The private mode of the root record file.
_PRIVATE_FILE_MODE = 0o600

#: The group- and other-write bits an ancestor must never carry ...
_ANCESTOR_WRITE_BITS = 0o022

#: ... unless it is a sticky shared directory such as ``/tmp``.
_ANCESTOR_STICKY_BIT = 0o1000

#: The fixed first namespace component under the root.
_STORE_FIRST_COMPONENT = "child-inputs"

#: The fixed second namespace component under the first.
_STORE_SECOND_COMPONENT = "sha256"

#: The conservatively refused path-component spelling of any
#: production data tree, refused case-folded on both the caller and
#: the strictly resolved spelling without ever reading or mutating it.
_REFUSED_DATA_COMPONENT = "data"

#: The exact concrete ``pathlib`` path flavors accepted as a root
#: alongside the exact built-in ``str``: any subclass — whose
#: ``strip``, ``str``, ``parts``, or ``is_absolute`` behavior could be
#: hostile — is refused before one of its methods is ever invoked.
_CONCRETE_PATH_TYPES = frozenset(
    flavor
    for flavor in (
        Path,
        getattr(pathlib, "PosixPath", None),
        getattr(pathlib, "WindowsPath", None),
    )
    if isinstance(flavor, type)
)

#: Whether this platform provides the operations the private-root
#: protocol requires. POSIX alone is not sufficient: the protocol
#: needs relative no-follow opens and stats, relative exclusive
#: directory creation, and descriptor directory listing — AND the
#: ``O_NOFOLLOW``, ``O_DIRECTORY``, and ``O_NONBLOCK`` flags
#: themselves, because POSIX does not standardize the two no-follow
#: flags (they are widespread Unix extensions; ``O_NONBLOCK`` is
#: standard but the gate still requires its presence explicitly
#: rather than trusting the platform). A POSIX platform missing any
#: one of them, and every non-POSIX platform — Windows above all —
#: fails closed with the fixed durability rejection before the first
#: filesystem access, so no weaker open, follow, or blocking
#: semantics are ever silently substituted.
_ROOT_STORE_OPERATIONS = (
    os.name == "posix"
    and os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.mkdir in os.supports_dir_fd
    and os.listdir in os.supports_fd
    and getattr(os, "O_NOFOLLOW", None) is not None
    and getattr(os, "O_DIRECTORY", None) is not None
    and getattr(os, "O_NONBLOCK", None) is not None
)

_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)

_HEX_DIGITS = frozenset("0123456789abcdef")

_ROOT_REFUSED_TEXT = (
    "the private child input content root must be one explicit absolute "
    "path with a plain final component, beneath existing ordinary "
    "non-reparse directories whose caller and resolved spellings carry "
    "no production data tree component and whose every ancestor is not "
    "writable by group or other unless it is a sticky shared directory"
)

_DURABILITY_UNSUPPORTED_TEXT = (
    "the private child input content root protocol requires a platform "
    "and filesystem providing exclusive no-follow creation, stable file "
    "identity, and file and directory fsync; this platform or "
    "filesystem does not, so the operation fails closed"
)

_ROOT_NOT_INITIALIZED_TEXT = (
    "the selected private child input content root is absent and not "
    "initialized; only initialization may create it"
)

_ROOT_INITIALIZATION_INCOMPLETE_TEXT = (
    "the selected private child input content root is a permanently "
    "unusable partially initialized root; it is never repaired, "
    "removed, or adopted and a fresh absent path is required"
)

_ROOT_NAMESPACE_PENDING_TEXT = (
    "the selected root holds a valid private root record but its fixed "
    "child-inputs namespace directories are absent; only "
    "initialization may create them"
)

_ROOT_CONFLICT_TEXT = (
    "the selected root conflicts with the private child input content "
    "root protocol; nothing is adopted, repaired, removed, or claimed"
)

#: Private sentinels for exclusive-creation outcomes whose typed
#: rejection must be raised only after the except handler has
#: finished, so neither ``__cause__`` nor ``__context__`` can carry
#: the underlying value-bearing error or its filename.
_CREATED = object()
_EXISTS = object()


class SidecarChildInputContentRootStoreRejection(PersistenceError):
    """One typed fixed-secret-safe fail-closed root-store failure.

    The fixed message text names only the failure category — a
    refused root, an unsupported durability platform, an
    uninitialized root, a permanently incomplete initialization, a
    pending namespace, or a conflict. No rejected path, identity,
    store id, nonce, handle, or hostile exception text is ever
    echoed, and ``from None`` at every raise site suppresses
    exception chaining. The failure is never a statement about
    content publication: this seam publishes no payload, intent, or
    commit record and claims no content leaf.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


def _initialize_private_sidecar_child_input_content_root(
    root: object,
) -> tuple[str, str, str, str]:
    """Create or complete one private root; return its identity tuple.

    One bounded initialization: the selected root is fenced exactly
    like the d4b1 resolver, an absent root is created with one
    exclusive ``mkdir(0700)`` beneath a pinned no-follow parent, and
    the fresh root is completed — exclusive ``0600`` root record
    flushed and reverified byte-identical, root directory flushed,
    then each fixed ``0700`` namespace directory created exclusively
    and its parent flushed — or an existing root is replayed and,
    when its record is exactly valid, completed by creating only the
    exact missing subtrees. A crashed partial initialization is
    refused permanently; every foreign or conflicting fact fails
    closed; and the returned tuple is only the validated record
    identity — never a publication fact or capability.
    """

    resolved = _resolve_selected_root(root)
    parent_text = str(resolved.parent)
    name = resolved.name
    parent_fd = _open_pinned_directory(parent_text, None)
    if parent_fd is None or not _pinned_ordinary_directory(parent_fd):
        _reject(_ROOT_REFUSED_TEXT)
    try:
        outcome = _exclusive_mkdir(name, _PRIVATE_DIRECTORY_MODE, parent_fd)
        if outcome is None:
            _reject(_ROOT_REFUSED_TEXT)
        if outcome is _CREATED:
            _flush_or_refuse(parent_fd)
            return _complete_fresh_root(parent_fd, name)
        return _complete_existing_root(parent_fd, name, create_missing=True)
    finally:
        _safe_close(parent_fd)


def _verify_private_sidecar_child_input_content_root(
    root: object,
) -> tuple[str, str, str, str]:
    """Strictly revalidate one initialized private root, read-only.

    Zero creation, zero flush, zero mutation: the selected root is
    fenced exactly like initialization, then every root fact — the
    ordinary ``0700`` uid-owned directory, the exact canonical record
    bytes, the owner-uid and device/inode binding, the single-linked
    ``0600`` marker, and both fixed private namespace directories —
    is proven through pinned no-follow descriptors. The returned
    tuple is only the validated record identity; a later writer must
    reopen and independently revalidate every root fact itself.
    """

    resolved = _resolve_selected_root(root)
    parent_text = str(resolved.parent)
    name = resolved.name
    parent_fd = _open_pinned_directory(parent_text, None)
    if parent_fd is None or not _pinned_ordinary_directory(parent_fd):
        _reject(_ROOT_REFUSED_TEXT)
    try:
        return _complete_existing_root(parent_fd, name, create_missing=False)
    finally:
        _safe_close(parent_fd)


# -- the strict root-record codec ----------------------------------------


def _encode_root_record(
    store_id: object, owner_uid: object, device: object, file: object
) -> bytes:
    """The exact canonical bytes of one root record.

    Sorted keys, compact separators, non-escaped Unicode, and no NaN
    or infinities — the established strict codec profile — over
    exactly the frozen key set. The internally derived field values
    are fenced first, so no hostile value ever reaches the encoder.
    """

    if not (
        _is_lower_hex(store_id, 32, 32)
        and _is_lower_hex(owner_uid, 1, 16)
        and _is_lower_hex(device, 1, 16)
        and _is_lower_hex(file, 1, 16)
    ):
        _reject(_ROOT_REFUSED_TEXT)
    payload = {
        "$schema": _ROOT_SCHEMA,
        "owner_uid": owner_uid,
        "root_identity": {
            "kind": _IDENTITY_KIND,
            "device": device,
            "file": file,
        },
        "store_id": store_id,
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
    if blob is None or len(blob) > _MAX_ROOT_RECORD_BYTES:
        # The outcome is normalized and the typed rejection is raised
        # only after the except handler has finished, so neither
        # ``__cause__`` nor ``__context__`` can carry the raw encoder
        # error or its text.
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


def _decode_root_record(blob: object) -> tuple[str, str, str, str] | None:
    """Strictly decode one root record, or ``None``.

    Every noncanonical aspect of untrusted bytes rejects to ``None``:
    wrong or empty or oversized type, BOM, malformed UTF-8, unpaired
    surrogates, duplicate object keys, NaN or infinities, leading or
    trailing or insignificant whitespace, any differently ordered or
    spaced re-encoding, a wrong root type, a wrong schema or identity
    kind, an inexact key set, non-string fields, and every wrong-shape
    hex value. The result — when not ``None`` — is the exact decoded
    identity of byte-canonical input.
    """

    if type(blob) is not bytes or not blob or len(blob) > _MAX_ROOT_RECORD_BYTES:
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
        "store_id",
        "owner_uid",
        "root_identity",
    }:
        return None
    identity = decoded["root_identity"]
    if type(identity) is not dict or set(identity) != {
        "kind",
        "device",
        "file",
    }:
        return None
    if decoded["$schema"] != _ROOT_SCHEMA:
        return None
    if identity["kind"] != _IDENTITY_KIND:
        return None
    if not (
        _is_lower_hex(decoded["store_id"], 32, 32)
        and _is_lower_hex(decoded["owner_uid"], 1, 16)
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
        decoded["store_id"],
        decoded["owner_uid"],
        identity["device"],
        identity["file"],
    )


# -- the root selection boundary -----------------------------------------


def _resolve_selected_root(root: object) -> Path:
    """Resolve the selected root; refuse every uncontrolled spelling.

    The root must be caller-supplied, absolute, and of one exact
    built-in type — a plain ``str`` or one concrete ``pathlib``
    flavor — with a plain non-dot final component, so a hostile
    subclass is refused before any of its methods is invoked and the
    filesystem anchor itself is never selected. The conservative
    production-data refusal runs next, purely lexically on the caller
    spelling, before any resolution or stat. The platform gate
    follows: a platform without the required POSIX descriptor
    operations fails closed before the first filesystem access, so
    Windows never mutates or even stats anything. The caller spelling
    is then lstat-walked — every ancestor must be an ordinary
    non-reparse directory, and the root itself, when present, an
    ordinary directory — the path is strictly resolved, and the
    resolved spelling is re-fenced and re-walked before every
    ancestor is proven non-writable by group/other or sticky. Any
    failure — including the ``ValueError`` of an embedded NUL — is
    the one fresh fixed value-free typed root refusal.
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
    _refuse_data_components(candidate)
    if not candidate.name or candidate.name in (".", ".."):
        _reject(_ROOT_REFUSED_TEXT)
    if not _ROOT_STORE_OPERATIONS:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    if not _ordinary_root_ancestry(candidate):
        _reject(_ROOT_REFUSED_TEXT)
    resolved = _strictly_resolved(candidate)
    if (
        resolved is None
        or not resolved.is_absolute()
        or not resolved.name
        or resolved.name in (".", "..")
    ):
        _reject(_ROOT_REFUSED_TEXT)
    _refuse_data_components(resolved)
    if not _ordinary_root_ancestry(resolved):
        _reject(_ROOT_REFUSED_TEXT)
    if not _private_ancestry(resolved):
        _reject(_ROOT_REFUSED_TEXT)
    return resolved


def _strictly_resolved(candidate: Path) -> Path | None:
    """The strictly resolved spelling, or ``None`` when malformed."""

    try:
        return Path(os.path.realpath(str(candidate)))
    except (OSError, ValueError):
        return None


def _refuse_data_components(path: Path) -> None:
    """Refuse any production-data component of one absolute spelling."""

    for component in path.parts[1:]:
        if component.casefold() == _REFUSED_DATA_COMPONENT:
            _reject(_ROOT_REFUSED_TEXT)


def _ordinary_root_ancestry(path: Path) -> bool:
    """Whether every ancestor is ordinary and the root is absent or a
    plain directory.

    Every component from the anchor through the parent must lstat as
    an ordinary non-reparse directory; the final component — the root
    itself — may be absent (the fresh-root case) or must itself be an
    ordinary non-reparse directory. A symlink, junction, reparse
    point, file, unstat'able component, or malformed spelling
    normalizes to a plain ``False``.
    """

    current = path.anchor
    components = path.parts[1:]
    for index, component in enumerate(components):
        current = os.path.join(current, component)
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            return index == len(components) - 1
        except (OSError, ValueError):
            return False
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
            return False
    return True


def _private_ancestry(resolved: Path) -> bool:
    """Whether every ancestor of the resolved root is non-writable by
    group/other or a sticky shared directory.

    The one trust-anchor location rule of the private root: a group-
    or other-writable ancestor without the sticky bit could let
    another user replace the path, so it refuses closed; a sticky
    shared directory such as ``/tmp`` is the one allowed writable
    ancestor.
    """

    current = resolved.anchor
    for component in resolved.parts[1:-1]:
        current = os.path.join(current, component)
        try:
            info = os.lstat(current)
        except (OSError, ValueError):
            return False
        mode = stat.S_IMODE(info.st_mode)
        if mode & _ANCESTOR_WRITE_BITS and not mode & _ANCESTOR_STICKY_BIT:
            return False
    return True


# -- pinned descriptor primitives ----------------------------------------


def _open_pinned_directory(name: str, dir_fd: int | None) -> int | None:
    """Open one directory no-follow, absolute or relative.

    Any failure normalizes to ``None`` so the caller raises its typed
    rejection freshly in normal flow, never inside an active
    OS-failure handler.
    """

    try:
        if dir_fd is None:
            return os.open(name, os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY)
        return os.open(
            name,
            os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY,
            dir_fd=dir_fd,
        )
    except (OSError, ValueError):
        return None


def _fstat_or_none(fd: int) -> os.stat_result | None:
    """One descriptor's ``fstat``, or ``None`` on any failure."""

    try:
        return os.fstat(fd)
    except OSError:
        return None


def _pinned_ordinary_directory(fd: int) -> bool:
    """Whether the pinned descriptor is an ordinary directory."""

    info = _fstat_or_none(fd)
    return info is not None and stat.S_ISDIR(info.st_mode) and not _is_reparse(info)


def _is_private_directory(info: os.stat_result | None) -> bool:
    """Whether one stat result is the exact private directory fact."""

    return (
        info is not None
        and stat.S_ISDIR(info.st_mode)
        and not _is_reparse(info)
        and stat.S_IMODE(info.st_mode) == _PRIVATE_DIRECTORY_MODE
        and info.st_uid == os.geteuid()
    )


def _exclusive_mkdir(name: str, mode: int, dir_fd: int) -> object:
    """One exclusive ``mkdir``; ``_CREATED``, ``_EXISTS``, or ``None``."""

    try:
        os.mkdir(name, mode, dir_fd=dir_fd)
    except FileExistsError:
        return _EXISTS
    except (OSError, ValueError):
        return None
    return _CREATED


def _flush_or_refuse(fd: int) -> None:
    """Flush one pinned descriptor or fail closed on the durability
    category; success is never claimed for an unflushed fact.

    The flush outcome is normalized here and the typed rejection is
    raised only after the except handler has finished, so neither
    ``__cause__`` nor ``__context__`` can carry the raw OS error.
    """

    flushed = False
    try:
        os.fsync(fd)
        flushed = True
    except OSError:
        flushed = False
    if not flushed:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)


def _listed_entries(dir_fd: int) -> list[str] | None:
    """The pinned directory's entry names, or ``None`` unlisted."""

    try:
        return os.listdir(dir_fd)
    except OSError:
        return None


def _read_marker(dir_fd: int) -> tuple[os.stat_result, bytes] | None:
    """The marker's no-follow facts and bounded bytes, or ``None``.

    The marker is opened no-follow and non-blocking relative to the
    pinned root descriptor, so a planted FIFO or device entry at the
    marker name can never block the open or the read — the open
    returns immediately and the caller's regular-file fact check
    rejects the entry as the fixed conflict. A non-blocking regular
    file is unaffected, so genuine markers read exactly as before;
    the ``fstat`` and at most the record ceiling plus one byte are
    read through the one handle, and any failure — including the
    ``EAGAIN`` a non-regular non-blocking entry can raise —
    normalizes to ``None`` so the caller rejects freshly in normal
    flow.
    """

    try:
        fd = os.open(
            _RECORD_NAME,
            os.O_RDONLY | _BINARY | _NOFOLLOW | _NONBLOCK,
            dir_fd=dir_fd,
        )
    except (OSError, ValueError):
        return None
    try:
        info = _fstat_or_none(fd)
        blob = _bounded_read(fd)
    except OSError:
        return None
    finally:
        _safe_close(fd)
    if info is None:
        return None
    return info, blob


def _bounded_read(fd: int) -> bytes:
    """At most the record ceiling plus one byte, never more.

    Every read request is capped to the remaining allowance, so a
    growing or hostile marker is consumed at exactly the ceiling plus
    the one overflow byte and never streamed beyond it.
    """

    chunks: list[bytes] = []
    total = 0
    while True:
        allowance = _MAX_ROOT_RECORD_BYTES + 1 - total
        chunk = os.read(fd, min(4096, allowance))
        if not chunk:
            break
        total += len(chunk)
        chunks.append(chunk)
        if total > _MAX_ROOT_RECORD_BYTES:
            break
    return b"".join(chunks)


# -- the fresh root completion -------------------------------------------


def _complete_fresh_root(parent_fd: int, name: str) -> tuple[str, str, str, str]:
    """Complete one just-created root: record, flushes, subtrees."""

    root_fd = _open_pinned_directory(name, parent_fd)
    if root_fd is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    child_fd: int | None = None
    shard_fd: int | None = None
    try:
        info = _fstat_or_none(root_fd)
        if not _is_private_directory(info):
            _reject(_ROOT_CONFLICT_TEXT)
        root_identity = (info.st_dev, info.st_ino)
        owner_uid = format(os.geteuid(), "x")
        store_id = secrets.token_hex(16)
        blob = _encode_root_record(
            store_id,
            owner_uid,
            format(root_identity[0], "x"),
            format(root_identity[1], "x"),
        )
        _create_record_exclusively(root_fd, blob)
        _reverify_record_exactly(root_fd, blob)
        _flush_or_refuse(root_fd)
        entries = _listed_entries(root_fd)
        if entries != [_RECORD_NAME]:
            _reject(_ROOT_CONFLICT_TEXT)
        child_fd = _create_fixed_subtree(root_fd, _STORE_FIRST_COMPONENT)
        child_identity = _pinned_identity(child_fd)
        if _listed_entries(child_fd) != []:
            _reject(_ROOT_CONFLICT_TEXT)
        shard_fd = _create_fixed_subtree(child_fd, _STORE_SECOND_COMPONENT)
        shard_identity = _pinned_identity(shard_fd)
        _final_revalidation(
            parent_fd,
            name,
            root_fd,
            child_fd,
            shard_fd,
            blob,
            root_identity,
            child_identity,
            shard_identity,
        )
        return (
            store_id,
            owner_uid,
            format(root_identity[0], "x"),
            format(root_identity[1], "x"),
        )
    finally:
        if shard_fd is not None:
            _safe_close(shard_fd)
        if child_fd is not None:
            _safe_close(child_fd)
        _safe_close(root_fd)


def _create_record_exclusively(root_fd: int, blob: bytes) -> None:
    """Create the marker exclusively at ``0600``, write and flush it."""

    fd: int | None = None
    try:
        fd = os.open(
            _RECORD_NAME,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY | _NOFOLLOW,
            _PRIVATE_FILE_MODE,
            dir_fd=root_fd,
        )
    except (OSError, ValueError):
        fd = None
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


def _write_all(fd: int, blob: bytes) -> bool:
    """Write every byte; ``False`` on any failure, never a partial
    claim."""

    try:
        view = memoryview(blob)
        offset = 0
        while offset < len(blob):
            count = os.write(fd, view[offset:])
            if not count:
                return False
            offset += count
        return True
    except (OSError, ValueError):
        return False


def _reverify_record_exactly(root_fd: int, blob: bytes) -> None:
    """Reopen the fresh marker no-follow and prove it byte-identical."""

    loaded = _read_marker(root_fd)
    if loaded is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    info, actual = loaded
    if actual != blob or not _marker_facts_hold(info):
        _reject(_DURABILITY_UNSUPPORTED_TEXT)


def _marker_facts_hold(info: os.stat_result) -> bool:
    """Whether one marker stat is the exact private ``0600`` fact."""

    return (
        stat.S_ISREG(info.st_mode)
        and not _is_reparse(info)
        and info.st_nlink == 1
        and stat.S_IMODE(info.st_mode) == _PRIVATE_FILE_MODE
        and info.st_uid == os.geteuid()
    )


def _create_fixed_subtree(dir_fd: int, name: str) -> int:
    """Create one fixed subtree exclusively and flush its parent."""

    outcome = _exclusive_mkdir(name, _PRIVATE_DIRECTORY_MODE, dir_fd)
    if outcome is not _CREATED:
        _reject(_ROOT_CONFLICT_TEXT)
    _flush_or_refuse(dir_fd)
    child_fd = _open_pinned_directory(name, dir_fd)
    if child_fd is None:
        _reject(_DURABILITY_UNSUPPORTED_TEXT)
    if not _is_private_directory(_fstat_or_none(child_fd)):
        _safe_close(child_fd)
        _reject(_ROOT_CONFLICT_TEXT)
    return child_fd


def _pinned_identity(fd: int) -> tuple[int, int]:
    """The pinned descriptor's private directory identity."""

    info = _fstat_or_none(fd)
    if not _is_private_directory(info):
        _reject(_ROOT_CONFLICT_TEXT)
    return (info.st_dev, info.st_ino)


# -- the existing root inspection and completion -------------------------


def _complete_existing_root(
    parent_fd: int, name: str, *, create_missing: bool
) -> tuple[str, str, str, str]:
    """Strictly classify one existing root; complete it only when
    ``create_missing`` and its record is exactly valid."""

    root_fd = _open_pinned_directory(name, parent_fd)
    if root_fd is None:
        _classify_absent_root(name, parent_fd)
    child_fd: int | None = None
    shard_fd: int | None = None
    try:
        root_identity = _pinned_identity(root_fd)
        entries = _listed_entries(root_fd)
        if entries is None or not set(entries) <= {
            _RECORD_NAME,
            _STORE_FIRST_COMPONENT,
        }:
            _reject(_ROOT_CONFLICT_TEXT)
        if _RECORD_NAME not in entries:
            if entries:
                _reject(_ROOT_CONFLICT_TEXT)
            _reject(_ROOT_INITIALIZATION_INCOMPLETE_TEXT)
        store_id, owner_uid, device, file = _validated_existing_record(
            root_fd, root_identity
        )
        if create_missing:
            # The crash-row continuation: complete the pending root
            # directory flush before any subtree work.
            _flush_or_refuse(root_fd)
        child_fd, child_entries = _fixed_subtree_state(
            root_fd,
            entries,
            _STORE_FIRST_COMPONENT,
            create_missing=create_missing,
        )
        child_identity = _pinned_identity(child_fd)
        if not set(child_entries) <= {_STORE_SECOND_COMPONENT}:
            _reject(_ROOT_CONFLICT_TEXT)
        shard_fd, _ = _fixed_subtree_state(
            child_fd,
            child_entries,
            _STORE_SECOND_COMPONENT,
            create_missing=create_missing,
        )
        shard_identity = _pinned_identity(shard_fd)
        blob = _canonical_existing_record_blob(root_fd)
        _final_revalidation(
            parent_fd,
            name,
            root_fd,
            child_fd,
            shard_fd,
            blob,
            root_identity,
            child_identity,
            shard_identity,
        )
        return (store_id, owner_uid, device, file)
    finally:
        if shard_fd is not None:
            _safe_close(shard_fd)
        if child_fd is not None:
            _safe_close(child_fd)
        _safe_close(root_fd)


def _classify_absent_root(name: str, parent_fd: int) -> NoReturn:
    """Classify an unopenable root: absent, or a fixed conflict.

    Only a genuinely absent root is the not-initialized observation;
    any statable object — a file, symlink, or reparse alias — or an
    unstatable spelling is a foreign object and a fixed conflict.
    """

    absent = False
    try:
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        absent = True
    except (OSError, ValueError):
        absent = False
    if absent:
        _reject(_ROOT_NOT_INITIALIZED_TEXT)
    _reject(_ROOT_CONFLICT_TEXT)


def _validated_existing_record(
    root_fd: int, root_identity: tuple[int, int]
) -> tuple[str, str, str, str]:
    """Load, strictly decode, and cross-check the existing marker."""

    loaded = _read_marker(root_fd)
    if loaded is None:
        _reject(_ROOT_CONFLICT_TEXT)
    info, blob = loaded
    if not _marker_facts_hold(info):
        _reject(_ROOT_CONFLICT_TEXT)
    decoded = _decode_root_record(blob)
    if decoded is None:
        # A partial, malformed, or oversized marker is exactly the
        # crashed initialization state: permanently incomplete, never
        # repaired or readopted.
        _reject(_ROOT_INITIALIZATION_INCOMPLETE_TEXT)
    store_id, owner_uid, device, file = decoded
    if (int(device, 16), int(file, 16)) != root_identity or owner_uid != format(
        os.geteuid(), "x"
    ):
        # A record bound to another root or owner models a replaced
        # root or marker identity: never adopted.
        _reject(_ROOT_CONFLICT_TEXT)
    return decoded


def _canonical_existing_record_blob(root_fd: int) -> bytes:
    """The existing marker's exact on-disk bytes for revalidation."""

    loaded = _read_marker(root_fd)
    if loaded is None:
        _reject(_ROOT_CONFLICT_TEXT)
    return loaded[1]


def _fixed_subtree_state(
    dir_fd: int,
    entries: list[str],
    name: str,
    *,
    create_missing: bool,
) -> tuple[int, list[str]]:
    """Open one fixed subtree, creating it only when authorized.

    When the subtree is present it is opened no-follow, proven the
    exact private directory, and its parent flushed before use — the
    crash-row revalidation of a subtree created before its parent's
    flush. When absent, read-only verification classifies the pending
    namespace, while initialization creates only this one missing
    subtree and flushes the parent.
    """

    if name in entries:
        child_fd = _open_pinned_directory(name, dir_fd)
        info = _fstat_or_none(child_fd) if child_fd is not None else None
        if child_fd is None or not _is_private_directory(info):
            _safe_close(child_fd)
            _reject(_ROOT_CONFLICT_TEXT)
        if create_missing:
            _flush_or_refuse(dir_fd)
        return child_fd, _required_entries(child_fd)
    if not create_missing:
        _reject(_ROOT_NAMESPACE_PENDING_TEXT)
    child_fd = _create_fixed_subtree(dir_fd, name)
    return child_fd, _required_entries(child_fd)


def _required_entries(dir_fd: int) -> list[str]:
    """The opened directory's entries, or the conflict refusal."""

    entries = _listed_entries(dir_fd)
    if entries is None:
        _reject(_ROOT_CONFLICT_TEXT)
    return entries


def _final_revalidation(
    parent_fd: int,
    name: str,
    root_fd: int,
    child_fd: int,
    shard_fd: int,
    blob: bytes,
    root_identity: tuple[int, int],
    child_identity: tuple[int, int],
    shard_identity: tuple[int, int],
) -> None:
    """Recheck every pinned fact before any identity is returned."""

    for fd, identity in (
        (root_fd, root_identity),
        (child_fd, child_identity),
        (shard_fd, shard_identity),
    ):
        info = _fstat_or_none(fd)
        if not _is_private_directory(info) or (info.st_dev, info.st_ino) != (identity):
            _reject(_ROOT_CONFLICT_TEXT)
    reopened = _open_pinned_directory(name, parent_fd)
    info = _fstat_or_none(reopened) if reopened is not None else None
    if reopened is not None:
        _safe_close(reopened)
    if not _is_private_directory(info) or (info.st_dev, info.st_ino) != (root_identity):
        _reject(_ROOT_CONFLICT_TEXT)
    loaded = _read_marker(root_fd)
    if loaded is None or loaded[1] != blob or not _marker_facts_hold(loaded[0]):
        _reject(_ROOT_CONFLICT_TEXT)
    root_entries = _listed_entries(root_fd)
    child_entries = _listed_entries(child_fd)
    if root_entries is None or child_entries is None:
        _reject(_ROOT_CONFLICT_TEXT)
    if set(root_entries) != {
        _RECORD_NAME,
        _STORE_FIRST_COMPONENT,
    }:
        _reject(_ROOT_CONFLICT_TEXT)
    if set(child_entries) != {_STORE_SECOND_COMPONENT}:
        _reject(_ROOT_CONFLICT_TEXT)


# -- fixed helpers -------------------------------------------------------


def _is_lower_hex(value: object, minimum: int, maximum: int) -> bool:
    """Whether one value is exact lowercase ASCII hex of bounded length."""

    return (
        type(value) is str
        and minimum <= len(value) <= maximum
        and all(char in _HEX_DIGITS for char in value)
    )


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
    """Raise the typed fixed-secret-safe root-store rejection."""

    raise SidecarChildInputContentRootStoreRejection(message) from None
