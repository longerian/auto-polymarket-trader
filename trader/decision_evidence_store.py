"""V3-09A2 write-once decision evidence store: two required facts per identity.

Offline local-filesystem storage for the V3-09A1 decision evidence
envelope over one caller-designated dedicated root. The full protocol,
durability statement, and limits live in the 09A2 ADR; in brief: per
identity key ``k = SHA-256`` over the canonical identity rendering (a
storage selector, never an evidence digest), two independent on-disk
facts are required for any positive answer — ``objects/<k>/<digest>``
(the immutable exact canonical payload, addressed by the one 09A1
envelope digest) and ``claims/<k>/active`` (the immutable canonical
claim binding the identity to that digest, atomically renamed to
``claims/<k>/poisoned`` by the one conflict transition). An identity is
absent (neither fact's directory exists — publishable), active (both
facts verifying), poisoned, or partial (anything else); partial is
terminal: never finished or repaired by a retry, because its history
cannot be proven. A remaining objects tree prohibits creating a claim;
a remaining claim directory (empty included) prohibits creating
payloads — so losing either single fact, or any subtree after a poison
transition, can never restore authority. Only a coordinated rollback of
both fact families is undetectable here (no external witness). A
filesystem failure before the poison rename fails the submit without
promising a conflict; once the rename lands, later failures leave a
poisoned identity.

One permanent per-root ``writer.lock`` file serializes writers across
processes and threads: every ``submit`` opens a fresh descriptor and
takes a blocking exclusive lock (``fcntl.flock`` on POSIX,
``msvcrt.locking`` on Windows; no new dependency); readers take no lock
and never create anything. Submit strict-decodes its own canonical
payload through the 09A1 decoder against the caller's exact
``DecisionEvidenceReference`` before publishing, so only verified
canonical bytes are ever persisted; every read verifies the state, the
claim binding, the same reference, and the persisted bytes. Managed
path components must be real directories — static symlinks and Windows
reparse points (junctions) are rejected on read and write traversal,
and the root itself is reverified before every writer-lock acquisition
so a root statically redirected after construction can never place the
lock outside itself — and only ``FileNotFoundError`` means absence;
every other I/O failure becomes a fixed safe error that echoes no
bytes, identifiers, or paths. On Windows a plain reader briefly
holding ``active`` open denies the poison rename with a sharing
violation; because the writer lock is already held, only such readers
can cause it, so that one failure is slept through until they leave —
the only rename failure ever retried.
``assess_replay_readiness`` verifies first and reports any failed
verification as NON_REPLAYABLE; missing facts stay observable
independently of any decision, content bytes are never parsed, and
contract version 1 has no path to FULL.
"""

import errno
import hashlib
import json
import os
import stat
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, StrEnum
from pathlib import Path
from typing import NoReturn

from trader.decision_evidence import (
    DecisionEvidenceEnvelope,
    DecisionEvidenceRole,
    DecisionIdentity,
    canonical_decision_evidence_payload,
    decode_decision_evidence_payload,
)

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

#: Fixed names under the dedicated root; no raw caller identifier is a path.
OBJECTS_DIRNAME = "objects"
CLAIMS_DIRNAME = "claims"
STAGING_DIRNAME = "staging"
WRITER_LOCK_FILENAME = "writer.lock"
ACTIVE_CLAIM_FILENAME = "active"
POISONED_CLAIM_FILENAME = "poisoned"

_HEX_DIGITS = frozenset("0123456789abcdef")

#: Windows ERROR_SHARING_VIOLATION: a plain reader holding the active
#: claim open briefly denies the poison rename; the only retried rename
#: failure, always under the already-held writer lock.
_WINDOWS_ERROR_SHARING_VIOLATION = 32
_POISON_RENAME_RETRY_SECONDS = 0.01

_CLAIM_KEYS = frozenset({"digest", "identity"})
_CLAIM_IDENTITY_KEYS = frozenset({"decision_id", "code_revision", "consumed_at"})

