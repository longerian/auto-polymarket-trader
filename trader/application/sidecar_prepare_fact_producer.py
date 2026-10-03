"""V3-04V3c3a validated daily-review sidecar PREPARE fact producer.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-02-v3-04v3c3a-validated-prepare-fact-producer-plan.md``
is authoritative; this docstring maps it to code): one pure typed
operation ``produce_daily_review_prepare_facts`` accepts only an
explicitly injected immutable bounded source inventory, the
corresponding captured bytes, and one exact durable PREPARE
sequence-1 scene, authenticates every captured byte against its
declared digest, proves the captures cover exactly the declared
inventory, and derives the cutoff-filtered hindsight-free decision
sources and the fixed Judge A/B blind packets of exactly one
content-addressed genuine ``DailyReviewPrepareFactSet`` consumed by
the existing V3-04V3c2a assembler. It performs no persistence and no
external effect: it never reads or writes a file, database, store,
network, provider, credential, prompt, scheduler, runtime, or Agent
backend; never persists, assembles, or accepts a PREPARE manifest;
never appends a checkpoint, proves an effect, completes a phase,
spawns work, or finalizes a parent; and makes no strategy, risk,
approval, execution, settlement, or trading decision (V2 stays
production until V3-10).

The closed input contract is exactly the frozen versions
``DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION = 1`` and the
frozen capture schema ``DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA``. The
request and nested values are frozen/slotted/hashable, exact-class,
and non-coercing: exact built-in ``str``/``int``/``tuple``/``bytes``
values only — ``bool``, subclasses, lists, mappings, iterables,
bytearrays, memoryviews, duck types, and coercible scalars reject —
and every source and candidate identity is trimmed canonical text:
leading or trailing whitespace rejects.
The inventory is a bounded caller assertion, never a claim of
real-world completeness: the producer requires unique inventory ids,
unique expected capture digests, exactly one digest-authenticated
capture per entry, and no capture outside the inventory, and a
missing, extra, duplicate, digest-conflicting, or tampered input
rejects the whole request before any fact exists — no partial fact
set is ever minted. Inventory and capture order are non-semantic; the
producer sorts by ``source_id``.

Each capture is strict UTF-8 JSON with duplicate object keys rejected
and exactly the frozen envelope keys: the capture schema tag, the
source identity, and the exact occurrence/parent/intent scene
lineage. Strict JSON means finite numeric values only — the
non-standard ``NaN``/``Infinity`` constants and every decimal that
overflows a finite float (``1e999``) reject — and every bounded
decode failure of hostile bytes (invalid UTF-8, non-JSON text,
duplicate keys, depth- or size-hostile nesting, oversized numeric
literals) normalizes to the one typed fixed-secret-safe rejection,
never a raw interpreter error. Candidate-bearing envelopes carry
exactly the frozen candidate keys — ordinal, bounded trimmed
candidate id, exact boolean terminal suppression, null-or-string
decision cutoff and deadline, and an exact research object — with
collectively unique candidate ids and contiguous ordinals ``0..n-1``
in ordinal order independent of capture order.
Envelope lineage must equal the request scene exactly, so captured
bytes can never be rebound across a source, candidate scene,
occurrence, parent, or sequence-1 intent. A non-recursive structural
leakage fence rejects the frozen hindsight/settlement key names
anywhere in the captured JSON before derivation, and research may
carry only the allowed prepare research fields with evidence items
carrying only the five frozen evidence keys.

The deterministic kernel preserves the reviewed V2 production
semantics as fixtures — stable ordinal ordering, the explicit
``terminally_suppressed``/``unjudgeable`` disposition families,
filtering against the decision cutoff never kickoff or settlement
time, evidence with missing/malformed/naive/non-UTC/post-cutoff
timestamps never becoming forward evidence, cutoff equality retained,
a ready candidate producing exactly two role-distinct packets in
Judge A then Judge B order, and byte-identical outputs for identical
inputs — while deliberately not carrying forward SQLite discovery,
latest-run directory selection or absolute-path authority,
unparseable-JSON fallback hashing, naive-as-UTC interpretation,
file-existence inference, raw research bytes reaching a forward task,
or hindsight stripping that leaves post-cutoff material inside a
derived artifact.

Captured bytes are never handed to c2a: for every inventory source
the producer emits one canonical compact UTF-8 decision-source
artifact — frozen schema tag, captured digest, exact lineage, source
id, null-or-exact candidate, explicit disposition, the canonical
cutoff/deadline values that disposition allows, and the allowed
research fields with only retained pre-cutoff evidence — and for each
ready candidate exactly two canonical blind packets in Judge A then
Judge B order covering the frozen packet fields with the role inside
the packet bytes. The decision-source digests become the
``PrepareSourceFact`` digests and the packet digests become the two
``PrepareBlindPacketFact`` values, so every identity c2a consumes
addresses derived cutoff-safe forward bytes rather than raw captures.
Timestamps accept exactly timezone-aware UTC instants whose UTC
designation is a terminal ``Z`` or the exact ``+00:00`` suffix (both
canonicalized to the repository UTC form); date-only, naive,
non-UTC, and every alternative zero-offset spelling — ``+00``,
``+0000``, ``-00:00``, ``+00:00:00`` — is invalid, and an absent,
malformed, cutoff-inverted, or not-strictly-after-intent ready
deadline is the one typed production rejection — never a new
disposition.

The minted fact set is genuine: the producer privately mints a
capability bound to exactly one original ``DailyReviewPrepareFactSet``
object and its complete immutable semantics, excluded from equality,
hashing, ``repr``, and every fingerprint. The module-private
``_validate_genuine_prepare_fact_set`` handoff — called by the c2a
assembler at the start of its public operation and exported nowhere —
requires the exact fact-set class, the exact private capability class
and token, identity with the one bound object, every field and
fingerprint rechecked against the capability snapshot plus the
fact-set class's own complete structural re-proof, so direct
construction, duck types, subclasses, copied or wrong capabilities,
``dataclasses.replace``, exact-class clones, and reflective mutation
reject before any c2a routing or result minting.

Every fixed failure text is secret-safe: no raw capture, derived
bytes, claim token, credential, path, digest, id, ref, JSON, or
source exception text is ever echoed, and raise sites suppress
exception chains at the public operation boundary. This module
imports only the standard library, public pure ``trader.agents``
role contracts, public pure ``trader.jobs`` sidecar values, and the
sibling c2a fact classes with their canonical fingerprint formula; no
persistence, SQLite, gateway/backend/transport, V2 script, discovery
or materialization path, filesystem, environment, runtime,
scheduler, strategy, risk, CLI, or Web module is imported.
"""

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import NoReturn

