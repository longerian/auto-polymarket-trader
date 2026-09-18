"""V3-04B Product Control store snapshot adapter (read-only).

This module owns exactly one authority boundary: turning one
explicitly supplied, already-open, already-validated isolated V3
``CandidateStore`` into the pinned :class:`ProductControlSnapshot`
values the V3-04A read facade consumes, through one private read-only
SQLite connection. It is the concrete read-only implementation of the
04A ``ProductControlReadPort`` protocol; it mutates nothing, migrates
nothing, decides no overdue/lease/retry/eligibility or
required-action policy, and grants no Candidate, DomainJob,
scheduling, approval, or capital capability.

The constructor accepts exactly three inputs: the exact supplied
``CandidateStore`` (never a caller-supplied path, never a default or
environment location, never V2 ``Storage``), a bounded retention
integer in 2..256 inclusive (default 16, bool rejected), and an
injected UTC clock that is the adapter's sole time source. The
adapter derives the bound file from the supplied store's exact own
path, opens only its own private ``mode=ro`` URI connection with
``PRAGMA query_only = ON`` over that file, binds the file's exact
filesystem identity at construction and re-proves it before every
capture, probes the supplied store's connection exactly once at
construction and never uses it again, and guards the private
connection, the retained-snapshot cache, and the generation counter
behind exactly one adapter-owned ``threading.RLock``.

``load(None)`` performs one complete current capture inside a single
deferred SQLite read transaction — source-identity re-proof, the
foreign-key check, full authoritative reads, and strict
reconstruction — so concurrent writer commits can interleave between
captures but never inside one. ``load(exact_id)`` is cache-only: the
exact retained object or ``None``, never a reread, never a
reconstruction, never a rebinding. Unchanged truth (a freshly
captured digest equal to the current digest) returns the exact same
cached snapshot object without calling the clock or consuming
capacity; changed truth calls the clock exactly once, increments the
adapter-local generation, and mints the ``pcv1-`` snapshot id over
the canonical envelope of exactly schema, source digest,
``captured_at``, and generation. The retained-snapshot FIFO is
bounded and in-memory only; eviction, adapter restart, and a fresh
adapter make old ids unavailable.

Every public failure is one of the fixed-text, secret-safe 04A
exceptions — source unavailability or authoritative corruption —
raised with no active exception context, so neither ``__cause__`` nor
``__context__`` is ever set on a raised public failure, and no value,
path, id, key, token, nonce, ref, hash, payload, or raw SQLite text
can reach any traceback rendering.

The full authoritative capture is wired end to end: the source
binding (bound-file derivation from the supplied store, the one-time
store probe, the private read-only connection, and the
construction-time filesystem identity binding), the per-capture
current identity/ledger/table-shape proof, the full authoritative row
reads, the source digest, the strict receipt and publication
reconstruction (exact bundle shape, decode-every-row, unique
publication ids, and the exact intent/commit join), the strict
candidate reconstruction (decode-every-row over the full
candidates/candidate_events/legacy_imports captures through the
shared strict row decoders, native and imported origin anchoring, the
exact per-candidate version sequence and head equality, imported
trade-authority enforcement, and kernel-replayed event proofs with
exact event and semantic-fingerprint equality ending at the exact
projection), and the strict job reconstruction (decode-every-row over
the full jobs/job_transition_events/job_due_selections captures
through the shared strict codecs, unique job, event, and selection
ids, every event bound to a present job, the complete chain and head
proof for every job through the shared chain validator, and every due
selection's none/event link proven through the shared semantic link
validator) — so every current capture either reconstructs the whole
authoritative truth or fails closed. V3-04C derives each proven
candidate's typed timeline — origin, anchor, and the ordered safe
event reads — from that same completed lineage proof inside the same
transaction, with no second decode, query, connection, or policy;
the timelines are deterministic projections of the same raw rows and
never alter the source digest or the minted snapshot id.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import TracebackType
from typing import NoReturn

from trader.application.product_control_read import (
    PRODUCT_CONTROL_READ_CONTRACT_VERSION,
    CandidateOrigin,
    CandidateTimeline,
    CandidateTimelineEventRead,
    ProductControlSnapshot,
    ProductControlSourceCorrupt,
    ProductControlSourceUnavailable,
)
from trader.domain.candidate import (
    CAPITAL_TERMINAL_STATES,
    Candidate,
    CandidateIdentity,
)
from trader.domain.candidate_events import CandidateTransition
from trader.domain.transitions import (
    CandidateDomainError,
    apply_candidate_transition,
)
from trader.jobs.job import DomainJob
from trader.persistence import (
    IMPORT_FORBIDDEN_TARGET_STATES,
    ORIGIN_LEGACY_IMPORT,
    ORIGIN_NATIVE,
    AgentAcceptanceReceipt,
    AgentPublicationRecord,
    AgentPublicationState,
    CandidateStore,
    PersistenceError,
    derive_candidate_id,
    transition_semantic_fingerprint,
)
from trader.persistence.agent_publication import (
    decode_publication_commit,
    decode_publication_intent,
)
from trader.persistence.agent_receipt import decode_agent_acceptance_receipt
from trader.persistence.job_due_selection import (
    JobDueSelectionOutcome,
    JobDueSelectionRecord,
    decode_job_due_selection,
    validate_due_selection_link,
)
from trader.persistence.job_events import (
    JobTransitionEventRecord,
    decode_job_transition_event,
    validate_transition_chain,
)
from trader.persistence.job_repository import decode_job_snapshot
from trader.persistence.legacy_import import (
    OUTCOME_LINKED,
    LegacyCandidateExport,
    LegacyImportRow,
    decode_legacy_import_row,
)
from trader.persistence.repository import (
    CandidateProjectionRecord,
    CandidateTransitionEventRecord,
    decode_candidate_projection,
    decode_candidate_transition_event,
    legacy_import_problem,
)
from trader.persistence.schema import (
    V3StoreIdentityError,
    validate_existing_store,
)

#: Schema tag of the canonical store-snapshot envelope.
PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA = "v3.product-control.store-snapshot.v1"

#: Default and inclusive bounds of the retained-snapshot FIFO capacity.
PRODUCT_CONTROL_STORE_RETENTION_DEFAULT = 16
PRODUCT_CONTROL_STORE_RETENTION_MIN = 2
PRODUCT_CONTROL_STORE_RETENTION_MAX = 256

#: Prefix of every minted snapshot id: 5 + 64 = 69 printable characters.
_SNAPSHOT_ID_PREFIX = "pcv1-"

#: Fixed secret-safe text of every bound-file rejection.
_BOUND_FILE_TEXT = (
    "the supplied store must bind one ordinary filesystem database"
    " file"
)

#: The fixed authoritative read plan: one entry per table in the exact
#: capture and digest order, each with its exact primary-key column.
#: ``legacy_imports`` is captured in full — every status — and no
#: filter, projection, join, or future/extra table is ever read.
_AUTHORITATIVE_TABLE_PLAN: tuple[tuple[str, str], ...] = (
    ("v3_schema_migrations", "version"),
    ("candidates", "candidate_id"),
    ("candidate_events", "id"),
    ("legacy_imports", "id"),
    ("jobs", "job_id"),
    ("job_transition_events", "id"),
    ("job_due_selections", "id"),
    ("agent_acceptance_receipts", "receipt_id"),
    ("agent_publication_intents", "publication_id"),
    ("agent_publication_commits", "publication_id"),
)

# Internal capture-failure kinds; converted to the typed public
# exceptions only outside every exception handler.
_FAILURE_UNAVAILABLE = "unavailable"
_FAILURE_CORRUPT = "corrupt"

#: The ordinary failures one corrupt authoritative row can raise from
#: a canonical decoder or a value constructor; strict reconstruction
#: converts exactly these to the internal proof-rejected sentinel,
#: only after the handler has fully exited.
_RECONSTRUCTION_FAILURES: tuple[type[Exception], ...] = (
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
    RecursionError,
    PersistenceError,
)

#: The reconstructed values plus source digest of one complete capture.
_CapturedValues = tuple[
    tuple[Candidate, ...],
    tuple[DomainJob, ...],
    tuple[AgentAcceptanceReceipt, ...],
    tuple[AgentPublicationRecord, ...],
    tuple[CandidateTimeline, ...],
    str,
]


#: The bound file's filesystem identity: ``(st_dev, st_ino)``.
_FileIdentity = tuple[int, int]


class _SourceProofRejected(Exception):
    """Internal sentinel: the readable source failed a current proof.

    A wrong V3 identity, ledger, or table shape, a dirty foreign-key
    check, or an unsupported raw storage type; converted to the typed
    authoritative-corruption failure only outside every handler.
    """


class _SourceBindingLost(Exception):
    """Internal sentinel: the bound file is missing, replaced, or unbound.

    Converted to the typed source-unavailability failure only outside
    every handler.
    """


@dataclass(frozen=True, slots=True)
class _TableCapture:
    """One authoritative table's frozen full read.

    Retains every row's raw ``sqlite3.Row`` values together with the
    table's exact cursor-description column sequence — never a
    decoded, normalized, filtered, or reordered value.
    """

    table: str
    columns: tuple[str, ...]
    rows: tuple[sqlite3.Row, ...]


@dataclass(frozen=True, slots=True)
class _AuthoritativeRows:
    """The immutable full-capture bundle of the fixed table plan.

    One :class:`_TableCapture` per authoritative table in the exact
    fixed plan order; strict reconstruction and the source digest
    consume only this bundle.
    """

    captures: tuple[_TableCapture, ...]


class ProductControlStoreSnapshotAdapter:
    """The read-only store-backed ``ProductControlReadPort`` of V3-04B.

    Turns one explicitly supplied, already-open, already-validated
    isolated V3 ``CandidateStore`` into pinned
    :class:`ProductControlSnapshot` values through one private
    read-only SQLite connection. The adapter mutates nothing,
    migrates nothing, and decides no policy: every current load is one
    complete atomic capture inside a single deferred read transaction,
    and every pinned load is answered from the bounded in-memory
    retained-snapshot FIFO only. The private connection, the retained
    cache, and the generation counter are guarded by exactly one
    adapter-owned ``threading.RLock``; the supplied store's own
    connection is probed exactly once at construction and never used
    again. ``close()`` is idempotent, closes only the private
    connection, clears the cache, and the adapter is a context
    manager.
    """

    __slots__ = (
        "_guard",
        "_clock",
        "_connection",
        "_bound_file",
        "_bound_identity",
        "_retained",
        "_current_snapshot",
        "_current_digest",
        "_generation",
        "_closed",
    )

    def __init__(
        self,
        store: CandidateStore,
        retention: int = PRODUCT_CONTROL_STORE_RETENTION_DEFAULT,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        """Bind the exact supplied store with strict validation.

        ``store`` must be the exact ``CandidateStore`` type opened and
        validated by its caller; the adapter never accepts a path,
        never derives one from an environment variable or default
        location, and never opens a live V2 source. ``retention`` is
        an exact integer (bool rejected) in 2..256 inclusive.
        ``clock`` is the sole injected time source; there is no
        ambient clock default.
        """

        if type(store) is not CandidateStore:
            raise TypeError(
                "store must be an exact CandidateStore opened and"
                " validated by its caller"
            )
        if (
            type(retention) is not int
            or not (
                PRODUCT_CONTROL_STORE_RETENTION_MIN
                <= retention
                <= PRODUCT_CONTROL_STORE_RETENTION_MAX
            )
        ):
            raise ValueError(
                "retention must be an exact integer between"
                f" {PRODUCT_CONTROL_STORE_RETENTION_MIN} and"
                f" {PRODUCT_CONTROL_STORE_RETENTION_MAX}"
            )
        if not callable(clock):
            raise TypeError(
                "clock must be an injected callable returning exact"
                " UTC datetimes"
            )
        self._guard = threading.RLock()
        self._clock = clock
        self._retained: deque[ProductControlSnapshot] = deque(
            maxlen=retention
        )
        self._current_snapshot: ProductControlSnapshot | None = None
        self._current_digest: str | None = None
        self._generation = 0
        self._closed = False
        bound_file = _supplied_store_bound_file(store)
        probe_failed = False
        try:
            _probe_supplied_store_open(store, bound_file)
        except (sqlite3.Error, _SourceBindingLost):
            probe_failed = True
        if probe_failed:
            # Raised from plain control flow after the handler exited,
            # so the object carries no exception context.
            _raise_source_unavailable()
        bound_identity: _FileIdentity
        identity_failed = False
        try:
            bound_identity = _file_identity(bound_file)
        except OSError:
            identity_failed = True
        if identity_failed:
            # Same rule: raised outside every handler.
            _raise_source_unavailable()
        connection = _open_private_connection(bound_file)
        failure: str | None = None
        try:
            _prove_current_identity(connection, bound_file, bound_identity)
        except (sqlite3.Error, _SourceBindingLost):
            failure = _FAILURE_UNAVAILABLE
        except _SourceProofRejected:
            failure = _FAILURE_CORRUPT
        if failure is not None:
            # The private connection never survives a post-open failure.
            _close_quietly(connection)
            _raise_converted_failure(failure)
        self._connection = connection
        self._bound_file = bound_file
        self._bound_identity = bound_identity

    # -- port ----------------------------------------------------------------

    def load(
        self, snapshot_id: str | None
    ) -> ProductControlSnapshot | None:
        """Load the current snapshot or the exact retained one.

        ``snapshot_id is None`` performs one complete current capture
        under the adapter lock; an exact id is answered from the
        retained FIFO only — the exact retained object or ``None``
        when that snapshot is no longer retained, without touching
        SQLite. After ``close()`` every load fails closed as source
        unavailability.
        """

        with self._guard:
            if self._closed:
                _raise_source_unavailable()
            if snapshot_id is None:
                return self._load_current_locked()
            return self._lookup_retained_locked(snapshot_id)

    # -- lifecycle -----------------------------------------------------------

    def close(self) -> None:
        """Close the private connection; idempotent and cache-clearing.

        Closes only the adapter's own private read-only connection —
        never the supplied store's — clears the retained cache, and
        makes every later load fail closed as source unavailability.
        """

        with self._guard:
            if self._closed:
                return
            self._closed = True
            connection = self._connection
            self._connection = None
            self._retained.clear()
            self._current_snapshot = None
            self._current_digest = None
            if connection is not None:
                _close_quietly(connection)

    def __enter__(self) -> ProductControlStoreSnapshotAdapter:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    # -- current capture and retained lookup ---------------------------------

    def _load_current_locked(self) -> ProductControlSnapshot:
        """One complete current capture under the adapter lock.

        Opens one deferred read transaction, re-proves the source
        binding as the first act (which pins the SQLite read
        snapshot), checks foreign keys, reads and strictly
        reconstructs every authoritative value, computes the source
        digest, and commits. Any failure rolls back and is converted
        to the typed public failure only after the handler exits, so
        no cause or context survives; no persistence-typed failure of
        the reconstruction ever leaks past this boundary.
        """

        connection = self._connection
        captured: _CapturedValues | None = None
        failure: str | None = None
        try:
            connection.execute("BEGIN")
        except sqlite3.Error:
            failure = _FAILURE_UNAVAILABLE
        if failure is None:
            try:
                _prove_current_identity(
                    connection, self._bound_file, self._bound_identity
                )
                _require_clean_foreign_keys(connection)
                rows = _read_authoritative_rows(connection)
                candidates, timelines = _reconstruct_candidates(rows)
                jobs = _reconstruct_jobs(rows)
                receipts = _reconstruct_receipts(rows)
                publications = _reconstruct_publications(rows)
                digest = _source_digest(rows)
                captured = (
                    candidates,
                    jobs,
                    receipts,
                    publications,
                    timelines,
                    digest,
                )
            except (sqlite3.Error, _SourceBindingLost):
                failure = _FAILURE_UNAVAILABLE
            except (_SourceProofRejected, PersistenceError):
                failure = _FAILURE_CORRUPT
            if failure is None:
                try:
                    connection.commit()
                except sqlite3.Error:
                    failure = _FAILURE_UNAVAILABLE
        if failure is not None:
            _rollback_quietly(connection)
            _raise_converted_failure(failure)
        if captured is None:
            # Unreachable when failure is None; fail closed regardless.
            _raise_source_corrupt()
        candidates, jobs, receipts, publications, timelines, digest = captured
        if (
            self._current_snapshot is not None
            and digest == self._current_digest
        ):
            # Unchanged truth: the exact same object, clock uncalled,
            # no capacity consumed, nothing appended or evicted.
            return self._current_snapshot
        captured_at: datetime | None = None
        clock_failed = False
        try:
            captured_at = self._clock()
        except Exception:
            clock_failed = True
        if clock_failed or not _is_exact_utc_datetime(captured_at):
            _raise_source_corrupt()
        generation = self._generation + 1
        snapshot_id = _mint_snapshot_id(digest, captured_at, generation)
        snapshot: ProductControlSnapshot | None = None
        try:
            snapshot = ProductControlSnapshot(
                snapshot_id=snapshot_id,
                captured_at=captured_at,
                candidates=candidates,
                jobs=jobs,
                receipts=receipts,
                publications=publications,
                candidate_timelines=timelines,
            )
        except (ValueError, TypeError):
            snapshot = None
        if snapshot is None:
            _raise_source_corrupt()
        self._generation = generation
        self._current_digest = digest
        self._current_snapshot = snapshot
        self._retained.append(snapshot)
        return snapshot

    def _lookup_retained_locked(
        self, snapshot_id: str
    ) -> ProductControlSnapshot | None:
        """Cache-only pinned lookup; never refreshes or reorders."""

        for snapshot in self._retained:
            if snapshot.snapshot_id == snapshot_id:
                return snapshot
        return None


# -- private exception conversion ---------------------------------------------


def _raise_source_unavailable() -> NoReturn:
    """Raise the fixed typed failure with no active exception context.

    This (and every helper below like it) must be called only from
    plain control flow — never from inside an ``except`` suite — so
    the raised object carries neither ``__cause__`` nor
    ``__context__``; ``raise ... from None`` alone would still leave
    ``__context__`` set.
    """

    raise ProductControlSourceUnavailable()


def _raise_source_corrupt() -> NoReturn:
    """Raise the fixed typed failure with no active exception context."""

    raise ProductControlSourceCorrupt()


def _raise_converted_failure(failure: str) -> NoReturn:
    """Convert one internal capture-failure kind to its public failure."""

    if failure is _FAILURE_UNAVAILABLE:
        _raise_source_unavailable()
    _raise_source_corrupt()


# -- private mechanics helpers ----------------------------------------------


def _is_exact_utc_datetime(value: object) -> bool:
    """The exact clock-return rule: an aware zero-offset ``datetime``."""

    return (
        type(value) is datetime
        and type(value.tzinfo) is timezone
        and value.utcoffset() == timedelta(0)
    )


def _canonical_json(payload: object) -> bytes:
    """Canonical JSON bytes: sorted keys, compact, non-escaped, UTF-8."""

    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _mint_snapshot_id(
    source_digest: str, captured_at: datetime, generation: int
) -> str:
    """Mint ``pcv1-<lowercase SHA-256>`` over the canonical envelope.

    The envelope is exactly ``{schema, source_digest, captured_at,
    generation}``; the id is 69 bounded printable characters within
    the 04A snapshot-id contract.
    """

    envelope = {
        "schema": PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA,
        "source_digest": source_digest,
        "captured_at": captured_at.isoformat(),
        "generation": generation,
    }
    return (
        _SNAPSHOT_ID_PREFIX
        + hashlib.sha256(_canonical_json(envelope)).hexdigest()
    )


def _validated_bound_file(bound_file: Path) -> Path:
    """Require the raw shape of one ordinary filesystem database file.

    Special, URI-shaped, in-memory, empty, relative, or non-file paths
    are rejected with one fixed secret-safe text — never the path or
    any of its values. Called on the raw supplied path before any
    resolution or probing, so such a path is rejected immediately and
    never canonicalized or probed into a different failure.
    """

    if not isinstance(bound_file, Path):
        raise ValueError(_BOUND_FILE_TEXT)
    text = str(bound_file)
    if (
        not bound_file.name
        or bound_file.name == ":memory:"
        or "://" in text
        or text.startswith("file:")
        or not bound_file.is_absolute()
        or bound_file.is_dir()
        or (bound_file.exists() and not bound_file.is_file())
    ):
        raise ValueError(_BOUND_FILE_TEXT)
    return bound_file


def _open_private_connection(bound_file: Path) -> sqlite3.Connection:
    """Open the adapter's own private read-only connection.

    A ``mode=ro`` URI built by ``Path.as_uri`` — so a missing file can
    never be created, an older one can never be migrated, and every
    Windows path character is correctly percent-encoded — with
    ``query_only`` (an accidental write is impossible),
    ``foreign_keys`` enforcement, ``sqlite3.Row`` rows, and
    cross-thread use serialized only by the adapter lock. Both pragmas
    are read back and must report exactly 1; any failure is fully
    handled inside the handler and converted outside it.
    """

    uri = bound_file.as_uri() + "?mode=ro"
    connection: sqlite3.Connection | None = None
    open_failed = False
    try:
        connection = sqlite3.connect(
            uri,
            uri=True,
            isolation_level=None,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA foreign_keys = ON")
        query_only = connection.execute("PRAGMA query_only").fetchone()
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()
        if (
            query_only is None
            or foreign_keys is None
            or query_only[0] != 1
            or foreign_keys[0] != 1
        ):
            open_failed = True
    except sqlite3.Error:
        open_failed = True
    if open_failed:
        if connection is not None:
            _close_quietly(connection)
        _raise_source_unavailable()
    return connection


def _require_clean_foreign_keys(
    connection: sqlite3.Connection,
) -> None:
    """Require ``PRAGMA foreign_key_check`` to return zero rows.

    A dirty check is authoritative corruption; a SQLite failure here
    propagates to the capture handler and becomes unavailability.
    """

    violations = connection.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()
    if violations:
        raise _SourceProofRejected()


def _rollback_quietly(connection: sqlite3.Connection) -> None:
    """Best-effort rollback; must never mask the real capture failure."""

    try:
        connection.rollback()
    except sqlite3.Error:
        pass


def _close_quietly(connection: sqlite3.Connection) -> None:
    """Best-effort close of the private connection only."""

    try:
        connection.close()
    except sqlite3.Error:
        pass


# -- source binding and identity proof (V3-04B) ------------------------------
#
# The bound-file derivation from the supplied store, the one-time
# supplied-store probe, the per-capture current identity proof
# (filesystem identity, private main-database binding, and current V3
# schema validation), and the helpers they share.


def _file_identity(path: Path) -> _FileIdentity:
    """The binding identity of one file: ``(st_dev, st_ino)``.

    ``OSError`` — including a missing file — propagates to the caller,
    which maps it to the binding-lost sentinel outside every handler.
    """

    stat_result = os.stat(path)
    return (stat_result.st_dev, stat_result.st_ino)


def _same_canonical_path(left: Path, right: Path) -> bool:
    """One canonical same-file rule: case-folded absolute text equality."""

    return os.path.normcase(str(left)) == os.path.normcase(str(right))


def _main_database_file(connection: sqlite3.Connection) -> str:
    """The connection's main database file as SQLite itself reports it.

    Empty for an in-memory or unreported main database; a closed or
    unreadable connection raises ``sqlite3.Error`` to the caller's
    handler.
    """

    for row in connection.execute("PRAGMA database_list").fetchall():
        if str(row[1]) == "main":
            return str(row[2])
    return ""


def _is_same_file_binding(main_file: str, bound_file: Path) -> bool:
    """Whether one reported main database is the exact bound file."""

    if not main_file:
        return False
    try:
        reported = Path(main_file).resolve()
    except OSError:
        return False
    return _same_canonical_path(reported, bound_file)


def _supplied_store_bound_file(store: CandidateStore) -> Path:
    """The supplied store's own exact path as one canonical absolute file.

    Derived only from the exact supplied store object — never from a
    caller, environment, or default location. The raw path shape is
    validated first, before any resolution or probing, so a special,
    URI-shaped, in-memory, empty, relative, or non-file path is
    rejected immediately with the one fixed secret-safe bound-file
    text — never canonicalized or probed into a different failure.
    Only the validated raw path is then canonicalized, without touching
    the store's connection; a path that cannot be canonicalized is
    rejected with the same fixed text.
    """

    path = store.path
    if not isinstance(path, Path):
        raise ValueError(_BOUND_FILE_TEXT)
    _validated_bound_file(path)
    canonical: Path | None = None
    resolve_failed = False
    try:
        canonical = path.resolve()
    except OSError:
        resolve_failed = True
    if resolve_failed or canonical is None:
        raise ValueError(_BOUND_FILE_TEXT)
    return canonical


def _probe_supplied_store_open(
    store: CandidateStore, bound_file: Path
) -> None:
    """Probe the supplied store's connection exactly once, never again.

    One ``SELECT 1`` proves the connection is open and readable; one
    ``PRAGMA database_list`` proves its main database is the exact
    same file as the derived bound file. A closed or unreadable store
    raises ``sqlite3.Error`` and a different-file binding raises the
    binding-lost sentinel; the constructor maps both to source
    unavailability only after the handler exits.
    """

    connection = store.conn
    if not isinstance(connection, sqlite3.Connection):
        raise _SourceBindingLost()
    connection.execute("SELECT 1").fetchall()
    if not _is_same_file_binding(
        _main_database_file(connection), bound_file
    ):
        raise _SourceBindingLost()


def _prove_current_identity(
    connection: sqlite3.Connection,
    bound_file: Path,
    bound_identity: _FileIdentity,
) -> None:
    """Prove the private connection still reads the exact bound V3 file.

    The bound path must still carry its construction-time filesystem
    identity — a missing or replaced file raises the binding-lost
    sentinel and becomes source unavailability — the private
    connection's main database must still be that exact file by
    canonical path and by its own filesystem identity, and the
    readable file must still validate as the current isolated V3
    store through the shared schema validator — any identity, ledger,
    or shape rejection raises the proof-rejected sentinel and becomes
    authoritative corruption. ``sqlite3.Error`` propagates to the
    caller's handler and becomes unavailability.
    """

    stat_failed = False
    current_identity: _FileIdentity | None = None
    try:
        current_identity = _file_identity(bound_file)
    except OSError:
        stat_failed = True
    if stat_failed or current_identity != bound_identity:
        raise _SourceBindingLost()
    main_file = _main_database_file(connection)
    if not _is_same_file_binding(main_file, bound_file):
        raise _SourceBindingLost()
    main_failed = False
    main_identity: _FileIdentity | None = None
    try:
        main_identity = _file_identity(Path(main_file))
    except OSError:
        main_failed = True
    if main_failed or main_identity != bound_identity:
        raise _SourceBindingLost()
    schema_failed = False
    try:
        validate_existing_store(connection)
    except V3StoreIdentityError:
        schema_failed = True
    if schema_failed:
        raise _SourceProofRejected()


# -- authoritative capture (V3-04B) -------------------------------------------
#
# The full-row bundle read of the fixed authoritative table plan and
# the raw canonical source digest over it.


def _read_authoritative_rows(
    connection: sqlite3.Connection,
) -> _AuthoritativeRows:
    """Read every authoritative table fully, in exact primary-key order.

    Exactly the fixed authoritative table plan — no future or extra
    table is ever read — with one unfiltered ``SELECT *`` per table
    ordered only by its exact primary key, inside the caller's already
    open read transaction, so one capture sees one consistent
    snapshot. SQLite failures propagate to the capture handler and
    become source unavailability.
    """

    captures: list[_TableCapture] = []
    for table, primary_key in _AUTHORITATIVE_TABLE_PLAN:
        cursor = connection.execute(
            f"SELECT * FROM {table} ORDER BY {primary_key}"
        )
        columns = tuple(str(column[0]) for column in cursor.description)
        rows = tuple(cursor.fetchall())
        captures.append(_TableCapture(table, columns, rows))
    return _AuthoritativeRows(tuple(captures))


def _digest_value(value: object) -> object:
    """One raw SQLite value for the digest envelope, or corruption.

    Exactly the current schema's storage classes — ``int``, ``str``,
    and ``None`` — pass through untouched; every other class a foreign
    or future schema might store (float, bytes, bool, or worse)
    raises the proof-rejected sentinel instead of being coerced.
    """

    if value is None or type(value) is int or type(value) is str:
        return value
    raise _SourceProofRejected()


def _source_digest(rows: _AuthoritativeRows) -> str:
    """The canonical source-envelope digest of the authoritative rows.

    The envelope is schema-tagged with the one public
    ``PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA`` value — the contract
    fixes no separate source-digest tag — and binds the fixed table
    order, each table's exact cursor column names and order, and every
    raw SQLite value of every row in the returned deterministic
    primary-key order — never a decoded, normalized, or reordered
    value. The digest is the lowercase SHA-256 over the canonical
    UTF-8 JSON encoding of the envelope; any unsupported raw storage
    type is authoritative corruption raised as the proof-rejected
    sentinel.
    """

    tables = []
    for capture in rows.captures:
        tables.append(
            {
                "table": capture.table,
                "columns": list(capture.columns),
                "rows": [
                    [_digest_value(value) for value in row]
                    for row in capture.rows
                ],
            }
        )
    envelope = {"schema": PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA, "tables": tables}
    return hashlib.sha256(_canonical_json(envelope)).hexdigest()


# -- strict reconstruction (V3-04B) --------------------------------------------
#
# Candidates, jobs, receipts, and publications are strictly
# reconstructed from the frozen authoritative bundle through the
# canonical persistence codecs and the shared strict row decoders —
# no codec or decode logic is duplicated here.

#: The closed vocabulary of unresolved reasons the repository's import
#: classification can record: the four ``legacy_import_problem``
#: classifications plus the two lineage-conflict reasons of the
#: repository's linked-candidate path. The audit record JSON is
#: deliberately lossy for invalid exported values (an unprovable
#: export must stay representable), so the recomputed classification
#: of a legitimately recorded row may differ from its recorded reason;
#: only the two losslessly derivable classifications are re-proven
#: against the decoded record.
_RECORDED_UNRESOLVED_REASONS = frozenset(
    {
        "imported_trade_authority_forbidden",
        "invalid_snapshot_hash",
        "invalid_identity",
        "invalid_state_proof",
        "conflicting_lineage",
        "native_lineage_conflict",
    }
)

#: The two losslessly derivable unresolved classifications, whose
#: recorded reason must equal the recomputed shared classification
#: exactly: the writer records each only when the classification
#: recomputes precisely it — trade authority is refused first and
#: unconditionally, so a trade-forbidden record can never legitimately
#: be recorded as ``invalid_snapshot_hash`` however real its hash
#: mismatch. The remaining recorded reasons stay membership-only: their
#: audit truth is deliberately lossy or lineage-dependent.
_REPROVEN_UNRESOLVED_REASONS = frozenset(
    {
        "imported_trade_authority_forbidden",
        "invalid_snapshot_hash",
    }
)


def _required_table_capture(rows: object, table: str) -> _TableCapture:
    """Fetch exactly one fixed-plan table capture from the bundle.

    The bundle must be the exact ``_AuthoritativeRows`` type carrying
    exactly one exact ``_TableCapture`` per fixed plan table in the
    exact fixed plan sequence — any wrong bundle type and any missing,
    duplicate, extra, or reordered capture raises the proof-rejected
    sentinel — and the one capture of the named fixed table is
    returned.
    """

    if type(rows) is not _AuthoritativeRows:
        raise _SourceProofRejected()
    captured_tables: list[str] = []
    for capture in rows.captures:
        if type(capture) is not _TableCapture:
            raise _SourceProofRejected()
        captured_tables.append(capture.table)
    if tuple(captured_tables) != tuple(
        name for name, _ in _AUTHORITATIVE_TABLE_PLAN
    ):
        raise _SourceProofRejected()
    for capture in rows.captures:
        if capture.table == table:
            return capture
    raise _SourceProofRejected()


def _reconstruct_candidates(
    rows: object,
) -> tuple[tuple[Candidate, ...], tuple[CandidateTimeline, ...]]:
    """Strictly reconstruct every candidate and its full lineage.

    Requires the exact bundle with exactly one ``candidates``,
    ``candidate_events``, and ``legacy_imports`` capture, decodes every
    captured row of all three tables through the shared strict row
    decoders before any grouping, and proves each candidate's whole
    lineage: every event belongs to a present candidate, the
    per-candidate version sequence runs exactly anchor-to-head with no
    gap, the origin is anchored exactly — native at
    ``Candidate.discovered`` with no linked legacy proof, imported at
    the snapshot its strictly decoded linked legacy exports prove with
    trade authority enforced — every event is re-proved by replaying
    reconstructed command semantics through the shared kernel with an
    exactly equal event and an exactly equal recomputed semantic
    fingerprint, and the final replayed snapshot equals the projection.
    The same completed proof derives each candidate's typed timeline —
    origin, anchor, and the ordered safe event reads — inside this
    same capture, never a second decode or query. Any ordinary decode,
    replay, or timeline-construction failure becomes the
    proof-rejected sentinel only after the handler has fully exited.
    """

    reconstruction_failed = False
    try:
        candidates, timelines = _reconstructed_candidates(rows)
    except _RECONSTRUCTION_FAILURES:
        reconstruction_failed = True
    if reconstruction_failed:
        # Raised from plain control flow after the handler exited, so
        # the sentinel carries no exception context.
        raise _SourceProofRejected()
    return candidates, timelines


def _reconstructed_candidates(
    rows: object,
) -> tuple[tuple[Candidate, ...], tuple[CandidateTimeline, ...]]:
    """Decode every captured candidate, event, and legacy-import row."""

    projections: list[CandidateProjectionRecord] = []
    present: set[str] = set()
    for row in _required_table_capture(rows, "candidates").rows:
        projection = decode_candidate_projection(row)
        candidate_id = projection.candidate.identity.candidate_id
        if candidate_id in present:
            raise _SourceProofRejected()
        present.add(candidate_id)
        projections.append(projection)
    events = [
        decode_candidate_transition_event(row)
        for row in _required_table_capture(rows, "candidate_events").rows
    ]
    events_by_candidate: dict[str, list[CandidateTransitionEventRecord]] = {}
    for record in events:
        candidate_id = record.event.candidate_id
        if candidate_id not in present:
            raise _SourceProofRejected()
        events_by_candidate.setdefault(candidate_id, []).append(record)
    linked_by_candidate: dict[str, list[LegacyImportRow]] = {}
    for row in _required_table_capture(rows, "legacy_imports").rows:
        imported = decode_legacy_import_row(row)
        _require_classified_import(imported)
        if imported.status != OUTCOME_LINKED:
            continue
        if imported.candidate_id not in present:
            raise _SourceProofRejected()
        linked_by_candidate.setdefault(imported.candidate_id, []).append(
            imported
        )
    reconstructed = [
        _reconstructed_candidate(
            projection,
            events_by_candidate.get(
                projection.candidate.identity.candidate_id, ()
            ),
            linked_by_candidate.get(
                projection.candidate.identity.candidate_id, ()
            ),
        )
        for projection in projections
    ]
    return (
        tuple(candidate for candidate, _ in reconstructed),
        tuple(timeline for _, timeline in reconstructed),
    )


def _require_classified_import(imported: LegacyImportRow) -> None:
    """Prove the recorded outcome is one the import path can record.

    A linked row must still classify as fully provable through the
    repository's shared classification — trade authority included. An
    unresolved row must name a reason the repository records and, for
    the two classifications the audit record proves losslessly, must
    still equal the recomputed classification exactly.
    """

    problem = legacy_import_problem(
        imported.record, imported.semantic_fingerprint
    )
    if imported.status == OUTCOME_LINKED:
        if problem is not None:
            raise _SourceProofRejected()
        return
    reason = imported.reason
    if reason not in _RECORDED_UNRESOLVED_REASONS:
        raise _SourceProofRejected()
    if reason in _REPROVEN_UNRESOLVED_REASONS and problem != reason:
        raise _SourceProofRejected()


def _reconstructed_candidate(
    projection: CandidateProjectionRecord,
    event_records: list[CandidateTransitionEventRecord],
    linked_rows: list[LegacyImportRow],
) -> tuple[Candidate, CandidateTimeline]:
    """Prove one candidate's projection against its whole lineage."""

    candidate = projection.candidate
    origin = projection.origin_kind
    if origin == ORIGIN_NATIVE:
        if linked_rows:
            # A native lineage can never carry linked legacy proof.
            raise _SourceProofRejected()
        anchor = Candidate.discovered(
            candidate.identity, occurred_at=candidate.created_at
        )
    elif origin == ORIGIN_LEGACY_IMPORT:
        anchor = _imported_anchor(
            candidate.identity.candidate_id, linked_rows
        )
        for record in event_records:
            if record.event.result_state in IMPORT_FORBIDDEN_TARGET_STATES:
                raise _SourceProofRejected()
    else:
        # The strict decoder admits exactly the two recorded origins.
        raise _SourceProofRejected()
    current = anchor
    ordered_records = sorted(
        event_records, key=lambda record: record.event.result_version
    )
    for record in ordered_records:
        event = record.event
        if (
            event.prior_version != current.version
            or event.result_version != current.version + 1
        ):
            raise _SourceProofRejected()
        current = _proved_transition_result(current, record)
    if current != candidate:
        raise _SourceProofRejected()
    timeline = CandidateTimeline(
        contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
        candidate_id=candidate.identity.candidate_id,
        origin=CandidateOrigin(origin),
        anchor=anchor,
        events=tuple(_timeline_event_read(record) for record in ordered_records),
    )
    return candidate, timeline


