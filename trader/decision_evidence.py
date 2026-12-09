"""Pure V3-09A1 decision evidence envelope: in-memory binding only.

This module defines the versioned, in-memory decision-evidence binding
for one decision consumption point: ``DecisionIdentity`` (the stable
decision identifier, the lowercase 40- or 64-character hex code
revision, and the exact UTC consumption instant),
``DecisionEvidenceItem`` (one ``DecisionEvidenceRole``, the exact UTC
observation instant, one frozen ``ArtifactRef``, and the exact raw
content bytes), and ``DecisionEvidenceEnvelope`` (contract version 1,
the identity, the tuple of items, the declared SHA-256 digest, and the
observable ``missing_roles`` projection over the four known roles:
``configuration``, ``prompt``, ``schema``, ``producer_output``).

The envelope binds evidence, it does not judge it. There is no
readiness field, no FULL/PARTIAL/NON_REPLAYABLE vocabulary, and no
producer-supplied success bit: partial evidence stays observable
through ``missing_roles``, and completeness classification is deferred
to a later independent verifier. This slice captures nothing from a
real decision, resolves/reads/writes no artifact, stores nothing, and
replays nothing; write-once storage, conflict poisoning, producer
capture, replay execution, and evaluation remain later work, and L-014
is not complete.

Every record is a frozen/slots dataclass over exact nested value types
and immutable tuples: lists, dicts, sets, and iterators are rejected
without coercion, the role field requires an actual enum member (raw
strings — including hindsight or settlement labels — are never
coerced), content requires the exact ``bytes`` type (``bytearray``,
``memoryview``, ``str``, and subclasses are rejected), and public
constructors validate every field. Exactness is structural, not
``isinstance``-based: every field accepts only the exact declared
type, the exact ``datetime`` class carrying an immutable
``datetime.timezone`` at exact zero offset, the exact nested contract
class, and the exact enum member — so an ordinary subclass cannot
smuggle mutability into a frozen parent after construction. Each
item's raw content bytes are validated against its ``ArtifactRef``
SHA-256 at construction: the binding never trusts a declared digest
over unverified bytes.

The declared envelope digest is format-checked but not matched at
construction, so a structurally valid envelope can carry a stale or
altered digest and ``verify_decision_evidence`` can report the
mismatch. The digest is SHA-256 over one canonical UTF-8 JSON
rendering (sorted keys, compact separators) of the complete versioned
payload: contract version, decision identity (identifier, code
revision, consumed instant), and — sorted by role so equivalent
orderings seal identically — every item's role, observation instant,
artifact ref and digest, and raw bytes as base64. ``seal`` is pure and
deterministic, ``recompute`` never reads the declared digest, and
``verify`` only ever compares the independently recomputed digest
against the declared one. Every rejection flows through one central
helper that raises a fixed ``ValueError`` text — naming only the field
and the expectation — with suppressed exception chaining: a rejected
value is never echoed. The module imports nothing outside the standard
library plus the frozen ``ArtifactRef`` from
``trader.agents.contracts``; it deliberately does not import
``trader.persistence.serialization``, which is not a pure dependency.

Two public adapters expose that one canonical rendering without ever
adding a second digest contract: ``canonical_decision_evidence_payload``
returns the exact canonical bytes one sealed envelope's digest was
computed over, and ``decode_decision_evidence_payload`` strictly
decodes persisted canonical bytes back into an envelope at a trust
boundary. Decoding validates every shape and type, constructs only
through the exact public constructors, and re-encodes the result to
compare byte-for-byte against the input, so exactly one rendering is
accepted and no normalization or coercion happens; it stays pure —
no file, store, or artifact ref is ever read, written, or
dereferenced.
"""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn

from trader.agents.contracts import ArtifactRef

#: The one decision-evidence envelope contract version this module defines.
DECISION_EVIDENCE_CONTRACT_VERSION = 1

#: Maximum length every bounded canonical identifier field accepts.
IDENTIFIER_MAX_LENGTH = 256

_HEX_DIGITS = frozenset("0123456789abcdef")

#: Exact JSON key sets the strict canonical payload decoder accepts.
_PAYLOAD_KEYS = frozenset({"contract_version", "identity", "evidence"})
_IDENTITY_KEYS = frozenset({"decision_id", "code_revision", "consumed_at"})
_EVIDENCE_KEYS = frozenset({"role", "observed_at", "artifact", "content_base64"})
_ARTIFACT_KEYS = frozenset({"ref", "sha256"})


class DecisionEvidenceRole(StrEnum):
    """Typed role of one decision-time input inside the envelope.

    Exactly four members exist. Settlement and hindsight labels are
    deliberately absent from the vocabulary: they are never a role, so
    a raw string carrying them cannot be coerced into evidence.
    """

    CONFIGURATION = "configuration"
    PROMPT = "prompt"
    SCHEMA = "schema"
    PRODUCER_OUTPUT = "producer_output"