from trader.agents import AgentRole
from trader.application.sidecar_prepare_assembler import (
    DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
    DailyReviewPrepareFactSet,
    PrepareBlindPacketFact,
    PrepareCandidateDisposition,
    PrepareCandidateFact,
    PrepareSourceFact,
    SidecarPrepareAssemblyRejection,
    _canonical_json,
    _fact_set_payload,
    _sha256_bytes,
    _sha256_hex,
)
from trader.jobs import (
    DailyReviewSidecarOccurrence,
    SidecarCheckpointKind,
    SidecarPhase,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH

#: The one closed producer contract version this module defines.
DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION = 1

#: The one frozen captured-source envelope schema tag this module reads.
DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA = (
    "v3.daily-review-sidecar.prepare-captured-source.v1"
)

#: Domain-separation tag of the canonical derived decision-source bytes.
_DECISION_SOURCE_SCHEMA = "v3.daily-review-sidecar.prepare-decision-source.v1"

#: Domain-separation tag of the canonical derived blind-packet bytes.
_BLIND_PACKET_SCHEMA = "v3.daily-review-sidecar.prepare-blind-packet.v1"

#: Domain-separation tag of the canonical artifact-set fingerprint.
_ARTIFACT_SET_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.prepare-fact-production.artifact-set.v1"
)

#: Exact top-level key set of one captured-source envelope.
_CAPTURE_ENVELOPE_KEYS = frozenset(
    {
        "$schema",
        "source_id",
        "occurrence_id",
        "parent_job_fingerprint",
        "intent_checkpoint_id",
        "intent_fingerprint",
        "candidate",
    }
)

#: Exact key set of one envelope candidate object.
_CAPTURE_CANDIDATE_KEYS = frozenset(
    {
        "ordinal",
        "candidate_id",
        "terminally_suppressed",
        "decision_cutoff",
        "deadline",
        "research",
    }
)

#: The only research fields a captured source may carry.
_ALLOWED_RESEARCH_KEYS = frozenset(
    {
        "ranking",
        "confidence",
        "market_consistency",
        "contrary_case",
        "summary",
        "evidence",
        "veto_reasons",
        "limitations",
        "ranking_rationale",
        "source_count",
        "timestamp",
    }
)

#: The only keys one captured evidence item may carry.
_EVIDENCE_ITEM_KEYS = frozenset(
    {"claim", "source_url", "source_name", "published_at", "supports"}
)

#: The structural hindsight/settlement leakage fence: these key names
#: reject anywhere in the captured JSON before derivation.
_FORBIDDEN_CAPTURE_KEYS = frozenset(
    {
        "final_score",
        "realized_pnl",
        "closing_price",
        "result",
        "outcome",
        "actual_result",
        "settlement",
        "resolution",
        "winning_outcome",
        "realized_return",
    }
)

#: V2 slug rule of the deterministic evidence id: collapse every
#: non-``[a-z0-9]`` run to one hyphen, strip edges, else ``unknown``.
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")

_HEX_DIGITS = frozenset("0123456789abcdef")


class SidecarPrepareFactProductionRejection(Exception):
    """One typed fixed-secret-safe fail-closed production outcome.

    The fixed message text names only the failed expectation category:
    a rejected value, capture, digest, timestamp, or identity is never
    echoed, and every raise site suppresses exception chaining so no
    value-bearing failure can travel into any traceback or log
    rendering. It proves only that deterministic fact production
    failed closed — never a PREPARE effect, completion, or authority
    fact.
    """


@dataclass(frozen=True, slots=True)
class PrepareSourceInventoryEntry:
    """One immutable bounded inventory assertion: identity plus digest.

    ``source_id`` is a bounded canonical identity and
    ``captured_sha256`` is the exact lowercase SHA-256 the supplied
    capture bytes must authenticate against. The inventory is the
    caller's bounded completeness assertion for exactly one scene;
    this module never resolves, reads, or writes either value.
    """

    source_id: str
    captured_sha256: str

    def __post_init__(self) -> None:
        _require_source_id("source_id", self.source_id)
        _require_hex64("captured_sha256", self.captured_sha256)


@dataclass(frozen=True, slots=True)
class PrepareCapturedSource:
    """One immutable authenticated capture: identity plus exact bytes.

    ``content_bytes`` are the exact immutable non-empty captured bytes
    (never a bytearray, memoryview, or str) and are excluded from
    ``repr`` so no captured content can travel into a log rendering.
    """

    source_id: str
    content_bytes: bytes = field(repr=False)

    def __post_init__(self) -> None:
        _require_source_id("source_id", self.source_id)
        if type(self.content_bytes) is not bytes or not self.content_bytes:
            _value_reject("content_bytes must be non-empty exact bytes")


@dataclass(frozen=True, slots=True)
class ProduceDailyReviewPrepareFactsRequest:
    """One immutable production request; fail-closed on construction.

    The caller supplies only the exact producer contract version, the
    exact durable sidecar occurrence whose checkpoint prefix is
    exactly one valid sequence-1 PREPARE INTENT, the bounded source
    inventory, and the matching captures. No field can name a route,
    backend, profile, model, tool, schema, prompt, path, filesystem
    object, credential, free text, or success boolean.
    """

    producer_contract_version: int
    occurrence: DailyReviewSidecarOccurrence
    source_inventory: tuple[PrepareSourceInventoryEntry, ...]
    captures: tuple[PrepareCapturedSource, ...]

    def __post_init__(self) -> None:
        if (
            type(self.producer_contract_version) is not int
            or self.producer_contract_version
            != DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
        ):
            _value_reject(
                "producer_contract_version must be the exact producer "
                "contract version"
            )
        if type(self.occurrence) is not DailyReviewSidecarOccurrence:
            _value_reject("occurrence must be a DailyReviewSidecarOccurrence")
        if type(self.source_inventory) is not tuple or not self.source_inventory:
            _value_reject(
                "source_inventory must be a non-empty tuple of inventory entries"
            )
        for entry in self.source_inventory:
            if type(entry) is not PrepareSourceInventoryEntry:
                _value_reject(
                    "source_inventory items must be "
                    "PrepareSourceInventoryEntry values"
                )
        if type(self.captures) is not tuple or not self.captures:
            _value_reject("captures must be a non-empty tuple of captured sources")
        for capture in self.captures:
            if type(capture) is not PrepareCapturedSource:
                _value_reject("captures items must be PrepareCapturedSource values")


@dataclass(frozen=True, slots=True)
class PrepareDecisionSourceArtifact:
    """One immutable derived decision-source artifact.

    The canonical compact UTF-8 bytes this slice derives from one
    authenticated capture — cutoff-safe, hindsight-free, never the raw
    capture — and their exact SHA-256, which becomes the
    ``PrepareSourceFact`` digest c2a consumes. Byte fields are
    excluded from ``repr``.
    """

    source_id: str
    content_bytes: bytes = field(repr=False)
    sha256: str

    def __post_init__(self) -> None:
        _require_source_id("source_id", self.source_id)
        if type(self.content_bytes) is not bytes or not self.content_bytes:
            _value_reject("content_bytes must be non-empty exact bytes")
        _require_hex64("sha256", self.sha256)
        if self.sha256 != _sha256_bytes(self.content_bytes):
            _value_reject("sha256 must be the digest of the decision-source bytes")