#: Mode-specific §4.7 requirements contract version 1 cannot capture.
DETERMINISTIC_STRATEGY_MISSING_REQUIREMENTS: tuple[str, ...] = (
    "strategy definition and calibration identity",
    "gate, risk, sizing, and account state at consumption",
    "market snapshot at consumption",
    "validated decision inputs",
)
FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS: tuple[str, ...] = (
    "requested-effective model and fallback path",
    "session and delegation evidence",
    "feature snapshot at consumption",
    "retrieval and web evidence bytes",
    "strategy configuration when the research consumes one",
    "proof that bound bytes are the complete producer-visible context",
)


class DecisionEvidenceStoreError(Exception):
    """Base store failure; every message is fixed and echoes no bytes."""


class EvidenceRecordUnverifiableError(DecisionEvidenceStoreError):
    """Persisted or supplied bytes failed strict verification."""


class EvidenceClaimMissingError(DecisionEvidenceStoreError):
    """No durable claim exists for the expected identity."""


class PublishedRecordMissingError(DecisionEvidenceStoreError):
    """A claim exists but its content-addressed payload is absent."""


class PublishedRecordDamagedError(DecisionEvidenceStoreError):
    """A claimed payload exists but its bytes are not the canonical ones."""


class IdentityPartialError(DecisionEvidenceStoreError):
    """The identity's facts are incomplete; they can never be completed."""


class EvidenceConflictError(DecisionEvidenceStoreError):
    """A different digest is claimed for one identity; now poisoned."""


class IdentityQuarantinedError(DecisionEvidenceStoreError):
    """The identity is durably poisoned by conflicting claims."""


class _IdentityState(Enum):
    """The four per-identity on-disk states; partial is always terminal."""

    ABSENT = "absent"
    ACTIVE = "active"
    POISONED = "poisoned"
    PARTIAL = "partial"


class ReplayMode(StrEnum):
    """The two §4.7 replay capabilities, never conflated."""

    DETERMINISTIC_STRATEGY = "deterministic_strategy"
    FROZEN_CONTEXT_RESEARCH = "frozen_context_research"


class ReplayReadinessGrade(StrEnum):
    """Verifier-derived readiness vocabulary; FULL needs later capture."""

    FULL = "full"
    PARTIAL = "partial"
    NON_REPLAYABLE = "non_replayable"


@dataclass(frozen=True, slots=True)
class ReplayReadiness:
    """One mode's verifier-derived readiness over verified bound facts.

    ``bound_facts`` lists only the demonstrably mode-relevant facts the
    verified record actually binds; ``missing_requirements`` lists the
    mode-core roles that are absent plus every §4.7 capture dependency
    contract version 1 cannot provide, or, for a record that failed
    verification, the failure itself.
    """

    mode: ReplayMode
    grade: ReplayReadinessGrade
    bound_facts: tuple[str, ...]
    missing_requirements: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.mode) is not ReplayMode:
            _reject("mode must be a ReplayMode member")
        if type(self.grade) is not ReplayReadinessGrade:
            _reject("grade must be a ReplayReadinessGrade member")
        _require_str_tuple("bound_facts", self.bound_facts)
        _require_str_tuple("missing_requirements", self.missing_requirements)


@dataclass(frozen=True, slots=True)
class DecisionEvidenceReference:
    """Caller-held exact expectation: full identity plus envelope digest."""

    identity: DecisionIdentity
    digest: str

    def __post_init__(self) -> None:
        if type(self.identity) is not DecisionIdentity:
            _reject("identity must be a DecisionIdentity")
        _require_sha256_hex(self.digest)


@dataclass(frozen=True, slots=True)
class DecisionEvidenceSubmitResult:
    """Outcome of one idempotent submit (True = already committed)."""

    already_committed: bool

    def __post_init__(self) -> None:
        if type(self.already_committed) is not bool:
            _reject("already_committed must be a bool")