def _timeline_event_read(
    record: CandidateTransitionEventRecord,
) -> CandidateTimelineEventRead:
    """Derive one safe event read from an already proven record.

    Pure projection of the validated ``CandidateTransitionEvent`` plus
    its stored semantic fingerprint and ``recorded_at``: the typed
    ``(candidate_id, result_version)`` identity and the safe fields
    only — the command idempotency key, the actor, the raw evidence
    refs (only their ordered SHA-256 digests survive), and the SQLite
    row id are structurally absent. No decode, no policy, no second
    truth.
    """

    event = record.event
    return CandidateTimelineEventRead(
        contract_version=PRODUCT_CONTROL_READ_CONTRACT_VERSION,
        candidate_id=event.candidate_id,
        result_version=event.result_version,
        schema_version=event.schema_version,
        prior_state=event.prior_state,
        result_state=event.result_state,
        prior_version=event.prior_version,
        occurred_at=event.occurred_at,
        recorded_at=record.recorded_at,
        input_fingerprint=event.input_fingerprint,
        evidence_sha256=tuple(ref.sha256 for ref in event.evidence),
        semantic_fingerprint=record.semantic_fingerprint,
        terminal_reason=event.terminal_reason,
        strategy_id=event.strategy_id,
        approval_fingerprint=event.approval_fingerprint,
        originating_job_id=event.originating_job_id,
        originating_attempt=event.originating_attempt,
        occurrence_id=event.occurrence_id,
    )


