"""Durable immutable filesystem publication repository (V3-03C2b).

V3-03C2b owns exactly one authority boundary here: one output already
proven by a committed V3-03C2a ``AgentAcceptanceReceipt`` may be
published once from an explicit isolated staging root to an explicit
isolated publication root, with a durable intent committed before any
filesystem mutation and a separate durable commit receipt written only
after immutable, hash-bound filesystem publication is proven. The
repository is pre-cutover cognitive artifact evidence only: a
COMMITTED publication advances no Candidate or DomainJob, makes no
research eligible, chooses no retry/backoff/terminality, schedules no
work, approves no strategy, and grants no execution or capital
authority. There is no transport, process spawning, network, or
composition root anywhere in this module, and recovery never invokes a
backend or gateway.

SQLite and a filesystem are not one ACID transaction, and no API here
claims otherwise. ``publish(request)`` executes the only truthful
state machine::

    ABSENT
      -- SQLite transaction commits immutable intent --> PREPARED
    PREPARED
      -- exact source-set verification
      -- owned temporary byte snapshot
      -- no-replace publication
      -- target/ownership verification
      -- separate SQLite transaction commits evidence --> COMMITTED

``PREPARED`` is not success and a visible target is not success: only
a strictly decoded commit row joined to its strictly decoded intent
and C2a receipt is ``COMMITTED``. Publication state is derived by
commit-row existence; the commit is an append-only one-to-one row,
never an update that overwrites PREPARED evidence.

The sole input authority is the frozen
:class:`~trader.persistence.agent_publication.AgentPublicationRequestV1`
carrying only a bounded publication idempotency key, the committed C2a
``receipt_id``, the selected output ref, the tuple of source bindings
in the exact order of every receipt output, and one canonical
target-relative path. The receipt is reloaded by ``receipt_id`` from
the same validated store, strictly decoded and revalidated, and the
binding tuple must equal the receipt's complete ordered
``(ref, sha256)`` output tuple with the selected ref identifying
exactly one member. A fresh ``GatewayOutcome``, ``ValidatedBundle``,
``AgentResult``, backend-declared VALID state, caller boolean,
digest-only assertion, or separately constructed receipt is absent
from the API and can never prepare or publish.

The root is explicit, absolute, strictly resolved, and pre-existing:
the repository never consults cwd, home, environment variables, V2
``data/``, or a default root, and the root plus every ancestor and
component used by the protocol must be ordinary directories — not
symlinks, junctions, or Windows reparse points. The resolved root is
also refused outright when it is — textually, case aliases included —
the live V2 production data directory or any directory inside it,
without that tree ever being read or mutated. The intent additionally
persists a three-way root binding: the case-folded identity, the exact
resolved root text, and the root directory's own filesystem identity —
device and inode, canonically encoded as bounded lowercase hex and
included in the semantic fingerprint — derived at repository
construction from an ordinary no-reparse root handle (or the root's
just-proven lstat where the platform has no directory-handle
contract). Every get, recovery, and filesystem touch first requires
that binding to equal the constructing repository's own root, and the
root's current identity is re-proven before every filesystem attempt
and recovery: a PREPARED intent can never be redirected through
another root — a same-path replacement directory included — while
distinct case-fold-equal roots still collide on their canonical
target claim rather than redirect. The three controlled subtrees
(``staging/``, ``published/``, ``.publication-tmp/``) must already
exist; C2b creates no source or target parent directory.

Every attempt reopens and hash-verifies all source bytes in receipt
order through no-follow opens with regular-file, reparse, hard-link
(``st_nlink != 1``), path-swap, and pre/post-read stability checks,
retaining only the selected output's exact bytes for the intent-owned
temporary snapshot. Every source open, the publication link, and the
strict target verification reopen are parent-bound: relative to a
pinned no-follow directory descriptor where the platform supports it
(``_PARENT_DIRFD_OPERATIONS``) — the pinned descriptor is closed in a
failure-contained ``finally`` and is never discarded — otherwise by
immediately revalidating the parent's bound stat identity around the
open or link, so a parent swapped between validation and use — even
one planted with exact-hash bytes or an exact-inode hard link — fails
closed. The exact ``.publication-tmp`` parent is bound the same way,
once per publication attempt around every bounded marker/snapshot
operation — exclusive creates, no-follow lstats, handle hashes and
stats, the publication link's source, and owned unlinks — so a
temporary-parent swap can redirect none of them into an uncontrolled
replacement; the best-effort post-COMMITTED cleanup pass holds its own
identical binding and deletes nothing when that parent's identity
changed. The PREPARED intent carries a random 128-bit nonce and the
protocol-owned temporary names are derived from the publication id
together with that nonce, so they are unpredictable before PREPARED
commits; after PREPARED commits, an exact zero-byte owner marker is
created with exclusive create at the nonce-derived name and fsynced
before it can count as proof, and that
marker plus the matching intent is the only ownership proof for the
adjacent byte snapshot — a missing, non-regular, non-zero, reparse,
wrong-name, or conflicting marker proves nothing, and no other file
is ever removed. Publication is an atomic same-filesystem hard link
(the portable no-replace primitive: it fails if the target exists,
unlike rename/replace). The snapshot stays present until COMMITTED so
recovery can prove the visible target and snapshot are the same
filesystem object; C2b then strictly reopens and hashes the target by
handle before commit and never chmods, rewrites, truncates, replaces,
renames away, quarantines, or deletes a target. On POSIX the snapshot
file and target parent directory are fsynced before the commit row —
the parent through the exact pinned target-parent descriptor the
no-replace link resolved through, before that descriptor is closed,
and on the owned-target recovery path through a freshly bound pin of
the exact current parent, never an unpinned absolute reopen — so a
parent swapped after the link cannot redirect the directory fsync
into the replacement. Every durability fsync open is itself proven by
handle: the snapshot is reopened no-follow and its ``fstat`` must
match the identity this attempt already hash-proved, and the
fallback's parent path open is no-follow and ``fstat``-proven to be
exactly the bound directory — so a swapped symlink or non-regular
leaf is never followed or flushed, and a swap-open-restore of the
parent pathname can never lend the replacement directory as the
proof. On Windows CPython has no portable
directory-fsync contract, so the
required process-crash proof is the successful exclusive hard-link
creation followed by reopening, same-file/stat verification, and full
target hash verification after the already-fsynced snapshot (the
module-level ``_DIRECTORY_FSYNC_SUPPORTED`` flag names the branch;
tests exercise both sides explicitly). Power-loss guarantees beyond
the host filesystem's documented flushed-file and directory-entry
semantics are not claimed.

Concurrency is serialization, not cross-resource atomicity:
publication and recovery hold one ``BEGIN IMMEDIATE`` transaction
across the bounded filesystem proof and commit-row insert, so at most
one repository connection can act as publisher/recoverer at a time,
a database lock before that transaction causes no filesystem
mutation, and a process death rolls the transaction back while the
durable intent and owned filesystem facts remain recoverable. Exact
replay after COMMITTED verifies the current target against its
committed identity and hash and returns the original record without
rewrite — hashing no more bytes than the commit row's own byte
count, exactly which must arrive; a missing, changed, replaced, or
non-regular target after COMMITTED is durable corruption that is
never self-healed from source or temporary bytes. Post-COMMITTED
cleanup removes only the
matching owned snapshot and zero-byte owner marker, best-effort,
after durable success, and only while the commit evidence still
proves each entry — the snapshot ordinary, exact-hash, and the same
filesystem identity as the committed target, the marker the exact
zero-byte regular file at the nonce-derived name; anything absent or
conflicting is left in place, and cleanup failures (including
``BaseException``) never replace the committed result.

All ordinary and ``BaseException`` paths roll back best-effort only
when this connection owns a transaction; rollback and cleanup failures
never replace the primary error, and no exception, SQLite, or OS text,
path, ref, key, hash, or content is ever echoed — repository errors
expose only the closed reason/stage enums and fixed text from
:mod:`trader.persistence.errors`. The repository records facts; it
does not choose retries, delays, or domain terminality.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import stat
from datetime import UTC, datetime
from pathlib import Path

from trader.persistence.agent_publication import (
    PUBLICATION_PUBLISHED_SUBTREE,
    PUBLICATION_STAGING_SUBTREE,
    PUBLICATION_TEMPORARY_SUBTREE,
    AgentPublicationBoundSource,
    AgentPublicationCommit,
    AgentPublicationIntent,
    AgentPublicationRecord,
    AgentPublicationRequestV1,
    AgentPublicationState,
    build_publication_intent,
    decode_publication_commit,
    decode_publication_intent,
    derive_publication_target_identity,
    encode_publication_commit_payload,
    encode_publication_intent_payload,
    require_agent_publication_id,
    require_agent_publication_output_ref,
)
from trader.persistence.agent_receipt import (
    AgentAcceptanceReceipt,
    decode_agent_acceptance_receipt,
    require_agent_acceptance_receipt_id,
)
from trader.persistence.errors import (
    AgentAcceptanceCorruption,
    AgentPublicationConflict,
    AgentPublicationCorruption,
    AgentPublicationFilesystemError,
    AgentPublicationReason,
    AgentPublicationRejection,
    AgentPublicationSourceFailure,
    AgentPublicationStage,
    AgentPublicationStoreError,
    V3StoreIdentityError,
)
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import format_utc

#: Whether this platform has the portable directory-fsync contract the
#: POSIX durability branch requires. Windows CPython has none, so the
#: required crash proof there is the no-replace hard link plus reopen,
#: same-file/stat verification, and full target hash verification of
#: the already-fsynced snapshot. Tests exercise both branches.
_DIRECTORY_FSYNC_SUPPORTED = os.name == "posix"

#: Whether this platform supports directory-fd-relative no-follow
#: opens, no-follow stats, unlinks, and hard-link creation. The
#: lstat-relative requirement is probed through ``os.stat``:
#: ``os.lstat(path, dir_fd=...)`` is the documented wrapper for
#: ``os.stat(..., follow_symlinks=False)``, and Python — 3.12 on
#: Linux included — does not advertise ``os.lstat`` itself in
#: ``os.supports_dir_fd`` even where the wrapper accepts ``dir_fd``.
#: Where supported, every source open, the publication link, the
#: strict target verification reopen, and every bounded
#: marker/snapshot operation are performed relative to a pinned
#: parent directory descriptor — the open and both lstat
#: cross-checks resolve the basename inside the pinned directory
#: itself — so a parent swapped between validation and use cannot
#: redirect any of them; where unsupported (Windows), the parent's
#: stat identity is bound immediately before the operation and
#: revalidated immediately after it instead. Tests exercise both
#: branches.
_PARENT_DIRFD_OPERATIONS = (
    os.name == "posix"
    and os.open in os.supports_dir_fd
    and os.link in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
)

#: The live V2 production data directory of this checkout — the
#: repository root's own ``data/`` tree this module lives three levels
#: beneath (``trader/persistence/``). Refused — textually, including
#: case aliases — as a publication root or as an ancestor of one,
#: without ever reading, stat'ing, creating, or mutating it: the
#: directory does not even have to exist for the refusal to fire.
_LIVE_V2_DATA_DIRECTORY = Path(__file__).resolve().parents[2] / "data"

#: Streaming chunk size for byte verification and snapshot writes.
_READ_CHUNK = 1 << 20

_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)


class _PublicationRepositoryCapability:
    """Private construction token held only by
    :meth:`CandidateStore.publication_repository`."""

    __slots__ = ()


_PUBLICATION_REPOSITORY_CAPABILITY = _PublicationRepositoryCapability()


class _TemporaryParentBinding:
    """One attempt-scoped binding of the exact protocol temporary parent.

    The ``.publication-tmp`` directory proven ordinary at the binding is
    bound once around every bounded marker/snapshot operation of one
    publication attempt — exclusive creates, no-follow lstats, handle
    hashes and stats, the publication link's source, and owned unlinks —
    so a parent swapped between those operations can never redirect any
    of them. On the directory-fd branch the binding holds the pinned
    ``O_NOFOLLOW|O_DIRECTORY`` descriptor itself and every operation
    resolves its basename inside it; on the revalidation branch it holds
    the parent's bound stat identity and every operation revalidates the
    current parent against it immediately before and after use. The
    binding also retains the owned byte snapshot's attempt-proven
    filesystem identity — set once :meth:`_ensure_owned_snapshot` has
    hash-proven the exact bytes this attempt — because the POSIX
    durability pass's later fsync reopen of the snapshot must name
    exactly that proven file, never whatever the leaf name points at by
    then. Closing the binding is failure-contained and idempotent.
    """

    __slots__ = ("parent", "identity", "fd", "snapshot_identity")

    def __init__(self, parent: str, identity: tuple[int, int], fd: int | None) -> None:
        self.parent = parent
        self.identity = identity
        self.fd = fd
        self.snapshot_identity: tuple[int, int] | None = None

    def close(self) -> None:
        if self.fd is not None:
            _safe_close(self.fd)
            self.fd = None


class AgentPublicationRepository:
    """Immutable publication persistence for V3-03C2b.

    Constructed only through :meth:`CandidateStore.publication_repository`,
    which supplies the already-validated isolated V3 connection plus an
    explicit publication root. The private capability token is a naming
    convention that can be imported, so construction itself fails
    closed as well: the connection is revalidated as a supported
    current-version V3 store with foreign keys enabled, and the root is
    validated as an explicit absolute strictly resolved existing
    ordinary directory carrying the three pre-existing controlled
    subtrees. The public surface is exactly ``publish``, ``recover``,
    the read-only lookups ``get`` and ``get_by_receipt_output``, and
    the one bool-only current-target observation
    ``inspect_current_target_by_receipt_output``; there is no update,
    replace, adopt, repair, quarantine, or delete API.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        root: str | Path,
        capability: _PublicationRepositoryCapability | None = None,
    ) -> None:
        if capability is not _PUBLICATION_REPOSITORY_CAPABILITY:
            raise TypeError(
                "AgentPublicationRepository is constructed only through "
                "CandidateStore.publication_repository, which validates "
                "store identity and schema before any repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "AgentPublicationRepository requires PRAGMA foreign_keys to "
                "already be enabled on the connection; construct it through "
                "CandidateStore.publication_repository, which uses the "
                "store's validated connection",
                reason="foreign_keys_disabled",
            )
        self._conn = conn
        self._root_path = self._resolve_root(root)
        self._root_identity = _canonical_root_identity(self._root_path)
        self._resolved_root = _root_binding_text(self._root_path)
        self._root_file_identity = self._capture_root_identity()
        self._validate_controlled_root()

    # -- public surface ------------------------------------------------------

    def publish(self, request: AgentPublicationRequestV1) -> AgentPublicationRecord:
        """Prepare one immutable intent, then attempt its publication.

        Every request and receipt check runs before the prepare
        transaction, so a rejected call never opens one. The unique
        idempotency key decides replay: identical semantics reuse the
        originally prepared intent — its original nonce and
        ``prepared_at`` included — without a second row; different
        semantics under the same key, or another intent claiming the
        selected output or the canonical target, raise the typed
        fixed-text conflict before any filesystem mutation by the
        loser. A failed call never returns a record; only a committed
        commit row does.
        """

        if type(request) is not AgentPublicationRequestV1:
            raise AgentPublicationRejection(
                reason=AgentPublicationReason.REQUEST,
                stage=AgentPublicationStage.REQUEST,
            )
        receipt = self._load_receipt(request.receipt_id)
        try:
            intent = build_publication_intent(
                idempotency_key=request.idempotency_key,
                receipt=receipt,
                sources=request.sources,
                selected_output_ref=request.selected_output_ref,
                root_identity=self._root_identity,
                resolved_root=self._resolved_root,
                root_device=self._root_file_identity[0],
                root_inode=self._root_file_identity[1],
                target_path=request.target_path,
                nonce=self._allocate_nonce(),
                prepared_at=datetime.now(UTC),
            )
        except ValueError:
            # Every public request-semantic refusal — reordered,
            # dropped, or extra bindings, a foreign selected ref, an
            # aliased target — is the typed fixed-text rejection; no
            # value-bearing ValueError ever escapes the public API.
            raise AgentPublicationRejection(
                reason=AgentPublicationReason.REQUEST,
                stage=AgentPublicationStage.REQUEST,
            ) from None
        publication_id = self._prepare_transaction(intent)
        return self._publication_transaction(publication_id)

    def recover(self, publication_id: str) -> AgentPublicationRecord | None:
        """Resume one PREPARED publication from durable facts only.

        Accepts no task, result, bundle, receipt value, source mapping,
        target, or caller proof: the committed receipt, the persisted
        intent, the configured root, and current filesystem facts are
        the only inputs. A publication with no durable intent returns
        ``None``; otherwise the same serialized publication transaction
        proves the complete facts again and commits exactly as
        ``publish`` would.
        """

        try:
            require_agent_publication_id("publication_id", publication_id)
        except ValueError:
            raise AgentPublicationRejection(
                reason=AgentPublicationReason.REQUEST,
                stage=AgentPublicationStage.REQUEST,
            ) from None
        try:
            row = self._conn.execute(
                "SELECT publication_id FROM agent_publication_intents "
                "WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.LOOKUP
            ) from None
        if row is None:
            return None
        return self._publication_transaction(publication_id)

    def get(self, publication_id: str) -> AgentPublicationRecord | None:
        """Return the reconstructed durable publication record, or ``None``.

        The read-only lookup: the strictly decoded intent, and — when a
        commit row exists — the strictly decoded commit joined to it.
        Publication state is derived by commit-row existence. The
        lookup never writes and never consults the filesystem; a
        COMMITTED target whose current facts changed is surfaced by
        replay, not repaired here.
        """

        try:
            require_agent_publication_id("publication_id", publication_id)
        except ValueError:
            raise AgentPublicationRejection(
                reason=AgentPublicationReason.REQUEST,
                stage=AgentPublicationStage.REQUEST,
            ) from None
        try:
            intent_row = self._conn.execute(
                "SELECT * FROM agent_publication_intents WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.LOOKUP
            ) from None
        if intent_row is None:
            return None
        intent = decode_publication_intent(intent_row)
        self._require_intent_root_binding(intent, stage=AgentPublicationStage.LOOKUP)
        try:
            commit_row = self._conn.execute(
                "SELECT * FROM agent_publication_commits WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.LOOKUP
            ) from None
        commit = None if commit_row is None else decode_publication_commit(commit_row)
        return AgentPublicationRecord(
            publication_id=publication_id,
            state=(
                AgentPublicationState.PREPARED
                if commit is None
                else AgentPublicationState.COMMITTED
            ),
            intent=intent,
            commit=commit,
        )

    def get_by_receipt_output(
        self, receipt_id: str, selected_output_ref: str
    ) -> AgentPublicationRecord | None:
        """Return the record for one exact receipt/output pair, or ``None``.

        The receipt/output-keyed read over the immutable
        ``UNIQUE (receipt_id, selected_output_ref)`` intent edge: one
        explicit ``BEGIN``/``COMMIT`` read transaction on the
        repository's validated connection holds the exact-pair select,
        the C2a receipt select and strict decode, the intent
        reconstruction and root binding check, the receipt/intent
        cross-record check — the decoded receipt's complete ordered
        ``(ref, sha256)`` outputs must equal the decoded intent's
        bound sources, so a canonical intent can never bind a foreign
        ref/hash to a real receipt — and the optional commit select,
        strict decode, and intent cross-validation inside one SQLite
        snapshot. ``get`` is never called as a second
        non-atomic read, and no write-capable or filesystem-verifying
        path — ``publish``, ``recover``,
        ``_publication_transaction`` — is ever entered. A present
        pair is returned exactly as ``get`` would return it:
        ``PREPARED`` only when no commit row exists, ``COMMITTED``
        only when its strictly decoded commit row matches its decoded
        intent on every joined field. No matching pair is ``None`` —
        a valid but unrelated receipt or ref is never guessed,
        normalized, or widened.

        The lookup writes nothing, opens no filesystem path, and
        reads no output bytes: a positive result is a durable record
        lookup, not a proof. It establishes no child association,
        Gateway acceptance provenance beyond the decoded C2a receipt
        row, live publication bytes, currentness, delivery, child
        success, GREEN, or execution permission, and ``COMMITTED``
        asserts nothing about the target's present contents.

        Malformed identifiers reject with the fixed request rejection
        before any SQL runs. A multiply matched pair, a foreign root,
        a missing, mismatched, or output-disagreeing receipt — a
        corrupt C2a receipt row included, re-classified onto the C2b
        corruption class — a tampered intent/commit row, or an
        unknown record schema fails closed through the existing fixed
        corruption/conflict classes; a transaction the connection
        cannot safely start or finish — including one already open by
        another caller — is the fixed store error, and only a
        transaction this method started is ever rolled back.
        """

        try:
            require_agent_acceptance_receipt_id("receipt_id", receipt_id)
            require_agent_publication_output_ref(
                "selected_output_ref", selected_output_ref
            )
        except ValueError:
            raise AgentPublicationRejection(
                reason=AgentPublicationReason.REQUEST,
                stage=AgentPublicationStage.REQUEST,
            ) from None
        conn = self._conn
        if conn.in_transaction:
            # Another caller's transaction already owns the connection:
            # this lookup cannot safely start its scoped snapshot, and
            # it must never roll back someone else's work.
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.LOOKUP
            ) from None
        try:
            conn.execute("BEGIN")
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.LOOKUP
            ) from None
        try:
            rows = conn.execute(
                "SELECT * FROM agent_publication_intents "
                "WHERE receipt_id = ? AND selected_output_ref = ?",
                (receipt_id, selected_output_ref),
            ).fetchall()
            if not rows:
                conn.execute("COMMIT")
                return None
            # The unique edge makes two matched rows impossible in a
            # genuine store; a multiply matched fixture is corruption,
            # never an arbitrary pick.
            if len(rows) != 1:
                raise AgentPublicationCorruption()
            intent = decode_publication_intent(rows[0])
            self._require_intent_root_binding(
                intent, stage=AgentPublicationStage.LOOKUP
            )
            receipt_row = conn.execute(
                "SELECT * FROM agent_acceptance_receipts WHERE receipt_id = ?",
                (intent.receipt_id,),
            ).fetchone()
            if receipt_row is None:
                raise AgentPublicationCorruption(
                    reason=AgentPublicationReason.RECEIPT,
                    stage=AgentPublicationStage.RECEIPT,
                )
            try:
                receipt = decode_agent_acceptance_receipt(receipt_row)
            except AgentAcceptanceCorruption:
                # The C2a decoder's own fixed corruption is
                # re-classified to the C2b receipt corruption: the
                # public surface of this repository stays the closed
                # C2b error taxonomy, and no value-bearing cause or
                # context travels with the re-classification.
                raise AgentPublicationCorruption(
                    reason=AgentPublicationReason.RECEIPT,
                    stage=AgentPublicationStage.RECEIPT,
                ) from None
            if (
                receipt.receipt_id != intent.receipt_id
                or receipt.semantic_fingerprint != intent.receipt_fingerprint
            ):
                raise AgentPublicationCorruption(
                    reason=AgentPublicationReason.RECEIPT,
                    stage=AgentPublicationStage.RECEIPT,
                )
            # Cross-record consistency the intent's own decoder cannot
            # prove: the decoded intent may be internally canonical
            # yet bind a foreign ref/hash set to this real receipt.
            # Every receipt output must equal the bound source of the
            # same position — complete, ordered, ref and digest — so
            # the selected ref/digest (already proven the agreeing
            # member of the bound set by the intent decoder) is also
            # exactly one genuine output of the decoded receipt.
            receipt_outputs = tuple(
                (output.ref, output.sha256) for output in receipt.outputs
            )
            bound_sources = tuple(
                (source.output_ref, source.sha256) for source in intent.sources
            )
            if receipt_outputs != bound_sources:
                raise AgentPublicationCorruption(
                    reason=AgentPublicationReason.RECEIPT,
                    stage=AgentPublicationStage.RECEIPT,
                )
            commit_row = conn.execute(
                "SELECT * FROM agent_publication_commits WHERE publication_id = ?",
                (intent.publication_id,),
            ).fetchone()
            commit = (
                None if commit_row is None else decode_publication_commit(commit_row)
            )
            if commit is not None and not _commit_matches_intent(commit, intent):
                raise AgentPublicationCorruption()
            record = AgentPublicationRecord(
                publication_id=intent.publication_id,
                state=(
                    AgentPublicationState.PREPARED
                    if commit is None
                    else AgentPublicationState.COMMITTED
                ),
                intent=intent,
                commit=commit,
            )
            conn.execute("COMMIT")
            return record
        except (
            AgentPublicationConflict,
            AgentPublicationCorruption,
            AgentPublicationRejection,
        ):
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.LOOKUP
            ) from None
        except BaseException:
            self._rollback()
            raise

    def inspect_current_target_by_receipt_output(
        self, receipt_id: str, selected_output_ref: str
    ) -> bool:
        """One fixed, value-free observation: is the current target the
        committed one?

        ``True`` means exactly this and nothing more: inside one safe
        SQLite read snapshot the exact C2a receipt, C2b intent, root
        binding, and C2b commit were strictly reconstructed as
        ``COMMITTED`` — through :meth:`get_by_receipt_output`, whose
        strict row decoding, ordered receipt/output validation, root
        binding, commit-to-intent cross-checks, and one-snapshot
        behavior this observation reuses whole rather than duplicating
        or weakening — and after that snapshot closed the repository's
        explicit root identity was revalidated, the subsequently
        opened current target passed the existing shared no-follow,
        parent-pinned, stable identity/size/link-count/hash/
        path-recheck verifier with exactly the decoded commit's
        ``target_bytes`` as its cumulative read bound, and that same
        root identity was revalidated once more after the proof
        closed, bracketing it.

        The two phases are not one atomic fact. The SQLite snapshot and
        the later bounded filesystem read are separate observations:
        ``True`` says only that the strict committed record existed in
        that database snapshot and the subsequent bounded read matched
        the commit at that observation, with the root identity holding
        at both ends of that read. The closing revalidation narrows
        the replacement window but locks nothing: the target, the
        root, or the database may still change after the closing
        revalidation or the instant the method returns; nothing is
        locked, re-checked, or repaired after the fact.

        ``False`` covers every non-positive state or failed proof and
        carries no detail: an absent pair, a ``PREPARED`` record, a
        malformed identifier, a foreign receipt, ref, or root, a
        tampered or undecodable row, a store or transaction failure, a
        replaced root or target, a symlink, a missing, wrong-sized, or
        corrupted target, an unstable or failing read, and any other
        unexpected or ambiguous repository or filesystem condition all
        fail closed to the same fixed boolean. No record, path, root,
        ref, digest, content, byte count, exception detail, cause, or
        context is returned, rendered, raised, or logged, and the
        observation writes nothing, materializes no output, and never
        enters ``publish``, ``recover``, ``_publication_transaction``,
        or any cleanup path.

        The observation proves nothing else: no child association, no
        C2a acceptance provenance beyond the decoded receipt row the
        pair read already proved, no Agent output quality or
        acceptance, no delivery, GREEN, scheduling, execution, or
        trading authority — ``True`` is one instantaneous read-only
        fact about a committed publication's current target bytes.
        """

        try:
            record = self.get_by_receipt_output(receipt_id, selected_output_ref)
        except Exception:
            # Every non-positive lookup state — malformed identifiers,
            # a foreign root, tampered or undecodable rows, a store or
            # transaction failure — collapses into the one fixed
            # negative verdict; no typed text, cause, or context
            # survives the boolean surface.
            return False
        if record is None or record.commit is None:
            # Only a strictly COMMITTED record with a decoded commit
            # proceeds to any filesystem fact: PREPARED and absent
            # pairs stop here, snapshot already closed.
            return False
        intent = record.intent
        commit = record.commit
        try:
            # Filesystem work starts only now, after the read snapshot
            # closed: the root's full chain and captured filesystem
            # identity are re-proven immediately around the target
            # proof, so a same-path replacement root fails closed
            # before the target is ever named.
            self._revalidate_root(stage=AgentPublicationStage.REPLAY)
            # The sole bounded shared-reader proof, unchanged: the
            # decoded commit's own ``target_bytes`` is the cumulative
            # read bound and its pinned filesystem identity is the
            # expected one.
            self._verify_committed_target(intent, commit)
            # The bracket's closing half: the verifier above pins the
            # target's parent, not the root, so a root replaced at the
            # same path during the proof — even one whose canonical
            # target path carries a hard link to the exact committed
            # inode, passing every per-leaf check — is refused here
            # before ``True`` is ever returned.
            self._revalidate_root(stage=AgentPublicationStage.REPLAY)
        except Exception:
            return False
        return True

    # -- root validation -----------------------------------------------------

    def _resolve_root(self, root: str | Path) -> Path:
        """Resolve the explicit root; refuse every uncontrolled spelling.

        The root must be caller-supplied and absolute. Every component
        from the anchor down — the root and all its ancestors — must
        exist as an ordinary non-reparse directory right now, so a
        symlink, junction, or reparse-point alias can never smuggle an
        uncontrolled directory into the protocol. The resolved root may
        never be the live V2 production data directory or live inside
        it — refused by textual identity, case aliases included,
        without the tree ever being read or mutated. The identity is
        the strictly resolved absolute text; cwd, home, environment
        variables, and any default root are never consulted.
        """

        if isinstance(root, Path):
            candidate = root
        elif isinstance(root, str) and root.strip():
            candidate = Path(root)
        else:
            raise self._root_rejection()
        if not candidate.is_absolute():
            raise self._root_rejection()
        try:
            resolved = Path(os.path.realpath(str(candidate)))
        except OSError:
            raise self._root_rejection() from None
        if not resolved.is_absolute():
            raise self._root_rejection()
        # The live-V2 refusal is purely textual and precedes every
        # existence check: the refused tree need not exist, and it is
        # never read or mutated by the refusal itself.
        self._refuse_live_v2_root(resolved)
        # The caller-supplied chain is lstat-walked first: a symlink,
        # junction, or reparse point anywhere the caller spelled would
        # otherwise vanish behind the resolution above.
        self._require_ordinary_directory_chain(candidate)
        self._require_ordinary_directory_chain(resolved)
        return resolved

    def _refuse_live_v2_root(self, resolved: Path) -> None:
        """Refuse the live V2 production data tree as (or above) the root.

        A purely textual, case-folded comparison of the resolved root
        against the live V2 ``data/`` directory: equal to it or inside
        it is refused before any component validation, so the tree is
        never read, stat'ed, created, or mutated — it need not exist.
        """

        root_text = _root_binding_text(resolved)
        live_text = _root_binding_text(_LIVE_V2_DATA_DIRECTORY)
        folded = root_text.casefold()
        live_folded = live_text.casefold()
        if folded == live_folded or folded.startswith(live_folded + "/"):
            raise self._root_rejection()

    def _require_intent_root_binding(
        self, intent: AgentPublicationIntent, *, stage: AgentPublicationStage
    ) -> None:
        """Prove the persisted intent belongs to this constructed root.

        The exact resolved root binding and the persisted filesystem
        identity — device and inode captured from the constructing
        repository's proven root handle — must both equal this
        repository's own before the intent can be read through a
        publication record, recovered, or used for any filesystem
        fact: a PREPARED intent can never be redirected through
        another root — including a distinct case-fold-equal spelling,
        or a replacement directory at the exact same resolved path —
        only its original root may complete it.
        """

        if (
            intent.resolved_root != self._resolved_root
            or (
                intent.root_device,
                intent.root_inode,
            )
            != self._root_file_identity
        ):
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.ROOT,
                stage=stage,
            )

    def _root_rejection(self) -> AgentPublicationRejection:
        return AgentPublicationRejection(
            reason=AgentPublicationReason.ROOT,
            stage=AgentPublicationStage.REQUEST,
        )

    def _validate_controlled_root(self) -> None:
        """Require the three pre-existing controlled subtrees.

        C2b creates no source or target parent directory: ``staging/``,
        ``published/``, and ``.publication-tmp/`` must already exist as
        ordinary non-reparse directories inside the root.
        """

        for name in (
            PUBLICATION_STAGING_SUBTREE,
            PUBLICATION_PUBLISHED_SUBTREE,
            PUBLICATION_TEMPORARY_SUBTREE,
        ):
            subtree = self._root_path / name
            self._require_ordinary_directory_chain(subtree)

    def _require_ordinary_directory_chain(self, path: Path) -> None:
        """lstat every component from the anchor: ordinary directories only."""

        current = path.anchor
        for component in path.parts[1:]:
            current = os.path.join(current, component)
            try:
                info = os.lstat(current)
            except OSError:
                raise self._root_rejection() from None
            if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
                raise self._root_rejection()

    def _capture_root_identity(self) -> tuple[int, int]:
        """Capture the root's filesystem identity from a proven handle.

        The identity — device and inode — is derived from an ordinary
        no-reparse root handle where the platform supports directory
        handles (``_PARENT_DIRFD_OPERATIONS``: an
        ``O_NOFOLLOW|O_DIRECTORY`` open whose ``fstat`` must prove the
        same ordinary directory the chain walk just proved), otherwise
        from the root's own just-proven lstat. It is frozen into every
        intent this repository prepares and re-proven before every
        filesystem attempt and recovery, so a same-path replacement
        directory can never silently stand in for the root.
        """

        identity = self._stat_root_identity()
        if identity is None:
            raise self._root_rejection()
        return identity

    def _stat_root_identity(self) -> tuple[int, int] | None:
        """The root's current filesystem identity, or ``None`` when it
        is not provably the same ordinary non-reparse directory."""

        if _PARENT_DIRFD_OPERATIONS:
            try:
                handle = os.open(
                    str(self._root_path),
                    os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY,
                )
            except OSError:
                return None
            try:
                info = os.fstat(handle)
            except OSError:
                _safe_close(handle)
                return None
            except BaseException:
                _safe_close(handle)
                raise
            _safe_close(handle)
            if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
                return None
            return (info.st_dev, info.st_ino)
        try:
            info = os.lstat(self._root_path)
        except OSError:
            return None
        if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
            return None
        return (info.st_dev, info.st_ino)

    def _revalidate_root(self, *, stage: AgentPublicationStage) -> None:
        """Re-prove the full root chain and identity on every attempt.

        The ordinary-directory chain and the three controlled subtrees
        are re-proven, and the root's current filesystem identity must
        still equal the identity captured at construction — the one
        frozen into every intent this repository prepares. A root
        replaced at the same path between attempts fails closed with
        the typed ROOT conflict before any filesystem mutation.
        """

        self._require_ordinary_directory_chain(self._root_path)
        self._validate_controlled_root()
        if self._stat_root_identity() != self._root_file_identity:
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.ROOT,
                stage=stage,
            )

    def _absolute(self, relative_path: str) -> str:
        """Join one validated canonical relative path under the root."""
        return str(self._root_path.joinpath(*relative_path.split("/")))

    # -- transactions ---------------------------------------------------------

    def _prepare_transaction(self, intent: AgentPublicationIntent) -> str:
        """Commit the immutable intent before any filesystem mutation.

        One ``BEGIN IMMEDIATE`` transaction: the C2a receipt is re-read
        and strictly revalidated under the lock; the idempotency-key,
        output-claim, and target-claim unique edges are resolved;
        absent semantics insert exactly one intent and commit; same
        key/same full semantics commits the empty transaction and
        returns the original intent — its original nonce and
        ``prepared_at`` included; same key/different semantics or
        another intent claiming the output/target rolls back with the
        typed fixed-text conflict. Lock/write/commit uncertainty
        returns no success and is resolved only by exact replay or
        read.
        """

        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.PREPARE
            ) from None
        try:
            locked_receipt = self._load_receipt(intent.receipt_id)
            if (
                locked_receipt.receipt_id != intent.receipt_id
                or locked_receipt.semantic_fingerprint != intent.receipt_fingerprint
            ):
                raise AgentPublicationCorruption(
                    reason=AgentPublicationReason.RECEIPT,
                    stage=AgentPublicationStage.RECEIPT,
                )
            stored = conn.execute(
                "SELECT * FROM agent_publication_intents WHERE idempotency_key = ?",
                (intent.idempotency_key,),
            ).fetchone()
            if stored is None:
                self._resolve_output_claim(intent)
                self._resolve_target_claim(intent)
                self._insert_intent(intent)
                conn.execute("COMMIT")
                return intent.publication_id
            decoded = decode_publication_intent(stored)
            if not _same_intent_semantics(decoded, intent):
                raise AgentPublicationConflict(
                    reason=AgentPublicationReason.REPLAY,
                    stage=AgentPublicationStage.PREPARE,
                )
            conn.execute("COMMIT")
            return decoded.publication_id
        except (
            AgentPublicationConflict,
            AgentPublicationCorruption,
            AgentPublicationRejection,
        ):
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.PREPARE
            ) from None
        except BaseException:
            self._rollback()
            raise

    def _resolve_output_claim(self, intent: AgentPublicationIntent) -> None:
        claim = self._conn.execute(
            "SELECT publication_id FROM agent_publication_intents "
            "WHERE receipt_id = ? AND selected_output_ref = ?",
            (intent.receipt_id, intent.selected_output_ref),
        ).fetchone()
        if claim is not None:
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.CLAIM,
                stage=AgentPublicationStage.PREPARE,
            )

    def _resolve_target_claim(self, intent: AgentPublicationIntent) -> None:
        claim = self._conn.execute(
            "SELECT publication_id FROM agent_publication_intents "
            "WHERE target_identity = ?",
            (
                derive_publication_target_identity(
                    intent.root_identity, intent.target_path
                ),
            ),
        ).fetchone()
        if claim is not None:
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.CLAIM,
                stage=AgentPublicationStage.PREPARE,
            )

    def _publication_transaction(self, publication_id: str) -> AgentPublicationRecord:
        """Hold the write lock across the bounded filesystem proof.

        A new ``BEGIN IMMEDIATE`` transaction serializes at most one
        publisher/recoverer at a time. With a valid commit row already
        present, exact replay verifies the current target against its
        committed identity/hash and returns the original record without
        rewrite. Otherwise every source is reopened and hash-verified
        in receipt order, the owned marker/snapshot protocol runs, the
        no-replace hard link publishes, the target is reopened and
        hashed, and only then does the append-only commit row commit.
        Any failure rolls the transaction back; the durable intent and
        owned filesystem facts remain recoverable.
        """

        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.COMMIT
            ) from None
        try:
            intent = self._load_intent(publication_id)
            self._require_intent_root_binding(
                intent, stage=AgentPublicationStage.REPLAY
            )
            # The root's filesystem identity is re-proven before every
            # filesystem attempt and recovery — committed-replay
            # verification and cleanup included — so a same-path
            # replacement root fails closed before any target or
            # temporary fact is touched.
            self._revalidate_root(stage=AgentPublicationStage.REPLAY)
            commit_row = conn.execute(
                "SELECT * FROM agent_publication_commits WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
            if commit_row is not None:
                commit = decode_publication_commit(commit_row)
                record = AgentPublicationRecord(
                    publication_id=publication_id,
                    state=AgentPublicationState.COMMITTED,
                    intent=intent,
                    commit=commit,
                )
                self._verify_committed_target(intent, commit)
                conn.execute("COMMIT")
                self._cleanup_owned_temporary(intent, commit)
                return record

            receipt = self._load_receipt(intent.receipt_id)
            if receipt.semantic_fingerprint != intent.receipt_fingerprint:
                raise AgentPublicationCorruption(
                    reason=AgentPublicationReason.RECEIPT,
                    stage=AgentPublicationStage.RECEIPT,
                )
            record = self._attempt_publication(intent, receipt)
            conn.execute("COMMIT")
            self._cleanup_owned_temporary(intent, record.commit)
            return record
        except (
            AgentPublicationConflict,
            AgentPublicationCorruption,
            AgentPublicationRejection,
            AgentPublicationSourceFailure,
            AgentPublicationFilesystemError,
        ):
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.COMMIT
            ) from None
        except BaseException:
            self._rollback()
            raise

    # -- the bounded filesystem proof ----------------------------------------

    def _attempt_publication(
        self, intent: AgentPublicationIntent, receipt: AgentAcceptanceReceipt
    ) -> AgentPublicationRecord:
        """Verify everything, publish once, and build the commit evidence.

        Runs entirely inside the publication transaction: the root
        chain is re-proved against the intent's exact root binding, the
        complete ordered source set is reopened and hash-verified with
        only the selected bytes retained, the owned marker/snapshot
        protocol runs — every bounded temporary operation resolving
        through one attempt-scoped binding of the exact
        ``.publication-tmp`` parent, closed failure-contained — the
        no-replace hard link (or the ownership-proven reuse of an
        already-visible target) publishes, and the reopened target's
        exact bytes and filesystem identity become the commit evidence.
        """

        self._require_intent_root_binding(intent, stage=AgentPublicationStage.PUBLISH)
        self._revalidate_root(stage=AgentPublicationStage.PUBLISH)
        if tuple((output.ref, output.sha256) for output in receipt.outputs) != tuple(
            (source.output_ref, source.sha256) for source in intent.sources
        ):
            raise AgentPublicationCorruption(
                reason=AgentPublicationReason.RECEIPT,
                stage=AgentPublicationStage.RECEIPT,
            )
        selected_bytes = self._verify_sources(intent)

        temporary = self._bind_temporary_parent()
        try:
            marker_ok = self._ensure_owner_marker(intent, temporary)
            self._ensure_owned_snapshot(intent, selected_bytes, marker_ok, temporary)
            target_absolute = self._absolute(intent.target_path)
            self._publish_target(intent, target_absolute, temporary)
            commit = self._verify_target_and_build_commit(
                intent, target_absolute, temporary
            )
        finally:
            temporary.close()
        self._insert_commit(commit)
        return AgentPublicationRecord(
            publication_id=intent.publication_id,
            state=AgentPublicationState.COMMITTED,
            intent=intent,
            commit=commit,
        )

    def _verify_sources(self, intent: AgentPublicationIntent) -> bytes:
        """Reopen and hash-verify every source in exact receipt order.

        Every receipt output is streamed and SHA-256 verified, but only
        the selected output's exact bytes are retained in memory: the
        non-selected sources are proven and immediately dropped, so a
        multi-output receipt never accumulates unselected bytes.
        """

        if len({source.output_ref for source in intent.sources}) != len(intent.sources):
            raise AgentPublicationSourceFailure()
        selected_bytes: bytes | None = None
        for index, source in enumerate(intent.sources):
            retained = self._read_verified_source(
                source, retain=index == intent.selected_index
            )
            if index == intent.selected_index:
                selected_bytes = retained
        if selected_bytes is None:  # pragma: no cover - index is proven
            raise AgentPublicationSourceFailure()
        return selected_bytes

    def _read_verified_source(
        self, source: AgentPublicationBoundSource, *, retain: bool
    ) -> bytes | None:
        """One source: bound parent, no-follow open, streamed hash.

        The parent chain is proven ordinary and its identity bound
        immediately around the open — through a pinned directory
        descriptor where the platform supports it, otherwise by
        before/after identity revalidation — so a parent swapped
        between validation and use fails closed even when the
        replacement carries exact-hash bytes. The file is opened
        without following the leaf symlink, ``fstat``-checked as a
        regular single-linked (``st_nlink == 1``) non-reparse file,
        cross-checked against the lstat identity of the path, and
        streamed once with SHA-256 verified against the receipt-bound
        digest; pre/post-read identity, size, mtime, and ctime must be
        stable. Bytes are accumulated only when ``retain`` is set.
        C2a receipt existence never substitutes for current staging
        bytes.
        """

        absolute = self._absolute(source.source_path)
        parent = os.path.dirname(absolute)
        parent_fd, parent_identity = self._bind_parent_directory(
            parent, self._source_parent_failure
        )
        try:
            if parent_fd is not None:
                try:
                    handle = os.open(
                        os.path.basename(absolute),
                        os.O_RDONLY | _BINARY | _NOFOLLOW,
                        dir_fd=parent_fd,
                    )
                except OSError:
                    raise AgentPublicationSourceFailure() from None
            else:
                try:
                    handle = os.open(absolute, os.O_RDONLY | _BINARY | _NOFOLLOW)
                except OSError:
                    raise AgentPublicationSourceFailure() from None
            try:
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
                    raise AgentPublicationSourceFailure()
                digest = hashlib.sha256()
                chunks: list[bytes] = []
                while True:
                    chunk = os.read(handle, _READ_CHUNK)
                    if not chunk:
                        break
                    digest.update(chunk)
                    if retain:
                        chunks.append(chunk)
                after = os.fstat(handle)
                if (
                    (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
                    or after.st_size != opened.st_size
                    or after.st_mtime_ns != opened.st_mtime_ns
                    or after.st_ctime_ns != opened.st_ctime_ns
                    or after.st_nlink != 1
                ):
                    raise AgentPublicationSourceFailure()
                if digest.hexdigest() != source.sha256:
                    raise AgentPublicationSourceFailure()
                if parent_fd is None:
                    # The bound-parent revalidation branch: a parent
                    # swapped across the read fails closed even when
                    # the bytes themselves verified.
                    self._require_parent_identity(
                        parent, parent_identity, self._source_parent_failure
                    )
                return b"".join(chunks) if retain else None
            finally:
                _safe_close(handle)
        finally:
            if parent_fd is not None:
                _safe_close(parent_fd)

    def _source_parent_failure(self) -> AgentPublicationSourceFailure:
        return AgentPublicationSourceFailure()

    def _bind_parent_directory(
        self, parent: str, failure
    ) -> tuple[int | None, tuple[int, int]]:
        """Bind one proven parent directory immediately around its use.

        The under-root chain is lstat-proven ordinary first — the
        returned identity is the direct parent's own. Where
        directory-fd-relative operations are supported, the parent is
        then pinned by an ``O_NOFOLLOW|O_DIRECTORY`` descriptor whose
        ``fstat`` identity must equal the chain's — a swap between the
        walk and the pin fails closed. Otherwise the chain identity is
        returned for immediate before/after revalidation around the
        caller's open or link.
        """

        identity = self._ordinary_parent_identity(parent, failure)
        if _PARENT_DIRFD_OPERATIONS:
            try:
                descriptor = os.open(
                    parent, os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY
                )
            except OSError:
                raise failure() from None
            try:
                pinned = os.fstat(descriptor)
                if (
                    not stat.S_ISDIR(pinned.st_mode)
                    or _is_reparse(pinned)
                    or (pinned.st_dev, pinned.st_ino) != identity
                ):
                    raise failure()
            except OSError:
                _safe_close(descriptor)
                raise failure() from None
            except BaseException:
                _safe_close(descriptor)
                raise
            return descriptor, identity
        return None, identity

    def _require_parent_identity(
        self, parent: str, identity: tuple[int, int], failure
    ) -> None:
        """Revalidate a bound parent identity; a swap fails closed."""
        try:
            info = os.lstat(parent)
        except OSError:
            raise failure() from None
        if (
            not stat.S_ISDIR(info.st_mode)
            or _is_reparse(info)
            or (info.st_dev, info.st_ino) != identity
        ):
            raise failure()

    def _ordinary_parent_identity(self, parent: str, failure) -> tuple[int, int]:
        """lstat every component of one under-root parent chain.

        Returns the direct parent's own stat identity for binding.
        """
        root_text = str(self._root_path)
        if not parent.startswith(root_text + os.sep):
            raise failure()
        relative = parent[len(root_text) + 1 :]
        info: os.stat_result | None = None
        current = root_text
        for component in relative.split(os.sep):
            if component in ("", ".", ".."):
                raise failure()
            current = os.path.join(current, component)
            try:
                info = os.lstat(current)
            except OSError:
                raise failure() from None
            if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
                raise failure()
        if info is None:
            raise failure()
        return (info.st_dev, info.st_ino)

    # -- the bound protocol temporary parent ----------------------------------

    def _bind_temporary_parent(self) -> _TemporaryParentBinding:
        """Bind the exact ``.publication-tmp`` around one attempt's uses.

        The protocol temporary parent is bound once per publication
        attempt (and once per best-effort cleanup pass): pinned by an
        ``O_NOFOLLOW|O_DIRECTORY`` descriptor whose ``fstat`` identity
        must equal the just-walked chain's where directory-fd operations
        are supported, otherwise by that chain's stat identity for
        immediate before/after revalidation. Every bounded marker and
        snapshot operation of the attempt then resolves through the
        binding, so a parent swapped between them — even one planted
        with exact-hash bytes or an exact-inode hard link — can never
        redirect an exclusive create, a read, a hash, a stat, or an
        owned unlink into the replacement.
        """

        parent = str(self._root_path / PUBLICATION_TEMPORARY_SUBTREE)
        fd, identity = self._bind_parent_directory(
            parent, self._temporary_parent_failure
        )
        return _TemporaryParentBinding(parent, identity, fd)

    def _revalidate_temporary_parent(self, temporary: _TemporaryParentBinding) -> None:
        """Revalidate the bound temporary parent; a swap fails closed.

        Revalidation-branch only: the pinned descriptor needs no path
        revalidation because every operation already resolves inside
        the pinned directory itself. The bound identity is the one
        captured at the attempt's binding, so a parent swapped at any
        point of the attempt after that binding — not merely between
        one operation's before and after checks — is exposed by the
        next bounded operation's revalidation.
        """

        if temporary.fd is None:
            self._require_parent_identity(
                temporary.parent, temporary.identity, self._temporary_parent_failure
            )

    def _temporary_lstat(
        self, temporary: _TemporaryParentBinding, name: str, absolute: str
    ) -> os.stat_result | None:
        """lstat one temporary leaf inside the bound parent; ``None`` if
        absent, a typed failure for anything unprovable.

        The pinned branch resolves the basename inside the pinned
        descriptor. The revalidation branch brackets its own lstat: the
        bound parent's identity is revalidated immediately before the
        path-based lstat and immediately after it — an absent verdict
        included, since absence is a fact about the bound parent — so a
        parent swapped across the operation fails closed instead of
        lending the replacement's entry as this attempt's fact.
        """

        if temporary.fd is not None:
            try:
                return os.lstat(name, dir_fd=temporary.fd)
            except FileNotFoundError:
                return None
            except OSError:
                raise self._temporary_parent_failure() from None
        self._revalidate_temporary_parent(temporary)
        try:
            info = os.lstat(absolute)
        except FileNotFoundError:
            self._revalidate_temporary_parent(temporary)
            return None
        except OSError:
            raise self._temporary_parent_failure() from None
        self._revalidate_temporary_parent(temporary)
        return info

    def _temporary_open_exclusive(
        self, temporary: _TemporaryParentBinding, name: str, absolute: str
    ) -> int:
        """Exclusive-create one temporary leaf inside the bound parent.

        The no-replace create resolves the basename inside the pinned
        directory descriptor where supported; an ``OSError`` from the
        create itself propagates for the caller's typed handling. The
        revalidation branch brackets its own create: the bound parent's
        identity is revalidated immediately before the path-based open
        and immediately after it, and a failed post-open revalidation
        closes the newly opened handle failure-contained before
        propagating, so a parent swapped across the create can neither
        contribute the entry nor leave an owned handle behind.
        """

        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY
        if temporary.fd is not None:
            return os.open(name, flags, 0o600, dir_fd=temporary.fd)
        self._revalidate_temporary_parent(temporary)
        handle = os.open(absolute, flags, 0o600)
        try:
            self._revalidate_temporary_parent(temporary)
        except BaseException:
            _safe_close(handle)
            raise
        return handle

    def _temporary_hash_regular(
        self,
        temporary: _TemporaryParentBinding,
        name: str,
        absolute: str,
        *,
        expected_identity: tuple[int, int] | None = None,
    ) -> tuple[str | None, os.stat_result | None]:
        """Strictly hash one temporary leaf through the bound parent.

        The pinned branch resolves the hash open and both lstat
        cross-checks inside the pinned descriptor. The revalidation
        branch brackets its own proof: the bound parent's identity is
        revalidated immediately before and immediately after the
        path-based open/hash, so a parent swapped across it — even one
        planted with exact-hash bytes — fails closed.
        """

        if temporary.fd is not None:
            return self._open_hash_regular_file(
                name, expected_identity=expected_identity, dir_fd=temporary.fd
            )
        self._revalidate_temporary_parent(temporary)
        digest, opened = self._open_hash_regular_file(
            absolute, expected_identity=expected_identity
        )
        self._revalidate_temporary_parent(temporary)
        return digest, opened

    def _temporary_stat_regular(
        self, temporary: _TemporaryParentBinding, name: str, absolute: str
    ) -> os.stat_result | None:
        """Prove one temporary leaf's stat identity through the bound
        parent; ``None`` for anything not provably that ordinary file.

        The pinned branch resolves the stat open and lstat cross-check
        inside the pinned descriptor. The revalidation branch brackets
        its own proof: the bound parent's identity is revalidated
        immediately before and immediately after the path-based
        open/stat.
        """

        if temporary.fd is not None:
            return self._stat_regular_file_nofollow(name, dir_fd=temporary.fd)
        self._revalidate_temporary_parent(temporary)
        opened = self._stat_regular_file_nofollow(absolute)
        self._revalidate_temporary_parent(temporary)
        return opened

    def _temporary_unlink(
        self, temporary: _TemporaryParentBinding, name: str, absolute: str
    ) -> None:
        """Unlink one proven-owned temporary leaf through the bound parent.

        The unlink resolves the basename inside the pinned descriptor
        where supported. On the revalidation branch the bound parent
        identity is revalidated immediately before the destructive
        unlink — a swapped parent deletes nothing — and immediately
        after it, bracketing the operation exactly as every bounded
        non-destructive one is bracketed.
        """

        if temporary.fd is not None:
            os.unlink(name, dir_fd=temporary.fd)
            return
        self._revalidate_temporary_parent(temporary)
        os.unlink(absolute)
        self._revalidate_temporary_parent(temporary)

    def _ensure_owner_marker(
        self, intent: AgentPublicationIntent, temporary: _TemporaryParentBinding
    ) -> bool:
        """Create or validate the exact zero-byte owner marker.

        Returns whether an exact owned marker is proven. After PREPARED
        commits, the marker is created with exclusive create inside the
        bound ``.publication-tmp`` — the basename resolved through the
        attempt's pinned temporary parent — at the nonce-derived
        protocol-owned name and fsynced before it is returned as proof,
        so ownership is never asserted on a merely-visible create, and a
        temporary parent swapped between the attempt's binding and the
        create cannot redirect it. That marker plus the matching intent
        is the ownership proof for the adjacent byte snapshot. A
        missing, non-regular, non-zero, reparse, or conflicting marker —
        and any pre-existing file at a non-derived spelling — proves
        nothing and is a typed temporary conflict.
        """

        absolute = self._absolute(intent.marker_path)
        name = os.path.basename(absolute)
        try:
            info = self._temporary_lstat(temporary, name, absolute)
            if info is not None:
                if (
                    not stat.S_ISREG(info.st_mode)
                    or stat.S_ISLNK(info.st_mode)
                    or _is_reparse(info)
                    or info.st_size != 0
                ):
                    raise AgentPublicationConflict(
                        reason=AgentPublicationReason.TEMPORARY,
                        stage=AgentPublicationStage.TEMPORARY,
                    )
                return True
            handle = self._temporary_open_exclusive(temporary, name, absolute)
            try:
                # The exclusively created marker is fsynced before it
                # can count as the ownership proof: the create must be
                # durable, not merely visible, and an fsync failure is
                # the typed temporary failure — never a half-proven
                # marker. The close in the finally is failure-contained
                # so it cannot replace either outcome.
                os.fsync(handle)
            finally:
                _safe_close(handle)
            return True
        except AgentPublicationConflict:
            raise
        except OSError:
            raise AgentPublicationFilesystemError(
                reason=AgentPublicationReason.TEMPORARY,
                stage=AgentPublicationStage.TEMPORARY,
            ) from None

    def _ensure_owned_snapshot(
        self,
        intent: AgentPublicationIntent,
        selected_bytes: bytes,
        marker_proven: bool,
        temporary: _TemporaryParentBinding,
    ) -> None:
        """Guarantee one complete intent-owned byte snapshot on disk.

        Every operation runs inside the attempt's bound temporary
        parent: an existing snapshot at the exact nonce-derived
        protocol-owned name is either the complete fsynced bytes
        (proven by a strict handle-based hash — no-follow, regular,
        stable — resolved through the binding, and reused; a crashed
        post-link attempt keeps its snapshot so the visible target can
        be proven the same file) or an owned partial from a crashed
        write, which only the proven matching marker permits removing
        and rewriting, and only while the bound name still names the
        hashed file. A snapshot without marker proof is a typed
        temporary conflict; no other file is ever removed. The
        snapshot is fsynced before it can become linkable, and the
        proven snapshot's filesystem identity is retained on the
        attempt's binding so the later POSIX durability reopen must
        name exactly the file this attempt proved.
        """

        if not marker_proven:
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.TEMPORARY,
                stage=AgentPublicationStage.TEMPORARY,
            )
        snapshot = self._absolute(intent.snapshot_path)
        name = os.path.basename(snapshot)
        try:
            info = self._temporary_lstat(temporary, name, snapshot)
            if info is None:
                self._write_snapshot_exclusive(
                    intent, snapshot, selected_bytes, temporary
                )
                return
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_ISLNK(info.st_mode)
                or _is_reparse(info)
            ):
                raise AgentPublicationConflict(
                    reason=AgentPublicationReason.TEMPORARY,
                    stage=AgentPublicationStage.TEMPORARY,
                )
            existing, hashed = self._temporary_hash_regular(temporary, name, snapshot)
            if existing is None:
                raise AgentPublicationConflict(
                    reason=AgentPublicationReason.TEMPORARY,
                    stage=AgentPublicationStage.TEMPORARY,
                )
            if existing != intent.selected_output_sha256:
                # An owned partial: remove and rewrite exactly it, but
                # only while the bound name still names the hashed
                # file — a swapped entry is a conflict, never a
                # deletion candidate, and the bound parent gates the
                # unlink itself.
                current = self._temporary_lstat(temporary, name, snapshot)
                if current is None or (current.st_dev, current.st_ino) != (
                    hashed.st_dev,
                    hashed.st_ino,
                ):
                    raise AgentPublicationConflict(
                        reason=AgentPublicationReason.TEMPORARY,
                        stage=AgentPublicationStage.TEMPORARY,
                    )
                self._temporary_unlink(temporary, name, snapshot)
                self._write_snapshot_exclusive(
                    intent, snapshot, selected_bytes, temporary
                )
                return
            # The reused snapshot's proven identity is retained for the
            # durability pass: its fsync reopen must name exactly this
            # attempt-proven file, never a later leaf swap.
            temporary.snapshot_identity = (hashed.st_dev, hashed.st_ino)
            return
        except AgentPublicationConflict:
            raise
        except AgentPublicationFilesystemError:
            raise
        except OSError:
            raise AgentPublicationFilesystemError(
                reason=AgentPublicationReason.TEMPORARY,
                stage=AgentPublicationStage.TEMPORARY,
            ) from None

    def _write_snapshot_exclusive(
        self,
        intent: AgentPublicationIntent,
        snapshot: str,
        payload: bytes,
        temporary: _TemporaryParentBinding,
    ) -> os.stat_result:
        handle = self._temporary_open_exclusive(
            temporary, os.path.basename(snapshot), snapshot
        )
        try:
            view = memoryview(payload)
            while view:
                written = os.write(handle, view)
                if not written:
                    # A zero-length write leaves the view unchanged;
                    # failing typed beats spinning on it forever.
                    raise AgentPublicationFilesystemError(
                        reason=AgentPublicationReason.TEMPORARY,
                        stage=AgentPublicationStage.TEMPORARY,
                    )
                view = view[written:]
            os.fsync(handle)
        finally:
            _safe_close(handle)
        digest, proven = self._temporary_hash_regular(
            temporary, os.path.basename(snapshot), snapshot
        )
        if digest != intent.selected_output_sha256 or proven is None:
            raise AgentPublicationFilesystemError(
                reason=AgentPublicationReason.TEMPORARY,
                stage=AgentPublicationStage.TEMPORARY,
            )
        # The freshly written snapshot's proven identity is retained
        # for the durability pass exactly as the reuse path's is.
        temporary.snapshot_identity = (proven.st_dev, proven.st_ino)
        return proven

    def _open_hash_regular_file(
        self,
        path: str,
        *,
        expected_identity: tuple[int, int] | None = None,
        expected_size: int | None = None,
        dir_fd: int | None = None,
    ) -> tuple[str | None, os.stat_result | None]:
        """Strictly open, prove, and hash one regular file by handle.

        The path is opened no-follow, the opened handle is
        ``fstat``-proven a regular non-reparse file and cross-checked
        against the path's own lstat identity (a swapped or symlinked
        path never matches the handle), the expected identity — when
        one is demanded — must be the opened file's, the bytes are
        streamed once through SHA-256, the handle's identity, size,
        link count, mtime, and ctime must be stable across the read —
        the link count compared directly, never inferred from ctime,
        whose platform meaning need not reflect a link-count change,
        while a stable pre-existing count stays valid — and the path
        must still name the same file afterwards. Anything less proves
        nothing: both return values are ``None``, never a partial
        verdict.

        ``expected_size`` is the optional trusted byte bound — supplied
        only from the strictly decoded commit's ``target_bytes`` by the
        committed replay verification. When present, a handle whose
        initial size is not exactly that count is rejected before a
        single byte is hashed, every read request is clamped to the
        unread remainder of the count so the cumulative stream never
        exceeds it, and exactly that many bytes must arrive — an early
        end-of-file or an overlong return proves nothing. ``None`` —
        every other caller — keeps the existing read-to-end-of-file
        semantics unchanged. The value is trusted caller input, never
        a policy ceiling invented here.

        With ``dir_fd`` the ``path`` is a basename and the open and
        both lstat cross-checks resolve it relative to that pinned
        parent directory descriptor, never through the absolute
        namespace — a parent swapped after the pin cannot redirect any
        of the three, so the proof covers exactly the directory the
        caller pinned. The caller owns the descriptor and must close
        it failure-contained.
        """

        try:
            handle = os.open(path, os.O_RDONLY | _BINARY | _NOFOLLOW, dir_fd=dir_fd)
        except OSError:
            return None, None
        try:
            opened = os.fstat(handle)
            listed = os.lstat(path, dir_fd=dir_fd)
            if (
                not stat.S_ISREG(opened.st_mode)
                or not stat.S_ISREG(listed.st_mode)
                or stat.S_ISLNK(listed.st_mode)
                or _is_reparse(opened)
                or _is_reparse(listed)
                or (opened.st_dev, opened.st_ino) != (listed.st_dev, listed.st_ino)
                or opened.st_size != listed.st_size
            ):
                return None, None
            if (
                expected_identity is not None
                and (
                    opened.st_dev,
                    opened.st_ino,
                )
                != expected_identity
            ):
                return None, None
            if expected_size is not None and opened.st_size != expected_size:
                # The trusted byte bound is initial-handle metadata: a
                # file already larger or smaller than it is rejected
                # before any byte is hashed.
                return None, None
            digest = hashlib.sha256()
            remaining: int | None = expected_size
            while remaining is None or remaining > 0:
                chunk = os.read(
                    handle,
                    _READ_CHUNK if remaining is None else min(_READ_CHUNK, remaining),
                )
                if not chunk:
                    break
                digest.update(chunk)
                if remaining is not None:
                    remaining -= len(chunk)
            if remaining is not None and remaining != 0:
                # Exactly the trusted byte count is the only passing
                # length: an early end-of-file — a shrink or a short
                # read — proves nothing.
                return None, None
            after = os.fstat(handle)
            if (
                (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
                or after.st_size != opened.st_size
                or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_ctime_ns != opened.st_ctime_ns
                # The link count is compared directly, never inferred
                # from ctime — whose platform meaning need not reflect a
                # link-count change — so a count mutated by a mid-read
                # hard link fails closed everywhere, while a stable
                # pre-existing count (the published target beside its
                # owned snapshot link) remains valid.
                or after.st_nlink != opened.st_nlink
            ):
                return None, None
            rechecked = os.lstat(path, dir_fd=dir_fd)
            if (rechecked.st_dev, rechecked.st_ino) != (
                opened.st_dev,
                opened.st_ino,
            ):
                return None, None
            return digest.hexdigest(), opened
        except OSError:
            return None, None
        finally:
            _safe_close(handle)

    def _stat_regular_file_nofollow(
        self, path: str, *, dir_fd: int | None = None
    ) -> os.stat_result | None:
        """Prove one regular file's stat identity through a no-follow
        open; ``None`` for anything not provably that ordinary file.

        With ``dir_fd`` the ``path`` is a basename and the open and the
        lstat cross-check resolve it relative to that pinned parent
        directory descriptor, never through the absolute namespace.
        """

        try:
            handle = os.open(path, os.O_RDONLY | _BINARY | _NOFOLLOW, dir_fd=dir_fd)
        except OSError:
            return None
        try:
            opened = os.fstat(handle)
            listed = os.lstat(path, dir_fd=dir_fd)
            if (
                not stat.S_ISREG(opened.st_mode)
                or not stat.S_ISREG(listed.st_mode)
                or stat.S_ISLNK(listed.st_mode)
                or _is_reparse(opened)
                or _is_reparse(listed)
                or (opened.st_dev, opened.st_ino) != (listed.st_dev, listed.st_ino)
            ):
                return None
            return opened
        except OSError:
            return None
        finally:
            _safe_close(handle)

    def _publish_target(
        self,
        intent: AgentPublicationIntent,
        target: str,
        temporary: _TemporaryParentBinding,
    ) -> None:
        """Publish through the portable no-replace primitive.

        A target that does not exist is published by an atomic
        same-filesystem hard link from the owned snapshot — link
        creation fails if the target already exists, unlike POSIX
        rename/replace. The link's source resolves through the
        attempt's bound temporary parent and its destination relative
        to the pinned target parent where directory-fd operations are
        supported, and both bound parents' identities are revalidated
        immediately around the link where they are not, so a parent
        swapped between validation and the link fails closed instead
        of publishing into a replacement. A target that already exists
        is adopted only when ownership is proven: the owned snapshot
        is present with the exact selected bytes — proven through the
        bound temporary parent — and the visible target is the same
        filesystem object. Hash equality alone is never ownership, and
        a target is never overwritten, repaired, deleted, quarantined,
        or renamed away.

        POSIX durability rides both paths: the link path fsyncs inside
        :meth:`_link_no_replace` — through the exact pinned target
        parent the link resolved through — and the owned-target
        recovery path fsyncs the exact current target parent through a
        freshly bound pin, never an unpinned absolute reopen, because
        the visible link of a crashed attempt may still be unflushed.
        Windows keeps its explicit no-directory-fsync branch.
        """

        parent = os.path.dirname(target)
        self._require_ordinary_target_parent(parent)
        try:
            if os.path.lexists(target):
                info = os.lstat(target)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or stat.S_ISLNK(info.st_mode)
                    or _is_reparse(info)
                ):
                    raise AgentPublicationConflict(
                        reason=AgentPublicationReason.TARGET,
                        stage=AgentPublicationStage.PUBLISH,
                    )
                snapshot = self._absolute(intent.snapshot_path)
                snapshot_stat = self._temporary_stat_regular(
                    temporary, os.path.basename(snapshot), snapshot
                )
                same = snapshot_stat is not None and (
                    snapshot_stat.st_dev,
                    snapshot_stat.st_ino,
                ) == (info.st_dev, info.st_ino)
                if not same:
                    raise AgentPublicationConflict(
                        reason=AgentPublicationReason.TARGET,
                        stage=AgentPublicationStage.PUBLISH,
                    )
                # POSIX durability for the recovery branch: before
                # COMMITTED the exact current target parent — bound and
                # pinned here — is fsynced together with the snapshot,
                # because the visible link of a crashed attempt may
                # still be unflushed.
                if _DIRECTORY_FSYNC_SUPPORTED:
                    self._fsync_snapshot_and_parent(intent, parent, temporary)
                return
            self._link_no_replace(intent, target, parent, temporary)
        except AgentPublicationConflict:
            raise
        except AgentPublicationFilesystemError:
            raise
        except OSError:
            raise AgentPublicationFilesystemError(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.PUBLISH,
            ) from None

    def _link_no_replace(
        self,
        intent: AgentPublicationIntent,
        target: str,
        parent: str,
        temporary: _TemporaryParentBinding,
    ) -> None:
        """The no-replace hard link, both parents bound where supported.

        With directory-fd operations the link's source basename
        resolves through the attempt's pinned temporary-parent
        descriptor and its destination relative to a pinned
        ``O_NOFOLLOW|O_DIRECTORY`` target-parent descriptor. Otherwise
        the target parent's and the bound temporary parent's
        identities are revalidated immediately around a plain
        path-based link: a parent swap in that window is a typed
        filesystem failure — never a commit, and never a deletion or
        repair of whatever the swap produced.

        Where the platform has the directory-fsync contract, the POSIX
        durability pass rides this method's exact bindings: the pinned
        branch fsyncs the very target-parent descriptor the link just
        resolved through — before it is closed, so a parent swapped
        after the link cannot redirect the directory fsync into the
        replacement — and the snapshot through the pinned temporary
        binding; the revalidation branch fsyncs the identity-bound
        target parent the same way. Both precede the commit row.
        """

        snapshot = self._absolute(intent.snapshot_path)
        if _PARENT_DIRFD_OPERATIONS:
            target_fd: int | None = None
            try:
                target_fd, _ = self._bind_parent_directory(
                    parent, self._target_parent_failure
                )
                if temporary.fd is None or target_fd is None:
                    # pragma: no cover - the pinned branch always pins
                    raise self._target_parent_failure()
                os.link(
                    os.path.basename(snapshot),
                    os.path.basename(target),
                    src_dir_fd=temporary.fd,
                    dst_dir_fd=target_fd,
                )
                # The durability pass must ride the link's own pinned
                # descriptor, not a later reopen of the parent path.
                if _DIRECTORY_FSYNC_SUPPORTED:
                    self._fsync_snapshot_and_parent(
                        intent, parent, temporary, pinned_parent_fd=target_fd
                    )
            finally:
                if target_fd is not None:
                    _safe_close(target_fd)
            return
        bound_fd, identity = self._bind_target_parent(parent)
        # The revalidation branch binds no descriptor while the
        # platform flag is false, but no binding site may discard a
        # returned fd: close one defensively rather than assume.
        if bound_fd is not None:
            _safe_close(bound_fd)
        self._revalidate_temporary_parent(temporary)
        try:
            os.link(snapshot, target)
        except OSError as exc:
            if os.path.lexists(target):
                raise AgentPublicationConflict(
                    reason=AgentPublicationReason.TARGET,
                    stage=AgentPublicationStage.PUBLISH,
                ) from None
            raise AgentPublicationFilesystemError(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.PUBLISH,
            ) from exc
        self._require_parent_identity(parent, identity, self._target_parent_failure)
        self._revalidate_temporary_parent(temporary)
        # POSIX durability on the identity-bound branch: the helper
        # binds the exact target parent — identity-bracketed around its
        # fsync open — instead of an unpinned absolute reopen.
        if _DIRECTORY_FSYNC_SUPPORTED:
            self._fsync_snapshot_and_parent(intent, parent, temporary)

    def _temporary_parent_failure(self) -> AgentPublicationFilesystemError:
        return AgentPublicationFilesystemError(
            reason=AgentPublicationReason.TEMPORARY,
            stage=AgentPublicationStage.TEMPORARY,
        )

    def _target_parent_failure(self) -> AgentPublicationFilesystemError:
        return AgentPublicationFilesystemError(
            reason=AgentPublicationReason.TARGET,
            stage=AgentPublicationStage.PUBLISH,
        )

    def _bind_target_parent(self, parent: str) -> tuple[int | None, tuple[int, int]]:
        """Bind one proven target parent around its use."""

        return self._bind_parent_directory(parent, self._target_parent_failure)

    def _require_ordinary_target_parent(self, parent: str) -> tuple[int, int]:
        """Prove the target parent chain ordinary; return its identity.

        The direct ``published`` subtree is itself a valid target
        parent — ``published/out.json`` is a path-contract target — as
        is any deeper chain of pre-existing ordinary non-reparse
        directories under it.
        """
        root_text = str(self._root_path)
        if not parent.startswith(root_text + os.sep):
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.PUBLISH,
            )
        relative = parent[len(root_text) + 1 :]
        if relative != PUBLICATION_PUBLISHED_SUBTREE and (
            not relative.startswith(PUBLICATION_PUBLISHED_SUBTREE + os.sep)
        ):
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.PUBLISH,
            )
        info: os.stat_result | None = None
        current = root_text
        for component in relative.split(os.sep):
            if component in ("", ".", ".."):
                raise AgentPublicationConflict(
                    reason=AgentPublicationReason.TARGET,
                    stage=AgentPublicationStage.PUBLISH,
                )
            current = os.path.join(current, component)
            try:
                info = os.lstat(current)
            except OSError:
                raise AgentPublicationFilesystemError(
                    reason=AgentPublicationReason.TARGET,
                    stage=AgentPublicationStage.PUBLISH,
                ) from None
            if not stat.S_ISDIR(info.st_mode) or _is_reparse(info):
                raise AgentPublicationConflict(
                    reason=AgentPublicationReason.TARGET,
                    stage=AgentPublicationStage.PUBLISH,
                )
        if info is None:
            raise AgentPublicationConflict(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.PUBLISH,
            )
        return (info.st_dev, info.st_ino)

    def _fsync_snapshot_and_parent(
        self,
        intent: AgentPublicationIntent,
        parent: str,
        temporary: _TemporaryParentBinding,
        *,
        pinned_parent_fd: int | None = None,
    ) -> None:
        """The POSIX durability branch body: file and directory fsync.

        Dispatched only where ``_DIRECTORY_FSYNC_SUPPORTED`` holds; the
        required Windows crash proof stays the no-replace hard link
        plus the reopen/stat/hash verification of the already-fsynced
        snapshot. The snapshot's fsync open resolves through the
        attempt's bound temporary parent like every other bounded
        snapshot operation — pinned where supported, otherwise
        identity-bracketed around the open — and is itself a no-follow
        open whose ``fstat`` must prove the ordinary non-reparse regular
        file that is exactly the identity this attempt already
        hash-proved, before any fsync: a leaf swapped for a symlink or
        a non-regular entry after the attempt's proof is never followed
        into nor flushed. The target parent is fsynced through the
        exact pinned descriptor the link resolved through when the
        caller still holds one — before that descriptor is closed, so a
        parent swapped after the link cannot redirect the durability
        pass into the replacement — otherwise the exact current parent
        is bound the same way every parent is bound here, and the
        fallback path open itself is a no-follow directory open whose
        ``fstat`` must prove the ordinary non-reparse directory that is
        exactly the bound identity before it is fsynced: a
        swap-open-restore of the parent pathname can re-lstat as the
        bound directory while the opened handle names the replacement,
        so the handle's own identity — not the pathname — is the
        durability proof. An fsync failure propagates: durability is
        proven before COMMITTED or not at all.
        """

        snapshot = self._absolute(intent.snapshot_path)
        if temporary.fd is not None:
            try:
                handle = os.open(
                    os.path.basename(snapshot),
                    os.O_RDONLY | _BINARY | _NOFOLLOW,
                    dir_fd=temporary.fd,
                )
            except OSError:
                raise self._temporary_parent_failure() from None
        else:
            self._revalidate_temporary_parent(temporary)
            try:
                handle = os.open(snapshot, os.O_RDONLY | _BINARY | _NOFOLLOW)
            except OSError:
                raise self._temporary_parent_failure() from None
            try:
                self._revalidate_temporary_parent(temporary)
            except BaseException:
                _safe_close(handle)
                raise
        try:
            reopened = os.fstat(handle)
            if (
                not stat.S_ISREG(reopened.st_mode)
                or _is_reparse(reopened)
                or temporary.snapshot_identity is None
                or (reopened.st_dev, reopened.st_ino) != temporary.snapshot_identity
            ):
                raise self._temporary_parent_failure()
            os.fsync(handle)
        finally:
            _safe_close(handle)
        if temporary.fd is None:
            self._revalidate_temporary_parent(temporary)
        if pinned_parent_fd is not None:
            os.fsync(pinned_parent_fd)
            return
        parent_fd, parent_identity = self._bind_target_parent(parent)
        try:
            if parent_fd is not None:
                os.fsync(parent_fd)
                return
            self._require_parent_identity(
                parent, parent_identity, self._target_parent_failure
            )
            directory = os.open(parent, os.O_RDONLY | _BINARY | _NOFOLLOW | _DIRECTORY)
            try:
                opened_directory = os.fstat(directory)
                if (
                    not stat.S_ISDIR(opened_directory.st_mode)
                    or _is_reparse(opened_directory)
                    or (opened_directory.st_dev, opened_directory.st_ino)
                    != parent_identity
                ):
                    # A swap-open-restore of the pathname re-lstats as
                    # the bound directory while this handle names the
                    # replacement: only the handle's own identity
                    # refuses it, before any fsync lends the wrong
                    # directory as the durability proof.
                    raise self._target_parent_failure()
                self._require_parent_identity(
                    parent, parent_identity, self._target_parent_failure
                )
                os.fsync(directory)
            finally:
                _safe_close(directory)
        finally:
            if parent_fd is not None:
                _safe_close(parent_fd)

    def _verify_target_and_build_commit(
        self,
        intent: AgentPublicationIntent,
        target: str,
        temporary: _TemporaryParentBinding,
    ) -> AgentPublicationCommit:
        """Reopen the target, prove identity and bytes, freeze the commit.

        The target is reopened read-only and no-follow through its
        bound parent — on the pinned-parent branch the open and both
        lstat cross-checks resolve the basename relative to the pinned
        parent descriptor itself (closed failure-contained whether the
        proof succeeds or fails), so a parent swapped after the bind —
        even one planted with an exact-inode hard link at the canonical
        path — cannot redirect what the commit evidence describes; on
        the revalidation branch the parent's bound identity is
        revalidated immediately around the absolute-path open. The
        owned snapshot's own stat — the expected identity the reopened
        target must match exactly — is proven through the attempt's
        bound temporary parent the same way. The reopened target is
        fully hashed with stable handle metadata, and its stat identity
        must be exactly the owned snapshot's (same device, inode, size,
        and mtime — samefile plus exact stat identity). The observed
        filesystem identity and byte count become the commit evidence
        with the exact UTC commit time.
        """

        snapshot = self._absolute(intent.snapshot_path)
        snapshot_stat = self._temporary_stat_regular(
            temporary, os.path.basename(snapshot), snapshot
        )
        parent = os.path.dirname(target)
        expected = (
            None
            if snapshot_stat is None
            else (snapshot_stat.st_dev, snapshot_stat.st_ino)
        )
        parent_fd, parent_identity = self._bind_target_parent(parent)
        try:
            if parent_fd is not None:
                digest, opened = self._open_hash_regular_file(
                    os.path.basename(target),
                    expected_identity=expected,
                    dir_fd=parent_fd,
                )
            else:
                digest, opened = self._open_hash_regular_file(
                    target,
                    expected_identity=expected,
                )
                self._require_parent_identity(
                    parent, parent_identity, self._target_parent_failure
                )
        finally:
            if parent_fd is not None:
                _safe_close(parent_fd)
        if (
            digest is None
            or opened is None
            or snapshot_stat is None
            or digest != intent.selected_output_sha256
            or (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
            != (
                snapshot_stat.st_dev,
                snapshot_stat.st_ino,
                snapshot_stat.st_size,
                snapshot_stat.st_mtime_ns,
            )
        ):
            raise AgentPublicationFilesystemError(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.VERIFY,
            )
        return AgentPublicationCommit(
            commit_schema_version=1,
            publication_id=intent.publication_id,
            intent_fingerprint=intent.semantic_fingerprint,
            receipt_id=intent.receipt_id,
            receipt_fingerprint=intent.receipt_fingerprint,
            selected_output_ref=intent.selected_output_ref,
            selected_output_sha256=intent.selected_output_sha256,
            root_identity=intent.root_identity,
            target_identity=derive_publication_target_identity(
                intent.root_identity, intent.target_path
            ),
            target_bytes=opened.st_size,
            target_device=opened.st_dev,
            target_inode=opened.st_ino,
            committed_at=datetime.now(UTC),
        )

    def _verify_committed_target(
        self, intent: AgentPublicationIntent, commit: AgentPublicationCommit
    ) -> None:
        """Exact replay: the current target against its committed identity.

        The target's parent is bound around the verification exactly as
        the pre-commit verifier binds it — pinned where directory
        descriptors are supported, with the open and both lstat
        cross-checks resolving the basename relative to the pinned
        parent descriptor itself (closed failure-contained whether the
        proof succeeds or fails), and the parent's stat identity
        revalidated immediately around the absolute-path open otherwise
        — so a parent swapped between the binding and the open, even
        one planted with a hard link to the committed inode carrying
        the exact committed bytes, cannot pass replay. The target
        itself is strictly re-proven by handle — no-follow open,
        regular, stable, path-rechecked — with the opened identity
        compared to the commit row's exact filesystem identity; a
        missing, changed, swapped, symlinked, or non-regular target
        after COMMITTED is durable corruption — never permission to
        restore it from source or temporary bytes. This is the sole
        bounded shared-reader caller: the trusted byte count is the
        decoded commit's own ``target_bytes``, so replay rejects a
        size-mismatched target before hashing, its stream never asks
        the reader for more bytes than were committed, and a growth,
        shrink, hard-link-count change, or metadata change during the
        stream still fails the reader's exact-length and stability
        proofs.
        """

        target = self._absolute(intent.target_path)
        parent = os.path.dirname(target)
        parent_fd, parent_identity = self._bind_parent_directory(
            parent, self._replay_parent_failure
        )
        try:
            if parent_fd is not None:
                digest, opened = self._open_hash_regular_file(
                    os.path.basename(target),
                    expected_identity=(commit.target_device, commit.target_inode),
                    expected_size=commit.target_bytes,
                    dir_fd=parent_fd,
                )
            else:
                digest, opened = self._open_hash_regular_file(
                    target,
                    expected_identity=(commit.target_device, commit.target_inode),
                    expected_size=commit.target_bytes,
                )
                self._require_parent_identity(
                    parent, parent_identity, self._replay_parent_failure
                )
        finally:
            if parent_fd is not None:
                _safe_close(parent_fd)
        if (
            digest is None
            or opened is None
            or digest != commit.selected_output_sha256
            or opened.st_size != commit.target_bytes
        ):
            raise AgentPublicationCorruption(
                reason=AgentPublicationReason.TARGET,
                stage=AgentPublicationStage.REPLAY,
            )

    def _replay_parent_failure(self) -> AgentPublicationCorruption:
        """The committed-replay flavor of a target-parent binding
        failure: durable corruption of the published tree's context,
        never a repair candidate."""

        return AgentPublicationCorruption(
            reason=AgentPublicationReason.TARGET,
            stage=AgentPublicationStage.REPLAY,
        )

    def _cleanup_owned_temporary(
        self,
        intent: AgentPublicationIntent,
        commit: AgentPublicationCommit | None,
    ) -> None:
        """Best-effort removal of the provably owned temporary pair.

        Happens only after durable success, cannot change the committed
        result, and cannot replace or conceal a publication failure.
        The whole pass runs through one binding of the exact
        ``.publication-tmp`` parent, so no operation — and no unlink —
        can be redirected into a replacement directory. The commit
        evidence gates every deletion, and each unlink is preceded by
        an immediate same-identity recheck of the exact name: the
        snapshot is removed only while it is still provably the
        committed target's own filesystem twin — ordinary, exact-hash,
        same device and inode at the moment of the unlink — and the
        marker only while the bound name still names the exact
        zero-byte regular file the check just proved. A leaf or parent
        swapped after its proof — even for one carrying the exact
        bytes or an exact-inode hard link — deletes nothing; anything
        absent or conflicting is left exactly in place. No target or
        source is ever touched, and every failure — OS or otherwise,
        including ``BaseException`` — is fully swallowed here: a
        leftover owned pair is harmless and may be cleaned on exact
        replay.
        """

        if commit is None:  # pragma: no cover - durable success has one
            return
        try:
            temporary = self._bind_temporary_parent()
            try:
                snapshot = self._absolute(intent.snapshot_path)
                snapshot_name = os.path.basename(snapshot)
                digest, proven = self._temporary_hash_regular(
                    temporary,
                    snapshot_name,
                    snapshot,
                    expected_identity=(commit.target_device, commit.target_inode),
                )
                if (
                    digest is not None
                    and proven is not None
                    and digest == commit.selected_output_sha256
                    and proven.st_size == commit.target_bytes
                ):
                    # The immediate pre-unlink recheck: the unlink runs
                    # only while the bound name still names the file
                    # the commit evidence proves — a leaf swapped after
                    # the proof is never a deletion candidate.
                    current = self._temporary_lstat(temporary, snapshot_name, snapshot)
                    if (
                        current is not None
                        and stat.S_ISREG(current.st_mode)
                        and not _is_reparse(current)
                        and (current.st_dev, current.st_ino)
                        == (commit.target_device, commit.target_inode)
                    ):
                        self._temporary_unlink(temporary, snapshot_name, snapshot)

                marker = self._absolute(intent.marker_path)
                marker_name = os.path.basename(marker)
                info = self._temporary_lstat(temporary, marker_name, marker)
                if (
                    info is not None
                    and stat.S_ISREG(info.st_mode)
                    and not stat.S_ISLNK(info.st_mode)
                    and not _is_reparse(info)
                    and info.st_size == 0
                ):
                    # The equivalent immediate pre-unlink recheck for
                    # the marker: only the exact file just proven —
                    # same device and inode, still the zero-byte
                    # regular file — is unlinked; anything changed
                    # deletes nothing.
                    recheck = self._temporary_lstat(temporary, marker_name, marker)
                    if (
                        recheck is not None
                        and stat.S_ISREG(recheck.st_mode)
                        and not stat.S_ISLNK(recheck.st_mode)
                        and not _is_reparse(recheck)
                        and recheck.st_size == 0
                        and (recheck.st_dev, recheck.st_ino)
                        == (info.st_dev, info.st_ino)
                    ):
                        self._temporary_unlink(temporary, marker_name, marker)
            finally:
                temporary.close()
        except BaseException:
            # Best-effort by contract: cleanup can never turn durable
            # success into a failure and never replaces a primary error.
            pass

    # -- store helpers --------------------------------------------------------

    def _load_receipt(self, receipt_id: str) -> AgentAcceptanceReceipt:
        try:
            row = self._conn.execute(
                "SELECT * FROM agent_acceptance_receipts WHERE receipt_id = ?",
                (receipt_id,),
            ).fetchone()
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.RECEIPT
            ) from None
        if row is None:
            raise AgentPublicationRejection(
                reason=AgentPublicationReason.RECEIPT,
                stage=AgentPublicationStage.RECEIPT,
            )
        return decode_agent_acceptance_receipt(row)

    def _load_intent(self, publication_id: str) -> AgentPublicationIntent:
        try:
            row = self._conn.execute(
                "SELECT * FROM agent_publication_intents WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        except Exception:
            raise AgentPublicationStoreError(
                stage=AgentPublicationStage.COMMIT
            ) from None
        if row is None:
            raise AgentPublicationCorruption(
                reason=AgentPublicationReason.CORRUPTION,
                stage=AgentPublicationStage.COMMIT,
            )
        return decode_publication_intent(row)

    def _insert_intent(self, intent: AgentPublicationIntent) -> None:
        self._conn.execute(
            """
            INSERT INTO agent_publication_intents (
              publication_id, idempotency_key, semantic_fingerprint,
              receipt_id, receipt_fingerprint, intent_schema_version,
              selected_output_ref, selected_output_sha256, root_identity,
              resolved_root, root_device, root_inode, target_identity,
              nonce, prepared_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                intent.publication_id,
                intent.idempotency_key,
                intent.semantic_fingerprint,
                intent.receipt_id,
                intent.receipt_fingerprint,
                intent.intent_schema_version,
                intent.selected_output_ref,
                intent.selected_output_sha256,
                intent.root_identity,
                intent.resolved_root,
                format(intent.root_device, "x"),
                format(intent.root_inode, "x"),
                derive_publication_target_identity(
                    intent.root_identity, intent.target_path
                ),
                intent.nonce,
                format_utc(intent.prepared_at),
                encode_publication_intent_payload(intent),
            ),
        )

    def _insert_commit(self, commit: AgentPublicationCommit) -> None:
        self._conn.execute(
            """
            INSERT INTO agent_publication_commits (
              publication_id, commit_schema_version, intent_fingerprint,
              receipt_id, receipt_fingerprint, selected_output_ref,
              selected_output_sha256, root_identity, target_identity,
              target_bytes, target_device, target_inode, committed_at,
              payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                commit.publication_id,
                commit.commit_schema_version,
                commit.intent_fingerprint,
                commit.receipt_id,
                commit.receipt_fingerprint,
                commit.selected_output_ref,
                commit.selected_output_sha256,
                commit.root_identity,
                commit.target_identity,
                commit.target_bytes,
                format(commit.target_device, "x"),
                format(commit.target_inode, "x"),
                format_utc(commit.committed_at),
                encode_publication_commit_payload(commit),
            ),
        )

    def _allocate_nonce(self) -> str:
        """A fresh cryptographically random 128-bit lowercase nonce."""
        return secrets.token_hex(16)

    def _rollback(self) -> None:
        """Best-effort rollback of the open transaction; never primary.

        A rollback that itself fails is fully handled here — ordinary
        exceptions and ``BaseException`` alike: it can neither replace
        the primary failure nor chain its own text into any
        caller-visible rendering. An abandoned open transaction is the
        accepted cost; the commit-uncertainty failure the caller
        receives already says to resolve durable state by replay or
        read.
        """

        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
        except BaseException:
            pass


def _is_reparse(info: os.stat_result) -> bool:
    """Whether one lstat/fstat result is a reparse point or symlink."""
    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT) or (
        stat.S_ISLNK(info.st_mode)
    )