#: The complete known-role vocabulary ``missing_roles`` projects over.
DECISION_EVIDENCE_ROLES: frozenset[DecisionEvidenceRole] = frozenset(
    DecisionEvidenceRole
)


@dataclass(frozen=True, slots=True)
class DecisionIdentity:
    """Immutable identity of one decision consumption point.

    ``decision_id`` is the caller-allocated stable identifier,
    ``code_revision`` is the lowercase 40- or 64-character hex
    repository/code revision identity consumed by the decision, and
    ``consumed_at`` is the exact UTC instant the inputs were consumed.
    The identity carries no session, model, or market fields: those
    belong to later producer capture, not this binding slice.
    """

    decision_id: str
    code_revision: str
    consumed_at: datetime

    def __post_init__(self) -> None:
        _require_canonical_identifier("decision_id", self.decision_id)
        _require_code_revision("code_revision", self.code_revision)
        _require_utc("consumed_at", self.consumed_at)


@dataclass(frozen=True, slots=True)
class DecisionEvidenceItem:
    """Immutable binding of one role's exact raw bytes at one instant.

    The ``content`` bytes are validated against ``artifact.sha256`` at
    construction, so an accepted item can never carry bytes that
    disagree with its declared content digest. The artifact stays an
    opaque declaration: nothing here resolves, reads, or writes it.
    """

    role: DecisionEvidenceRole
    observed_at: datetime
    artifact: ArtifactRef
    content: bytes

    def __post_init__(self) -> None:
        if type(self.role) is not DecisionEvidenceRole:
            _reject("role must be a DecisionEvidenceRole member")
        _require_utc("observed_at", self.observed_at)
        if type(self.artifact) is not ArtifactRef:
            _reject("artifact must be an ArtifactRef")
        if type(self.content) is not bytes:
            _reject("content must be exact bytes")
        if hashlib.sha256(self.content).hexdigest() != self.artifact.sha256:
            _reject("content must match the artifact sha256")


@dataclass(frozen=True, slots=True)
class DecisionEvidenceEnvelope:
    """One immutable sealed decision-evidence envelope (version 1).

    Carries the exact identity, a non-empty tuple of items with unique
    roles, and the declared SHA-256 digest over the canonical payload.
    The items may be any non-empty subset of the four known roles:
    known missing evidence stays observable through the derived
    ``missing_roles`` projection instead of being forbidden or silently
    defaulted. Every item must have been observed at or before the
    identity's consumption instant — later observation is hindsight,
    not decision evidence. The declared digest is format-checked only;
    matching it against the independently recomputed canonical digest
    is ``verify_decision_evidence``'s job, never the constructor's and
    never a producer's self-report. There is no readiness field.
    """

    contract_version: int
    identity: DecisionIdentity
    items: tuple[DecisionEvidenceItem, ...]
    digest: str

    def __post_init__(self) -> None:
        _require_contract_version("contract_version", self.contract_version)
        if type(self.identity) is not DecisionIdentity:
            _reject("identity must be a DecisionIdentity")
        _require_tuple_of("items", self.items, DecisionEvidenceItem)
        if not self.items:
            _reject("items must not be empty")
        roles = [item.role for item in self.items]
        if len(set(roles)) != len(roles):
            _reject("items must not repeat a role")
        for item in self.items:
            if item.observed_at > self.identity.consumed_at:
                _reject("observed_at cannot be after identity consumed_at")
        _require_sha256("digest", self.digest)

    @property
    def missing_roles(self) -> frozenset[DecisionEvidenceRole]:
        """Derived known roles this envelope does not bind; never stored.

        Observable partial evidence: the projection reports exactly the
        known-role vocabulary minus the bound roles and asserts nothing
        about completeness or replayability.
        """

        return DECISION_EVIDENCE_ROLES - {item.role for item in self.items}


def seal_decision_evidence(
    identity: DecisionIdentity, items: tuple[DecisionEvidenceItem, ...]
) -> DecisionEvidenceEnvelope:
    """Purely and deterministically seal one envelope from exact inputs.

    Computes the canonical-payload SHA-256 digest over the identity and
    the role-sorted items, then constructs the envelope (which
    independently revalidates every structural rule). Sealing writes
    nothing, reads nothing, and confers no execution authority.
    """

    if type(identity) is not DecisionIdentity:
        _reject("identity must be a DecisionIdentity")
    _require_tuple_of("items", items, DecisionEvidenceItem)
    digest = hashlib.sha256(_canonical_payload(identity, items)).hexdigest()
    return DecisionEvidenceEnvelope(
        contract_version=DECISION_EVIDENCE_CONTRACT_VERSION,
        identity=identity,
        items=items,
        digest=digest,
    )