def _imported_anchor(
    candidate_id: str, linked_rows: list[LegacyImportRow]
) -> Candidate:
    """The one exact first prior snapshot the linked exports prove.

    Only linked rows anchor an imported candidate. Multiple linked
    exports may differ in source provenance — ref and hash — but every
    one of them must prove the same exact imported snapshot under the
    deterministic candidate id, never a guess.
    """

    if not linked_rows:
        raise _SourceProofRejected()
    anchor: Candidate | None = None
    for imported in linked_rows:
        candidate = _legacy_anchor_candidate(imported.record)
        if candidate.identity.candidate_id != candidate_id:
            raise _SourceProofRejected()
        if anchor is None:
            anchor = candidate
        elif candidate != anchor:
            raise _SourceProofRejected()
    if anchor is None or anchor.state in IMPORT_FORBIDDEN_TARGET_STATES:
        raise _SourceProofRejected()
    return anchor


def _legacy_anchor_candidate(record: LegacyCandidateExport) -> Candidate:
    """The exact snapshot the repository builds from one linked export."""

    return Candidate(
        identity=CandidateIdentity(
            candidate_id=derive_candidate_id(
                record.workflow_id, record.candidate_key
            ),
            workflow_id=record.workflow_id,
            candidate_key=record.candidate_key,
            market_id=record.market_id,
            event_id=record.event_id,
        ),
        state=record.state,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
        terminal_reason=record.terminal_reason,
        strategy_id=record.strategy_id,
        approval_fingerprint=record.approval_fingerprint,
    )


