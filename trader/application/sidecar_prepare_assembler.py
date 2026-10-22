"""V3-04V3c2a deterministic daily-review sidecar PREPARE assembler.

This module owns exactly one new application authority boundary (the
Codex-approved contract
``docs/architecture/2026-09-30-v3-04v3c2a-deterministic-prepare-assembler-plan.md``
is authoritative; this docstring maps it to code): one pure
deterministic assembler accepts one exact V3-04V1 occurrence whose
durable chain ends at the sequence-1 PREPARE INTENT, one closed-version
strict content-addressed prepare fact set, and the current
ownership/time inputs, and mints one genuine assembly result carrying
the exact V3-04V3c1 manifest, the exact C1 acceptance command, and the
canonical in-memory work-plan bytes. It consumes the V3-04V2a central
route factory for the two fixed Judge A/B roles and performs no
persistence and no external effect: it never calls
``accept_prepare_manifest``, opens no store, appends no checkpoint,
executes no phase, invokes no Agent backend/transport, reads no clock,
file, environment, or network, and grants no proof, completion, SPAWN,
fairness, capacity, delivery, or production authority (V2 stays
production until V3-10).

The closed input contract is exactly the frozen versions
``DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION = 1``,
``DAILY_REVIEW_PREPARE_FACT_SET_VERSION = 1``, and
``DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION = 1``. The strict facts are
frozen/slotted/hashable, exact-class, and non-coercing: exact built-in
``str``/``int``/``tuple``/``bytes`` and exact zero-UTC ``datetime``
values only — ``bool``, subclasses, lists, mappings, duck types,
naive/non-UTC datetimes, uppercase/short digests, blank/unbounded
identifiers, and unknown versions or enum members reject with fixed
secret-safe text and suppressed value-bearing exception chains. A
``PrepareSourceFact`` is a bounded canonical source identity plus its
complete content digest — never a path. A ``PrepareBlindPacketFact``
carries only role, packet digest, decision cutoff, and the exact
source binding it was derived from; there is deliberately no field
through which final score, realized PnL, closing price, post-cutoff
evidence, another judge output, rationale, transcript, prompt, raw
packet bytes, ``AgentResult``, ``GatewayOutcome``, or arbitrary
text/bytes can enter. A ``PrepareCandidateFact`` is the typed
production disposition family — ``ready``, ``terminally_suppressed``,
and the four distinct ``unjudgeable`` dispositions — with the ordinal,
candidate identity, source binding, cutoff/deadline, and the exact
packet tuple. The
:class:`DailyReviewPrepareFactSet` is the complete already-validated
discovery result for exactly one durable scene, never a partial page
and never rebindable: it names its exact occurrence id, immutable
parent-job fingerprint, and sequence-1 PREPARE INTENT checkpoint id
and fingerprint, the assembler requires all four to equal the exact
durable occurrence and intent supplied (facts produced for another
occurrence, parent, or intent reject with one typed fixed-secret-safe
``SidecarPrepareAssemblyRejection`` and are never rebound), the
declared count equals the
tuple length, ordinals are the contiguous tuple order ``0..N-1``,
candidate ids and source digests are unique, every candidate digest
names exactly one source fact, one source id never names two digests
and one digest is never aliased by two ids, a ``ready`` candidate
requires an exact cutoff, an exact deadline, and exactly two packets
in the fixed Judge A then Judge B order binding the candidate digest
and exact cutoff with distinct packet digests, packet digests are
unique across the entire fact set (the C1 manifest's global
blind-packet namespace — equal packets are duplicate work), every
non-ready disposition carries no deadline and an empty packet tuple,
and the
domain-separated canonical ``fact_set_fingerprint`` covers the
version, the exact occurrence/parent/intent bindings, ordered
sources, declared count, and every ordered candidate
field — construction recomputes and re-proves it, so a forged
fingerprint cannot exist and the assembler independently re-proves it
again. There is no ``complete``/``success`` boolean, dict, filesystem
path, free-text reason, plan JSON, prompt text, or caller success
assertion anywhere in the public input.

The one public operation :func:`assemble_sidecar_prepare_manifest`
performs the bounded pure flow of the frozen ADR: strict request and
occurrence validation; the V3-04V3c3a exact genuine producer fact-set
requirement (the producer's module-private validator rejects directly
constructed, cloned, replaced, or reflectively mutated fact sets
before any fence, route, or result); the exact sole sequence-1
PREPARE INTENT prefix
requirement; the V3-04V3a projection requirement that the prefix-1
PREPARE reconciliation cell sits under current parent ``RUNNING``
ownership; the deterministic fail-fast attempt/token and
scheduled/intent/lease/deadline time fences (never a replacement for
the C1 transaction, which remains the later authoritative recheck);
the fact set's exact occurrence/parent/sequence-1 INTENT binding
requirement — facts produced for another occurrence, parent, or
intent reject and are never rebound; the fact-set fingerprint
re-proof; module-derived ordered C1 input
refs; per ready candidate exactly two inert routed tasks through the
public V2a factory under module-private frozen approved Judge A/B
route identities — never a caller route, "latest" selection, or
specialist fallback; the canonical work-plan bytes and digest; the
exact C1 manifest through the single-sourced C1 builder; and the exact
C1 acceptance command. The result is a strict private-capability
value: :class:`SidecarPrepareAssemblyResult` proves its exact bytes,
digest, fact-set fingerprint, manifest, and command against a
module-private capability minted only by this assembler for exactly
those semantics and exactly that one result object, so direct
construction, a lookalike manifest/command pair, a mismatched
capability, or a replayed genuine capability cannot masquerade. Claim
tokens are
excluded from ``repr`` and never appear in any payload, digest, or
error text. This module imports only the standard library, public
pure ``trader.jobs`` sidecar/C1 values and projector, and public pure
``trader.agents`` contracts/routing factory; no persistence, SQLite,
gateway/backend/transport, V2 script, filesystem, environment,
runtime, scheduler, strategy, risk, CLI, or Web module is imported.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from hashlib import sha256
from typing import NoReturn

from trader.agents import (
    AgentRole,
    AgentRouteIdentity,
    AgentRouteSelection,
    AgentTaskBusinessInputs,
    ArtifactRef,
    route_agent_task,
)
from trader.jobs import (
    DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION,
    SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA,
    AcceptSidecarPrepareManifestCommand,
    DailyReviewSidecarOccurrence,
    DailyReviewSidecarPrepareManifest,
    JobStatus,
    SidecarCheckpointKind,
    SidecarCheckpointProgress,
    SidecarOperationalPrerequisite,
    SidecarPhase,
    SidecarPrepareBlindPacketRef,
    SidecarPrepareInputRef,
    SidecarPrepareOutputExpectation,
    SidecarPrepareRouteRef,
    SidecarPrepareTask,
    SidecarPrepareTaskBindingEvidence,
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskInputRef,
    SidecarPrepareWorkItem,
    SidecarPrepareWorkPlanRef,
    build_daily_review_sidecar_prepare_manifest,
    build_sidecar_prepare_task_binding_evidence,
    derive_sidecar_prepare_blind_packet_id,
    derive_sidecar_prepare_route_id,
    derive_sidecar_prepare_work_plan_id,
    project_daily_review_sidecar_continuation,
    sidecar_prepare_task_spec_sha256,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH

#: The one closed assembler contract version this module defines.
DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION = 1

#: The one closed prepare fact-set version this module consumes.
DAILY_REVIEW_PREPARE_FACT_SET_VERSION = 1

#: The one closed canonical work-plan version this module renders.
DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION = 1

#: Domain-separation tag of the canonical fact-set fingerprint payload.
SIDECAR_PREPARE_FACT_SET_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.prepare-fact-set.fingerprint.v1"
)

#: Domain-separation tag of the canonical task-spec digest payload.
#: Single-sourced in ``trader.jobs`` since V3-04V3d4c5b; this binding
#: keeps the historical module-local name stable and the digest rule
#: byte-identical to the pre-d4c5b assembler output.
SIDECAR_PREPARE_TASK_SPEC_SCHEMA = SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA

#: Domain-separation tag of the canonical work-item semantic payload.
SIDECAR_PREPARE_WORK_ITEM_SEMANTIC_SCHEMA = (
    "v3.daily-review-sidecar.prepare-work-item.semantic.v1"
)

#: Domain-separation tag of the canonical work-plan payload.
SIDECAR_PREPARE_WORK_PLAN_PAYLOAD_SCHEMA = (
    "v3.daily-review-sidecar.prepare-work-plan.payload.v1"
)

#: Domain-separation tag of the derived source input id.
SIDECAR_PREPARE_SOURCE_INPUT_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-source.input-id.v1"
)

#: Domain-separation tag of the derived source artifact ref.
SIDECAR_PREPARE_SOURCE_REF_SCHEMA = "v3.daily-review-sidecar.prepare-source.ref.v1"

#: Domain-separation tag of the derived blind-packet artifact ref.
SIDECAR_PREPARE_PACKET_REF_SCHEMA = "v3.daily-review-sidecar.prepare-packet.ref.v1"

#: Domain-separation tag of the derived task id.
SIDECAR_PREPARE_TASK_ID_SCHEMA = "v3.daily-review-sidecar.prepare-task.task-id.v1"

#: Domain-separation tag of the derived task subject identity.
SIDECAR_PREPARE_SUBJECT_ID_SCHEMA = "v3.daily-review-sidecar.prepare-task.subject-id.v1"

#: Domain-separation tag of the derived task invocation id.
SIDECAR_PREPARE_INVOCATION_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-task.invocation-id.v1"
)

#: Domain-separation tag of the derived output id.
SIDECAR_PREPARE_OUTPUT_ID_SCHEMA = "v3.daily-review-sidecar.prepare-output.output-id.v1"

#: Domain-separation tag of the derived work-item id.
SIDECAR_PREPARE_WORK_ITEM_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-work-item.work-item-id.v1"
)

#: Domain-separation tag of the derived work-plan ref.
SIDECAR_PREPARE_WORK_PLAN_REF_SCHEMA = (
    "v3.daily-review-sidecar.prepare-work-plan.ref.v1"
)

#: Opaque fixed prefix of every derived source input id.
SIDECAR_PREPARE_SOURCE_INPUT_ID_PREFIX = "drspai_"

#: Opaque fixed prefix of every derived source artifact ref.
SIDECAR_PREPARE_SOURCE_REF_PREFIX = "drsprf_"

#: Opaque fixed prefix of every derived blind-packet artifact ref.
SIDECAR_PREPARE_PACKET_REF_PREFIX = "drsprk_"

#: Opaque fixed prefix of every derived task id.
SIDECAR_PREPARE_TASK_ID_PREFIX = "drsptk_"

#: Opaque fixed prefix of every derived task subject identity.
SIDECAR_PREPARE_SUBJECT_ID_PREFIX = "drspst_"

#: Opaque fixed prefix of every derived task invocation id.
SIDECAR_PREPARE_INVOCATION_ID_PREFIX = "drspiv_"

#: Opaque fixed prefix of every derived output id.
SIDECAR_PREPARE_OUTPUT_ID_PREFIX = "drspot_"

#: Opaque fixed prefix of every derived work-item id.
SIDECAR_PREPARE_WORK_ITEM_ID_PREFIX = "drspwi_"

#: Opaque fixed prefix of every derived work-plan ref.
SIDECAR_PREPARE_WORK_PLAN_REF_PREFIX = "drsppl_"

_HEX_DIGITS = frozenset("0123456789abcdef")


class SidecarPrepareAssemblyRejection(Exception):
    """One typed fixed-secret-safe fail-closed assembly outcome.

    The fixed message text names only the failed expectation: a
    rejected value, token, digest, time, or identity is never echoed,
    and every raise site suppresses exception chaining so no
    value-bearing failure can travel into any traceback or log
    rendering. It proves only that deterministic assembly failed
    closed — never a PREPARE effect, completion, or authority fact.
    """


class PrepareCandidateDisposition(StrEnum):
    """Typed closed disposition of one evaluated prepare candidate.

    The reviewed production families: ``ready`` is the only
    work-producing disposition; ``terminally_suppressed`` is a
    completion-state-suppressed candidate; and the four distinct
    ``unjudgeable`` members keep missing cutoff, invalid cutoff, no
    evidence, and zero retained pre-cutoff evidence separate so
    source/cutoff insufficiency is never erased.
    """

    READY = "ready"
    TERMINALLY_SUPPRESSED = "terminally_suppressed"
    UNJUDGEABLE_MISSING_CUTOFF = "unjudgeable_missing_cutoff"
    UNJUDGEABLE_INVALID_CUTOFF = "unjudgeable_invalid_cutoff"
    UNJUDGEABLE_NO_EVIDENCE = "unjudgeable_no_evidence"
    UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE = "unjudgeable_no_pre_cutoff_evidence"


@dataclass(frozen=True, slots=True)
class PrepareSourceFact:
    """One immutable validated source fact: identity plus digest.

    ``source_id`` is a bounded canonical identity — never a path, and
    this module never resolves, reads, or writes it.
    """

    source_id: str
    source_sha256: str

    def __post_init__(self) -> None:
        _require_text("source_id", self.source_id)
        _require_hex64("source_sha256", self.source_sha256)


@dataclass(frozen=True, slots=True)
class PrepareBlindPacketFact:
    """One immutable role-bound blind-packet fact.

    Carries only the exact judge role, the complete packet content
    digest, the exact decision cutoff, and the exact source digest the
    packet was derived from. Packet bytes themselves, prompt text, and
    every hindsight field are structurally unrepresentable.
    """

    role: AgentRole
    packet_sha256: str
    decision_cutoff: datetime
    source_sha256: str

    def __post_init__(self) -> None:
        if type(self.role) is not AgentRole:
            _reject("role must be an AgentRole member")
        _require_hex64("packet_sha256", self.packet_sha256)
        _require_utc("decision_cutoff", self.decision_cutoff)
        _require_hex64("source_sha256", self.source_sha256)


@dataclass(frozen=True, slots=True)
class PrepareCandidateFact:
    """One immutable evaluated prepare candidate fact.

    A ``ready`` candidate requires an exact cutoff, an exact deadline,
    and exactly two packet facts in the fixed Judge A then Judge B
    order binding this candidate's source digest and exact cutoff with
    distinct packet digests. Every non-ready disposition carries no
    deadline and an empty packet tuple: an unjudgeable or terminally
    suppressed candidate can never produce work. The deadline fence
    against the durable intent time is proven by the assembler, which
    owns that time.
    """

    ordinal: int
    candidate_id: str
    source_sha256: str
    disposition: PrepareCandidateDisposition
    decision_cutoff: datetime | None
    deadline: datetime | None
    blind_packets: tuple[PrepareBlindPacketFact, ...]

    def __post_init__(self) -> None:
        if type(self.ordinal) is not int or self.ordinal < 0:
            _reject("ordinal must be a nonnegative integer")
        _require_text("candidate_id", self.candidate_id)
        _require_hex64("source_sha256", self.source_sha256)
        if type(self.disposition) is not PrepareCandidateDisposition:
            _reject("disposition must be a PrepareCandidateDisposition member")
        if self.decision_cutoff is not None:
            _require_utc("decision_cutoff", self.decision_cutoff)
        if self.deadline is not None:
            _require_utc("deadline", self.deadline)
        if type(self.blind_packets) is not tuple:
            _reject("blind_packets must be a tuple of packet facts")
        for packet in self.blind_packets:
            if type(packet) is not PrepareBlindPacketFact:
                _reject("blind_packets items must be PrepareBlindPacketFact values")
        if self.disposition is PrepareCandidateDisposition.READY:
            if self.decision_cutoff is None:
                _reject("a ready candidate requires an exact decision cutoff")
            if self.deadline is None:
                _reject("a ready candidate requires an exact deadline")
            if len(self.blind_packets) != 2:
                _reject("a ready candidate requires exactly two blind packet facts")
            if (
                self.blind_packets[0].role is not AgentRole.DAILY_REVIEW_JUDGE_A
                or self.blind_packets[1].role is not AgentRole.DAILY_REVIEW_JUDGE_B
            ):
                _reject(
                    "a ready candidate's packets must carry the fixed Judge A "
                    "then Judge B role order"
                )
            for packet in self.blind_packets:
                if packet.source_sha256 != self.source_sha256:
                    _reject(
                        "a ready candidate's packets must bind the candidate "
                        "source digest"
                    )
                if packet.decision_cutoff != self.decision_cutoff:
                    _reject(
                        "a ready candidate's packets must bind the exact "
                        "decision cutoff"
                    )
            if (
                self.blind_packets[0].packet_sha256
                == self.blind_packets[1].packet_sha256
            ):
                _reject("a ready candidate's two packet digests must be distinct")
        else:
            if self.deadline is not None:
                _reject("a non-ready candidate cannot carry a deadline")
            if self.blind_packets:
                _reject("a non-ready candidate cannot carry blind packet facts")


@dataclass(frozen=True, slots=True)
class DailyReviewPrepareFactSet:
    """One immutable complete validated prepare fact set.

    The complete already-validated discovery result for exactly one
    assembler invocation, never a partial page: it carries its exact
    durable scene binding — the sidecar occurrence id, the immutable
    parent-job fingerprint, and the exact sequence-1 PREPARE INTENT
    checkpoint id and fingerprint it was produced for — and the
    assembler requires those bindings to equal the exact occurrence
    and intent supplied, so facts produced for another occurrence,
    parent, or intent reject rather than being rebound. Count/ordinal/
    source proofs hold by construction and the canonical
    ``fact_set_fingerprint`` is recomputed and re-proven over the
    version, the exact occurrence/parent/intent bindings, the ordered
    sources, the declared count, and every ordered candidate field, so
    a forged fingerprint cannot construct. There is no ``complete`` or
    ``success`` boolean; completeness is this closed shape. An ordered
    empty ``candidates`` tuple with a non-empty source tuple is the
    legitimate zero-discovered-candidate fact set.

    Since V3-04V3c3a the value carries one private repr-excluded,
    compare-excluded ``_capability`` token: this constructor stays the
    structural validator (direct construction remains useful for
    structural tests), but only the fact producer mints the genuine
    capability bound to exactly one fact-set object and its complete
    semantics, and :func:`assemble_sidecar_prepare_manifest` rejects
    every non-genuine value through the producer's module-private
    validator before occurrence fences, routing, or any result is
    minted.
    """

    contract_version: int
    occurrence_id: str
    parent_job_fingerprint: str
    intent_checkpoint_id: str
    intent_fingerprint: str
    source_facts: tuple[PrepareSourceFact, ...]
    evaluated_candidate_count: int
    candidates: tuple[PrepareCandidateFact, ...]
    fact_set_fingerprint: str
    _capability: object = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def __post_init__(self) -> None:
        if (
            type(self.contract_version) is not int
            or self.contract_version != DAILY_REVIEW_PREPARE_FACT_SET_VERSION
        ):
            _reject("contract_version must be the exact prepare fact-set version")
        _require_text("occurrence_id", self.occurrence_id)
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        if type(self.source_facts) is not tuple or not self.source_facts:
            _reject("source_facts must be a non-empty tuple of source facts")
        source_ids: set[str] = set()
        source_digests: set[str] = set()
        for fact in self.source_facts:
            if type(fact) is not PrepareSourceFact:
                _reject("source_facts items must be PrepareSourceFact values")
            if fact.source_id in source_ids:
                _reject("source ids must be unique within the fact set")
            if fact.source_sha256 in source_digests:
                _reject("source digests must be unique within the fact set")
            source_ids.add(fact.source_id)
            source_digests.add(fact.source_sha256)
        if (
            type(self.evaluated_candidate_count) is not int
            or self.evaluated_candidate_count < 0
        ):
            _reject("evaluated_candidate_count must be a nonnegative integer")
        if type(self.candidates) is not tuple:
            _reject("candidates must be a tuple of candidate facts")
        if self.evaluated_candidate_count != len(self.candidates):
            _reject(
                "evaluated_candidate_count must equal the exact candidate tuple length"
            )
        candidate_ids: set[str] = set()
        candidate_digests: set[str] = set()
        packet_digests: set[str] = set()
        for ordinal, candidate in enumerate(self.candidates):
            if type(candidate) is not PrepareCandidateFact:
                _reject("candidates items must be PrepareCandidateFact values")
            if candidate.ordinal != ordinal:
                _reject("candidate ordinals must be the contiguous tuple order 0..N-1")
            if candidate.candidate_id in candidate_ids:
                _reject("candidate ids must be unique within the fact set")
            if candidate.source_sha256 in candidate_digests:
                _reject("candidate source digests must be unique within the fact set")
            if candidate.source_sha256 not in source_digests:
                _reject(
                    "every candidate source digest must name exactly one source fact"
                )
            for packet in candidate.blind_packets:
                if packet.packet_sha256 in packet_digests:
                    _reject(
                        "blind packet digests must be unique across the "
                        "entire fact set; equal packets are duplicate work"
                    )
                packet_digests.add(packet.packet_sha256)
            candidate_ids.add(candidate.candidate_id)
            candidate_digests.add(candidate.source_sha256)
        _require_hex64("fact_set_fingerprint", self.fact_set_fingerprint)
        if self.fact_set_fingerprint != _sha256_hex(
            _canonical_json(_fact_set_payload(self))
        ):
            _reject(
                "fact_set_fingerprint must be the digest of the canonical "
                "fact-set payload"
            )


@dataclass(frozen=True, slots=True)
class AssembleSidecarPrepareManifestRequest:
    """One immutable assembly request; fail-closed on construction.

    The caller supplies only the exact occurrence, the exact closed
    fact set, the current ownership capability/evidence (exact
    positive attempt count, exact UTC occurrence time, and the secret
    claim token excluded from ``repr``), and the exact lowercase
    40-hex Git code revision. No field can name a route, backend,
    profile, model, fallback, tool, schema, prompt, eval policy, task
    type, output contract, path, free text, success boolean, or any
    runtime/persistence object.
    """

    assembler_contract_version: int
    occurrence: DailyReviewSidecarOccurrence
    facts: DailyReviewPrepareFactSet
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)
    code_revision: str

    def __post_init__(self) -> None:
        if (
            type(self.assembler_contract_version) is not int
            or self.assembler_contract_version
            != DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
        ):
            _reject(
                "assembler_contract_version must be the exact assembler "
                "contract version"
            )
        if type(self.occurrence) is not DailyReviewSidecarOccurrence:
            _reject("occurrence must be a DailyReviewSidecarOccurrence")
        if type(self.facts) is not DailyReviewPrepareFactSet:
            _reject("facts must be a DailyReviewPrepareFactSet")
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)
        _require_code_revision("code_revision", self.code_revision)


class _AssemblyToken:
    """Module-private construction token for the assembly capability."""

    __slots__ = ()


_ASSEMBLY_TOKEN = _AssemblyToken()


class _AssemblerCapability:
    """Module-private capability minted only by the assembler.

    Bound by object identity to the exact work-plan bytes, digest,
    fact-set fingerprint, manifest, and acceptance command of that one
    assembly, so a capability replayed against different result values
    carries no proof. It is additionally bound to exactly the one
    genuine result object it was minted for: the exact result class's
    own construction claims it once, revalidating that original result
    is a no-op, and constructing or revalidating any other exact-class
    object through it rejects — so replaying the genuine capability
    cannot prove a second equal-semantics clone. A subclass never
    claims the binding and is already rejected by every exact-class
    gate. It is immutable under ordinary supported
    Python operations: attribute assignment and deletion reject with
    fixed text. It has no public constructor, factory, or export; like
    every authority boundary here this is a supported-Python-API
    marker, not a sandbox against reflection.
    """

    __slots__ = (
        "_work_plan_bytes",
        "_work_plan_sha256",
        "_fact_set_fingerprint",
        "_manifest",
        "_accept_command",
        "_evidence",
        "_result",
    )

    def __init__(
        self,
        token: _AssemblyToken,
        *,
        work_plan_bytes: bytes,
        work_plan_sha256: str,
        fact_set_fingerprint: str,
        manifest: DailyReviewSidecarPrepareManifest,
        accept_command: AcceptSidecarPrepareManifestCommand,
        evidence: SidecarPrepareTaskBindingEvidenceBatch,
    ) -> None:
        if token is not _ASSEMBLY_TOKEN:
            _reject("assembly capability is minted only by the assembler")
        object.__setattr__(self, "_work_plan_bytes", work_plan_bytes)
        object.__setattr__(self, "_work_plan_sha256", work_plan_sha256)
        object.__setattr__(self, "_fact_set_fingerprint", fact_set_fingerprint)
        object.__setattr__(self, "_manifest", manifest)
        object.__setattr__(self, "_accept_command", accept_command)
        object.__setattr__(self, "_evidence", evidence)
        object.__setattr__(self, "_result", None)

    def _bind_result(self, result: "SidecarPrepareAssemblyResult") -> None:
        """Claim this capability for exactly one genuine result object.

        The one genuine construction performs the first and only bind;
        revalidating that same original object is a no-op; every other
        object — including an exact-class clone replaying this exact
        capability — rejects, so the capability can never prove two
        result objects.
        """

        bound = self._result
        if bound is None:
            object.__setattr__(self, "_result", result)
        elif bound is not result:
            _reject(
                "the assembler capability is bound to exactly one genuine "
                "assembly result"
            )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the assembler capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the assembler capability is immutable")


@dataclass(frozen=True, slots=True)
class SidecarPrepareAssemblyResult:
    """One genuine immutable deterministic assembly result.

    Carries the exact canonical work-plan bytes, their digest, the
    fact-set fingerprint, the exact C1 manifest, the exact C1
    acceptance command, and — since V3-04V3d4c5b — the exact immutable
    versioned task-binding evidence batch captured from the original
    routed task objects, plus the module-private assembler capability
    in ``_capability`` — excluded from ``repr``, equality, and hash.
    Construction re-proves the complete result semantics: the digest
    recomputes from the exact bytes, the command binds exactly this
    manifest, the manifest binds exactly this work-plan digest, the
    evidence batch binds exactly this manifest and agrees task for
    task with its work items in the fixed Judge A/B order, and the
    capability was minted for exactly these values — then (for the
    exact class only) binds that capability to exactly this one result
    object, so re-running the same invariants over the original stays
    valid while a second exact-class construction replaying the genuine
    capability rejects; a subclass stays unbound and non-genuine.
    Direct construction, a lookalike manifest/command pair, a
    mismatched capability, or a replayed genuine capability therefore
    cannot masquerade as a genuine result. The
    result proves deterministic assembly only — never a PREPARE
    effect, completion, parent transition, or delivery authority.
    """

    assembler_contract_version: int
    fact_set_fingerprint: str
    work_plan_bytes: bytes
    work_plan_sha256: str
    manifest: DailyReviewSidecarPrepareManifest
    accept_command: AcceptSidecarPrepareManifestCommand
    task_binding_evidence: SidecarPrepareTaskBindingEvidenceBatch
    _capability: _AssemblerCapability | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def __post_init__(self) -> None:
        if (
            type(self.assembler_contract_version) is not int
            or self.assembler_contract_version
            != DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
        ):
            _reject(
                "assembler_contract_version must be the exact assembler "
                "contract version"
            )
        _require_hex64("fact_set_fingerprint", self.fact_set_fingerprint)
        if type(self.work_plan_bytes) is not bytes or not self.work_plan_bytes:
            _reject("work_plan_bytes must be non-empty exact bytes")
        _require_hex64("work_plan_sha256", self.work_plan_sha256)
        if self.work_plan_sha256 != _sha256_bytes(self.work_plan_bytes):
            _reject("work_plan_sha256 must be the digest of the work-plan bytes")
        if type(self.manifest) is not DailyReviewSidecarPrepareManifest:
            _reject("manifest must be a DailyReviewSidecarPrepareManifest")
        if type(self.accept_command) is not AcceptSidecarPrepareManifestCommand:
            _reject("accept_command must be an AcceptSidecarPrepareManifestCommand")
        if self.accept_command.manifest is not self.manifest:
            _reject("the accept command must bind the result's exact manifest")
        if self.manifest.work_plan.sha256 != self.work_plan_sha256:
            _reject("the manifest must bind the result's exact work-plan digest")
        if self.manifest.occurrence_id != self.accept_command.occurrence_id:
            _reject("the manifest and the accept command must bind one occurrence")
        _require_evidence_matches_manifest(
            self.task_binding_evidence, self.manifest
        )
        if type(self._capability) is not _AssemblerCapability:
            _reject("an assembly result requires the assembler capability")
        capability = self._capability
        if (
            capability._work_plan_bytes is not self.work_plan_bytes
            or capability._work_plan_sha256 != self.work_plan_sha256
            or capability._fact_set_fingerprint != self.fact_set_fingerprint
            or capability._manifest is not self.manifest
            or capability._accept_command is not self.accept_command
            or capability._evidence is not self.task_binding_evidence
        ):
            _reject(
                "the assembler capability does not match this result's "
                "complete semantics"
            )
        # The final invariant: the capability is claimed by exactly this
        # one result object, so an exact-class clone replaying it cannot
        # construct or revalidate, while the original re-proves
        # unchanged. Only the exact result class claims the binding: a
        # subclass constructs unbound exactly as before and remains
        # rejected by every exact-class gate downstream.
        if type(self) is SidecarPrepareAssemblyResult:
            capability._bind_result(self)


#: Fixed secret-safe text of the one genuine-result failure the
#: module-private sibling handoff (V3-04V3c2b) normalizes every
#: non-genuine outcome to.
_NOT_GENUINE_RESULT_TEXT = (
    "the supplied value is not an exact genuine prepare assembly result "
    "minted by the assembler over its complete assembly semantics"
)


def _validate_genuine_prepare_assembly_result(
    result: SidecarPrepareAssemblyResult,
) -> None:
    """Module-private genuine-result validation handoff (V3-04V3c2b).

    The minimum private handoff the one sibling application persistence
    service consumes before any durable read or acceptance attempt. It
    requires the exact result class — never a subclass, tuple, mapping,
    duck type, manifest, command, or lookalike — and then re-runs the
    complete frozen result invariants from their single source of
    truth, the result class's own ``__post_init__``, over the supplied
    value's current fields: the closed assembler contract version, the
    exact work-plan bytes and their digest, the fact-set fingerprint
    shape, the exact C1 manifest and command classes, the
    command-to-manifest identity binding, the manifest-to-plan digest
    binding, the one occurrence binding, and the module-private
    assembler capability bound to exactly those objects and semantics
    and to exactly the one original result object it was minted for.
    Every validation failure — including a reflectively tampered field
    that would raise a raw type or attribute error inside the
    derivation — is normalized to the one typed fixed-secret-safe
    assembly rejection with suppressed cause and context, so no source
    message, value, ref, hash, token, or secret can leak. It mints
    nothing, creates no result or public alternate constructor, and
    changes no public constructor validation taxonomy.
    """

    if type(result) is not SidecarPrepareAssemblyResult:
        _assembly_reject(_NOT_GENUINE_RESULT_TEXT)
    try:
        # The single source of truth for every result-value invariant
        # and the exact private assembler-capability binding, re-run
        # over the current field values of the already constructed
        # instance.
        SidecarPrepareAssemblyResult.__post_init__(result)
    except Exception:
        _assembly_reject(_NOT_GENUINE_RESULT_TEXT)


#: Module-private frozen approved Judge A route selection (V3-04V2a).
#: The exact identity is pinned here on purpose: the assembler never
#: selects "latest", copies registry fields, or degrades to a caller
#: route, so a route-policy change makes this identity stale and
#: assembly fails closed until the assembler contract is explicitly
#: reviewed and re-versioned.
_JUDGE_A_ROUTE_SELECTION = AgentRouteSelection(
    identity=AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_A,
        route_key="daily-review-judge-a-openclaw",
        route_version=1,
    )
)

#: Module-private frozen approved Judge B route selection (V3-04V2a).
_JUDGE_B_ROUTE_SELECTION = AgentRouteSelection(
    identity=AgentRouteIdentity(
        role=AgentRole.DAILY_REVIEW_JUDGE_B,
        route_key="daily-review-judge-b-openclaw",
        route_version=1,
    )
)

#: Frozen private bindings of the routing authority path: the public
#: factory and contract classes stay the caller-facing names, but the
#: assembly flow consults only these private bindings, so reassigning
#: any public module or package name can neither swap the approved
#: route selection, misread a judge role, nor alter a routed task or
#: its business inputs here. The remaining tampering surface is
#: reflection against private internals, which is out of scope (an
#: authority marker, not a sandbox).
_ROUTE_FACTORY = route_agent_task
_ROUTE_SELECTION_A = _JUDGE_A_ROUTE_SELECTION
_ROUTE_SELECTION_B = _JUDGE_B_ROUTE_SELECTION
_AGENT_ROLE_TYPE = AgentRole
_BUSINESS_INPUTS_TYPE = AgentTaskBusinessInputs
_ARTIFACT_REF_TYPE = ArtifactRef


def assemble_sidecar_prepare_manifest(
    request: AssembleSidecarPrepareManifestRequest,
) -> SidecarPrepareAssemblyResult:
    """The sole public deterministic assembly operation (V3-04V3c2a).

    Accepts only the exact request class and performs the one bounded
    pure flow of the frozen ADR: exact request/occurrence/intent
    validation, the V3-04V3c3a genuine producer fact-set requirement
    (the private c3a-to-c2a handoff rejects every non-genuine fact set
    before any fence, route, or result), the V3-04V3a prefix-1
    PREPARE reconciliation projection
    and current running ownership requirement, the deterministic
    attempt/token and scheduled/intent/lease/deadline fail-fast fences,
    the fact set's exact durable occurrence/parent/intent binding
    requirement, the independent fact-set fingerprint re-proof,
    module-derived
    ordered C1 input refs, exactly two inert V2a-routed Judge A/B
    tasks per ready candidate, the canonical work-plan bytes and
    digest, the exact C1 manifest through the single-sourced C1
    builder, and the exact C1 acceptance command. Deterministic and
    total: identical exact inputs produce identical results across
    repeated calls. There is no write, retry, loop beyond the bounded
    tuple assembly, clock read, checkpoint append, Agent invocation,
    or parent transition, and ``accept_prepare_manifest`` is never
    called.
    """

    if type(request) is not AssembleSidecarPrepareManifestRequest:
        _assembly_reject("assembly requires an AssembleSidecarPrepareManifestRequest")
    _require_genuine_prepare_facts(request.facts)
    occurrence = request.occurrence
    facts = request.facts
    intent = _require_prepare_intent_prefix(occurrence)
    _require_running_continuation_cell(occurrence)
    _require_ownership_and_time_fences(occurrence, intent, request)
    _require_fact_set_durable_bindings(occurrence, intent, facts)
    _reprove_fact_set_fingerprint(facts)

    inputs = tuple(_source_input_ref(fact) for fact in facts.source_facts)
    source_by_digest = {fact.source_sha256: fact for fact in facts.source_facts}
    work_items: list[SidecarPrepareWorkItem] = []
    plan_candidates: list[dict] = []
    evidence_tasks: list[SidecarPrepareTaskBindingEvidence] = []
    for candidate in facts.candidates:
        if candidate.disposition is PrepareCandidateDisposition.READY:
            if candidate.deadline <= intent.occurred_at:
                _assembly_reject(
                    "a ready candidate's deadline must be strictly after "
                    "the durable prepare intent time"
                )
            work_item, plan_entry, evidence_pair = _assemble_ready_candidate(
                occurrence,
                intent,
                candidate,
                request,
                source_by_digest,
                work_item_ordinal=len(work_items) + 1,
                task_ordinal=len(evidence_tasks) + 1,
            )
            work_items.append(work_item)
            plan_candidates.append(plan_entry)
            evidence_tasks.extend(evidence_pair)
        else:
            plan_candidates.append(_non_ready_plan_candidate(candidate))

    work_plan_bytes = _render_work_plan_bytes(
        occurrence=occurrence,
        intent=intent,
        facts=facts,
        plan_candidates=plan_candidates,
        code_revision=request.code_revision,
    )
    work_plan_sha256 = _sha256_bytes(work_plan_bytes)
    work_plan = SidecarPrepareWorkPlanRef(
        plan_id=derive_sidecar_prepare_work_plan_id(work_plan_sha256),
        ref=_work_plan_ref(occurrence, work_plan_sha256),
        sha256=work_plan_sha256,
    )
    manifest = build_daily_review_sidecar_prepare_manifest(
        occurrence_id=occurrence.occurrence_id,
        parent_job_identity=occurrence.parent_job.identity,
        parent_job_fingerprint=occurrence.parent_job_fingerprint,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
        intent_operation_key=intent.operation_key,
        intent_idempotency_key=intent.idempotency_key,
        intent_evidence=intent.evidence,
        inputs=inputs,
        work_plan=work_plan,
        work_items=tuple(work_items),
    )
    evidence = build_sidecar_prepare_task_binding_evidence(
        evidence_schema_version=(
            DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION
        ),
        occurrence_id=occurrence.occurrence_id,
        intent_checkpoint_id=intent.checkpoint_id,
        intent_fingerprint=intent.semantic_fingerprint,
        manifest_id=manifest.manifest_id,
        manifest_fingerprint=manifest.manifest_fingerprint,
        work_plan_id=work_plan.plan_id,
        work_plan_sha256=work_plan_sha256,
        tasks=tuple(evidence_tasks),
    )
    accept_command = AcceptSidecarPrepareManifestCommand(
        occurrence_id=occurrence.occurrence_id,
        expected_attempt_count=request.expected_attempt_count,
        occurred_at=request.occurred_at,
        claim_token=request.claim_token,
        manifest=manifest,
    )
    return SidecarPrepareAssemblyResult(
        assembler_contract_version=DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
        fact_set_fingerprint=facts.fact_set_fingerprint,
        work_plan_bytes=work_plan_bytes,
        work_plan_sha256=work_plan_sha256,
        manifest=manifest,
        accept_command=accept_command,
        task_binding_evidence=evidence,
        _capability=_AssemblerCapability(
            _ASSEMBLY_TOKEN,
            work_plan_bytes=work_plan_bytes,
            work_plan_sha256=work_plan_sha256,
            fact_set_fingerprint=facts.fact_set_fingerprint,
            manifest=manifest,
            accept_command=accept_command,
            evidence=evidence,
        ),
    )


def _require_evidence_matches_manifest(
    evidence: SidecarPrepareTaskBindingEvidenceBatch,
    manifest: DailyReviewSidecarPrepareManifest,
) -> None:
    """Require the evidence batch to bind exactly this manifest.

    The result-level evidence fence (V3-04V3d4c5b): the batch names
    this exact occurrence, intent, manifest identity/fingerprint, and
    work-plan identity/digest, and carries exactly one evidence task
    per manifest work-item task in the same fixed order with exact
    agreement on every field both carry. A partial, reordered,
    cross-wired, or foreign batch never mints a genuine result.
    """

    if type(evidence) is not SidecarPrepareTaskBindingEvidenceBatch:
        _reject("task_binding_evidence must be a task-binding evidence batch")
    if (
        evidence.occurrence_id != manifest.occurrence_id
        or evidence.intent_checkpoint_id != manifest.intent_checkpoint_id
        or evidence.intent_fingerprint != manifest.intent_fingerprint
        or evidence.manifest_id != manifest.manifest_id
        or evidence.manifest_fingerprint != manifest.manifest_fingerprint
        or evidence.work_plan_id != manifest.work_plan.plan_id
        or evidence.work_plan_sha256 != manifest.work_plan.sha256
    ):
        _reject("the evidence batch must bind the result's exact manifest")
    manifest_tasks = [
        (item.work_item_id, task)
        for item in manifest.work_items
        for task in item.tasks
    ]
    if evidence.task_count != len(manifest_tasks) or len(evidence.tasks) != len(
        manifest_tasks
    ):
        _reject("the evidence batch must carry every manifest task exactly")
    for evidence_task, (work_item_id, task) in zip(
        evidence.tasks, manifest_tasks
    ):
        if (
            evidence_task.work_item_id != work_item_id
            or evidence_task.task_id != task.task_id
            or evidence_task.task_spec_sha256 != task.task_spec_sha256
            or evidence_task.route_id != task.route.route_id
            or evidence_task.route_fingerprint != task.route.route_fingerprint
            or evidence_task.blind_packet_id != task.blind_packet.blind_packet_id
            or evidence_task.blind_packet_sha256 != task.blind_packet.sha256
        ):
            _reject(
                "the evidence batch must agree with the manifest task for "
                "task exactly"
            )


def _require_genuine_prepare_facts(facts: DailyReviewPrepareFactSet) -> None:
    """Require one exact genuine producer-minted fact set (V3-04V3c3a).

    The one private c3a-to-c2a handoff: before occurrence fences,
    routing, or result minting, the supplied fact set must be the
    exact class carrying the module-private producer capability bound
    to exactly that one object and its complete bounded-input
    production semantics — never a directly constructed, cloned,
    replaced, subclassed, or reflectively mutated value. The
    validator lives in and is minted only by the producer module; it
    is imported lazily here because the producer imports this
    module's fact classes, and it is exported nowhere.
    """

    from trader.application.sidecar_prepare_fact_producer import (
        _validate_genuine_prepare_fact_set,
    )

    _validate_genuine_prepare_fact_set(facts)


def _require_prepare_intent_prefix(
    occurrence: DailyReviewSidecarOccurrence,
):
    """Require the exact sole sequence-1 PREPARE INTENT prefix.

    Any other durable prefix — empty, advanced past the intent, or a
    different boundary — fails closed before any result is minted.
    The record's own constructor already bound it to this occurrence
    and parent job.
    """

    checkpoints = occurrence.checkpoints
    if len(checkpoints) != 1:
        _assembly_reject(
            "assembly requires the exact one-row sequence-1 prepare intent prefix"
        )
    intent = checkpoints[0]
    if (
        intent.sequence != 1
        or intent.phase is not SidecarPhase.PREPARE
        or intent.kind is not SidecarCheckpointKind.INTENT
    ):
        _assembly_reject(
            "assembly requires the exact one-row sequence-1 prepare intent prefix"
        )
    return intent


def _require_running_continuation_cell(
    occurrence: DailyReviewSidecarOccurrence,
) -> None:
    """Require the V3-04V3a prefix-1 PREPARE cell under running ownership.

    The projector is the sole continuation interpretation: prefix one
    always projects the PREPARE intent reconciliation progress, and
    only the no-prerequisite cell means the parent is currently
    ``RUNNING``. A scheduled/claimed/terminal parent fails closed
    here; the C1 transaction remains the later authoritative recheck.
    """

    projection = project_daily_review_sidecar_continuation(occurrence)
    if (
        projection.progress is not SidecarCheckpointProgress.PREPARE_INTENT_COMMITTED
        or projection.operational_prerequisite
        is not SidecarOperationalPrerequisite.NONE
    ):
        _assembly_reject(
            "assembly requires current running ownership of the "
            "prepare-intent continuation cell"
        )


def _require_ownership_and_time_fences(
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    request: AssembleSidecarPrepareManifestRequest,
) -> None:
    """The deterministic fail-fast ownership/time fence set.

    Exact current attempt and claim-token ownership plus the
    scheduled/intent/lease/deadline window fences, mirroring the
    authoritative C1 acceptance prechecks as fail-fast checks only.
    Reclaim, requeue, lease movement, and concurrency stay decided
    solely at the C1 persistence boundary.
    """

    parent = occurrence.parent_job
    if parent.status is not JobStatus.RUNNING:
        _assembly_reject("assembly requires the parent job to be currently running")
    if parent.attempt_count != request.expected_attempt_count:
        _assembly_reject(
            "the request's expected attempt count must equal the parent "
            "job's current attempt count"
        )
    if parent.claim_token != request.claim_token:
        _assembly_reject(
            "the request's claim token must match the parent job's current lease"
        )
    if request.occurred_at < parent.scheduled_at:
        _assembly_reject(
            "the request occurred_at cannot precede the parent job's scheduled_at"
        )
    if request.occurred_at >= parent.lease_until:
        _assembly_reject(
            "the request occurred_at must precede the parent job's "
            "lease_until; equality at lease expiry cannot assemble"
        )
    if request.occurred_at >= parent.deadline_at:
        _assembly_reject(
            "the request occurred_at must precede the parent job's deadline"
        )
    if request.occurred_at < intent.occurred_at:
        _assembly_reject(
            "the request occurred_at cannot predate the durable prepare intent it binds"
        )


def _require_fact_set_durable_bindings(
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    facts: DailyReviewPrepareFactSet,
) -> None:
    """Require the fact set's exact durable scene binding.

    The fact set names the exact occurrence, immutable parent-job
    fingerprint, and sequence-1 PREPARE INTENT checkpoint id and
    fingerprint it was produced for; all four must equal the exact
    durable truth supplied to this assembly. Facts produced for
    another occurrence, parent, or intent reject here — before any
    route resolution, identity derivation, or result is minted — and
    are never silently rebound. The C1 transaction remains the later
    authoritative lineage recheck.
    """

    if facts.occurrence_id != occurrence.occurrence_id:
        _assembly_reject(
            "the fact set's occurrence binding must equal the exact "
            "durable sidecar occurrence"
        )
    if facts.parent_job_fingerprint != occurrence.parent_job_fingerprint:
        _assembly_reject(
            "the fact set's parent binding must equal the exact immutable "
            "parent-job fingerprint"
        )
    if facts.intent_checkpoint_id != intent.checkpoint_id:
        _assembly_reject(
            "the fact set's intent binding must equal the exact sequence-1 "
            "prepare intent checkpoint"
        )
    if facts.intent_fingerprint != intent.semantic_fingerprint:
        _assembly_reject(
            "the fact set's intent semantics must equal the exact durable "
            "prepare intent fingerprint"
        )


def _reprove_fact_set_fingerprint(facts: DailyReviewPrepareFactSet) -> None:
    """Independently re-prove the canonical fact-set fingerprint.

    Construction already recomputed it; this second proof is the
    assembler's own step-four re-derivation over the frozen tuples,
    never a trust in the constructor having run.
    """

    if facts.fact_set_fingerprint != _sha256_hex(
        _canonical_json(_fact_set_payload(facts))
    ):
        _assembly_reject(
            "the fact-set fingerprint must re-prove from the canonical fact-set payload"
        )


def _assemble_ready_candidate(
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    candidate: PrepareCandidateFact,
    request: AssembleSidecarPrepareManifestRequest,
    source_by_digest: dict,
    *,
    work_item_ordinal: int,
    task_ordinal: int,
):
    """Build one ready candidate's C1 work item, plan entry, and evidence.

    Calls the V2a route factory exactly once for Judge A and once for
    Judge B in the fixed order, derives the complete task identities,
    and returns the one work item, the plan candidate entry, and the
    pair of original task-binding evidence values captured from the
    exact routed task objects while they are still in memory. The
    routed tasks are in-memory policy evidence only.
    """

    binding = _task_binding_payload(occurrence, intent, candidate)
    source_fact = source_by_digest[candidate.source_sha256]
    source_ref = _source_artifact_ref(source_fact)
    work_item_id = SIDECAR_PREPARE_WORK_ITEM_ID_PREFIX + _tagged_digest(
        SIDECAR_PREPARE_WORK_ITEM_ID_SCHEMA, binding
    )
    prepare_tasks: list[SidecarPrepareTask] = []
    plan_tasks: list[dict] = []
    evidence_tasks: list[SidecarPrepareTaskBindingEvidence] = []
    for packet in candidate.blind_packets:
        packet_binding = {
            **binding,
            "role": packet.role.value,
            "packet_sha256": packet.packet_sha256,
        }
        inputs = _BUSINESS_INPUTS_TYPE(
            task_id=(
                SIDECAR_PREPARE_TASK_ID_PREFIX
                + _tagged_digest(SIDECAR_PREPARE_TASK_ID_SCHEMA, packet_binding)
            ),
            subject_id=(
                SIDECAR_PREPARE_SUBJECT_ID_PREFIX
                + _tagged_digest(SIDECAR_PREPARE_SUBJECT_ID_SCHEMA, packet_binding)
            ),
            input_refs=(
                _packet_artifact_ref(packet),
                source_ref,
            ),
            created_at=intent.occurred_at,
            decision_cutoff=candidate.decision_cutoff,
            deadline=candidate.deadline,
            invocation_id=(
                SIDECAR_PREPARE_INVOCATION_ID_PREFIX
                + _tagged_digest(SIDECAR_PREPARE_INVOCATION_ID_SCHEMA, packet_binding)
            ),
            code_revision=request.code_revision,
        )
        selection = (
            _ROUTE_SELECTION_A
            if packet.role is _AGENT_ROLE_TYPE.DAILY_REVIEW_JUDGE_A
            else _ROUTE_SELECTION_B
        )
        routed = _ROUTE_FACTORY(selection, inputs)
        task = _build_prepare_task(routed, packet, packet_binding)
        prepare_tasks.append(task)
        plan_tasks.append(_plan_task_entry(task, packet))
        evidence_tasks.append(
            _capture_task_binding_evidence(
                routed,
                packet,
                candidate,
                work_item_id=work_item_id,
                work_item_ordinal=work_item_ordinal,
                ordinal=task_ordinal + len(evidence_tasks),
            )
        )
    work_item = SidecarPrepareWorkItem(
        work_item_id=work_item_id,
        semantic_sha256=_sha256_hex(
            _canonical_json(
                {
                    "$schema": SIDECAR_PREPARE_WORK_ITEM_SEMANTIC_SCHEMA,
                    "candidate": _candidate_payload(candidate),
                    "tasks": [
                        {
                            "task_id": task.task_id,
                            "task_spec_sha256": task.task_spec_sha256,
                        }
                        for task in prepare_tasks
                    ],
                }
            )
        ),
        tasks=tuple(prepare_tasks),
    )
    entry = _candidate_payload(candidate)
    entry["tasks"] = plan_tasks
    return work_item, entry, tuple(evidence_tasks)


def _capture_task_binding_evidence(
    routed,
    packet: PrepareBlindPacketFact,
    candidate: PrepareCandidateFact,
    *,
    work_item_id: str,
    work_item_ordinal: int,
    ordinal: int,
) -> SidecarPrepareTaskBindingEvidence:
    """Capture one exact original routed-task binding (V3-04V3d4c5b).

    Reads only the exact routed task object and its V2a route snapshot
    while the routed task is still in memory: the original task and
    subject identities, the ordered original input refs, the original
    UTC creation/cutoff/deadline, the original invocation provenance,
    the registered route identity, the role-bound packet binding, and
    the existing task-spec digest. The strict constructor re-proves
    the digest from exactly these values, so any substituted caller
    value rejects here.
    """

    snapshot = routed.snapshot
    task = routed.task
    return SidecarPrepareTaskBindingEvidence(
        ordinal=ordinal,
        work_item_ordinal=work_item_ordinal,
        role=packet.role.value,
        work_item_id=work_item_id,
        candidate_id=candidate.candidate_id,
        source_sha256=candidate.source_sha256,
        task_id=task.identity.task_id,
        subject_id=task.identity.subject_id,
        input_refs=tuple(
            SidecarPrepareTaskInputRef(ref=item.ref, sha256=item.sha256)
            for item in task.input_refs
        ),
        created_at=task.created_at,
        decision_cutoff=task.decision_cutoff,
        deadline=task.deadline,
        invocation_id=task.expected_provenance.invocation_id,
        code_revision=task.expected_provenance.code_revision,
        route_id=derive_sidecar_prepare_route_id(snapshot.route_fingerprint),
        route_fingerprint=snapshot.route_fingerprint,
        blind_packet_id=derive_sidecar_prepare_blind_packet_id(
            packet.packet_sha256
        ),
        blind_packet_sha256=packet.packet_sha256,
        task_spec_sha256=sidecar_prepare_task_spec_sha256(
            task_id=task.identity.task_id,
            subject_id=task.identity.subject_id,
            input_refs=tuple(
                (item.ref, item.sha256) for item in task.input_refs
            ),
            created_at=task.created_at,
            decision_cutoff=task.decision_cutoff,
            deadline=task.deadline,
            invocation_id=task.expected_provenance.invocation_id,
            code_revision=task.expected_provenance.code_revision,
            route_fingerprint=snapshot.route_fingerprint,
        ),
    )


def _build_prepare_task(
    routed,
    packet: PrepareBlindPacketFact,
    packet_binding: dict,
) -> SidecarPrepareTask:
    """Derive one C1 task from one genuine routed handoff.

    ``task_spec_sha256`` covers the complete business inputs plus the
    genuine route fingerprint over a c2a-owned domain-separated
    canonical payload; the output expectation carries the returned
    V2a route snapshot's output-schema identity, never caller data.
    """

    snapshot = routed.snapshot
    task = routed.task
    task_spec_sha256 = sidecar_prepare_task_spec_sha256(
        task_id=task.identity.task_id,
        subject_id=task.identity.subject_id,
        input_refs=tuple(
            (ref.ref, ref.sha256) for ref in task.input_refs
        ),
        created_at=task.created_at,
        decision_cutoff=task.decision_cutoff,
        deadline=task.deadline,
        invocation_id=task.expected_provenance.invocation_id,
        code_revision=task.expected_provenance.code_revision,
        route_fingerprint=snapshot.route_fingerprint,
    )
    return SidecarPrepareTask(
        task_id=task.identity.task_id,
        task_spec_sha256=task_spec_sha256,
        route=SidecarPrepareRouteRef(
            route_id=derive_sidecar_prepare_route_id(snapshot.route_fingerprint),
            route_fingerprint=snapshot.route_fingerprint,
        ),
        blind_packet=SidecarPrepareBlindPacketRef(
            blind_packet_id=derive_sidecar_prepare_blind_packet_id(
                packet.packet_sha256
            ),
            sha256=packet.packet_sha256,
        ),
        outputs=(
            SidecarPrepareOutputExpectation(
                output_id=(
                    SIDECAR_PREPARE_OUTPUT_ID_PREFIX
                    + _tagged_digest(
                        SIDECAR_PREPARE_OUTPUT_ID_SCHEMA,
                        {
                            **packet_binding,
                            "task_id": task.identity.task_id,
                        },
                    )
                ),
                output_contract=snapshot.output_schema.name,
                output_schema_sha256=snapshot.output_schema.sha256,
            ),
        ),
    )


def _plan_task_entry(task: SidecarPrepareTask, packet) -> dict:
    """The plan-bytes entry of one generated judge task."""

    return {
        "task_id": task.task_id,
        "role": packet.role.value,
        "route_fingerprint": task.route.route_fingerprint,
        "packet_sha256": task.blind_packet.sha256,
        "packet_decision_cutoff": packet.decision_cutoff.isoformat(),
        "packet_source_sha256": packet.source_sha256,
        "task_spec_sha256": task.task_spec_sha256,
        "outputs": [
            {
                "output_id": output.output_id,
                "output_contract": output.output_contract,
                "output_schema_sha256": output.output_schema_sha256,
            }
            for output in task.outputs
        ],
    }


def _non_ready_plan_candidate(candidate: PrepareCandidateFact) -> dict:
    """The plan-bytes entry of one evaluated non-ready candidate.

    Source/cutoff insufficiency is never erased: the exact typed
    unjudgeable or terminally suppressed disposition stays explicit in
    the work-plan bytes even though it yields no task.
    """

    return _candidate_payload(candidate)


def _render_work_plan_bytes(
    *,
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    facts: DailyReviewPrepareFactSet,
    plan_candidates: list,
    code_revision: str,
) -> bytes:
    """Render the one canonical UTF-8 JSON work-plan byte string.

    Sorted keys, compact separators, ``ensure_ascii=False``, and
    explicit arrays preserving every semantic tuple order. The payload
    covers the occurrence/parent/sequence-1 INTENT identity, the
    fact-set version and fingerprint, every ordered source fact, every
    ordered candidate including non-ready dispositions and the
    explicit zero-candidate representation, both generated tasks per
    ready candidate in fixed A/B order, and the code revision.
    """

    identity = occurrence.parent_job.identity
    return _canonical_json(
        {
            "$schema": SIDECAR_PREPARE_WORK_PLAN_PAYLOAD_SCHEMA,
            "work_plan_version": DAILY_REVIEW_PREPARE_WORK_PLAN_VERSION,
            "assembler_contract_version": (
                DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
            ),
            "occurrence": {
                "occurrence_id": occurrence.occurrence_id,
                "parent_job_identity": {
                    "job_id": identity.job_id,
                    "job_type": identity.job_type,
                    "subject_type": identity.subject_type.value,
                    "subject_id": identity.subject_id,
                    "idempotency_key": identity.idempotency_key,
                },
                "parent_job_fingerprint": occurrence.parent_job_fingerprint,
                "intent": {
                    "checkpoint_id": intent.checkpoint_id,
                    "semantic_fingerprint": intent.semantic_fingerprint,
                    "operation_key": intent.operation_key,
                    "idempotency_key": intent.idempotency_key,
                    "occurred_at": intent.occurred_at.isoformat(),
                    "evidence": [
                        {"ref": item.ref, "sha256": item.sha256}
                        for item in intent.evidence
                    ],
                },
            },
            "fact_set": {
                "fact_set_version": facts.contract_version,
                "occurrence_id": facts.occurrence_id,
                "parent_job_fingerprint": facts.parent_job_fingerprint,
                "intent_checkpoint_id": facts.intent_checkpoint_id,
                "intent_fingerprint": facts.intent_fingerprint,
                "fact_set_fingerprint": facts.fact_set_fingerprint,
                "evaluated_candidate_count": facts.evaluated_candidate_count,
            },
            "sources": [
                [fact.source_id, fact.source_sha256] for fact in facts.source_facts
            ],
            "candidates": plan_candidates,
            "code_revision": code_revision,
        }
    ).encode("utf-8")


def _work_plan_ref(
    occurrence: DailyReviewSidecarOccurrence, work_plan_sha256: str
) -> str:
    """Derive the opaque bounded work-plan ref; never a path."""

    return SIDECAR_PREPARE_WORK_PLAN_REF_PREFIX + _tagged_digest(
        SIDECAR_PREPARE_WORK_PLAN_REF_SCHEMA,
        {
            "occurrence_id": occurrence.occurrence_id,
            "work_plan_sha256": work_plan_sha256,
        },
    )


def _source_input_ref(fact: PrepareSourceFact) -> SidecarPrepareInputRef:
    """Derive the ordered C1 input ref of one source fact.

    Module-derived ids and content-addressed refs from the exact
    source identity plus digest; the caller supplies only those two
    values.
    """

    payload = {
        "source_id": fact.source_id,
        "source_sha256": fact.source_sha256,
    }
    return SidecarPrepareInputRef(
        input_id=(
            SIDECAR_PREPARE_SOURCE_INPUT_ID_PREFIX
            + _tagged_digest(SIDECAR_PREPARE_SOURCE_INPUT_ID_SCHEMA, payload)
        ),
        ref=(
            SIDECAR_PREPARE_SOURCE_REF_PREFIX
            + _tagged_digest(SIDECAR_PREPARE_SOURCE_REF_SCHEMA, payload)
        ),
        sha256=fact.source_sha256,
    )


def _source_artifact_ref(fact: PrepareSourceFact) -> ArtifactRef:
    """The task input artifact ref of one candidate source fact.

    The exact same content-addressed ref derived for the manifest
    inputs, so the plan, manifest, and task evidence name one source
    identity.
    """

    return _ARTIFACT_REF_TYPE(
        ref=(
            SIDECAR_PREPARE_SOURCE_REF_PREFIX
            + _tagged_digest(
                SIDECAR_PREPARE_SOURCE_REF_SCHEMA,
                {
                    "source_id": fact.source_id,
                    "source_sha256": fact.source_sha256,
                },
            )
        ),
        sha256=fact.source_sha256,
    )


def _packet_artifact_ref(packet: PrepareBlindPacketFact) -> ArtifactRef:
    """Derive the content-addressed task artifact ref of one packet."""

    return _ARTIFACT_REF_TYPE(
        ref=(
            SIDECAR_PREPARE_PACKET_REF_PREFIX
            + _tagged_digest(
                SIDECAR_PREPARE_PACKET_REF_SCHEMA,
                {
                    "role": packet.role.value,
                    "packet_sha256": packet.packet_sha256,
                    "decision_cutoff": packet.decision_cutoff.isoformat(),
                    "source_sha256": packet.source_sha256,
                },
            )
        ),
        sha256=packet.packet_sha256,
    )


def _task_binding_payload(
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    candidate: PrepareCandidateFact,
) -> dict:
    """The shared identity-binding payload of one candidate's tasks."""

    return {
        "occurrence_id": occurrence.occurrence_id,
        "parent_job_id": occurrence.parent_job.identity.job_id,
        "intent_checkpoint_id": intent.checkpoint_id,
        "intent_fingerprint": intent.semantic_fingerprint,
        "candidate_ordinal": candidate.ordinal,
        "candidate_id": candidate.candidate_id,
        "candidate_source_sha256": candidate.source_sha256,
    }