def recompute_decision_evidence_digest(
    envelope: DecisionEvidenceEnvelope,
) -> str:
    """Independently recompute the canonical digest of one envelope.

    Never reads the declared ``digest`` field: the recomputation binds
    only the identity and the items, so a stale or altered declared
    digest can always be detected by comparison.
    """

    if type(envelope) is not DecisionEvidenceEnvelope:
        _reject("envelope must be a DecisionEvidenceEnvelope")
    return hashlib.sha256(
        _canonical_payload(envelope.identity, envelope.items)
    ).hexdigest()


def verify_decision_evidence(envelope: DecisionEvidenceEnvelope) -> bool:
    """Report whether the declared digest matches the recomputed one.

    Recomputes from the envelope's own identity and items and compares
    against the declared digest in constant time. There is no producer
    success bit to trust: ``False`` means the declared digest is stale
    or altered with respect to the bound payload, nothing more — the
    check confers no readiness, authenticity, or completeness.
    """

    return hmac.compare_digest(
        recompute_decision_evidence_digest(envelope), envelope.digest
    )


def canonical_decision_evidence_payload(
    envelope: DecisionEvidenceEnvelope,
) -> bytes:
    """Public reusable exact canonical serializer for one sealed envelope.

    Returns the same deterministic canonical UTF-8 JSON bytes the
    digest is computed over, so a caller or storage adapter can persist
    exactly the payload that was sealed — never a second rendering,
    schema, or digest contract. Pure: writes nothing, reads nothing.
    """

    if type(envelope) is not DecisionEvidenceEnvelope:
        _reject("envelope must be a DecisionEvidenceEnvelope")
    return _canonical_payload(envelope.identity, envelope.items)


def decode_decision_evidence_payload(
    payload: bytes,
) -> DecisionEvidenceEnvelope:
    """Strictly decode canonical payload bytes into one sealed envelope.

    Trust-boundary decode for bytes read back from persistence: every
    JSON shape and type is validated before construction, construction
    flows only through the exact public constructors (which
    independently revalidate every rule, including content/artifact
    digest agreement, the exact-UTC instants, and the no-hindsight
    cutoff), and the decoded record is re-encoded and compared
    byte-for-byte against the input, so exactly one canonical
    rendering is accepted and any ambiguity — reordered keys,
    whitespace, escapes, duplicate keys, or a semantically equal but
    differently rendered payload — is rejected. The declared digest is
    set to the SHA-256 of the input bytes, which the byte comparison
    proves equals the canonical recomputation. No rejected value is
    ever echoed; nothing is normalized, coerced, read, or written.
    """

    if type(payload) is not bytes:
        _reject("payload must be exact bytes")
    document = _load_canonical_json(payload)
    if set(document) != _PAYLOAD_KEYS:
        _reject("payload keys must be exactly the canonical set")
    identity = _decode_identity(document["identity"])
    evidence = document["evidence"]
    if type(evidence) is not list or not evidence:
        _reject("evidence must be a non-empty list")
    items = []
    for entry in evidence:
        if type(entry) is not dict:
            _reject("evidence entries must be objects")
        if set(entry) != _EVIDENCE_KEYS:
            _reject("evidence entry keys must be exactly the canonical set")
        artifact = entry["artifact"]
        if type(artifact) is not dict:
            _reject("artifact must be an object")
        if set(artifact) != _ARTIFACT_KEYS:
            _reject("artifact keys must be exactly the canonical set")
        items.append(
            DecisionEvidenceItem(
                role=_decode_role(entry["role"]),
                observed_at=_decode_instant("observed_at", entry["observed_at"]),
                artifact=ArtifactRef(
                    ref=_require_exact_str("ref", artifact["ref"]),
                    sha256=_require_exact_str("sha256", artifact["sha256"]),
                ),
                content=_decode_base64(entry["content_base64"]),
            )
        )
    envelope = DecisionEvidenceEnvelope(
        contract_version=document["contract_version"],
        identity=identity,
        items=tuple(items),
        digest=hashlib.sha256(payload).hexdigest(),
    )
    if _canonical_payload(envelope.identity, envelope.items) != payload:
        _reject("payload must be the exact canonical rendering")
    return envelope