def _proved_transition_result(
    prior: Candidate, record: CandidateTransitionEventRecord
) -> Candidate:
    """Prove one stored event by replaying its command semantics.

    The command is reconstructed from the stored event and the prior
    snapshot and replayed through the shared kernel — no transition
    table or action policy is copied here. The only legitimate
    ambiguity is an attached ``strategy_id``/``approval_fingerprint``
    the prior snapshot already carries: the command may have omitted
    or repeated it, and the kernel folds both onto the same event.
    Accept exactly the variant whose kernel result equals the stored
    event and whose recomputed semantic fingerprint equals the stored
    fingerprint.
    """

    event = record.event
    command_reason = (
        event.terminal_reason
        if event.result_state in CAPITAL_TERMINAL_STATES
        else None
    )
    for strategy_id in _inherited_values(
        prior.strategy_id, event.strategy_id
    ):
        for approval_fingerprint in _inherited_values(
            prior.approval_fingerprint, event.approval_fingerprint
        ):
            command = CandidateTransition(
                target_state=event.result_state,
                expected_version=event.prior_version,
                idempotency_key=event.idempotency_key,
                input_fingerprint=event.input_fingerprint,
                evidence=event.evidence,
                occurred_at=event.occurred_at,
                actor=event.actor,
                terminal_reason=command_reason,
                strategy_id=strategy_id,
                approval_fingerprint=approval_fingerprint,
                originating_job_id=event.originating_job_id,
                originating_attempt=event.originating_attempt,
                occurrence_id=event.occurrence_id,
            )
            try:
                result = apply_candidate_transition(prior, command)
            except CandidateDomainError:
                # This variant of the one legitimate ambiguity is not a
                # command the kernel accepts; another variant may be.
                continue
            if (
                result.event == event
                and transition_semantic_fingerprint(command)
                == record.semantic_fingerprint
            ):
                return result.candidate
    raise _SourceProofRejected()