def decision_identity_key(identity: DecisionIdentity) -> str:
    """SHA-256 storage selector binding all three identity fields.

    A different identity — even the same decision id at another instant
    or revision — addresses a different pair of fact directories; a
    storage address, never an evidence digest.
    """

    if type(identity) is not DecisionIdentity:
        _reject("identity must be a DecisionIdentity")
    return hashlib.sha256(
        _canonical_json(_canonical_identity_document(identity))
    ).hexdigest()


def _classify_replay_readiness(
    envelope: DecisionEvidenceEnvelope, mode: ReplayMode
) -> ReplayReadiness:
    """Derive one mode's readiness from one verified envelope.

    PARTIAL requires every mode-core fact: the configuration role (plus
    code revision and consumption instant) for deterministic strategy
    replay, the prompt, schema, and producer-output roles for
    frozen-context research replay. Anything less is NON_REPLAYABLE with
    the absent core facts named first. Content bytes are never parsed.
    """

    bound = {item.role for item in envelope.items}
    if mode is ReplayMode.DETERMINISTIC_STRATEGY:
        if DecisionEvidenceRole.CONFIGURATION in bound:
            bound_facts = (
                "identity.code_revision",
                "identity.consumed_at",
                "roles.configuration",
            )
            missing_core: tuple[str, ...] = ()
        else:
            bound_facts = ("identity.code_revision", "identity.consumed_at")
            missing_core = ("roles.configuration",)
        gaps = DETERMINISTIC_STRATEGY_MISSING_REQUIREMENTS
    else:
        research_core = (
            (DecisionEvidenceRole.PROMPT, "roles.prompt"),
            (DecisionEvidenceRole.SCHEMA, "roles.schema"),
            (DecisionEvidenceRole.PRODUCER_OUTPUT, "roles.producer_output"),
        )
        bound_facts = ("identity.consumed_at",) + tuple(
            token for role, token in research_core if role in bound
        )
        missing_core = tuple(
            token for role, token in research_core if role not in bound
        )
        gaps = FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS
    grade = (
        ReplayReadinessGrade.PARTIAL
        if not missing_core
        else ReplayReadinessGrade.NON_REPLAYABLE
    )
    return ReplayReadiness(
        mode=mode,
        grade=grade,
        bound_facts=bound_facts,
        missing_requirements=missing_core + gaps,
    )