def _canonical_payload(
    identity: DecisionIdentity, items: tuple[DecisionEvidenceItem, ...]
) -> bytes:
    """Canonical UTF-8 JSON bytes of the complete versioned payload.

    Sorted keys and compact separators make the rendering
    deterministic; items are ordered by role so equivalent orderings
    seal identically; every bound fact — contract version, identity,
    code revision, consumption instant, each role, observation instant,
    artifact ref and digest, and the raw bytes as base64 — is inside
    the digest.
    """

    payload = {
        "contract_version": DECISION_EVIDENCE_CONTRACT_VERSION,
        "identity": {
            "decision_id": identity.decision_id,
            "code_revision": identity.code_revision,
            "consumed_at": identity.consumed_at.isoformat(),
        },
        "evidence": [
            {
                "role": item.role.value,
                "observed_at": item.observed_at.isoformat(),
                "artifact": {
                    "ref": item.artifact.ref,
                    "sha256": item.artifact.sha256,
                },
                "content_base64": base64.b64encode(item.content).decode("ascii"),
            }
            for item in sorted(items, key=lambda item: item.role.value)
        ],
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection used by every check.

    The message names only the field and the expectation — a rejected
    value is never rendered into it — and ``from None`` suppresses
    exception chaining, so an exception active at the raise site can
    never travel into any later ``str``/``repr``/traceback rendering
    of the rejection.
    """

    raise ValueError(message) from None


def _require_canonical_identifier(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > IDENTIFIER_MAX_LENGTH
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be a canonical identifier")


def _require_contract_version(name: str, value: int) -> None:
    if type(value) is not int or value != DECISION_EVIDENCE_CONTRACT_VERSION:
        _reject(f"{name} must be exactly {DECISION_EVIDENCE_CONTRACT_VERSION}")


def _require_code_revision(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) not in (40, 64)
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase 40- or 64-character hex revision")


def _require_sha256(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_utc(name: str, value: datetime) -> None:
    """Require the exact ``datetime`` with an immutable zero-UTC zone.

    Only the real ``datetime`` class with a ``datetime.timezone``
    instance whose offset is exactly zero is accepted: naive datetimes,
    nonzero offsets, datetime subclasses (including ones that spoof
    ``utcoffset``), custom or mutable tzinfo implementations, and
    plain dates are rejected — never normalized or copied — so an
    accepted temporal value cannot change its offset afterwards. The
    type checks short-circuit before ``utcoffset`` is ever consulted,
    so no attacker-controlled tzinfo method runs during validation.
    """

    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_tuple_of(name: str, value: tuple, item_type: type) -> None:
    if type(value) is not tuple:
        _reject(f"{name} must be a tuple")
    for item in value:
        if type(item) is not item_type:
            _reject(f"{name} items must be {item_type.__name__} values")


def _load_canonical_json(payload: bytes) -> dict:
    """Parse payload bytes as one JSON object, fail-closed on any error.

    Pathological input — malformed bytes or nesting deep enough to
    break the JSON parser's own recursion — is rejected the same way,
    so the trust boundary never leaks an interpreter crash.
    """

    try:
        parsed = json.loads(payload)
    except (ValueError, RecursionError):
        _reject("payload must be canonical JSON")
    if type(parsed) is not dict:
        _reject("payload must be a JSON object")
    return parsed


def _require_exact_str(name: str, value: object) -> str:
    """Require one exact ``str`` from parsed JSON before construction."""

    if type(value) is not str:
        _reject(f"{name} must be a string")
    return value  # type: ignore[return-value]


def _decode_identity(value: object) -> DecisionIdentity:
    """Build one exact identity from its parsed canonical JSON object."""

    if type(value) is not dict or set(value) != _IDENTITY_KEYS:
        _reject("identity keys must be exactly the canonical set")
    return DecisionIdentity(
        decision_id=_require_exact_str("decision_id", value["decision_id"]),
        code_revision=_require_exact_str("code_revision", value["code_revision"]),
        consumed_at=_decode_instant("consumed_at", value["consumed_at"]),
    )


def _decode_instant(name: str, value: object) -> datetime:
    """Parse one ISO instant string; zone exactness stays the constructor's."""

    if type(value) is not str:
        _reject(f"{name} must be an ISO instant string")
    try:
        return datetime.fromisoformat(value)  # type: ignore[arg-type]
    except ValueError:
        _reject(f"{name} must be an ISO instant string")


def _decode_role(value: object) -> DecisionEvidenceRole:
    """Map one parsed string onto the known-role vocabulary, never coerce."""

    if type(value) is not str:
        _reject("role must be a known role value")
    try:
        return DecisionEvidenceRole(value)
    except ValueError:
        _reject("role must be a known role value")


def _decode_base64(value: object) -> bytes:
    """Decode strict canonical base64 into the exact raw content bytes."""

    if type(value) is not str:
        _reject("content_base64 must be a canonical base64 string")
    try:
        return base64.b64decode(value, validate=True)  # type: ignore[arg-type]
    except ValueError:
        _reject("content_base64 must be a canonical base64 string")