def _inherited_values(
    prior_value: str | None, event_value: str | None
) -> tuple[str | None, ...]:
    """The only legitimate spellings of one attached command value.

    A value the prior snapshot already carries may have been omitted
    (``None``) or repeated verbatim on the command; the kernel folds
    both onto the same result. A value the prior lacks can only arrive
    explicitly, and a dropped value can never arrive at all.
    """

    if prior_value is not None and event_value == prior_value:
        return (event_value, None)
    return (event_value,)


def _reconstruct_jobs(rows: object) -> tuple[DomainJob, ...]:
    """Strictly reconstruct every job, its chain, and its selections.

    Requires the exact bundle with exactly one ``jobs``,
    ``job_transition_events``, and ``job_due_selections`` capture,
    decodes every captured row of all three tables through the shared
    strict codecs before any grouping, and proves the persisted job
    continuity: job ids are unique, every event belongs to a present
    job, every job's complete chain and head are proven through the
    shared chain validator — empty chains and their initial head
    included — selection ids, keys, and referenced events are unique
    as the schema specifies, and every non-empty selection's exact
    event/outcome link is proven through the shared semantic link
    validator against its referenced event, that job's complete chain,
    and the current projection. No due eligibility, overdue, or
    action policy is derived here. Any ordinary decode, chain, or
    link failure becomes the proof-rejected sentinel only after the
    handler has fully exited.
    """

    reconstruction_failed = False
    try:
        jobs = _reconstructed_jobs(rows)
    except _RECONSTRUCTION_FAILURES:
        reconstruction_failed = True
    if reconstruction_failed:
        # Raised from plain control flow after the handler exited, so
        # the sentinel carries no exception context.
        raise _SourceProofRejected()
    return jobs