def _fact_set_payload(facts: DailyReviewPrepareFactSet) -> dict:
    """The canonical domain-separated fact-set fingerprint payload.

    Covers the version, the exact occurrence/parent/intent bindings,
    the ordered sources, the declared count, and every ordered
    candidate field.
    """

    return {
        "$schema": SIDECAR_PREPARE_FACT_SET_FINGERPRINT_SCHEMA,
        "fact_set_version": facts.contract_version,
        "occurrence_id": facts.occurrence_id,
        "parent_job_fingerprint": facts.parent_job_fingerprint,
        "intent_checkpoint_id": facts.intent_checkpoint_id,
        "intent_fingerprint": facts.intent_fingerprint,
        "sources": [
            [fact.source_id, fact.source_sha256] for fact in facts.source_facts
        ],
        "evaluated_candidate_count": facts.evaluated_candidate_count,
        "candidates": [_candidate_payload(candidate) for candidate in facts.candidates],
    }


def _candidate_payload(candidate: PrepareCandidateFact) -> dict:
    """The canonical payload of one ordered candidate: every field."""

    return {
        "ordinal": candidate.ordinal,
        "candidate_id": candidate.candidate_id,
        "source_sha256": candidate.source_sha256,
        "disposition": candidate.disposition.value,
        "decision_cutoff": _optional_iso(candidate.decision_cutoff),
        "deadline": _optional_iso(candidate.deadline),
        "blind_packets": [
            {
                "role": packet.role.value,
                "packet_sha256": packet.packet_sha256,
                "decision_cutoff": packet.decision_cutoff.isoformat(),
                "source_sha256": packet.source_sha256,
            }
            for packet in candidate.blind_packets
        ],
    }


def _optional_iso(value: datetime | None):
    """The canonical optional-datetime encoding: exact ISO or ``None``."""

    return None if value is None else value.isoformat()


def _tagged_digest(schema: str, payload: dict) -> str:
    """SHA-256 over one domain-separated canonical JSON payload.

    The ``$schema`` tag is prepended by this helper alone and internal
    payloads never carry their own ``$schema`` key, so every identity
    derivation is uniquely domain-separated. Canonical JSON only —
    delimiter concatenation and ``repr`` are forbidden.
    """

    return _sha256_hex(_canonical_json({"$schema": schema, **payload}))


def _canonical_json(payload: object) -> str:
    """Deterministic JSON: sorted keys, compact, unicode kept."""

    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha256_hex(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(payload: bytes) -> str:
    return sha256(payload).hexdigest()


def _assembly_reject(message: str) -> NoReturn:
    """Raise the one typed fixed-secret-safe assembly rejection."""

    raise SidecarPrepareAssemblyRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        _reject(f"{name} must be bounded non-empty text")


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_code_revision(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 40
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase Git commit identity")