@dataclass(frozen=True, slots=True)
class PrepareBlindPacketArtifact:
    """One immutable derived role-bound blind-packet artifact.

    The canonical compact UTF-8 bytes of one judge packet — lineage,
    candidate, role, canonical cutoff, the derived decision-source
    digest, and the same allowed cutoff-filtered research payload —
    and their exact SHA-256, which becomes the ``PrepareBlindPacketFact``
    digest c2a consumes. The role is inside the packet bytes, so
    Judge A and Judge B digests stay distinct even for equal research
    content. Byte fields are excluded from ``repr``.
    """

    candidate_id: str
    role: AgentRole
    source_sha256: str
    decision_cutoff: datetime
    content_bytes: bytes = field(repr=False)
    sha256: str

    def __post_init__(self) -> None:
        _require_source_id("candidate_id", self.candidate_id)
        if type(self.role) is not AgentRole:
            _value_reject("role must be an AgentRole member")
        _require_hex64("source_sha256", self.source_sha256)
        _require_utc("decision_cutoff", self.decision_cutoff)
        if type(self.content_bytes) is not bytes or not self.content_bytes:
            _value_reject("content_bytes must be non-empty exact bytes")
        _require_hex64("sha256", self.sha256)
        if self.sha256 != _sha256_bytes(self.content_bytes):
            _value_reject("sha256 must be the digest of the blind-packet bytes")


@dataclass(frozen=True, slots=True)
class _DerivedCandidate:
    """One internally derived candidate evaluation, pre-fact.

    Carries the decided disposition, the canonical cutoff/deadline
    values that disposition allows, and the already cutoff-filtered
    derived research payload, so every derived artifact consumes one
    single derivation.
    """

    source_id: str
    captured_sha256: str
    ordinal: int
    candidate_id: str
    disposition: PrepareCandidateDisposition
    decision_cutoff: datetime | None
    deadline: datetime | None
    research_payload: dict


@dataclass(frozen=True, slots=True)
class _SceneLineage:
    """The exact durable scene identity every derived artifact binds."""

    occurrence_id: str
    parent_job_fingerprint: str
    intent_checkpoint_id: str
    intent_fingerprint: str


@dataclass(frozen=True, slots=True)
class _FactSetSeed:
    """Attribute-shaped seed for the c2a-owned fingerprint formula.

    Carries exactly the field names ``_fact_set_payload`` reads so the
    canonical fact-set fingerprint stays single-sourced in the c2a
    module; the real fact set is constructed only after its
    fingerprint is proven.
    """

    contract_version: int
    occurrence_id: str
    parent_job_fingerprint: str
    intent_checkpoint_id: str
    intent_fingerprint: str
    source_facts: tuple
    evaluated_candidate_count: int
    candidates: tuple


class _PrepareFactToken:
    """Module-private construction token for the fact-set capability."""

    __slots__ = ()


_PREPARE_FACT_TOKEN = _PrepareFactToken()