class DecisionEvidenceStore:
    """Producer-side write-once handle over one dedicated scratch root.

    Opening prepares (only) the fixed directories and the permanent
    writer-lock file. Every ``submit`` runs inside the blocking
    exclusive writer lock; nothing is ever overwritten and no repair
    path exists.
    """

    def __init__(self, root: Path) -> None:
        if not isinstance(root, Path):
            _reject("root must be a Path designating one dedicated scratch root")
        self._root = Path(os.path.abspath(root))
        try:
            self._root.mkdir(parents=True, exist_ok=True)
        except OSError:
            _reject("store root could not be prepared")
        _require_real_dir(self._root)
        for dirname in (OBJECTS_DIRNAME, CLAIMS_DIRNAME, STAGING_DIRNAME):
            _prepare_real_dir(self._root / dirname)
        # Prepare the permanent lock file, releasing its descriptor at once;
        # every submit opens a fresh one under the acquired-root check.
        os.close(_open_lock_file(self._root / WRITER_LOCK_FILENAME))
        self._staging = self._root / STAGING_DIRNAME

    @property
    def root(self) -> Path:
        return self._root

    def submit(
        self,
        reference: DecisionEvidenceReference,
        envelope: DecisionEvidenceEnvelope,
    ) -> DecisionEvidenceSubmitResult:
        """Publish one sealed envelope under its exact expected lineage.

        The preflight strict decode and reference checks write and
        poison nothing. Inside the writer lock: poisoned stays poisoned,
        partial fails closed forever, an active identity with the same
        digest is verified idempotently, an active identity with a
        different digest is poisoned by the claim rename, and an absent
        identity is published for the first time.
        """

        payload = _verified_payload(reference, envelope)
        key = decision_identity_key(reference.identity)
        lock = _acquire_writer_lock(self._root)
        try:
            state, claim_dir, object_dir = _identity_state(self._root, key)
            if state is _IdentityState.POISONED:
                raise IdentityQuarantinedError(
                    "identity is quarantined by conflicting claims"
                )
            if state is _IdentityState.PARTIAL:
                raise IdentityPartialError(
                    "identity state is partial and can never be completed"
                )
            if state is _IdentityState.ACTIVE:
                return self._resolve_active(
                    key, claim_dir, object_dir, reference, payload
                )
            self._publish_new(key, reference, payload)
            return DecisionEvidenceSubmitResult(already_committed=False)
        finally:
            os.close(lock)

    def _resolve_active(
        self,
        key: str,
        claim_dir: Path,
        object_dir: Path | None,
        reference: DecisionEvidenceReference,
        payload: bytes,
    ) -> DecisionEvidenceSubmitResult:
        """Verify an identical retry of an active identity, or poison it."""

        claim = _read_regular_bytes(claim_dir / ACTIVE_CLAIM_FILENAME)
        if claim is None:
            raise IdentityPartialError(
                "identity state is partial and can never be completed"
            )
        claimed_identity, claimed_digest = _decode_claim(claim)
        if decision_identity_key(claimed_identity) != key:
            _reject_unverifiable("claim is misbound to its identity address")
        if claimed_digest != reference.digest:
            self._poison(claim_dir, object_dir, reference, payload)
        persisted = _claimed_payload_bytes(object_dir, claimed_digest)
        if persisted != payload:
            raise PublishedRecordDamagedError(
                "claimed payload bytes are not the canonical rendering"
            )
        return DecisionEvidenceSubmitResult(already_committed=True)

    def _publish_new(
        self,
        key: str,
        reference: DecisionEvidenceReference,
        payload: bytes,
    ) -> None:
        """First publication: the object fact strictly before the claim.

        Both files are staged and fsynced before the first durable
        identity reservation (the per-key directory creation), so a
        fault while staging leaves an absent identity a retry can start
        from scratch; a fault after the reservation leaves exactly the
        documented terminal partial state.
        """

        claim = _claim_bytes(reference.identity, reference.digest)
        payload_stage = _write_staged(self._staging, payload)
        try:
            claim_stage = _write_staged(self._staging, claim)
            try:
                object_dir = _prepare_identity_dir(self._root, OBJECTS_DIRNAME, key)
                _link_no_clobber(payload_stage, payload, object_dir / reference.digest)
                _fsync_directory(object_dir)
                claim_dir = _prepare_identity_dir(self._root, CLAIMS_DIRNAME, key)
                _link_no_clobber(claim_stage, claim, claim_dir / ACTIVE_CLAIM_FILENAME)
                _fsync_directory(claim_dir)
            finally:
                _discard(claim_stage)
        finally:
            _discard(payload_stage)

    def _poison(
        self,
        claim_dir: Path,
        object_dir: Path | None,
        reference: DecisionEvidenceReference,
        payload: bytes,
    ) -> NoReturn:
        """The one conflict transition: rename the required active claim.

        The atomic rename is the linearization point that removes
        positive authority; a filesystem failure before it propagates
        and promises nothing — except that a plain Windows reader still
        holding ``active`` open only delays the rename until it leaves
        (``_poison_rename``). After it the challenger's already-verified
        in-memory bytes are kept under their own digest as a best-effort
        diagnostic — never a copy of the incumbent's unverified stored
        bytes, and never a recreation of a missing objects subtree.
        """

        try:
            _poison_rename(claim_dir)
        except OSError:
            _reject("poison transition failed")
        _fsync_directory(claim_dir)
        if object_dir is not None:
            try:
                stage = _write_staged(self._staging, payload)
                try:
                    _link_no_clobber(stage, payload, object_dir / reference.digest)
                finally:
                    _discard(stage)
            except DecisionEvidenceStoreError:
                pass  # authority already moved; the challenger copy is diagnostic
        raise EvidenceConflictError(
            "a different digest is already claimed for this identity"
        )