def _reconstructed_jobs(rows: object) -> tuple[DomainJob, ...]:
    """Decode every captured job, event, and due-selection row."""

    jobs_by_id: dict[str, DomainJob] = {}
    for row in _required_table_capture(rows, "jobs").rows:
        job = decode_job_snapshot(row)
        job_id = job.identity.job_id
        if job_id in jobs_by_id:
            raise _SourceProofRejected()
        jobs_by_id[job_id] = job
    events_by_id: dict[int, JobTransitionEventRecord] = {}
    events_by_job: dict[str, list[JobTransitionEventRecord]] = {}
    for row in _required_table_capture(rows, "job_transition_events").rows:
        record = decode_job_transition_event(row)
        event_id = _captured_event_id(row)
        if event_id in events_by_id:
            raise _SourceProofRejected()
        events_by_id[event_id] = record
        if record.job_id not in jobs_by_id:
            # Every persisted event belongs to a present job.
            raise _SourceProofRejected()
        events_by_job.setdefault(record.job_id, []).append(record)
    chains_by_job = {
        job_id: sorted(records, key=lambda record: record.sequence)
        for job_id, records in events_by_job.items()
    }
    for job_id, job in jobs_by_id.items():
        validate_transition_chain(
            job_id, chains_by_job.get(job_id, ()), job
        )
    selections: list[JobDueSelectionRecord] = []
    selection_ids: set[int] = set()
    selection_keys: set[str] = set()
    linked_event_ids: set[int] = set()
    for row in _required_table_capture(rows, "job_due_selections").rows:
        record = decode_job_due_selection(row)
        if (
            record.id in selection_ids
            or record.idempotency_key in selection_keys
        ):
            raise _SourceProofRejected()
        selection_ids.add(record.id)
        selection_keys.add(record.idempotency_key)
        if record.event_id is not None:
            if record.event_id in linked_event_ids:
                raise _SourceProofRejected()
            linked_event_ids.add(record.event_id)
        selections.append(record)
    for record in selections:
        if record.outcome == JobDueSelectionOutcome.NONE:
            # The strict decoder already proved a none outcome
            # references no event: an exact empty scan needs no
            # historical rescan and proves no job continuity.
            continue
        if record.event_id not in events_by_id:
            raise _SourceProofRejected()
        event = events_by_id[record.event_id]
        validate_due_selection_link(
            record,
            event,
            chains_by_job[event.job_id],
            jobs_by_id[event.job_id],
        )
    return tuple(jobs_by_id[job_id] for job_id in sorted(jobs_by_id))


