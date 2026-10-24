"""Canonical V3-03C2b immutable publication request, values, and codec.

This module owns the frozen half of the C2b authority boundary: the
exact public mutation request one caller may place, and the immutable
intent/commit values plus the one canonical serialization authority
the isolated V3 store persists for them. A publication is pre-cutover
cognitive artifact evidence only: it records that one output already
proven by a committed V3-03C2a ``AgentAcceptanceReceipt`` was
immutably published from one isolated staging root to one isolated
publication root. It advances no Candidate or DomainJob, makes no
research eligible, chooses no retry/backoff/terminality, schedules no
work, approves no strategy, and grants no execution or capital
authority. This module performs no I/O, owns no transaction,
connection, or filesystem fact, and resolves no ref: the opaque
receipt output refs are bound as evidence, and only the separately
reviewed repository module ever opens a path.

The public mutation surface is exactly ``AgentPublicationRequestV1``:
a bounded canonical publication idempotency key, the committed C2a
``receipt_id``, the selected output ref, the tuple of source bindings
in the exact order of every receipt output (each binding the output
ref and one canonical source-relative path), and one canonical
target-relative path. No fresh ``GatewayOutcome``, ``ValidatedBundle``,
``AgentResult``, backend-declared VALID state, caller boolean,
digest-only assertion, or separately constructed receipt is ever part
of the request; the repository re-derives every hash from the
same-store committed receipt and the current staging bytes.

Canonical relative paths use ``/``-separated lowercase ASCII
components under a bounded grammar: no empty/dot/dot-dot components,
no absolute/UNC/drive paths, no backslashes or colons (alternate data
streams included), no control characters, no trailing dots or spaces,
no non-ASCII text, and no reserved Windows device names. Source
bindings live under ``staging/`` and the target under ``published/``;
neither may name the protocol-owned ``.publication-tmp/`` subtree, and
source and target bindings are distinct. Canonical case-folded root
and target identities are derived here so Linux cannot create a pair
that aliases on Windows.

Serialization is one codec: UTF-8 JSON with sorted keys, compact
separators, ``ensure_ascii=False``, no NaN/Infinity, exact key sets at
every level, canonical UTC text, exact integers (never bool), and
byte-identical decode/re-encode. The intent semantic fingerprint is
SHA-256 over a domain-separated, versioned canonical payload
containing every semantic field — receipt binding, complete ordered
bound source set, selected output, canonical root identity, the root
directory's exact filesystem identity (device and inode as canonical
bounded lowercase hex words), and target path — except the derived
publication id, the idempotency key, the 128-bit lowercase nonce, and
the operational ``prepared_at``. The
publication id is SHA-256 over a separate domain-separated canonical
tuple of the key and the fingerprint with an opaque fixed prefix;
delimiter concatenation is forbidden. The exact strictly-resolved root is bound
beside the case-folded identity — carried by the canonical payload
and revalidated on every read — while only the folded identity enters
the portable target claim, so two roots
that differ solely by case fold collide on their target claim instead
of redirecting each other's publications; the filesystem identity
words are full semantics, so a same-path replacement directory after
PREPARED is a different root, never a silent redirect. The protocol-owned
temporary owner-marker and byte-snapshot relative paths are
deterministic functions of the derived publication id together with
the persisted random nonce, so they are validated against that
derivation on every read rather than fingerprinted, and no id-only
deterministic spelling can predict or squat them.
Publication state is derived by commit-row existence; the commit binds
the publication id, intent fingerprint, receipt binding, selected
ref/hash, root/target identities, the nonnegative target byte count,
the exact post-publication filesystem identity (device and inode),
and the UTC ``committed_at``.

Corrupt or noncanonical rows raise the typed secret-safe
:class:`~trader.persistence.errors.AgentPublicationCorruption` with
value-bearing exception chaining suppressed — its one fixed message
never echoes ids, keys, refs, hashes, paths, payloads, or SQLite text,
and neither ``__cause__`` nor ``__context__`` can carry a value-bearing
rejection into any traceback or log rendering. Nothing is normalized,
inferred, or repaired. The module imports only the standard library
and ``trader.persistence`` contracts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any, NoReturn

from trader.persistence.agent_receipt import (
    AgentAcceptanceReceipt,
    require_agent_acceptance_receipt_id,
    require_receipt_idempotency_key,
)
from trader.persistence.errors import AgentPublicationCorruption
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    require_hex64,
    sha256_hex,
)

#: Exact intent schema version this codec reads and writes.
AGENT_PUBLICATION_INTENT_SCHEMA_VERSION = 1

#: Exact commit schema version this codec reads and writes.
AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION = 1

#: Canonical payload schema tags.
AGENT_PUBLICATION_INTENT_PAYLOAD_SCHEMA = "v3.agent-publication.intent.v1"
AGENT_PUBLICATION_INTENT_SEMANTIC_SCHEMA = "v3.agent-publication.intent.semantic.v1"
AGENT_PUBLICATION_COMMIT_PAYLOAD_SCHEMA = "v3.agent-publication.commit.v1"

#: Domain-separation tag for the deterministic publication id tuple.
AGENT_PUBLICATION_IDENTITY_SCHEMA = "v3.agent-publication.identity.v1"

#: Domain-separation tag for the nonce-bound temporary-name tuple.
AGENT_PUBLICATION_TEMPORARY_SCHEMA = "v3.agent-publication.temporary.v1"

#: Opaque fixed prefix of every derived publication id.
AGENT_PUBLICATION_ID_PREFIX = "agpub_"

#: The controlled subtrees of an isolated publication root.
PUBLICATION_STAGING_SUBTREE = "staging"
PUBLICATION_PUBLISHED_SUBTREE = "published"
PUBLICATION_TEMPORARY_SUBTREE = ".publication-tmp"

#: Path grammar bounds: component characters, component length, path
#: depth, and total text length. Lowercase ASCII only.
_PATH_COMPONENT_MIN = 1
_PATH_COMPONENT_MAX = 64
_PATH_DEPTH_MAX = 16
_PATH_TOTAL_MAX = 256
_ROOT_IDENTITY_MAX = 1024
_REF_MAX = 256

_COMPONENT_FIRST = frozenset("abcdefghijklmnopqrstuvwxyz0123456789")
_COMPONENT_CHARS = _COMPONENT_FIRST | frozenset("._-")
_COMPONENT_LAST = _COMPONENT_FIRST | frozenset("-")

#: The canonical spelling of a 64-bit filesystem identity word: up to
#: 16 lowercase hex digits (Windows volume serials are unsigned 64-bit
#: values outside SQLite's signed INTEGER range, so the identity is
#: persisted as this bounded lowercase hex text, never as an integer).
_IDENTITY_WORD_MAX = 0xFFFFFFFFFFFFFFFF

#: Reserved Windows device names a component may never spell (checked
#: exactly and with the classic trailing-digit extensions).
_RESERVED_DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{digit}" for digit in range(10)}
    | {f"lpt{digit}" for digit in range(10)}
)

_HEX_DIGITS = frozenset("0123456789abcdef")

_INTENT_PAYLOAD_KEYS = frozenset(
    {
        "$schema",
        "idempotency_key",
        "intent_schema_version",
        "nonce",
        "prepared_at",
        "publication_id",
        "receipt_fingerprint",
        "receipt_id",
        "resolved_root",
        "root_device",
        "root_identity",
        "root_inode",
        "selected",
        "semantic_fingerprint",
        "sources",
        "target_path",
    }
)
_INTENT_SEMANTIC_KEYS = frozenset(
    {
        "$schema",
        "intent_schema_version",
        "receipt_fingerprint",
        "receipt_id",
        "root_device",
        "root_identity",
        "root_inode",
        "selected",
        "sources",
        "target_path",
    }
)
_SOURCE_KEYS = frozenset({"path", "ref", "sha256"})
_BINDING_KEYS = frozenset({"path", "ref"})
_SELECTED_KEYS = frozenset({"index", "ref", "sha256"})
_COMMIT_PAYLOAD_KEYS = frozenset(
    {
        "$schema",
        "commit_schema_version",
        "committed_at",
        "intent_fingerprint",
        "publication_id",
        "receipt_fingerprint",
        "receipt_id",
        "root_identity",
        "selected",
        "target_bytes",
        "target_device",
        "target_identity",
        "target_inode",
    }
)
_COMMIT_SELECTED_KEYS = frozenset({"ref", "sha256"})


class AgentPublicationState(StrEnum):
    """Derived publication state; commit-row existence decides it."""

    PREPARED = "prepared"
    COMMITTED = "committed"


@dataclass(frozen=True, slots=True)
class AgentPublicationSourceBinding:
    """One request source binding: an output ref and its source path.

    Construction is fail-closed: exact types only, the output ref is
    bounded canonical text, and the source path is one canonical
    ``staging/``-relative path. The binding asserts no hash — the
    receipt and the current staging bytes re-derive it on every
    attempt.
    """

    output_ref: str
    source_path: str

    def __post_init__(self) -> None:
        _require_ref("output_ref", self.output_ref)
        require_publication_source_path("source_path", self.source_path)


@dataclass(frozen=True, slots=True)
class AgentPublicationBoundSource:
    """One intent-bound source: output ref, receipt hash, and path.

    The immutable triple the PREPARED intent freezes for every receipt
    output, in exact receipt order. Construction revalidates every
    field, including the canonical ``staging/``-relative path.
    """

    output_ref: str
    sha256: str
    source_path: str

    def __post_init__(self) -> None:
        _require_ref("output_ref", self.output_ref)
        require_hex64("sha256", self.sha256)
        require_publication_source_path("source_path", self.source_path)


@dataclass(frozen=True, slots=True)
class AgentPublicationRequestV1:
    """The exact frozen public mutation surface of ``publish``.

    Construction is fail-closed and fully self-verifying: exact types
    only, a bounded canonical publication idempotency key, an exact
    derived C2a receipt id, a bounded selected output ref, a nonempty
    tuple of exact source bindings in the exact order of every receipt
    output, and one canonical ``published/``-relative target path that
    is distinct from every source binding. The request carries no
    bundle, result, gateway outcome, hash, boolean proof, or root: the
    repository takes the root from its own validated construction and
    every hash from the same-store committed receipt and the current
    staging bytes.
    """

    idempotency_key: str
    receipt_id: str
    selected_output_ref: str
    sources: tuple[AgentPublicationSourceBinding, ...]
    target_path: str

    def __post_init__(self) -> None:
        require_receipt_idempotency_key("idempotency_key", self.idempotency_key)
        require_agent_acceptance_receipt_id("receipt_id", self.receipt_id)
        _require_ref("selected_output_ref", self.selected_output_ref)
        if type(self.sources) is not tuple or not self.sources:
            _reject("sources must be a nonempty tuple of source bindings")
        for binding in self.sources:
            if type(binding) is not AgentPublicationSourceBinding:
                _reject("sources items must be source bindings")
        require_publication_target_path("target_path", self.target_path)
        for binding in self.sources:
            if binding.source_path == self.target_path:
                _reject("the target path must be distinct from every source path")
        if (
            sum(
                1
                for binding in self.sources
                if binding.output_ref == (self.selected_output_ref)
            )
            != 1
        ):
            _reject("the selected output ref must identify exactly one source binding")


@dataclass(frozen=True, slots=True)
class AgentPublicationIntent:
    """One immutable PREPARED publication intent (version 1).

    Construction is fail-closed and fully self-verifying: every field
    accepts only its exact declared type, the semantic fingerprint
    must equal the recomputed canonical semantics, the publication id
    must equal the deterministic derivation from the idempotency key
    and that fingerprint, the temporary marker/snapshot paths must
    equal the protocol-owned names derived from that id together with
    the persisted nonce, the selected index/ref/hash must agree with
    the complete ordered bound-source tuple, no output ref may repeat,
    and the target must be distinct from every source. The nonce is
    128 random bits in 32 lowercase hex characters; it never
    participates in the fingerprint, but it does bind the
    protocol-owned temporary names, so ownership is unguessable before
    PREPARED commits. The exact resolved root is bound beside the
    case-folded identity without entering the fingerprint. An intent
    is durable evidence of publication intent, never permission to
    skip revalidation of the receipt, the sources, or the filesystem.

    The root is bound three ways: the case-folded identity, the exact
    resolved text, and the root directory's own filesystem identity —
    device and inode as exact 64-bit nonnegative integers, carried by
    the canonical payload as bounded lowercase hex words and included
    in the semantic fingerprint. Text alone cannot distinguish a
    same-path replacement directory after PREPARED; the filesystem
    identity can, so every read, recovery, and attempt re-proves it.
    """

    intent_schema_version: int
    publication_id: str
    idempotency_key: str
    semantic_fingerprint: str
    receipt_id: str
    receipt_fingerprint: str
    sources: tuple[AgentPublicationBoundSource, ...]
    selected_index: int
    selected_output_ref: str
    selected_output_sha256: str
    root_identity: str
    resolved_root: str
    root_device: int
    root_inode: int
    target_path: str
    marker_path: str
    snapshot_path: str
    nonce: str
    prepared_at: datetime

    def __post_init__(self) -> None:
        if (
            type(self.intent_schema_version) is not int
            or self.intent_schema_version != AGENT_PUBLICATION_INTENT_SCHEMA_VERSION
        ):
            _reject(
                "intent_schema_version must be the exact integer "
                f"{AGENT_PUBLICATION_INTENT_SCHEMA_VERSION}"
            )
        require_agent_publication_id("publication_id", self.publication_id)
        require_receipt_idempotency_key("idempotency_key", self.idempotency_key)
        require_hex64("semantic_fingerprint", self.semantic_fingerprint)
        require_agent_acceptance_receipt_id("receipt_id", self.receipt_id)
        require_hex64("receipt_fingerprint", self.receipt_fingerprint)
        require_publication_nonce("nonce", self.nonce)
        _require_ref("selected_output_ref", self.selected_output_ref)
        require_hex64("selected_output_sha256", self.selected_output_sha256)
        require_publication_root_identity("root_identity", self.root_identity)
        require_publication_resolved_root("resolved_root", self.resolved_root)
        _require_identity_word_value("root_device", self.root_device)
        _require_identity_word_value("root_inode", self.root_inode)
        require_publication_target_path("target_path", self.target_path)
        if type(self.sources) is not tuple or not self.sources:
            _reject("sources must be a nonempty tuple of bound sources")
        for source in self.sources:
            if type(source) is not AgentPublicationBoundSource:
                _reject("sources items must be bound sources")
        if len({source.output_ref for source in self.sources}) != len(self.sources):
            _reject("the bound sources must not repeat an output ref")
        if type(self.selected_index) is not int or not (
            0 <= self.selected_index < len(self.sources)
        ):
            _reject("selected_index must index the bound sources")
        selected = self.sources[self.selected_index]
        if (
            selected.output_ref != self.selected_output_ref
            or selected.sha256 != self.selected_output_sha256
        ):
            _reject("the selected output must agree with its bound source")
        if (
            sum(
                1
                for source in self.sources
                if source.output_ref == (self.selected_output_ref)
            )
            != 1
        ):
            _reject("the selected output ref must identify exactly one source")
        if derive_publication_temp_paths(self.publication_id, self.nonce) != (
            self.marker_path,
            self.snapshot_path,
        ):
            _reject(
                "the temporary paths must be the nonce-derived protocol-owned names"
            )
        for source in self.sources:
            if source.source_path == self.target_path:
                _reject("the target path must be distinct from every source path")
        _require_exact_utc("prepared_at", self.prepared_at)
        if (
            publication_intent_semantic_fingerprint(
                receipt_id=self.receipt_id,
                receipt_fingerprint=self.receipt_fingerprint,
                sources=self.sources,
                selected_index=self.selected_index,
                selected_output_ref=self.selected_output_ref,
                selected_output_sha256=self.selected_output_sha256,
                root_identity=self.root_identity,
                root_device=self.root_device,
                root_inode=self.root_inode,
                target_path=self.target_path,
            )
            != self.semantic_fingerprint
        ):
            _reject("semantic_fingerprint must match the intent semantics")
        if (
            derive_agent_publication_id(self.idempotency_key, self.semantic_fingerprint)
            != self.publication_id
        ):
            _reject("publication_id must be derived from the key and fingerprint")


@dataclass(frozen=True, slots=True)
class AgentPublicationCommit:
    """One immutable COMMITTED publication evidence row (version 1).

    Construction is fail-closed: exact types only, the exact commit
    schema version, a well-formed publication id, strict lowercase
    digests, nonnegative exact integers for the target byte count and
    filesystem identity (never bool), and an exact UTC ``committed_at``.
    The commit is append-only evidence bound to its intent; it never
    overwrites PREPARED facts and grants no downstream authority.
    """

    commit_schema_version: int
    publication_id: str
    intent_fingerprint: str
    receipt_id: str
    receipt_fingerprint: str
    selected_output_ref: str
    selected_output_sha256: str
    root_identity: str
    target_identity: str
    target_bytes: int
    target_device: int
    target_inode: int
    committed_at: datetime

    def __post_init__(self) -> None:
        if (
            type(self.commit_schema_version) is not int
            or self.commit_schema_version != AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION
        ):
            _reject(
                "commit_schema_version must be the exact integer "
                f"{AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION}"
            )
        require_agent_publication_id("publication_id", self.publication_id)
        require_hex64("intent_fingerprint", self.intent_fingerprint)
        require_agent_acceptance_receipt_id("receipt_id", self.receipt_id)
        require_hex64("receipt_fingerprint", self.receipt_fingerprint)
        _require_ref("selected_output_ref", self.selected_output_ref)
        require_hex64("selected_output_sha256", self.selected_output_sha256)
        require_publication_root_identity("root_identity", self.root_identity)
        require_publication_target_identity("target_identity", self.target_identity)
        if type(self.target_bytes) is not int or self.target_bytes < 0:
            _reject("target_bytes must be a nonnegative exact integer")
        _require_identity_word_value("target_device", self.target_device)
        _require_identity_word_value("target_inode", self.target_inode)
        _require_exact_utc("committed_at", self.committed_at)


@dataclass(frozen=True, slots=True)
class AgentPublicationRecord:
    """The reconstructed publication record; the public read handoff.

    ``state`` is derived, never stored: ``COMMITTED`` exactly when a
    strictly decoded commit row exists, ``PREPARED`` otherwise.
    Construction verifies the intent/commit join — same publication
    id, intent fingerprint, receipt binding, selected output, root,
    and canonical target identity — so a mismatched pair can never
    render as one publication.
    """

    publication_id: str
    state: AgentPublicationState
    intent: AgentPublicationIntent
    commit: AgentPublicationCommit | None

    def __post_init__(self) -> None:
        require_agent_publication_id("publication_id", self.publication_id)
        if type(self.intent) is not AgentPublicationIntent:
            _reject("intent must be an AgentPublicationIntent")
        if self.intent.publication_id != self.publication_id:
            _reject("the intent must carry the record publication id")
        if self.commit is not None:
            if type(self.commit) is not AgentPublicationCommit:
                _reject("commit must be an AgentPublicationCommit")
            commit = self.commit
            if self.state is not AgentPublicationState.COMMITTED:
                _reject("a commit row makes the state COMMITTED")
            if commit.publication_id != self.publication_id:
                _reject("the commit must carry the record publication id")
            if (
                commit.intent_fingerprint != self.intent.semantic_fingerprint
                or commit.receipt_id != self.intent.receipt_id
                or commit.receipt_fingerprint != self.intent.receipt_fingerprint
                or commit.selected_output_ref != self.intent.selected_output_ref
                or (commit.selected_output_sha256 != self.intent.selected_output_sha256)
                or commit.root_identity != self.intent.root_identity
                or commit.target_identity
                != derive_publication_target_identity(
                    self.intent.root_identity, self.intent.target_path
                )
            ):
                _reject("the commit must agree with the joined intent")
        elif self.state is not AgentPublicationState.PREPARED:
            _reject("without a commit row the state is PREPARED")


def require_publication_source_path(name: str, value: str) -> None:
    """Require one canonical ``staging/``-relative source path."""
    _require_relative_path(name, value, PUBLICATION_STAGING_SUBTREE)


def require_publication_target_path(name: str, value: str) -> None:
    """Require one canonical ``published/``-relative target path."""
    _require_relative_path(name, value, PUBLICATION_PUBLISHED_SUBTREE)


def require_publication_root_identity(name: str, value: str) -> None:
    """Require one canonical case-folded root identity text.

    The identity is the strictly resolved absolute root spelled with
    forward slashes, case-folded, without a trailing separator. It is
    an identity, not a protocol relative path: a drive-letter prefix
    is legitimate on Windows, and no component grammar applies.
    """

    _require_root_binding_text(name, value)


def require_publication_resolved_root(name: str, value: str) -> None:
    """Require one canonical exact resolved root binding text.

    The exact binding is the strictly resolved absolute root spelled
    with forward slashes, without case folding and without a trailing
    separator. It is persisted beside the case-folded identity so a
    repository constructed at another root — including a distinct
    case-fold-equal spelling on a case-sensitive filesystem — can
    never get, recover, or publish another root's intent, while the
    folded identity alone continues to carry the portable target
    collision semantics.
    """

    _require_root_binding_text(name, value)


def _require_root_binding_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > _ROOT_IDENTITY_MAX
        or "\\" in value
        or value.endswith("/")
        or "//" in value
        or any(char < " " or char == "\x7f" for char in value)
    ):
        _reject(f"{name} must be a canonical root binding text")


def derive_publication_target_identity(root_identity: str, target_path: str) -> str:
    """Derive the canonical case-folded target identity.

    The root identity is validated and the target path revalidated,
    then joined with one ``/``; because the canonical grammar is
    lowercase ASCII with no empty components, the joined text is an
    unambiguous identity two intents cannot share by spelling.
    """

    require_publication_root_identity("root_identity", root_identity)
    require_publication_target_path("target_path", target_path)
    return f"{root_identity}/{target_path}"


def require_publication_target_identity(name: str, value: str) -> None:
    """Require one canonical case-folded target identity text."""

    if (
        type(value) is not str
        or not value
        or len(value) > _ROOT_IDENTITY_MAX + 1 + _PATH_TOTAL_MAX
        or "\\" in value
        or value.endswith("/")
        or "//" in value
        or any(char < " " or char == "\x7f" for char in value)
    ):
        _reject(f"{name} must be a canonical case-folded target identity")


def require_publication_nonce(name: str, value: str) -> None:
    """Require a 128-bit lowercase hex nonce (exactly 32 characters)."""

    if (
        type(value) is not str
        or len(value) != 32
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a 128-bit lowercase hex nonce")


def require_agent_publication_id(name: str, value: str) -> None:
    """Require one exact derived agent publication id.

    Only the exact opaque prefix plus 64 lowercase hex digits is a
    publication id, so a malformed identifier is refused before any
    SQL or filesystem access, and the fixed rejection never echoes the
    value.
    """

    prefix = AGENT_PUBLICATION_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived agent publication id")


def require_agent_publication_output_ref(name: str, value: str) -> None:
    """Require one bounded canonical receipt output ref.

    The public lookup-identifier check consumed by the repository's
    receipt/output-keyed read handoff: the exact bounded canonical
    text rule every intent and commit ref field already enforces, so
    a malformed ref is refused before any SQL runs, and the fixed
    rejection never echoes the value.
    """

    _require_ref(name, value)


def derive_publication_temp_paths(publication_id: str, nonce: str) -> tuple[str, str]:
    """The protocol-owned temporary marker/snapshot relative paths.

    Deterministic functions of the derived publication id together
    with the persisted 128-bit random nonce: the exact owner-marker
    and byte-snapshot names inside ``.publication-tmp/``. Binding the
    nonce makes the names unpredictable before PREPARED commits, so a
    pre-existing file at any id-derived spelling can never squat or
    impersonate this intent's ownership, while an exact replay still
    resolves to precisely the persisted nonce's names. Every read
    revalidates a stored intent against this derivation.
    """

    require_agent_publication_id("publication_id", publication_id)
    require_publication_nonce("nonce", nonce)
    stem = sha256_hex(
        _canonical_dumps(
            {
                "$schema": AGENT_PUBLICATION_TEMPORARY_SCHEMA,
                "nonce": nonce,
                "publication_id": publication_id,
            }
        )
    )
    return (
        f"{PUBLICATION_TEMPORARY_SUBTREE}/{stem}.marker",
        f"{PUBLICATION_TEMPORARY_SUBTREE}/{stem}.snapshot",
    )


def publication_intent_semantic_fingerprint(
    *,
    receipt_id: str,
    receipt_fingerprint: str,
    sources: tuple[AgentPublicationBoundSource, ...],
    selected_index: int,
    selected_output_ref: str,
    selected_output_sha256: str,
    root_identity: str,
    root_device: int,
    root_inode: int,
    target_path: str,
) -> str:
    """Fingerprint the complete publication intent semantics.

    SHA-256 over the domain-separated, versioned canonical payload of
    the receipt binding, the complete ordered bound-source set, the
    selected output, the canonical root identity, the root directory's
    exact filesystem identity (device and inode), and the target
    path: every intent semantic except the derived publication id, the
    idempotency key, the nonce, and the operational ``prepared_at``.
    """

    return sha256_hex(
        _canonical_dumps(
            _intent_semantic_payload(
                receipt_id=receipt_id,
                receipt_fingerprint=receipt_fingerprint,
                sources=sources,
                selected_index=selected_index,
                selected_output_ref=selected_output_ref,
                selected_output_sha256=selected_output_sha256,
                root_identity=root_identity,
                root_device=root_device,
                root_inode=root_inode,
                target_path=target_path,
            )
        )
    )


def derive_agent_publication_id(idempotency_key: str, semantic_fingerprint: str) -> str:
    """Derive the deterministic opaque publication id.

    SHA-256 over a separate domain-separated canonical tuple of the
    idempotency key and the semantic fingerprint, carrying an opaque
    fixed prefix. The tuple is canonical JSON, never delimiter
    concatenation, so key and digest boundaries can never alias.
    """

    require_receipt_idempotency_key("idempotency_key", idempotency_key)
    require_hex64("semantic_fingerprint", semantic_fingerprint)
    payload = {
        "$schema": AGENT_PUBLICATION_IDENTITY_SCHEMA,
        "idempotency_key": idempotency_key,
        "semantic_fingerprint": semantic_fingerprint,
    }
    return AGENT_PUBLICATION_ID_PREFIX + sha256_hex(_canonical_dumps(payload))


def build_publication_intent(
    *,
    idempotency_key: str,
    receipt: AgentAcceptanceReceipt,
    sources: tuple[AgentPublicationSourceBinding, ...],
    selected_output_ref: str,
    root_identity: str,
    resolved_root: str,
    root_device: int,
    root_inode: int,
    target_path: str,
    nonce: str,
    prepared_at: datetime,
) -> AgentPublicationIntent:
    """Freeze one PREPARED intent from a request and a C2a receipt.

    The binding tuple's output refs must equal the receipt's complete
    ordered output refs exactly; the selected ref must identify
    exactly one member; every hash is taken from the committed
    receipt, never from the caller. The root is bound three ways: the
    case-folded identity and the root directory's exact filesystem
    identity (device and inode, from the constructing repository's
    proven root handle) both enter the fingerprint, while the exact
    resolved text is persisted beside them without changing semantics.
    The nonce must be freshly allocated 128 random bits and
    ``prepared_at`` an exact UTC time; neither participates in the
    derived fingerprint or id, and the nonce additionally derives the
    protocol-owned temporary names.
    """

    if type(receipt) is not AgentAcceptanceReceipt:
        _reject("build_publication_intent requires a committed receipt value")
    require_publication_nonce("nonce", nonce)
    require_publication_resolved_root("resolved_root", resolved_root)
    _require_identity_word_value("root_device", root_device)
    _require_identity_word_value("root_inode", root_inode)
    _require_exact_utc("prepared_at", prepared_at)
    request = AgentPublicationRequestV1(
        idempotency_key=idempotency_key,
        receipt_id=receipt.receipt_id,
        selected_output_ref=selected_output_ref,
        sources=sources,
        target_path=target_path,
    )
    if request.receipt_id != receipt.receipt_id:
        _reject("the request receipt id must equal the receipt binding")
    bound: list[AgentPublicationBoundSource] = []
    for binding, output in zip(request.sources, receipt.outputs, strict=True):
        if binding.output_ref != output.ref:
            _reject("the source bindings must equal the receipt outputs in order")
        bound.append(
            AgentPublicationBoundSource(
                output_ref=binding.output_ref,
                sha256=output.sha256,
                source_path=binding.source_path,
            )
        )
    selected_index = next(
        index
        for index, binding in enumerate(request.sources)
        if binding.output_ref == request.selected_output_ref
    )
    selected = bound[selected_index]
    fingerprint = publication_intent_semantic_fingerprint(
        receipt_id=receipt.receipt_id,
        receipt_fingerprint=receipt.semantic_fingerprint,
        sources=tuple(bound),
        selected_index=selected_index,
        selected_output_ref=request.selected_output_ref,
        selected_output_sha256=selected.sha256,
        root_identity=root_identity,
        root_device=root_device,
        root_inode=root_inode,
        target_path=request.target_path,
    )
    publication_id = derive_agent_publication_id(request.idempotency_key, fingerprint)
    marker_path, snapshot_path = derive_publication_temp_paths(publication_id, nonce)
    return AgentPublicationIntent(
        intent_schema_version=AGENT_PUBLICATION_INTENT_SCHEMA_VERSION,
        publication_id=publication_id,
        idempotency_key=request.idempotency_key,
        semantic_fingerprint=fingerprint,
        receipt_id=receipt.receipt_id,
        receipt_fingerprint=receipt.semantic_fingerprint,
        sources=tuple(bound),
        selected_index=selected_index,
        selected_output_ref=request.selected_output_ref,
        selected_output_sha256=selected.sha256,
        root_identity=root_identity,
        resolved_root=resolved_root,
        root_device=root_device,
        root_inode=root_inode,
        target_path=request.target_path,
        marker_path=marker_path,
        snapshot_path=snapshot_path,
        nonce=nonce,
        prepared_at=prepared_at,
    )


def encode_publication_intent_payload(intent: AgentPublicationIntent) -> str:
    """Freeze the canonical complete intent payload text."""
    return _canonical_dumps(_intent_payload(intent))


def encode_publication_commit_payload(commit: AgentPublicationCommit) -> str:
    """Freeze the canonical complete commit payload text."""
    return _canonical_dumps(_commit_payload(commit))


def decode_publication_intent(row: Any) -> AgentPublicationIntent:
    """Strictly decode one persisted intent row; fail closed on
    anything the encoder would not have produced.

    The full payload is re-decoded, every duplicated lookup column,
    the fingerprint, the derived publication id, the derived temporary
    paths, the selected/bound-source agreement, and the canonical
    re-encoding are verified. Corrupt rows are never normalized or
    repaired; the fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled.
    """

    try:
        return _decode_intent(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        pass
    raise AgentPublicationCorruption() from None


def decode_publication_commit(row: Any) -> AgentPublicationCommit:
    """Strictly decode one persisted commit row; fail closed on
    anything the encoder would not have produced."""

    try:
        return _decode_commit(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        pass
    raise AgentPublicationCorruption() from None


# -- encode -----------------------------------------------------------------


def _intent_semantic_payload(
    *,
    receipt_id: str,
    receipt_fingerprint: str,
    sources: tuple[AgentPublicationBoundSource, ...],
    selected_index: int,
    selected_output_ref: str,
    selected_output_sha256: str,
    root_identity: str,
    root_device: int,
    root_inode: int,
    target_path: str,
) -> dict[str, Any]:
    return {
        "$schema": AGENT_PUBLICATION_INTENT_SEMANTIC_SCHEMA,
        "intent_schema_version": AGENT_PUBLICATION_INTENT_SCHEMA_VERSION,
        "receipt_id": receipt_id,
        "receipt_fingerprint": receipt_fingerprint,
        "root_device": format(root_device, "x"),
        "root_identity": root_identity,
        "root_inode": format(root_inode, "x"),
        "selected": {
            "index": selected_index,
            "ref": selected_output_ref,
            "sha256": selected_output_sha256,
        },
        "sources": [_source_payload(source) for source in sources],
        "target_path": target_path,
    }


def _intent_payload(intent: AgentPublicationIntent) -> dict[str, Any]:
    semantic = _intent_semantic_payload(
        receipt_id=intent.receipt_id,
        receipt_fingerprint=intent.receipt_fingerprint,
        sources=intent.sources,
        selected_index=intent.selected_index,
        selected_output_ref=intent.selected_output_ref,
        selected_output_sha256=intent.selected_output_sha256,
        root_identity=intent.root_identity,
        root_device=intent.root_device,
        root_inode=intent.root_inode,
        target_path=intent.target_path,
    )
    return {
        **semantic,
        "$schema": AGENT_PUBLICATION_INTENT_PAYLOAD_SCHEMA,
        "idempotency_key": intent.idempotency_key,
        "nonce": intent.nonce,
        "prepared_at": format_utc(intent.prepared_at),
        "publication_id": intent.publication_id,
        "resolved_root": intent.resolved_root,
        "semantic_fingerprint": intent.semantic_fingerprint,
    }


def _source_payload(source: AgentPublicationBoundSource) -> dict[str, str]:
    return {
        "path": source.source_path,
        "ref": source.output_ref,
        "sha256": source.sha256,
    }


def _commit_payload(commit: AgentPublicationCommit) -> dict[str, Any]:
    return {
        "$schema": AGENT_PUBLICATION_COMMIT_PAYLOAD_SCHEMA,
        "commit_schema_version": commit.commit_schema_version,
        "committed_at": format_utc(commit.committed_at),
        "intent_fingerprint": commit.intent_fingerprint,
        "publication_id": commit.publication_id,
        "receipt_fingerprint": commit.receipt_fingerprint,
        "receipt_id": commit.receipt_id,
        "root_identity": commit.root_identity,
        "selected": {
            "ref": commit.selected_output_ref,
            "sha256": commit.selected_output_sha256,
        },
        "target_bytes": commit.target_bytes,
        "target_device": format(commit.target_device, "x"),
        "target_identity": commit.target_identity,
        "target_inode": format(commit.target_inode, "x"),
    }


# -- decode -----------------------------------------------------------------


def _decode_intent(row: Any) -> AgentPublicationIntent:
    publication_id = _row_text(row, "publication_id")
    idempotency_key = _row_text(row, "idempotency_key")
    fingerprint = _row_text(row, "semantic_fingerprint")
    require_hex64("semantic_fingerprint", fingerprint)
    receipt_id = _row_text(row, "receipt_id")
    receipt_fingerprint = _row_text(row, "receipt_fingerprint")
    require_hex64("receipt_fingerprint", receipt_fingerprint)
    intent_version = _row_int(row, "intent_schema_version")
    selected_ref = _row_text(row, "selected_output_ref")
    selected_sha256 = _row_text(row, "selected_output_sha256")
    require_hex64("selected_output_sha256", selected_sha256)
    root_identity = _row_text(row, "root_identity")
    resolved_root = _row_text(row, "resolved_root")
    root_device_text = _row_text(row, "root_device")
    root_device = _identity_word("root_device", root_device_text)
    root_inode_text = _row_text(row, "root_inode")
    root_inode = _identity_word("root_inode", root_inode_text)
    target_identity = _row_text(row, "target_identity")
    nonce = _row_text(row, "nonce")
    prepared_at_text = _row_text(row, "prepared_at")
    payload_text = _row_text(row, "payload_json")

    payload = _load_payload(payload_text)
    _require_keys("publication intent", payload, _INTENT_PAYLOAD_KEYS)
    if payload["$schema"] != AGENT_PUBLICATION_INTENT_PAYLOAD_SCHEMA:
        raise ValueError("intent payload carries an unknown schema tag")
    if (
        type(payload["intent_schema_version"]) is not int
        or payload["intent_schema_version"] != AGENT_PUBLICATION_INTENT_SCHEMA_VERSION
    ):
        raise ValueError("intent payload carries an unsupported version")
    require_publication_nonce("nonce", _payload_text(payload, "nonce"))
    require_receipt_idempotency_key("idempotency_key", idempotency_key)
    require_publication_resolved_root(
        "resolved_root", _payload_text(payload, "resolved_root")
    )

    semantic = {
        key: value for key, value in payload.items() if key in _INTENT_SEMANTIC_KEYS
    }
    _require_keys("publication intent semantics", semantic, _INTENT_SEMANTIC_KEYS)
    require_agent_acceptance_receipt_id(
        "receipt_id", _payload_text(semantic, "receipt_id")
    )
    require_hex64("receipt_fingerprint", _payload_text(semantic, "receipt_fingerprint"))
    require_publication_root_identity(
        "root_identity", _payload_text(semantic, "root_identity")
    )
    require_publication_target_path(
        "target_path", _payload_text(semantic, "target_path")
    )
    sources = tuple(_decode_sources(semantic["sources"]))
    selected = _decode_selected(semantic["selected"], sources)

    prepared_at = parse_exact_utc("prepared_at", _payload_text(payload, "prepared_at"))
    payload_publication_id = _payload_text(payload, "publication_id")
    marker_path, snapshot_path = derive_publication_temp_paths(
        payload_publication_id, payload["nonce"]
    )
    intent = AgentPublicationIntent(
        intent_schema_version=payload["intent_schema_version"],
        publication_id=payload_publication_id,
        idempotency_key=idempotency_key,
        semantic_fingerprint=_payload_text(payload, "semantic_fingerprint"),
        receipt_id=semantic["receipt_id"],
        receipt_fingerprint=semantic["receipt_fingerprint"],
        sources=sources,
        selected_index=selected,
        selected_output_ref=sources[selected].output_ref,
        selected_output_sha256=sources[selected].sha256,
        root_identity=semantic["root_identity"],
        resolved_root=payload["resolved_root"],
        root_device=_payload_identity_word(semantic, "root_device"),
        root_inode=_payload_identity_word(semantic, "root_inode"),
        target_path=semantic["target_path"],
        marker_path=marker_path,
        snapshot_path=snapshot_path,
        nonce=payload["nonce"],
        prepared_at=prepared_at,
    )

    # Canonical spelling: the reconstructed semantics must re-encode
    # to the exact stored text, and every duplicated column must
    # agree with the reconstructed intent.
    canonical = _canonical_dumps(_intent_payload(intent))
    if canonical != payload_text:
        raise ValueError("intent payload is not canonical")
    if intent.publication_id != publication_id:
        raise ValueError("publication id column does not match the payload")
    if intent.semantic_fingerprint != fingerprint:
        raise ValueError("fingerprint column does not match the payload")
    if intent.intent_schema_version != intent_version:
        raise ValueError("intent version column does not match the payload")
    if intent.receipt_id != receipt_id:
        raise ValueError("receipt id column does not match the payload")
    if intent.receipt_fingerprint != receipt_fingerprint:
        raise ValueError("receipt fingerprint column does not match the payload")
    if intent.selected_output_ref != selected_ref:
        raise ValueError("selected ref column does not match the payload")
    if intent.selected_output_sha256 != selected_sha256:
        raise ValueError("selected hash column does not match the payload")
    if intent.root_identity != root_identity:
        raise ValueError("root identity column does not match the payload")
    if intent.resolved_root != resolved_root:
        raise ValueError("resolved root column does not match the payload")
    if intent.root_device != root_device:
        raise ValueError("root device column does not match the payload")
    if intent.root_inode != root_inode:
        raise ValueError("root inode column does not match the payload")
    if format(intent.root_device, "x") != root_device_text:
        raise ValueError("root device column is not canonical")
    if format(intent.root_inode, "x") != root_inode_text:
        raise ValueError("root inode column is not canonical")
    if (
        derive_publication_target_identity(intent.root_identity, intent.target_path)
        != target_identity
    ):
        raise ValueError("target identity column does not match the payload")
    if intent.nonce != nonce:
        raise ValueError("nonce column does not match the payload")
    if format_utc(intent.prepared_at) != prepared_at_text:
        raise ValueError("prepared_at column is not canonical")
    return intent


def _decode_sources(payload: Any) -> list[AgentPublicationBoundSource]:
    if type(payload) is not list or not payload:
        raise ValueError("intent sources must be a nonempty JSON array")
    sources = [_decode_source(item) for item in payload]
    seen: set[str] = set()
    for source in sources:
        if source.output_ref in seen:
            raise ValueError("intent sources repeat no output ref")
        seen.add(source.output_ref)
    return sources


def _decode_source(payload: Any) -> AgentPublicationBoundSource:
    _require_keys("bound source", payload, _SOURCE_KEYS)
    return AgentPublicationBoundSource(
        output_ref=_payload_text(payload, "ref"),
        sha256=_payload_text(payload, "sha256"),
        source_path=_payload_text(payload, "path"),
    )


def _decode_selected(payload: Any, sources: list[AgentPublicationBoundSource]) -> int:
    _require_keys("selected output", payload, _SELECTED_KEYS)
    index = payload["index"]
    if type(index) is not int or not 0 <= index < len(sources):
        raise ValueError("selected index must index the bound sources")
    if (
        _payload_text(payload, "ref") != sources[index].output_ref
        or _payload_text(payload, "sha256") != sources[index].sha256
    ):
        raise ValueError("the selected output must agree with its bound source")
    return index


def _decode_commit(row: Any) -> AgentPublicationCommit:
    publication_id = _row_text(row, "publication_id")
    commit_version = _row_int(row, "commit_schema_version")
    intent_fingerprint = _row_text(row, "intent_fingerprint")
    receipt_id = _row_text(row, "receipt_id")
    receipt_fingerprint = _row_text(row, "receipt_fingerprint")
    selected_ref = _row_text(row, "selected_output_ref")
    selected_sha256 = _row_text(row, "selected_output_sha256")
    root_identity = _row_text(row, "root_identity")
    target_identity = _row_text(row, "target_identity")
    target_bytes = _row_int(row, "target_bytes")
    target_device_text = _row_text(row, "target_device")
    target_device = _identity_word("target_device", target_device_text)
    target_inode_text = _row_text(row, "target_inode")
    target_inode = _identity_word("target_inode", target_inode_text)
    committed_at_text = _row_text(row, "committed_at")
    payload_text = _row_text(row, "payload_json")

    payload = _load_payload(payload_text)
    _require_keys("publication commit", payload, _COMMIT_PAYLOAD_KEYS)
    if payload["$schema"] != AGENT_PUBLICATION_COMMIT_PAYLOAD_SCHEMA:
        raise ValueError("commit payload carries an unknown schema tag")
    committed_at = parse_exact_utc(
        "committed_at", _payload_text(payload, "committed_at")
    )
    selected = payload["selected"]
    _require_keys("commit selected output", selected, _COMMIT_SELECTED_KEYS)
    commit = AgentPublicationCommit(
        commit_schema_version=_payload_int(payload, "commit_schema_version"),
        publication_id=_payload_text(payload, "publication_id"),
        intent_fingerprint=_payload_text(payload, "intent_fingerprint"),
        receipt_id=_payload_text(payload, "receipt_id"),
        receipt_fingerprint=_payload_text(payload, "receipt_fingerprint"),
        selected_output_ref=_payload_text(selected, "ref"),
        selected_output_sha256=_payload_text(selected, "sha256"),
        root_identity=_payload_text(payload, "root_identity"),
        target_identity=_payload_text(payload, "target_identity"),
        target_bytes=_payload_int(payload, "target_bytes"),
        target_device=_payload_identity_word(payload, "target_device"),
        target_inode=_payload_identity_word(payload, "target_inode"),
        committed_at=committed_at,
    )

    canonical = _canonical_dumps(_commit_payload(commit))
    if canonical != payload_text:
        raise ValueError("commit payload is not canonical")
    if commit.publication_id != publication_id:
        raise ValueError("publication id column does not match the payload")
    if commit.commit_schema_version != commit_version:
        raise ValueError("commit version column does not match the payload")
    if commit.target_bytes != target_bytes:
        raise ValueError("target bytes column does not match the payload")
    if commit.target_device != target_device:
        raise ValueError("target device column does not match the payload")
    if commit.target_inode != target_inode:
        raise ValueError("target inode column does not match the payload")
    if commit.intent_fingerprint != intent_fingerprint:
        raise ValueError("intent fingerprint column does not match the payload")
    if commit.receipt_id != receipt_id:
        raise ValueError("receipt id column does not match the payload")
    if commit.receipt_fingerprint != receipt_fingerprint:
        raise ValueError("receipt fingerprint column does not match the payload")
    if commit.selected_output_ref != selected_ref:
        raise ValueError("selected ref column does not match the payload")
    if commit.selected_output_sha256 != selected_sha256:
        raise ValueError("selected hash column does not match the payload")
    if commit.root_identity != root_identity:
        raise ValueError("root identity column does not match the payload")
    if commit.target_identity != target_identity:
        raise ValueError("target identity column does not match the payload")
    if format(commit.target_device, "x") != target_device_text:
        raise ValueError("target device column does not match the payload")
    if format(commit.target_inode, "x") != target_inode_text:
        raise ValueError("target inode column does not match the payload")
    if format_utc(commit.committed_at) != committed_at_text:
        raise ValueError("committed_at column is not canonical")
    return commit


# -- strict JSON ------------------------------------------------------------


def _canonical_dumps(payload: Any) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _reject_constant(value: str) -> None:
    raise ValueError("publication payloads carry no nonfinite numbers")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("publication payloads repeat no object key")
        obj[key] = value
    return obj


def _load_payload(text: str) -> dict[str, Any]:
    payload = json.loads(
        text,
        object_pairs_hook=_no_duplicate_keys,
        parse_constant=_reject_constant,
    )
    if not isinstance(payload, dict):
        raise ValueError("payload_json must be a JSON object")
    return payload


# -- shared field checks ------------------------------------------------------


def _require_relative_path(name: str, value: str, subtree: str) -> None:
    """Require one canonical lowercase-ASCII relative path.

    The path is ``/``-separated under a fixed controlled subtree with
    a bounded component grammar: lowercase ASCII letters, digits, dot,
    underscore, and hyphen; no empty, dot, or dot-dot components; no
    leading drive/absolute/UNC spelling; no backslash, colon, control
    character, trailing dot or space, non-ASCII text, or reserved
    Windows device name; and bounded depth and total length.
    """

    if type(value) is not str:
        _reject(f"{name} must be a canonical relative path")
    if len(value) > _PATH_TOTAL_MAX or not value:
        _reject(f"{name} must be a bounded canonical relative path")
    components = value.split("/")
    if (
        len(components) < 2
        or len(components) > _PATH_DEPTH_MAX
        or components[0] != subtree
    ):
        _reject(f"{name} must live under the {subtree!r} subtree")
    for component in components[1:]:
        if (
            not _PATH_COMPONENT_MIN <= len(component) <= _PATH_COMPONENT_MAX
            or component[0] not in _COMPONENT_FIRST
            or component[-1] not in _COMPONENT_LAST
            or any(char not in _COMPONENT_CHARS for char in component)
            or ".." in component
            or _is_reserved_device_name(component)
        ):
            _reject(f"{name} must be a bounded canonical relative path")


def _is_reserved_device_name(component: str) -> bool:
    """Whether a component spells a reserved Windows device name.

    Win32 resolves device names through any extension (``CON.json`` is
    the console), so the stem before the first dot is what decides;
    ``conx`` remains an ordinary name.
    """

    return component.split(".", 1)[0] in _RESERVED_DEVICE_NAMES


def _require_ref(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > _REF_MAX
        or any(char < " " or char == "\x7f" for char in value)
    ):
        _reject(f"{name} must be bounded canonical text")


def _require_keys(name: str, payload: Any, keys: frozenset[str]) -> None:
    if not isinstance(payload, dict):
        raise ValueError(f"the {name} payload must be a JSON object")
    if set(payload) != keys:
        raise ValueError(f"the {name} payload has an unknown field set")


def _payload_text(payload: dict[str, Any], name: str) -> str:
    value = payload[name]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be non-empty text")
    return value


def _payload_int(payload: dict[str, Any], name: str) -> int:
    value = payload[name]
    if type(value) is not int:
        raise ValueError(f"{name} must be an exact integer")
    return value


def _identity_word(name: str, text: str) -> int:
    """Decode one canonical bounded lowercase hex identity word."""
    if (
        not isinstance(text, str)
        or not text
        or len(text) > 16
        or any(char not in _HEX_DIGITS for char in text)
    ):
        raise ValueError(f"{name} must be a bounded lowercase hex identity")
    return int(text, 16)


def _require_identity_word_value(name: str, value: int) -> None:
    """Require one 64-bit nonnegative exact-integer identity word."""

    if type(value) is not int or not 0 <= value <= _IDENTITY_WORD_MAX:
        _reject(f"{name} must be a 64-bit nonnegative exact integer")


def _payload_identity_word(payload: dict[str, Any], name: str) -> int:
    return _identity_word(name, payload[name])


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(f"persisted agent_publications.{name} must be text")
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(f"persisted agent_publications.{name} must be an integer")
    return value


def _require_exact_utc(name: str, value: datetime) -> None:
    """Require the exact ``datetime`` with an immutable zero-UTC zone."""

    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None