class DecisionEvidenceStoreReader:
    """Independent offline read-verification handle; never writes.

    Opening performs no mutation of any kind (a missing root stays
    missing; no lock is taken or lock file created). Reads verify
    before returning anything; readiness assessment reports failed
    verification as NON_REPLAYABLE instead of raising.
    """

    def __init__(self, root: Path) -> None:
        if not isinstance(root, Path):
            _reject("root must be a Path designating one dedicated scratch root")
        self._root = Path(os.path.abspath(root))
        if self._root.exists() or self._root.is_symlink():
            _require_real_dir(self._root)

    @property
    def root(self) -> Path:
        return self._root

    def read(self, reference: DecisionEvidenceReference) -> DecisionEvidenceEnvelope:
        """Return the persisted envelope that verifies against the reference.

        Fails closed on poisoned or partial identities, missing, misbound
        or corrupt claims, mismatched lineage or digest, missing or
        damaged payloads, extra objects, and any noncanonical byte.
        """

        _require_reference(reference)
        key = decision_identity_key(reference.identity)
        state, claim_dir, object_dir = _identity_state(self._root, key)
        if state is _IdentityState.POISONED:
            raise IdentityQuarantinedError(
                "identity is quarantined by conflicting claims"
            )
        if state is _IdentityState.PARTIAL:
            raise IdentityPartialError(
                "identity state is partial and can never be completed"
            )
        if state is _IdentityState.ABSENT:
            raise EvidenceClaimMissingError(
                "no published claim for the expected identity"
            )
        claim = _read_regular_bytes(claim_dir / ACTIVE_CLAIM_FILENAME)
        if claim is None:
            raise IdentityPartialError(
                "identity state is partial and can never be completed"
            )
        claimed_identity, claimed_digest = _decode_claim(claim)
        if decision_identity_key(claimed_identity) != key:
            _reject_unverifiable("claim is misbound to its identity address")
        if claimed_identity != reference.identity:
            _reject_unverifiable(
                "claimed identity does not match the expected identity"
            )
        if claimed_digest != reference.digest:
            _reject_unverifiable("claimed digest does not match the expected digest")
        envelope = _strict_decode_payload(
            _claimed_payload_bytes(object_dir, claimed_digest)
        )
        if envelope.identity != reference.identity:
            _reject_unverifiable(
                "persisted identity does not match the expected identity"
            )
        if envelope.digest != reference.digest:
            _reject_unverifiable(
                "persisted payload does not hash to the expected digest"
            )
        return envelope

    def assess_replay_readiness(
        self, reference: DecisionEvidenceReference, mode: ReplayMode
    ) -> ReplayReadiness:
        """Verify through ``read`` first; failed verification is
        NON_REPLAYABLE with the failure as the missing requirement."""

        _require_reference(reference)
        if type(mode) is not ReplayMode:
            _reject("mode must be a ReplayMode member")
        try:
            envelope = self.read(reference)
        except DecisionEvidenceStoreError as error:
            return ReplayReadiness(
                mode=mode,
                grade=ReplayReadinessGrade.NON_REPLAYABLE,
                bound_facts=(),
                missing_requirements=(
                    f"verified persisted record is required: {error}",
                ),
            )
        return _classify_replay_readiness(envelope, mode)


def _reject(message: str) -> NoReturn:
    """The one fixed safe base rejection; no value is ever echoed."""

    raise DecisionEvidenceStoreError(message) from None


def _reject_unverifiable(message: str) -> NoReturn:
    """The fixed unverifiable-record rejection; nothing is echoed."""

    raise EvidenceRecordUnverifiableError(message) from None


def _require_reference(reference: object) -> None:
    if type(reference) is not DecisionEvidenceReference:
        _reject("reference must be a DecisionEvidenceReference")