def _captured_event_id(row: sqlite3.Row) -> int:
    """One captured event row's exact integer primary key.

    The canonical event codec freezes the ledger's content but not its
    row identity, and the due-selection ledger references events by
    that primary key — so the exact captured ``id`` column value is
    the one join key between the two captures, and it is itself
    proven: an exact positive integer, never a coercion.
    """

    value = row["id"]
    if type(value) is not int or value < 1:
        raise _SourceProofRejected()
    return value


def _reconstruct_receipts(rows: object) -> tuple[AgentAcceptanceReceipt, ...]:
    """Strictly decode every acceptance-receipt row of one capture.

    Requires the exact bundle with exactly one
    ``agent_acceptance_receipts`` capture, decodes every captured row
    through the canonical receipt codec — no filter, projection,
    normalization, or repair — and preserves the capture's
    deterministic ``receipt_id`` row order. Any ordinary decoder or
    constructor failure is fully handled first and becomes the
    proof-rejected sentinel only after the handler exits, so no
    decoder text, cause, or value can chain into the eventual public
    failure.
    """

    receipts: list[AgentAcceptanceReceipt] = []
    decode_failed = False
    try:
        capture = _required_table_capture(rows, "agent_acceptance_receipts")
        for row in capture.rows:
            receipts.append(decode_agent_acceptance_receipt(row))
    except _RECONSTRUCTION_FAILURES:
        decode_failed = True
    if decode_failed:
        # Raised from plain control flow after the handler exited, so
        # the sentinel carries no exception context.
        raise _SourceProofRejected()
    return tuple(receipts)


