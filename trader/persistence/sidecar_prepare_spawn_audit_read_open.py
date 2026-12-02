"""V3-06U read-only explicit-path opener for the PREPARE/SPAWN audit
scene repository.

One narrow context-managed factory —
:meth:`open_read_only_sidecar_prepare_spawn_audit_repository` — that
opens one already-existing, current-identity/current-schema isolated
V3 SQLite file strictly read-only and yields exactly the existing
V3-04V3e1a ``SidecarPrepareSpawnAuditReadRepository`` over that one
connection, so an already-exited writer's durable PREPARE/SPAWN
evidence can be audited after the fact without a second
``CandidateStore`` (an ``open`` initializes/migrates and is therefore
never safe for a post-exit read).

The opener accepts only a caller-supplied filesystem path to an
already-existing regular file. It reuses the existing explicit-path
and live-V2 refusal boundary of ``trader.persistence.store``
verbatim — blank or malformed input, SQLite URI text, in-memory
names, and other aliases never reach a connection — then
canonicalizes the path and connects through the percent-safe absolute
``Path.as_uri() + "?mode=ro"`` URI; ``immutable=1`` is never used. An
unresolvable or cyclic path — a symlink loop included — is refused
with one fixed value-free unsafe-path error at the same boundary. It
calls no initialization and no migration, reusing only
``schema.validate_existing_store`` and the existing V3 identity/path
validation, and rejects a non-SQLite file, a foreign/V2 identity, an
old/future/malformed schema, a pre-existing ``-journal``/``-wal``/
``-shm`` sibling — a dangling symlink included — and any unsupported
journal mode with fixed value-free errors — never a path, raw SQLite
text, token, or credential. A WAL-format file is refused through one
read-only
header probe before any connection opens, because even a ``mode=ro``
connection to a WAL database may create the ``-wal``/``-shm`` index
files it needs — the one state change this opener must never
perform. It enables and verifies ``PRAGMA query_only = ON`` and
``PRAGMA foreign_keys = ON`` before constructing the repository
through its existing private capability, yields only that repository,
and closes the connection on normal exit and on every failure path.
It never creates a missing database, journal, WAL, SHM, parent
directory, or any other file, and it owns no read-write fallback,
repair, or checkpoint.

The guarantee is intentionally bounded to a stable
already-exited-writer file: the ordinary closed-writer V3 state —
rollback journal mode with no sidecar sibling present — is the one
supported state. A concurrent same-identity writer or a journal-mode
transition racing the opener's pre-open observations is outside the
opener's guarantee, and no zero-sidecar-write claim is made under
such a race. A ``mode=ro``/query-only open is not a database or
filesystem atomic snapshot, and the audit composition called through
the yielded repository keeps its frozen sequential
SQLite-scene-first, filesystem-second observation semantics.

This module owns no writer, capability, or generic path opener and
must not be imported by any scheduler, Agent, Product Control, CLI,
V2, or trading module.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import stat
from collections.abc import Iterator
from pathlib import Path

from trader.persistence.errors import V3StoreIdentityError, V3StorePathError
from trader.persistence.schema import validate_existing_store
from trader.persistence.sidecar_prepare_spawn_audit_read import (
    _PREPARE_SPAWN_AUDIT_READ_REPOSITORY_CAPABILITY,
    SidecarPrepareSpawnAuditReadRepository,
)
from trader.persistence.store import (
    _reject_live_v2_path,
    _require_explicit_path,
)

__all__ = ["open_read_only_sidecar_prepare_spawn_audit_repository"]

#: The refusal for every non-plain-path input shape: SQLite URI text,
#: in-memory names, query strings, and other unsupported aliases are
#: refused before any filesystem observation, with no input value
#: echoed.
_ALIAS_REFUSED_TEXT = (
    "the read-only prepare/spawn audit opener requires one explicit "
    "plain filesystem path to an already-existing isolated V3 store "
    "file; SQLite URI text, in-memory names, and other unsupported "
    "aliases are refused"
)

#: The refusal for a path that does not resolve to an existing entry
#: (or whose resolution cannot be proven): a missing input is never
#: created and never opened, and no path value is echoed.
_MISSING_FILE_TEXT = (
    "the read-only prepare/spawn audit opener requires the explicit "
    "path to name one already-existing regular file; a missing or "
    "unresolvable path is refused and never created"
)

#: The refusal for an existing entry that is not one regular file — a
#: directory, device, socket, or other special entry.
_NOT_REGULAR_FILE_TEXT = (
    "the read-only prepare/spawn audit opener requires the explicit "
    "path to name one already-existing regular file; a directory or "
    "other non-regular entry is refused"
)

#: The refusal for any pre-existing rollback-journal, WAL, or shared-
#: memory sibling beside the named file: the one supported state is
#: the ordinary closed-writer V3 state with no sidecar sibling
#: present, and the opener never deletes, checkpoints, or opens any
#: sibling.
_SIDECAR_SIBLING_PRESENT_TEXT = (
    "the read-only prepare/spawn audit opener refuses a store file "
    "that carries a pre-existing journal, WAL, or shared-memory "
    "sibling; the opener never deletes, checkpoints, or opens any "
    "such sibling"
)

#: The refusal re-raised when the reused live-V2 boundary rejects the
#: path: that existing boundary's own message names the live V2 path,
#: so this opener surfaces only this fresh fixed value-free text of
#: the same category instead. The boundary itself stays unchanged and
#: still runs before anything is opened.
_LIVE_V2_REFUSED_TEXT = (
    "the read-only prepare/spawn audit opener refuses the canonical "
    "live V2 runtime database path, including symlink aliases, in "
    "every mode; one explicit non-live isolated V3 store path is "
    "required"
)

#: The refusal for any path whose canonicalization fails — a symlink
#: loop (``Path.resolve`` raises a path-bearing ``RuntimeError``),
#: or any other resolution failure escaping the reused boundary's own
#: ``OSError`` fallback. The refusal names no path and never claims a
#: live database: it is exactly an unresolvable/unsafe-path
#: observation.
_UNSAFE_PATH_TEXT = (
    "the read-only prepare/spawn audit opener could not resolve the "
    "explicit path to one regular isolated V3 store file; an "
    "unresolvable or cyclic path is refused and never opened"
)

#: The refusal for any journal mode other than the ordinary
#: closed-writer rollback-journal mode: a WAL or otherwise
#: non-ordinary journaling state is outside the opener's bounded
#: guarantee and is never repaired or checkpointed.
_JOURNAL_MODE_UNSUPPORTED_TEXT = (
    "the read-only prepare/spawn audit opener supports only the "
    "ordinary closed-writer rollback-journal state of the isolated "
    "V3 store; any other journal mode is refused and never changed"
)

#: The refusal for a file that is not a readable SQLite database.
_NOT_SQLITE_TEXT = (
    "the read-only prepare/spawn audit opener could not read the "
    "named file as a SQLite database; no raw failure text is exposed"
)

#: The refusal when the read-only connection itself cannot be opened.
_NOT_OPENABLE_TEXT = (
    "the read-only prepare/spawn audit opener could not open the "
    "named file read-only; no raw failure text is exposed"
)

#: The refusal for every identity/schema rejection of the reused V3
#: validation: a foreign or V2 identity, an old, future, or malformed
#: schema, or a mixed-marker file is refused with one fixed text and
#: never repaired, migrated, or upgraded.
_IDENTITY_UNUSABLE_TEXT = (
    "the read-only prepare/spawn audit opener accepts only a current-"
    "identity current-schema isolated V3 store file; foreign, V2, "
    "mixed, old, future, or malformed stores are refused and never "
    "migrated or repaired"
)

#: The refusal when either connection guard could not be enabled and
#: verified exactly: the repository is constructed only over a
#: connection whose query-only and foreign-keys settings are both
#: proven enabled.
_PRAGMA_UNVERIFIED_TEXT = (
    "the read-only prepare/spawn audit opener could not enable and "
    "verify the read-only connection guards; no repository is "
    "constructed"
)

#: The one supported journal mode: the ordinary closed-writer
#: rollback-journal state every ``CandidateStore.open`` leaves behind.
_SUPPORTED_JOURNAL_MODE = "delete"

#: The sidecar sibling suffixes refused before any connection opens.
_SIDECAR_SIBLING_SUFFIXES = ("-journal", "-wal", "-shm")


def _require_plain_store_file_path(path: str | Path) -> Path:
    """Refuse every non-plain-path input shape before any open.

    Reuses the existing explicit-path boundary verbatim for blank and
    malformed input, then refuses SQLite URI text, in-memory names,
    query strings, and other unsupported aliases — every refusal is a
    fixed value-free error raised before any filesystem observation
    beyond the boundary's own canonicalization. The alias fence runs
    on the raw caller spelling, because ``pathlib`` collapses URI
    separators (``sqlite:///x`` becomes ``sqlite:/x``) and would
    otherwise smuggle URI text through as a plain path.
    """

    store_path = _require_explicit_path(path)
    raw = path if type(path) is str else str(store_path)
    lowered = raw.strip().lower()
    if (
        lowered.startswith("file:")
        or lowered.startswith(":memory:")
        or "?" in raw
        or "://" in raw
        or "\x00" in raw
    ):
        raise V3StorePathError(_ALIAS_REFUSED_TEXT)
    return store_path


def _canonical_regular_file(store_path: Path) -> Path:
    """Canonicalize the path and require one existing regular file.

    Never creates anything: an unresolvable, missing, or cyclic path,
    and any entry that is not one regular file, is refused with fixed
    value-free text before a connection is attempted. The refusals
    are raised only after the handler has finished, so no underlying
    ``OSError`` or symlink-loop ``RuntimeError`` — and no path either
    carries — can survive as a hidden ``__context__``.
    """

    canonical = store_path
    info = None
    stat_failed = False
    resolve_failed = False
    try:
        canonical = store_path.resolve()
        info = os.stat(canonical)
    except OSError:
        stat_failed = True
    except RuntimeError:
        # ``Path.resolve()`` raises a path-bearing RuntimeError for a
        # symlink loop; it is the fixed unsafe-path refusal, never a
        # missing-file claim and never a leaked path.
        resolve_failed = True
    if resolve_failed:
        raise V3StorePathError(_UNSAFE_PATH_TEXT)
    if stat_failed:
        raise V3StorePathError(_MISSING_FILE_TEXT)
    if not stat.S_ISREG(info.st_mode):
        raise V3StorePathError(_NOT_REGULAR_FILE_TEXT)
    return canonical


def _require_rollback_journal_header(canonical: Path) -> None:
    """Refuse a WAL-format header before any connection opens.

    A SQLite file records its journal family in header bytes 18/19
    (write/read format version: 1 rollback, 2 WAL). A WAL-format file
    must be refused before connecting, because even a ``mode=ro``
    connection to a WAL database may create the ``-wal``/``-shm``
    sidecar files it needs for its index — the one state change this
    opener must never perform. The probe is one ``O_RDONLY`` read of
    the first 20 bytes: it creates nothing, and a file too short or
    unreadable to judge simply flows on to the connection-stage
    probes that classify it.
    """

    descriptor = None
    header = b""
    read_failed = False
    try:
        descriptor = os.open(canonical, os.O_RDONLY)
        header = os.read(descriptor, 20)
    except OSError:
        read_failed = True
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
    if (
        not read_failed
        and len(header) >= 20
        and (header[18] == 2 or header[19] == 2)
    ):
        raise V3StoreIdentityError(
            _JOURNAL_MODE_UNSUPPORTED_TEXT,
            reason="journal_mode_unsupported",
        )


def _require_no_sidecar_sibling(canonical: Path) -> None:
    """Refuse any pre-existing journal/WAL/SHM sibling, fail-closed.

    Presence is observed without following the link — a dangling
    ``-journal``/``-wal``/``-shm`` symlink is a refused sibling too,
    never an invisible one — and any uncertainty about the
    observation fails closed the same way.
    """

    for suffix in _SIDECAR_SIBLING_SUFFIXES:
        sibling = Path(str(canonical) + suffix)
        try:
            present = os.path.lexists(sibling)
        except OSError:
            present = True
        if present:
            raise V3StorePathError(_SIDECAR_SIBLING_PRESENT_TEXT)


def _connect_read_only_audit_repository(
    canonical: Path,
) -> tuple[sqlite3.Connection, SidecarPrepareSpawnAuditReadRepository]:
    """Open the one read-only connection; build the one repository.

    Every staged failure — an unopenable file, a non-SQLite file, an
    unsupported journal mode, every identity/schema rejection of the
    reused V3 validation, and an unverifiable connection guard — is
    recorded and raised as one fresh fixed value-free error of its own
    category only after the failing handler has finished, so neither a
    ``__cause__`` nor a ``__context__`` can carry any caught
    exception, path, or raw SQLite text. The connection is closed on
    every failure path — the staged refusals through the cleanup below
    and any unexpected failure through the same cleanup before the
    original error propagates — and the yielded repository is the only
    value that ever leaves this module.
    """

    failure: tuple[str, str] | None = None
    conn: sqlite3.Connection | None = None
    repository: SidecarPrepareSpawnAuditReadRepository | None = None
    try:
        try:
            conn = sqlite3.connect(
                canonical.as_uri() + "?mode=ro",
                uri=True,
                isolation_level=None,
            )
        except sqlite3.Error:
            conn = None
            failure = (_NOT_OPENABLE_TEXT, "not_openable")
        if failure is None:
            conn.row_factory = sqlite3.Row
            # One read-only readability probe doubles as the journal
            # mode observation: a non-SQLite file fails its first
            # query here and never reaches the identity validation.
            journal_row = None
            try:
                journal_row = conn.execute("PRAGMA journal_mode").fetchone()
            except sqlite3.Error:
                failure = (_NOT_SQLITE_TEXT, "not_sqlite")
        if failure is None:
            journal_mode = journal_row[0] if journal_row is not None else None
            if (
                type(journal_mode) is not str
                or journal_mode.lower() != _SUPPORTED_JOURNAL_MODE
            ):
                failure = (
                    _JOURNAL_MODE_UNSUPPORTED_TEXT,
                    "journal_mode_unsupported",
                )
        if failure is None:
            try:
                validate_existing_store(conn)
            except V3StoreIdentityError:
                failure = (
                    _IDENTITY_UNUSABLE_TEXT,
                    "identity_or_schema_unsupported",
                )
            except sqlite3.Error:
                failure = (_NOT_SQLITE_TEXT, "not_sqlite")
        if failure is None:
            query_only_row = None
            foreign_keys_row = None
            try:
                conn.execute("PRAGMA query_only = ON")
                conn.execute("PRAGMA foreign_keys = ON")
                query_only_row = conn.execute("PRAGMA query_only").fetchone()
                foreign_keys_row = (
                    conn.execute("PRAGMA foreign_keys").fetchone()
                )
            except sqlite3.Error:
                # Every SQLite failure from enabling or verifying the
                # two connection guards — not only from the verifying
                # reads — is the one staged fixed refusal; the handler
                # finishes before the fresh error is raised, so no raw
                # exception text or context can survive.
                failure = (_PRAGMA_UNVERIFIED_TEXT, "guards_unverified")
            if failure is None and (
                query_only_row is None
                or int(query_only_row[0]) != 1
                or foreign_keys_row is None
                or int(foreign_keys_row[0]) != 1
            ):
                failure = (_PRAGMA_UNVERIFIED_TEXT, "guards_unverified")
        if failure is None:
            try:
                repository = SidecarPrepareSpawnAuditReadRepository(
                    conn, _PREPARE_SPAWN_AUDIT_READ_REPOSITORY_CAPABILITY
                )
            except V3StoreIdentityError:
                failure = (
                    _IDENTITY_UNUSABLE_TEXT,
                    "identity_or_schema_unsupported",
                )
            except sqlite3.Error:
                # The repository's own construction re-runs the store
                # identity validation and its foreign-keys read over
                # this same connection; every SQLite failure there is
                # the one staged fixed value-free not-readable
                # refusal raised after this handler — never the raw
                # error text through the outer fence.
                failure = (_NOT_SQLITE_TEXT, "not_sqlite")
    except BaseException:
        # Any unexpected failure closes the connection and propagates
        # the original error unchanged; no staged refusal may survive
        # as a hidden context of a different category.
        repository = None
        failure = None
        raise
    finally:
        if repository is None and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    if repository is None:
        if failure is not None:
            text, reason = failure
            raise V3StoreIdentityError(text, reason=reason) from None
        # Unreachable by construction: every path either constructed
        # the repository, recorded a staged refusal, or re-raised.
        raise V3StoreIdentityError(
            _NOT_OPENABLE_TEXT, reason="not_openable"
        ) from None
    return conn, repository


@contextlib.contextmanager
def open_read_only_sidecar_prepare_spawn_audit_repository(
    path: str | Path,
) -> Iterator[SidecarPrepareSpawnAuditReadRepository]:
    """Yield the one read-only PREPARE/SPAWN audit repository.

    ``path`` must name one already-existing regular isolated V3 store
    file in the ordinary closed-writer rollback-journal state; see the
    module docstring for the full refusal catalog and the bounded
    guarantee. The context manager yields exactly the existing
    ``SidecarPrepareSpawnAuditReadRepository`` — never a
    ``CandidateStore``, connection, other repository, capability
    token, generic path opener, or mutator — and closes the underlying
    connection on normal exit and on every exception path.
    """

    store_path = _require_plain_store_file_path(path)
    live_guard_failed = False
    resolution_failed = False
    try:
        _reject_live_v2_path(store_path)
    except V3StorePathError:
        live_guard_failed = True
    except (OSError, RuntimeError):
        # ``Path.resolve()`` inside the reused boundary raises a
        # path-bearing ``RuntimeError`` for a symlink loop (the
        # boundary's own ``OSError`` fallback covers only the OSError
        # shapes); the loop is an unsafe-path observation here, never
        # a live-database claim and never a leaked path.
        resolution_failed = True
    if live_guard_failed:
        # Raised only after the handler has finished: the reused
        # boundary's own rejection names the live V2 path, so neither
        # a ``__cause__`` nor a ``__context__`` may carry that
        # value-bearing error and only the fresh fixed value-free
        # refusal of the same category survives.
        raise V3StorePathError(_LIVE_V2_REFUSED_TEXT)
    if resolution_failed:
        # Raised only after the handler has finished, with no path,
        # cause, or context of the resolution failure.
        raise V3StorePathError(_UNSAFE_PATH_TEXT)
    canonical = _canonical_regular_file(store_path)
    _require_no_sidecar_sibling(canonical)
    _require_rollback_journal_header(canonical)
    conn, repository = _connect_read_only_audit_repository(canonical)
    try:
        yield repository
    finally:
        try:
            conn.close()
        except Exception:
            pass