def _require_sha256_hex(value: object) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject("digest must be a lowercase SHA-256 hex digest")


def _require_str_tuple(name: str, value: object) -> None:
    if type(value) is not tuple:
        _reject(f"{name} must be a tuple")
    for item in value:
        if type(item) is not str:
            _reject(f"{name} items must be strings")


def _verified_payload(
    reference: DecisionEvidenceReference, envelope: DecisionEvidenceEnvelope
) -> bytes:
    """Preflight: exact reference lineage plus a strict canonical decode.

    Nothing here is persisted, so nothing here poisons. Only bytes that
    round-trip through the 09A1 constructors against the expected
    identity and digest can ever be published.
    """

    _require_reference(reference)
    if type(envelope) is not DecisionEvidenceEnvelope:
        _reject("envelope must be a DecisionEvidenceEnvelope")
    if envelope.identity != reference.identity:
        _reject_unverifiable(
            "envelope identity does not match the expected reference identity"
        )
    payload = canonical_decision_evidence_payload(envelope)
    if (
        envelope.digest != reference.digest
        or hashlib.sha256(payload).hexdigest() != reference.digest
    ):
        _reject_unverifiable("envelope does not seal to the expected reference digest")
    decoded = _strict_decode_payload(payload)
    if decoded.identity != reference.identity or decoded.digest != reference.digest:
        _reject_unverifiable("canonical payload does not verify against the reference")
    return payload


def _strict_decode_payload(payload: bytes) -> DecisionEvidenceEnvelope:
    """Strict 09A1 canonical decode; failures are unverifiable, not crashes."""

    try:
        return decode_decision_evidence_payload(payload)
    except (ValueError, RecursionError):
        raise EvidenceRecordUnverifiableError(
            "payload failed strict canonical decode"
        ) from None


def _identity_state(
    root: Path, key: str
) -> tuple[_IdentityState, Path | None, Path | None]:
    """Classify one identity from its two independent fact directories.

    Neither directory existing is the only publishable state. A claim
    directory holding exactly one marker is active or poisoned;
    everything else — one family missing while the other exists, empty
    directories, foreign entries, both markers — is partial.
    """

    claim_dir = _identity_dir(root, CLAIMS_DIRNAME, key)
    object_dir = _identity_dir(root, OBJECTS_DIRNAME, key)
    if claim_dir is None and object_dir is None:
        return _IdentityState.ABSENT, None, None
    if claim_dir is None:
        return _IdentityState.PARTIAL, None, object_dir
    names = _dir_entry_names(claim_dir)
    if names == [ACTIVE_CLAIM_FILENAME]:
        return _IdentityState.ACTIVE, claim_dir, object_dir
    if names == [POISONED_CLAIM_FILENAME]:
        return _IdentityState.POISONED, claim_dir, object_dir
    return _IdentityState.PARTIAL, claim_dir, object_dir


def _claimed_payload_bytes(object_dir: Path | None, digest: str) -> bytes:
    """The one claimed payload file, present and alone in its directory.

    The claimed digest's file must exist (its absence is a missing
    published record, never a repairable gap) and must be the only
    object entry — extra entries beside an active claim are an
    inconsistency, not evidence.
    """

    if object_dir is None:
        raise PublishedRecordMissingError("claimed payload is missing from the store")
    names = _dir_entry_names(object_dir)
    if digest not in names:
        raise PublishedRecordMissingError("claimed payload is missing from the store")
    if names != [digest]:
        _reject_unverifiable("stored objects do not match the active claim")
    data = _read_regular_bytes(object_dir / digest)
    if data is None:
        raise PublishedRecordMissingError("claimed payload is missing from the store")
    return data


def _canonical_identity_document(identity: DecisionIdentity) -> dict:
    """The one canonical JSON document of exactly the identity fields."""

    return {
        "decision_id": identity.decision_id,
        "code_revision": identity.code_revision,
        "consumed_at": identity.consumed_at.isoformat(),
    }