class _PrepareFactCapability:
    """Module-private capability minted only by this producer.

    Bound by object identity to the complete immutable semantics of
    exactly one original ``DailyReviewPrepareFactSet`` — every field
    and the canonical fingerprint — and to that one fact-set object,
    so a capability replayed against a second equal-semantics value or
    a reflectively mutated field carries no proof. It is immutable
    under ordinary supported Python operations: attribute assignment
    and deletion reject with fixed text. It has no public constructor,
    factory, or export; like every authority boundary here this is a
    supported-Python-API marker, not a sandbox against reflection.
    """

    __slots__ = (
        "_contract_version",
        "_occurrence_id",
        "_parent_job_fingerprint",
        "_intent_checkpoint_id",
        "_intent_fingerprint",
        "_source_facts",
        "_evaluated_candidate_count",
        "_candidates",
        "_fact_set_fingerprint",
        "_fact_set",
    )

    def __init__(
        self,
        token: _PrepareFactToken,
        *,
        contract_version: int,
        occurrence_id: str,
        parent_job_fingerprint: str,
        intent_checkpoint_id: str,
        intent_fingerprint: str,
        source_facts: tuple,
        evaluated_candidate_count: int,
        candidates: tuple,
        fact_set_fingerprint: str,
    ) -> None:
        if token is not _PREPARE_FACT_TOKEN:
            _value_reject(
                "the prepare fact-set capability is minted only by the producer"
            )
        object.__setattr__(self, "_contract_version", contract_version)
        object.__setattr__(self, "_occurrence_id", occurrence_id)
        object.__setattr__(self, "_parent_job_fingerprint", parent_job_fingerprint)
        object.__setattr__(self, "_intent_checkpoint_id", intent_checkpoint_id)
        object.__setattr__(self, "_intent_fingerprint", intent_fingerprint)
        object.__setattr__(self, "_source_facts", source_facts)
        object.__setattr__(
            self, "_evaluated_candidate_count", evaluated_candidate_count
        )
        object.__setattr__(self, "_candidates", candidates)
        object.__setattr__(self, "_fact_set_fingerprint", fact_set_fingerprint)
        object.__setattr__(self, "_fact_set", None)

    def _bind_fact_set(self, facts: DailyReviewPrepareFactSet) -> None:
        """Claim this capability for exactly one genuine fact-set object."""

        bound = self._fact_set
        if bound is None:
            object.__setattr__(self, "_fact_set", facts)
        elif bound is not facts:
            _value_reject(
                "the prepare fact-set capability is bound to exactly one "
                "genuine prepare fact set"
            )

    def _matches(self, facts: DailyReviewPrepareFactSet) -> bool:
        """Whether every fact-set field still equals the bound snapshot."""

        return (
            self._contract_version == facts.contract_version
            and self._occurrence_id == facts.occurrence_id
            and self._parent_job_fingerprint == facts.parent_job_fingerprint
            and self._intent_checkpoint_id == facts.intent_checkpoint_id
            and self._intent_fingerprint == facts.intent_fingerprint
            and self._source_facts == facts.source_facts
            and self._evaluated_candidate_count == facts.evaluated_candidate_count
            and self._candidates == facts.candidates
            and self._fact_set_fingerprint == facts.fact_set_fingerprint
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _value_reject("the prepare fact-set capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _value_reject("the prepare fact-set capability is immutable")


#: Fixed secret-safe text of the one genuine-fact-set failure the
#: module-private handoff normalizes every non-genuine outcome to.
_NOT_GENUINE_FACT_SET_TEXT = (
    "the supplied fact set is not an exact genuine prepare fact set "
    "minted by the producer over its complete bounded-input "
    "production semantics"
)

#: Fixed categories of the typed production rejection.
_NOT_REQUEST_TEXT = "production requires a ProduceDailyReviewPrepareFactsRequest"
_PREFIX_TEXT = (
    "production requires the exact one-row sequence-1 prepare intent prefix"
)
_DUPLICATE_INVENTORY_ID_TEXT = (
    "source ids must be unique within the bounded source inventory"
)
_DUPLICATE_CAPTURE_ID_TEXT = "capture ids must be unique within the request"
_DUPLICATE_EXPECTED_DIGEST_TEXT = (
    "expected capture digests must be unique within the bounded source inventory"
)
_CAPTURE_OUTSIDE_INVENTORY_TEXT = (
    "no capture may fall outside the bounded source inventory"
)
_INCOMPLETE_COVERAGE_TEXT = (
    "every inventory entry requires exactly one matching capture"
)
_DIGEST_AUTHENTICATION_TEXT = (
    "every capture must authenticate against its declared captured digest"
)
_CAPTURE_SHAPE_TEXT = (
    "a captured source must be exact UTF-8 JSON with unique keys and the "
    "exact prepare capture schema"
)
_SCENE_BINDING_TEXT = (
    "the captured envelope must bind the exact source and durable prepare scene"
)
_CANDIDATE_SHAPE_TEXT = (
    "the captured candidate must be an exact prepare capture candidate object"
)
_CANDIDATE_NAMESPACE_TEXT = (
    "candidate ids must be unique across the bounded source inventory"
)
_ORDINAL_TEXT = (
    "candidate ordinals must be exact nonnegative integers, unique, and "
    "contiguous from zero"
)
_HINDSIGHT_TEXT = (
    "a captured source must not contain hindsight or settlement keys"
)
_RESEARCH_FIELD_TEXT = (
    "research may carry only the allowed prepare research fields"
)
_READY_DEADLINE_TEXT = (
    "a ready candidate requires a valid UTC deadline at or after the "
    "decision cutoff and strictly after the durable prepare intent time"
)
_NON_FINITE_TEXT = (
    "a captured source must contain only finite JSON numeric values"
)


@dataclass(frozen=True, slots=True)
class PrepareFactProductionResult:
    """One genuine immutable deterministic production result.

    Carries the producer contract version, the one genuine minted fact
    set, the ordered derived decision-source artifacts, the ordered
    derived blind-packet artifacts (Judge A then Judge B per ready
    candidate in ordinal order, empty when no candidate is ready),
    and the canonical artifact-set fingerprint covering the inventory
    capture digests, the derived source digests, the packet digests,
    and the fact-set fingerprint. The result is deterministic and
    equal across replay; byte fields never appear in ``repr``.
    """

    producer_contract_version: int
    fact_set: DailyReviewPrepareFactSet
    decision_sources: tuple[PrepareDecisionSourceArtifact, ...]
    blind_packets: tuple[PrepareBlindPacketArtifact, ...]
    artifact_set_fingerprint: str

    def __post_init__(self) -> None:
        if (
            type(self.producer_contract_version) is not int
            or self.producer_contract_version
            != DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
        ):
            _value_reject(
                "producer_contract_version must be the exact producer "
                "contract version"
            )
        if type(self.fact_set) is not DailyReviewPrepareFactSet:
            _value_reject("fact_set must be a DailyReviewPrepareFactSet")
        if type(self.decision_sources) is not tuple or not self.decision_sources:
            _value_reject(
                "decision_sources must be a non-empty tuple of "
                "decision-source artifacts"
            )
        for artifact in self.decision_sources:
            if type(artifact) is not PrepareDecisionSourceArtifact:
                _value_reject(
                    "decision_sources items must be "
                    "PrepareDecisionSourceArtifact values"
                )
        if type(self.blind_packets) is not tuple:
            _value_reject("blind_packets must be a tuple of blind-packet artifacts")
        for packet in self.blind_packets:
            if type(packet) is not PrepareBlindPacketArtifact:
                _value_reject(
                    "blind_packets items must be PrepareBlindPacketArtifact values"
                )
        _require_hex64("artifact_set_fingerprint", self.artifact_set_fingerprint)


def produce_daily_review_prepare_facts(
    request: ProduceDailyReviewPrepareFactsRequest,
) -> PrepareFactProductionResult:
    """The sole public deterministic fact-production operation.

    Accepts only the exact request class and performs the one bounded
    pure flow of the frozen ADR: exact request validation; the exact
    one-row sequence-1 PREPARE INTENT prefix requirement; unique
    inventory ids, unique expected digests, exact one-capture
    coverage, and full digest authentication over the bounded
    inventory; strict UTF-8/JSON/unique-key capture decoding; the
    non-recursive hindsight/settlement leakage fence; exact envelope
    schema, scene, and candidate shape validation with unique
    contiguous ordinals in ordinal order; the deterministic
    disposition kernel with cutoff-filtered evidence retention;
    canonical derived decision-source and Judge A/B blind-packet
    bytes; and one genuine content-addressed fact set minted through
    the module-private capability. Deterministic and total: identical
    exact inputs produce equal results and byte-identical derived
    artifacts across repeated calls and a fresh interpreter. There is
    no cache, retry, loop beyond the bounded tuple assembly, clock
    read, write, or side effect. Depth-hostile captures that decode
    but overflow the deterministic derivation normalize to the one
    typed fixed-secret-safe rejection; no raw interpreter error
    escapes this boundary.
    """

    if type(request) is not ProduceDailyReviewPrepareFactsRequest:
        _production_reject(_NOT_REQUEST_TEXT)
    try:
        return _produce_daily_review_prepare_facts(request)
    except RecursionError:
        _production_reject(_CAPTURE_SHAPE_TEXT)


def _produce_daily_review_prepare_facts(
    request: ProduceDailyReviewPrepareFactsRequest,
) -> PrepareFactProductionResult:
    """The bounded pure production flow behind the public operation."""

    occurrence = request.occurrence
    intent = _require_prepare_intent_prefix(occurrence)
    lineage = _SceneLineage(
        occurrence_id=occurrence.occurrence_id,
        parent_job_fingerprint=occurrence.parent_job_fingerprint,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
    )
    authenticated = _authenticate_bounded_inventory(request)
    parsed = tuple(
        _parse_capture(source_id, captured_sha256, content, occurrence, intent)
        for source_id, captured_sha256, content in authenticated
    )
    derived = _derive_candidates(parsed, intent.occurred_at)
    derived_by_source = {candidate.source_id: candidate for candidate in derived}
    decision_sources = tuple(
        _derive_decision_source(
            source_id,
            captured_sha256,
            candidate,
            derived_by_source.get(source_id),
            lineage,
        )
        for source_id, captured_sha256, candidate in parsed
    )
    source_digest_by_id = {
        artifact.source_id: artifact.sha256 for artifact in decision_sources
    }
    blind_packets = tuple(
        packet
        for candidate in derived
        if candidate.disposition is PrepareCandidateDisposition.READY
        for packet in _derive_blind_packets(
            candidate, source_digest_by_id[candidate.source_id], lineage
        )
    )
    fact_set = _mint_genuine_fact_set(
        occurrence=occurrence,
        intent=intent,
        decision_sources=decision_sources,
        derived=derived,
        source_digest_by_id=source_digest_by_id,
        blind_packets=blind_packets,
    )
    return PrepareFactProductionResult(
        producer_contract_version=DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
        fact_set=fact_set,
        decision_sources=decision_sources,
        blind_packets=blind_packets,
        artifact_set_fingerprint=_sha256_hex(
            _canonical_json(
                {
                    "$schema": _ARTIFACT_SET_FINGERPRINT_SCHEMA,
                    "producer_contract_version": (
                        DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                    ),
                    "captures": [
                        [source_id, captured_sha256]
                        for source_id, captured_sha256, _ in authenticated
                    ],
                    "decision_sources": [
                        [artifact.source_id, artifact.sha256]
                        for artifact in decision_sources
                    ],
                    "blind_packets": [
                        [packet.candidate_id, packet.role.value, packet.sha256]
                        for packet in blind_packets
                    ],
                    "fact_set_fingerprint": fact_set.fact_set_fingerprint,
                }
            )
        ),
    )


def _validate_genuine_prepare_fact_set(
    facts: DailyReviewPrepareFactSet,
) -> None:
    """Module-private genuine-fact-set validation handoff (c3a to c2a).

    The minimum private handoff the c2a assembler consumes at the
    start of its public operation, before occurrence fences, routing,
    or result minting. It requires the exact fact-set class — never a
    subclass, tuple, mapping, or duck type — the exact private
    capability class minted only by this producer for exactly those
    semantics, identity with the one fact-set object the capability
    was bound to, every field and fingerprint rechecked against the
    capability snapshot, and the fact-set class's own complete
    structural re-proof over the supplied value's current fields.
    Every validation failure — including a reflectively mutated field
    — is normalized to the one typed fixed-secret-safe assembly
    rejection with suppressed cause and context, so no source message,
    value, digest, id, or token can leak.
    """

    if type(facts) is not DailyReviewPrepareFactSet:
        _assembly_reject(_NOT_GENUINE_FACT_SET_TEXT)
    capability = facts._capability
    if type(capability) is not _PrepareFactCapability:
        _assembly_reject(_NOT_GENUINE_FACT_SET_TEXT)
    try:
        # The single source of truth for every structural fact-set
        # invariant, re-run over the current field values of the
        # already constructed instance.
        DailyReviewPrepareFactSet.__post_init__(facts)
    except Exception:
        _assembly_reject(_NOT_GENUINE_FACT_SET_TEXT)
    if capability._fact_set is not facts or not capability._matches(facts):
        _assembly_reject(_NOT_GENUINE_FACT_SET_TEXT)


def _require_prepare_intent_prefix(occurrence: DailyReviewSidecarOccurrence):
    """Require the exact sole sequence-1 PREPARE INTENT prefix.

    The parent, occurrence, checkpoint, and intent fingerprints are
    injected durable facts this boundary never reads or advances; any
    other prefix fails closed before any capture is parsed.
    """

    checkpoints = occurrence.checkpoints
    if len(checkpoints) != 1:
        _production_reject(_PREFIX_TEXT)
    intent = checkpoints[0]
    if (
        intent.sequence != 1
        or intent.phase is not SidecarPhase.PREPARE
        or intent.kind is not SidecarCheckpointKind.INTENT
    ):
        _production_reject(_PREFIX_TEXT)
    return intent


def _authenticate_bounded_inventory(request) -> tuple:
    """Authenticate the bounded inventory and merge it in sorted order.

    Requires unique inventory source ids, unique expected capture
    digests, exactly one capture for every inventory entry, no capture
    absent from the inventory, and ``sha256(content_bytes)`` equal to
    every declared digest. Order is non-semantic: the result is
    sorted by ``source_id``.
    """

    expected: dict[str, str] = {}
    declared_digests: set[str] = set()
    for entry in request.source_inventory:
        if entry.source_id in expected:
            _production_reject(_DUPLICATE_INVENTORY_ID_TEXT)
        if entry.captured_sha256 in declared_digests:
            _production_reject(_DUPLICATE_EXPECTED_DIGEST_TEXT)
        expected[entry.source_id] = entry.captured_sha256
        declared_digests.add(entry.captured_sha256)
    supplied: dict[str, PrepareCapturedSource] = {}
    for capture in request.captures:
        if capture.source_id in supplied:
            _production_reject(_DUPLICATE_CAPTURE_ID_TEXT)
        if capture.source_id not in expected:
            _production_reject(_CAPTURE_OUTSIDE_INVENTORY_TEXT)
        supplied[capture.source_id] = capture
    if set(supplied) != set(expected):
        _production_reject(_INCOMPLETE_COVERAGE_TEXT)
    authenticated = []
    for source_id in sorted(expected):
        capture = supplied[source_id]
        if _sha256_bytes(capture.content_bytes) != expected[source_id]:
            _production_reject(_DIGEST_AUTHENTICATION_TEXT)
        authenticated.append(
            (source_id, expected[source_id], capture.content_bytes)
        )
    return tuple(authenticated)


def _parse_capture(
    source_id: str,
    captured_sha256: str,
    content: bytes,
    occurrence: DailyReviewSidecarOccurrence,
    intent,
) -> tuple[str, str, object]:
    """Decode, fence, and scene-bind exactly one captured envelope.

    Returns the ``(source_id, captured_sha256, candidate)`` triple of
    one authenticated capture, where ``candidate`` is ``None`` or the
    exact parsed candidate object.
    """

    document = _decode_capture_document(content)
    _require_no_forbidden_keys(document)
    if (
        set(document) != _CAPTURE_ENVELOPE_KEYS
        or document["$schema"] != DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA
        or type(document["source_id"]) is not str
    ):
        _production_reject(_CAPTURE_SHAPE_TEXT)
    if (
        document["source_id"] != source_id
        or document["occurrence_id"] != occurrence.occurrence_id
        or document["parent_job_fingerprint"] != occurrence.parent_job_fingerprint
        or document["intent_checkpoint_id"] != intent.checkpoint_id
        or document["intent_fingerprint"] != intent.semantic_fingerprint
    ):
        _production_reject(_SCENE_BINDING_TEXT)
    candidate = document["candidate"]
    if candidate is not None:
        _require_candidate_shape(candidate)
    return source_id, captured_sha256, candidate


def _decode_capture_document(content: bytes) -> dict:
    """Decode exact UTF-8 strict JSON with duplicate keys rejected.

    Strict JSON only: the non-standard ``NaN``/``Infinity`` constants
    and every decimal literal that overflows a finite float (such as
    ``1e999``) reject, so no derived canonical artifact can ever
    carry a non-standard or non-finite numeric token. Every bounded
    decode failure of hostile bytes — non-JSON text, duplicate keys,
    depth-hostile nesting, oversized numeric literals — normalizes to
    the one typed fixed-secret-safe rejection; no raw
    ``RecursionError`` or ``ValueError`` escapes the decode.
    """

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        _production_reject(_CAPTURE_SHAPE_TEXT)

    def _unique_object(pairs):
        document = {}
        for key, value in pairs:
            if key in document:
                _production_reject(_CAPTURE_SHAPE_TEXT)
            document[key] = value
        return document

    def _reject_non_finite(token: str) -> NoReturn:
        _production_reject(_NON_FINITE_TEXT)

    def _finite_float(token: str) -> float:
        value = float(token)
        if not math.isfinite(value):
            _production_reject(_NON_FINITE_TEXT)
        return value

    try:
        document = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_non_finite,
            parse_float=_finite_float,
        )
    except SidecarPrepareFactProductionRejection:
        # Hook rejections are already the typed fixed-text outcome.
        raise
    except Exception:
        # Hostile bytes (depth, oversized literals, any other bounded
        # decode failure) never leak a raw interpreter error.
        _production_reject(_CAPTURE_SHAPE_TEXT)
    if type(document) is not dict:
        _production_reject(_CAPTURE_SHAPE_TEXT)
    return document


def _require_no_forbidden_keys(document: object) -> None:
    """The structural hindsight/settlement leakage fence.

    Rejects the frozen hindsight and settlement key names anywhere in
    the captured JSON — including nested values — before any
    derivation, so a capture containing hindsight never becomes safe
    merely because a later serializer could omit it. The traversal is
    an explicit worklist, never recursion, so depth-hostile captures
    can never surface an interpreter recursion error from this fence.
    """

    # Iterating a list while appending to it also walks the appended
    # items: one explicit worklist bounded by the decoded document.
    worklist = [document]
    for node in worklist:
        if type(node) is dict:
            for key, value in node.items():
                if key in _FORBIDDEN_CAPTURE_KEYS:
                    _production_reject(_HINDSIGHT_TEXT)
                worklist.append(value)
        elif type(node) is list:
            worklist.extend(node)


def _require_candidate_shape(candidate: object) -> None:
    """Require one exact envelope candidate object shape.

    Exact key set, exact nonnegative integer ordinal (never a
    boolean), bounded candidate id, exact boolean terminal
    suppression flag, null-or-string cutoff and deadline, and an
    exact research object carrying only allowed fields.
    """

    if type(candidate) is not dict or set(candidate) != _CAPTURE_CANDIDATE_KEYS:
        _production_reject(_CANDIDATE_SHAPE_TEXT)
    if type(candidate["ordinal"]) is not int or candidate["ordinal"] < 0:
        _production_reject(_ORDINAL_TEXT)
    _require_candidate_id_value(candidate["candidate_id"])
    if type(candidate["terminally_suppressed"]) is not bool:
        _production_reject(_CANDIDATE_SHAPE_TEXT)
    if type(candidate["decision_cutoff"]) not in (type(None), str):
        _production_reject(_CANDIDATE_SHAPE_TEXT)
    if type(candidate["deadline"]) not in (type(None), str):
        _production_reject(_CANDIDATE_SHAPE_TEXT)
    if type(candidate["research"]) is not dict:
        _production_reject(_CANDIDATE_SHAPE_TEXT)
    if not _ALLOWED_RESEARCH_KEYS.issuperset(candidate["research"]):
        _production_reject(_RESEARCH_FIELD_TEXT)


def _derive_candidates(parsed: tuple, intent_time: datetime) -> tuple:
    """Evaluate every candidate-bearing capture through the kernel.

    Orders candidates by ordinal — independent of capture order — and
    requires unique candidate ids and the contiguous ordinals
    ``0..n-1`` before any disposition is decided.
    """

    bearing = [entry for entry in parsed if entry[2] is not None]
    bearing.sort(key=lambda entry: entry[2]["ordinal"])
    seen_ids: set[str] = set()
    for position, (_, _, candidate) in enumerate(bearing):
        if candidate["ordinal"] != position:
            _production_reject(_ORDINAL_TEXT)
        if candidate["candidate_id"] in seen_ids:
            _production_reject(_CANDIDATE_NAMESPACE_TEXT)
        seen_ids.add(candidate["candidate_id"])
    return tuple(
        _derive_one(source_id, captured_sha256, candidate, intent_time)
        for source_id, captured_sha256, candidate in bearing
    )


def _derive_one(
    source_id: str, captured_sha256: str, candidate: dict, intent_time: datetime
) -> _DerivedCandidate:
    """The fixed disposition kernel of exactly one candidate.

    The reviewed V2 order: explicit terminal suppression, missing
    cutoff, invalid cutoff, missing/empty raw evidence, non-empty raw
    evidence with zero retained pre-cutoff items, then ready. No
    confidence, ranking, market-consistency, strategy, calibration,
    or risk policy is decided here.
    """

    ordinal = candidate["ordinal"]
    candidate_id = candidate["candidate_id"]
    research = candidate["research"]
    if candidate["terminally_suppressed"]:
        if candidate["decision_cutoff"] is not None or candidate["deadline"] is not (
            None
        ):
            _production_reject(_CANDIDATE_SHAPE_TEXT)
        return _DerivedCandidate(
            source_id=source_id,
            captured_sha256=captured_sha256,
            ordinal=ordinal,
            candidate_id=candidate_id,
            disposition=PrepareCandidateDisposition.TERMINALLY_SUPPRESSED,
            decision_cutoff=None,
            deadline=None,
            research_payload=_derived_research_payload(research, None),
        )
    cutoff_text = candidate["decision_cutoff"]
    if cutoff_text is None or not cutoff_text.strip():
        return _derived(
            source_id,
            captured_sha256,
            ordinal,
            candidate_id,
            PrepareCandidateDisposition.UNJUDGEABLE_MISSING_CUTOFF,
            cutoff=None,
            research=research,
        )
    cutoff = _parse_utc_instant(cutoff_text)
    if cutoff is None:
        return _derived(
            source_id,
            captured_sha256,
            ordinal,
            candidate_id,
            PrepareCandidateDisposition.UNJUDGEABLE_INVALID_CUTOFF,
            cutoff=None,
            research=research,
        )
    payload = _derived_research_payload(research, cutoff)
    raw_evidence = research.get("evidence")
    if type(raw_evidence) is not list or not raw_evidence:
        return _DerivedCandidate(
            source_id=source_id,
            captured_sha256=captured_sha256,
            ordinal=ordinal,
            candidate_id=candidate_id,
            disposition=PrepareCandidateDisposition.UNJUDGEABLE_NO_EVIDENCE,
            decision_cutoff=cutoff,
            deadline=None,
            research_payload=payload,
        )
    if not payload["evidence"]:
        return _DerivedCandidate(
            source_id=source_id,
            captured_sha256=captured_sha256,
            ordinal=ordinal,
            candidate_id=candidate_id,
            disposition=(
                PrepareCandidateDisposition.UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE
            ),
            decision_cutoff=cutoff,
            deadline=None,
            research_payload=payload,
        )
    deadline = _require_ready_deadline(candidate, cutoff, intent_time)
    return _DerivedCandidate(
        source_id=source_id,
        captured_sha256=captured_sha256,
        ordinal=ordinal,
        candidate_id=candidate_id,
        disposition=PrepareCandidateDisposition.READY,
        decision_cutoff=cutoff,
        deadline=deadline,
        research_payload=payload,
    )


def _derived(
    source_id: str,
    captured_sha256: str,
    ordinal: int,
    candidate_id: str,
    disposition: PrepareCandidateDisposition,
    *,
    cutoff: datetime | None,
    research: dict,
) -> _DerivedCandidate:
    """One non-suppressed cutoff disposition with no deadline."""

    return _DerivedCandidate(
        source_id=source_id,
        captured_sha256=captured_sha256,
        ordinal=ordinal,
        candidate_id=candidate_id,
        disposition=disposition,
        decision_cutoff=cutoff,
        deadline=None,
        research_payload=_derived_research_payload(research, cutoff),
    )


def _require_ready_deadline(
    candidate: dict, cutoff: datetime, intent_time: datetime
) -> datetime:
    """Require the one valid ready deadline.

    Parsed only for a candidate that would otherwise be ready: a
    valid aware UTC instant, at or after the decision cutoff, and
    strictly after the durable prepare intent time. An absent or
    malformed ready deadline is the one typed production rejection —
    never a new disposition invented by this slice.
    """

    deadline = _parse_utc_instant(candidate["deadline"])
    if deadline is None or deadline < cutoff or deadline <= intent_time:
        _production_reject(_READY_DEADLINE_TEXT)
    return deadline


def _derived_research_payload(research: dict, cutoff: datetime | None) -> dict:
    """The allowed cutoff-filtered research payload of one candidate.

    Only the allowed research fields pass through, evidence is always
    present, and an item is retained only when it is an object
    carrying only the five frozen evidence keys with a valid aware
    UTC ``published_at`` at or before the decision cutoff. Missing,
    malformed, date-only, naive, non-UTC, and post-cutoff items are
    excluded; equality at the cutoff is retained; the original order
    is preserved and each retained item receives the deterministic
    V2 id ``evidence-{original_index}-{source_slug}``. Without a
    valid cutoff nothing is provably pre-cutoff, so no evidence is
    retained.
    """

    payload = {key: value for key, value in research.items() if key != "evidence"}
    payload["evidence"] = (
        [] if cutoff is None else _retained_evidence(research, cutoff)
    )
    return payload


def _retained_evidence(research: dict, cutoff: datetime) -> list:
    """The retained pre-cutoff evidence items in original order."""

    raw_evidence = research.get("evidence")
    items = raw_evidence if type(raw_evidence) is list else []
    retained = []
    for index, item in enumerate(items):
        if type(item) is not dict:
            continue
        if not _EVIDENCE_ITEM_KEYS.issuperset(item):
            continue
        published = item.get("published_at")
        if type(published) is not str:
            continue
        moment = _parse_utc_instant(published)
        if moment is None or moment > cutoff:
            continue
        retained.append(_retained_evidence_item(item, index))
    return retained


def _retained_evidence_item(item: dict, index: int) -> dict:
    """One retained item: the five allowed keys plus the stable id."""

    source_name = str(item.get("source_name", "unknown"))
    slug = _SLUG_PATTERN.sub("-", source_name.lower()).strip("-") or "unknown"
    retained = {"evidence_id": f"evidence-{index}-{slug}"}
    for key in ("claim", "source_url", "source_name", "published_at", "supports"):
        if key in item:
            retained[key] = item[key]
    return retained


def _derive_decision_source(
    source_id: str,
    captured_sha256: str,
    candidate: object,
    derived: _DerivedCandidate | None,
    lineage: _SceneLineage,
) -> PrepareDecisionSourceArtifact:
    """Mint the canonical decision-source artifact of one source.

    For null-candidate sources the artifact is the explicit
    zero-candidate source fact; candidate-bearing sources carry the
    ordinal/id, the explicit disposition, only the canonical
    cutoff/deadline values that disposition allows, and the already
    derived cutoff-filtered research payload. Raw captured bytes
    never enter the artifact.
    """

    if derived is None:
        candidate_entry = None
        disposition = None
        cutoff_text = None
        deadline_text = None
        research_payload: dict = {}
    else:
        candidate_entry = {
            "ordinal": derived.ordinal,
            "candidate_id": derived.candidate_id,
        }
        disposition = derived.disposition.value
        cutoff_text = (
            None
            if derived.decision_cutoff is None
            else derived.decision_cutoff.isoformat()
        )
        deadline_text = (
            None if derived.deadline is None else derived.deadline.isoformat()
        )
        research_payload = derived.research_payload
    content = _canonical_json(
        {
            "$schema": _DECISION_SOURCE_SCHEMA,
            "producer_contract_version": (
                DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
            ),
            "occurrence_id": lineage.occurrence_id,
            "parent_job_fingerprint": lineage.parent_job_fingerprint,
            "intent_checkpoint_id": lineage.intent_checkpoint_id,
            "intent_fingerprint": lineage.intent_fingerprint,
            "source_id": source_id,
            "captured_sha256": captured_sha256,
            "candidate": candidate_entry,
            "disposition": disposition,
            "decision_cutoff": cutoff_text,
            "deadline": deadline_text,
            "research": research_payload,
        }
    ).encode("utf-8")
    return PrepareDecisionSourceArtifact(
        source_id=source_id,
        content_bytes=content,
        sha256=_sha256_bytes(content),
    )


def _derive_blind_packets(
    derived: _DerivedCandidate, source_sha256: str, lineage: _SceneLineage
) -> tuple[PrepareBlindPacketArtifact, PrepareBlindPacketArtifact]:
    """Mint exactly two canonical blind packets in Judge A/B order.

    The role is inside the packet bytes, so the two digests stay
    distinct even when the research payload is equal.
    """

    packets = []
    for role in (AgentRole.DAILY_REVIEW_JUDGE_A, AgentRole.DAILY_REVIEW_JUDGE_B):
        content = _canonical_json(
            {
                "$schema": _BLIND_PACKET_SCHEMA,
                "producer_contract_version": (
                    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                ),
                "occurrence_id": lineage.occurrence_id,
                "parent_job_fingerprint": lineage.parent_job_fingerprint,
                "intent_checkpoint_id": lineage.intent_checkpoint_id,
                "intent_fingerprint": lineage.intent_fingerprint,
                "candidate": {
                    "ordinal": derived.ordinal,
                    "candidate_id": derived.candidate_id,
                },
                "role": role.value,
                "decision_cutoff": derived.decision_cutoff.isoformat(),
                "source_sha256": source_sha256,
                "research": derived.research_payload,
            }
        ).encode("utf-8")
        packets.append(
            PrepareBlindPacketArtifact(
                candidate_id=derived.candidate_id,
                role=role,
                source_sha256=source_sha256,
                decision_cutoff=derived.decision_cutoff,
                content_bytes=content,
                sha256=_sha256_bytes(content),
            )
        )
    return (packets[0], packets[1])


def _mint_genuine_fact_set(
    *,
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    decision_sources: tuple,
    derived: tuple,
    source_digest_by_id: dict,
    blind_packets: tuple,
) -> DailyReviewPrepareFactSet:
    """Mint the one genuine content-addressed fact set.

    Builds the c2a fact values over the derived digests, proves the
    canonical fact-set fingerprint through the c2a-owned formula
    before construction, and binds the module-private capability to
    exactly this one fact-set object.
    """

    source_facts = tuple(
        PrepareSourceFact(
            source_id=artifact.source_id, source_sha256=artifact.sha256
        )
        for artifact in decision_sources
    )
    packet_digests = {
        (packet.candidate_id, packet.role): packet.sha256
        for packet in blind_packets
    }
    candidates = []
    for candidate in derived:
        source_sha256 = source_digest_by_id[candidate.source_id]
        if candidate.disposition is PrepareCandidateDisposition.READY:
            blind_packet_facts = (
                PrepareBlindPacketFact(
                    role=AgentRole.DAILY_REVIEW_JUDGE_A,
                    packet_sha256=packet_digests[
                        (candidate.candidate_id, AgentRole.DAILY_REVIEW_JUDGE_A)
                    ],
                    decision_cutoff=candidate.decision_cutoff,
                    source_sha256=source_sha256,
                ),
                PrepareBlindPacketFact(
                    role=AgentRole.DAILY_REVIEW_JUDGE_B,
                    packet_sha256=packet_digests[
                        (candidate.candidate_id, AgentRole.DAILY_REVIEW_JUDGE_B)
                    ],
                    decision_cutoff=candidate.decision_cutoff,
                    source_sha256=source_sha256,
                ),
            )
        else:
            blind_packet_facts = ()
        candidates.append(
            PrepareCandidateFact(
                ordinal=candidate.ordinal,
                candidate_id=candidate.candidate_id,
                source_sha256=source_sha256,
                disposition=candidate.disposition,
                decision_cutoff=candidate.decision_cutoff,
                deadline=candidate.deadline,
                blind_packets=blind_packet_facts,
            )
        )
    candidate_tuple = tuple(candidates)
    seed = _FactSetSeed(
        contract_version=DAILY_REVIEW_PREPARE_FACT_SET_VERSION,
        occurrence_id=occurrence.occurrence_id,
        parent_job_fingerprint=occurrence.parent_job_fingerprint,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
        source_facts=source_facts,
        evaluated_candidate_count=len(candidate_tuple),
        candidates=candidate_tuple,
    )
    fingerprint = _sha256_hex(_canonical_json(_fact_set_payload(seed)))
    capability = _PrepareFactCapability(
        _PREPARE_FACT_TOKEN,
        contract_version=seed.contract_version,
        occurrence_id=seed.occurrence_id,
        parent_job_fingerprint=seed.parent_job_fingerprint,
        intent_checkpoint_id=seed.intent_checkpoint_id,
        intent_fingerprint=seed.intent_fingerprint,
        source_facts=seed.source_facts,
        evaluated_candidate_count=seed.evaluated_candidate_count,
        candidates=seed.candidates,
        fact_set_fingerprint=fingerprint,
    )
    fact_set = DailyReviewPrepareFactSet(
        contract_version=seed.contract_version,
        occurrence_id=seed.occurrence_id,
        parent_job_fingerprint=seed.parent_job_fingerprint,
        intent_checkpoint_id=seed.intent_checkpoint_id,
        intent_fingerprint=seed.intent_fingerprint,
        source_facts=seed.source_facts,
        evaluated_candidate_count=seed.evaluated_candidate_count,
        candidates=seed.candidates,
        fact_set_fingerprint=fingerprint,
        _capability=capability,
    )
    capability._bind_fact_set(fact_set)
    return fact_set


def _parse_utc_instant(text: str) -> datetime | None:
    """Parse exactly one ISO-8601 timezone-aware UTC instant text.

    A terminal ``Z`` or the exact ``+00:00`` suffix are the only two
    accepted UTC designations, canonicalized to the repository's UTC
    form; malformed, date-only, naive, and non-UTC text is invalid,
    and so is every alternative zero-offset spelling — ``+00``,
    ``+0000``, ``-00:00``, ``+00:00:00``. Returns ``None`` for every
    invalid form — callers own the typed outcome.
    """

    if type(text) is not str or not text.strip():
        return None
    candidate = text.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    elif not candidate.endswith("+00:00"):
        return None
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        return None
    return moment


def _production_reject(message: str) -> NoReturn:
    """Raise the one typed fixed-secret-safe production rejection."""

    raise SidecarPrepareFactProductionRejection(message) from None


def _assembly_reject(message: str) -> NoReturn:
    """Raise the c2a typed rejection for one non-genuine fact set."""

    raise SidecarPrepareAssemblyRejection(message) from None


def _value_reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe structural value rejection."""

    raise ValueError(message) from None


def _require_source_id(name: str, value: str) -> None:
    """The trimmed bounded canonical identity rule of source ids."""

    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        _value_reject(f"{name} must be bounded non-empty text")


def _require_candidate_id_value(value: str) -> None:
    """The trimmed bounded identity rule of envelope candidate ids."""

    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        _production_reject(_CANDIDATE_SHAPE_TEXT)


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _value_reject(f"{name} must be a UTC-aware datetime")


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _value_reject(f"{name} must be a lowercase SHA-256 hex digest")