def _reconstruct_publications(
    rows: object,
) -> tuple[AgentPublicationRecord, ...]:
    """Strictly decode and join every publication intent and commit row.

    Requires the exact bundle with exactly one
    ``agent_publication_intents`` and one ``agent_publication_commits``
    capture and decodes every captured row of both through the
    canonical publication codec, keyed by the codec-verified decoded
    publication ids. Unique decoded intent ids are required; every
    commit must join exactly one intent with no duplicate, dangling,
    or unconsumed commit; and exactly one record is built per intent
    in decoded publication-id order — ``PREPARED`` with a ``None``
    commit, or ``COMMITTED`` with the exact joined commit — leaving
    the exact intent/commit binding to the record constructor. Any
    ordinary decoder or constructor failure becomes the proof-rejected
    sentinel only after the handler exits.
    """

    records: list[AgentPublicationRecord] = []
    decode_failed = False
    try:
        intents_capture = _required_table_capture(
            rows, "agent_publication_intents"
        )
        commits_capture = _required_table_capture(
            rows, "agent_publication_commits"
        )
        intents = [decode_publication_intent(row) for row in intents_capture.rows]
        commits = [decode_publication_commit(row) for row in commits_capture.rows]
        intents_by_id = {}
        for intent in intents:
            if intent.publication_id in intents_by_id:
                raise _SourceProofRejected()
            intents_by_id[intent.publication_id] = intent
        commits_by_id = {}
        for commit in commits:
            if (
                commit.publication_id not in intents_by_id
                or commit.publication_id in commits_by_id
            ):
                raise _SourceProofRejected()
            commits_by_id[commit.publication_id] = commit
        for publication_id in sorted(intents_by_id):
            commit = commits_by_id.get(publication_id)
            records.append(
                AgentPublicationRecord(
                    publication_id=publication_id,
                    state=(
                        AgentPublicationState.COMMITTED
                        if commit is not None
                        else AgentPublicationState.PREPARED
                    ),
                    intent=intents_by_id[publication_id],
                    commit=commit,
                )
            )
    except _RECONSTRUCTION_FAILURES:
        decode_failed = True
    if decode_failed:
        # Same rule: raised only after the handler fully exited.
        raise _SourceProofRejected()
    if sum(1 for record in records if record.commit is not None) != len(commits):
        raise _SourceProofRejected()
    return tuple(records)