def _canonical_json(document: dict) -> bytes:
    """Canonical UTF-8 JSON rendering shared by keys and claims."""

    return json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _claim_bytes(identity: DecisionIdentity, digest: str) -> bytes:
    """Canonical claim bytes binding one identity to one envelope digest."""

    return _canonical_json(
        {"digest": digest, "identity": _canonical_identity_document(identity)}
    )


def _decode_claim(data: bytes) -> tuple[DecisionIdentity, str]:
    """Strictly decode one claim; only the exact canonical rendering passes."""

    try:
        parsed = json.loads(data)
    except (ValueError, RecursionError):
        _reject_unverifiable("claim is not canonical JSON")
    if type(parsed) is not dict or set(parsed) != _CLAIM_KEYS:
        _reject_unverifiable("claim shape is not exact")
    digest = parsed["digest"]
    if (
        type(digest) is not str
        or len(digest) != 64
        or any(char not in _HEX_DIGITS for char in digest)
    ):
        _reject_unverifiable("claim digest is not a lowercase SHA-256 digest")
    value = parsed["identity"]
    if type(value) is not dict or set(value) != _CLAIM_IDENTITY_KEYS:
        _reject_unverifiable("claim identity shape is not exact")
    try:
        identity = DecisionIdentity(
            decision_id=value["decision_id"],
            code_revision=value["code_revision"],
            consumed_at=_parse_claim_instant(value["consumed_at"]),
        )
    except ValueError:
        _reject_unverifiable("claim identity is not exact")
    if _claim_bytes(identity, digest) != data:
        _reject_unverifiable("claim is not the canonical rendering")
    return identity, digest


def _parse_claim_instant(value: object) -> datetime:
    if type(value) is not str:
        _reject_unverifiable("claim consumed_at must be an ISO instant string")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        _reject_unverifiable("claim consumed_at must be an ISO instant string")


def _is_link_or_reparse(info: os.stat_result) -> bool:
    """Static symlink or Windows junction/reparse-point detector."""

    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) != 0


def _real_dir_or_absent(path: Path) -> Path | None:
    """A real directory, or None only for FileNotFoundError.

    Symlinks, reparse points, regular files, and unreadable managed
    addresses are never treated as absence: they fail closed.
    """

    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        _reject_unverifiable("managed path could not be read")
    if _is_link_or_reparse(info) or not stat.S_ISDIR(info.st_mode):
        _reject_unverifiable("managed path is not a real directory")
    return path


def _require_real_dir(path: Path) -> None:
    if _real_dir_or_absent(path) is None:
        _reject("managed directory must be a real directory")


def _prepare_real_dir(path: Path) -> Path:
    """Create one directory if missing and require it to be real."""

    try:
        path.mkdir(exist_ok=True)
    except OSError:
        _reject("managed directory could not be prepared")
    _require_real_dir(path)
    return path


def _prepare_identity_dir(root: Path, dirname: str, key: str) -> Path:
    """Ensure the namespace and per-key directories exist and are real."""

    return _prepare_real_dir(_prepare_real_dir(root / dirname) / key)


def _identity_dir(root: Path, dirname: str, key: str) -> Path | None:
    """Resolve root → namespace → key; every component real or absent."""

    if _real_dir_or_absent(root) is None:
        return None
    namespace = _real_dir_or_absent(root / dirname)
    if namespace is None:
        return None
    return _real_dir_or_absent(namespace / key)


def _dir_entry_names(directory: Path) -> list[str]:
    """Sorted entry names of one managed directory; I/O failures close."""

    try:
        return sorted(os.listdir(directory))
    except OSError:
        _reject_unverifiable("managed directory could not be read")


def _read_regular_bytes(path: Path) -> bytes | None:
    """Read one managed regular file; parents are checked by the caller."""

    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        _reject_unverifiable("managed file could not be read")
    if _is_link_or_reparse(info) or not stat.S_ISREG(info.st_mode):
        _reject_unverifiable("managed path is not a regular file")
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except OSError:
        _reject_unverifiable("managed file could not be read")