def _safe_close(handle: int) -> None:
    """Close one handle without ever replacing an established outcome.

    Every ``finally`` close on the protocol's paths goes through here:
    an ``OSError`` (or any injected ``BaseException``) raised by the
    close of an already-proven handle can neither replace the typed
    fixed-text failure the body established nor a committed success —
    the close of a read-only or already-fsynced handle carries no
    durable obligation of its own.
    """

    try:
        os.close(handle)
    except BaseException:
        pass


def _root_binding_text(resolved: Path) -> str:
    """The canonical exact root binding text.

    The strictly resolved absolute root spelled with forward slashes,
    without a trailing separator and without case folding: the exact
    text persisted at PREPARED and required to equal the constructing
    repository's own root before any get, recovery, or filesystem use.
    """

    text = str(resolved)
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    if text.endswith("/"):
        text = text[:-1]
    return text


def _canonical_root_identity(resolved: Path) -> str:
    """The canonical case-folded root identity text.

    The strictly resolved absolute root spelled with forward slashes,
    case-folded, without a trailing separator — persisted and compared
    so a pair created on Linux can never alias on Windows.
    """

    return _root_binding_text(resolved).casefold()


def _commit_matches_intent(
    commit: AgentPublicationCommit, intent: AgentPublicationIntent
) -> bool:
    """Whether one strictly decoded commit row joins its intent exactly.

    Every joined field the record contract pins: the publication id,
    the intent fingerprint, the receipt id and fingerprint, the
    selected output ref and digest, the root identity, and the
    canonical target identity re-derived from the intent. A decodable
    commit that disagrees on any of these is corruption, never a
    record.
    """

    return (
        commit.publication_id == intent.publication_id
        and commit.intent_fingerprint == intent.semantic_fingerprint
        and commit.receipt_id == intent.receipt_id
        and commit.receipt_fingerprint == intent.receipt_fingerprint
        and commit.selected_output_ref == intent.selected_output_ref
        and commit.selected_output_sha256 == intent.selected_output_sha256
        and commit.root_identity == intent.root_identity
        and commit.target_identity
        == derive_publication_target_identity(intent.root_identity, intent.target_path)
    )


def _same_intent_semantics(
    stored: AgentPublicationIntent, incoming: AgentPublicationIntent
) -> bool:
    """Exact replay equality: full semantics, operational fields aside.

    The stored intent is reused — its original nonce and
    ``prepared_at`` included — only when every semantic field equals
    the incoming intent: fingerprint, receipt binding, complete ordered
    bound sources, selected output, root identity, the root's
    filesystem identity, and target path.
    """

    return (
        stored.semantic_fingerprint == incoming.semantic_fingerprint
        and stored.receipt_id == incoming.receipt_id
        and stored.receipt_fingerprint == incoming.receipt_fingerprint
        and stored.sources == incoming.sources
        and stored.selected_index == incoming.selected_index
        and stored.selected_output_ref == incoming.selected_output_ref
        and stored.selected_output_sha256 == incoming.selected_output_sha256
        and stored.root_identity == incoming.root_identity
        and stored.root_device == incoming.root_device
        and stored.root_inode == incoming.root_inode
        and stored.target_path == incoming.target_path
    )