def _open_lock_file(path: Path) -> int:
    """Open (creating if needed) the per-root lock file; no redirection."""

    try:
        info = path.lstat()
    except FileNotFoundError:
        pass
    except OSError:
        _reject("writer lock file could not be inspected")
    else:
        if _is_link_or_reparse(info) or not stat.S_ISREG(info.st_mode):
            _reject("writer lock file must be a regular file")
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        _reject("writer lock file could not be opened")


def _acquire_writer_lock(root: Path) -> int:
    """Take the blocking exclusive writer lock on a fresh descriptor.

    The root itself must still be a real directory before its lock path
    is inspected, created, or opened, so a root statically redirected to
    a symlink or junction after construction can never place the lock
    file outside the root. A fresh descriptor per submit keeps threads
    of one process contending through the operating system exactly as
    separate processes do; ``LK_LOCK``/``flock`` block until the current
    writer releases, only true contention errors are retried, and a
    crashed holder is released by the operating system.
    """

    _require_real_dir(root)
    descriptor = _open_lock_file(root / WRITER_LOCK_FILENAME)
    try:
        if sys.platform == "win32":
            while True:
                try:
                    msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EDEADLK):
                        _reject("writer lock could not be acquired")
        else:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            except OSError:
                _reject("writer lock could not be acquired")
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _write_staged(staging_dir: Path, data: bytes) -> Path:
    """Create one exclusive staging file with fsynced exact bytes.

    The stage is cleaned only after this attempt owns it: a failed
    exclusive open never unlinks a path it did not create. Any OSError
    from the write, flush, or fsync becomes the same fixed safe error,
    never the raw operating-system message with its path. Stages left
    by crashed attempts are inert orphans.
    """

    _require_real_dir(staging_dir)
    stage = staging_dir / f"{uuid.uuid4().hex}.tmp"
    try:
        descriptor = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        _reject("staged write failed")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        _discard(stage)
        _reject("staged write failed")
    except BaseException:
        _discard(stage)
        raise
    return stage


def _link_no_clobber(stage: Path, data: bytes, final: Path) -> None:
    """Atomically link one staged file to its final no-clobber address.

    Bytes already at the address must be exactly the staged bytes;
    nothing is ever overwritten. The caller prepares the real parent
    directories.
    """

    try:
        os.link(stage, final)
    except FileExistsError:
        if _read_regular_bytes(final) != data:
            _reject_unverifiable(
                "published bytes at the address are not the exact expected bytes"
            )
        return
    except OSError:
        _reject("write-once publication failed")
    _fsync_directory(final.parent)


def _poison_rename(claim_dir: Path) -> None:
    """Atomically rename the active claim to its poisoned marker.

    Windows denies the rename with ERROR_SHARING_VIOLATION while any
    plain reader holds ``active`` open, so precisely that one error is
    retried after a small yield: this always runs under the held
    exclusive writer lock, meaning only such ordinary short-lived
    readers can be in the way, never another writer. Every other rename
    failure propagates untouched, and an uncaught KeyboardInterrupt may
    cancel the submit before the transition ever lands.
    """

    while True:
        try:
            os.rename(
                claim_dir / ACTIVE_CLAIM_FILENAME,
                claim_dir / POISONED_CLAIM_FILENAME,
            )
            return
        except OSError as error:
            if getattr(error, "winerror", None) != _WINDOWS_ERROR_SHARING_VIOLATION:
                raise
        time.sleep(_POISON_RENAME_RETRY_SECONDS)


def _fsync_directory(path: Path) -> None:
    """Best-effort directory fsync; unavailable on some platforms."""

    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _discard(stage: Path) -> None:
    """Clean the attempt's own stage; orphans from crashes stay inert."""

    try:
        stage.unlink()
    except OSError:
        pass
