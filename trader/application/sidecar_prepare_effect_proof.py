"""V3-04V3c3b deterministic PREPARE effect-proof foundation.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-03-v3-04v3c3b-prepare-effect-proof-foundation-plan.md``
is authoritative; this docstring maps it to code): one deterministic
read-only verifier may mint one strict immutable content-addressed
proof that the one committed V3-04V3c1
``SidecarPrepareManifestRecord`` of one exact daily-review sidecar
occurrence — whose checkpoint prefix is exactly the one sequence-1
PREPARE ``INTENT`` row under current ``RUNNING`` ownership — is
exactly the V3-04V3c2a manifest reconstructed by replaying the
genuine V3-04V3c3a fact producer over one strict bounded evidence
bundle bound to that exact INTENT. The verifier independently reads
exactly one current ``DailyReviewSidecarOccurrence``, exactly one
committed C1 record, and exactly one bounded evidence bundle through
one narrow injected read-only
:class:`SidecarPrepareEffectProofSource` protocol, and every request
field is an expectation checked against that loaded durable truth,
never caller authority.

The proof proves only that narrow replay-equivalence contract. It
does not prove that the bounded inventory discovered every real-world
source or candidate (#260 is explicitly not consumed), any fairness
or capacity property (#229), that a ``COMPLETED`` checkpoint exists
or may be appended (a separately contracted later slice owns that
proof-gated append), that any spawned work ran, that the parent job
is complete or healthy, or that delivery is authorized: this module
appends nothing, executes no phase, invokes no Agent backend, writes
no file/database/network, and decides no completeness, semantic
GREEN/DEGRADED, Product Control, or delivery question.

The frozen :class:`VerifySidecarPrepareEffectRequest` carries only
expected bindings — the exact contract/verifier version and prepare
verifier identity, the occurrence id, the exact parent
``JobIdentity``/fingerprint, the exact INTENT checkpoint
id/fingerprint, the exact ``PREPARE`` phase, the INTENT
operation/idempotency keys, the exact ordered evidence tuple, and
the expected committed manifest identity/fingerprint — never a fact
set, bare c2a result, manifest value, capture bytes, digest to
trust, mapping, boolean, path, free text, gateway/process/runtime
object, or success flag. The frozen derived source effect facts
(:class:`SidecarPrepareSourceEffectFact`) and the proof
(:class:`SidecarPrepareEffectProof`) are strict, non-coercing, and
hashable; the proof reuses the existing exact c2a fact classes for
its ordered candidates (with their nested role-bound packet facts)
and carries the exact committed
``DailyReviewSidecarPrepareManifest`` as the single source of truth
for the c2a work-plan digest/identity and the complete ordered
work-item/task/output set. The canonical proof fingerprint covers
every proof semantic except the derived id/fingerprint and the
private capability, and the separately domain-separated proof id is
derived from the exact intent checkpoint id plus that fingerprint.
Direct construction cannot mint a usable proof: the exact proof
class requires the module-private verifier capability bound by
object identity to exactly one original proof object and to its
complete semantics, and like the existing Gateway/routing
authorities this is a supported-Python-API boundary, not a sandbox
against reflection.

Every rejection is the one typed fixed-secret-safe
:class:`SidecarPrepareEffectProofRejection`: absence, source
failure, inexact source values, manifest multiplicity, ownership or
time fence drift, expected-identity drift, replay failure, and
manifest inequality remain distinct fail-closed fixed-text outcomes
(L-012/L-013), the typed c3a production and c2a assembly rejections
raised inside the replay are normalized to this boundary's typed
rejection, exception chaining is suppressed, and no source value,
ref, hash, path, payload, claim token, or exception text appears in
any error or ``repr``. The current claim token is read once from
the loaded parent and passed only into the replayed c2a request
whose field is ``repr``-excluded — never recorded in the proof,
fingerprinted, or echoed (L-010). This module imports only the
standard library, public pure ``trader.jobs`` sidecar/C1 values
(including the manifest record), and the public operations and fact
classes of the sibling ``sidecar_prepare_fact_producer`` and
``sidecar_prepare_assembler`` modules; no persistence, the c2b
persistence application, the collect proof/completion modules, a
concrete repository, Agent gateway/backend/transport, V2 code,
filesystem/path/environment, runtime/Prefect/scheduler, Product
Control, CLI/Web, prompt/cron/config, strategy, risk, approval,
execution, settlement, fairness, capacity, or delivery module is
imported, and it defines no concrete database adapter or composition
root — a later adapter must prove these reads come from one
validated isolated V3 store/snapshot without widening this API.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.application.sidecar_prepare_assembler import (
    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
    AssembleSidecarPrepareManifestRequest,
    PrepareCandidateFact,
    assemble_sidecar_prepare_manifest,
)
from trader.application.sidecar_prepare_fact_producer import (
    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
    PrepareCapturedSource,
    PrepareSourceInventoryEntry,
    ProduceDailyReviewPrepareFactsRequest,
    produce_daily_review_prepare_facts,
)
from trader.jobs import (
    DailyReviewSidecarOccurrence,
    DailyReviewSidecarPrepareManifest,
    JobIdentity,
    JobStatus,
    SidecarCheckpointKind,
    SidecarCheckpointProgress,
    SidecarOperationalPrerequisite,
    SidecarPhase,
    SidecarPrepareManifestRecord,
    project_daily_review_sidecar_continuation,
)
from trader.jobs.daily_review_sidecar import (
    SIDECAR_IDENTIFIER_MAX_LENGTH,
    SidecarEvidenceRef,
)

#: Exact contract version of this prepare effect-proof family.
SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION = 1

#: Exact closed version of the prepare c3a/c2a/c1 replay verifier.
SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION = 1

#: Domain-separation tag of the canonical proof-fingerprint payload.
SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.prepare-effect-proof.fingerprint.v1"
)

#: Domain-separation tag of the canonical proof-id payload.
SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA = (
    "v3.daily-review-sidecar.prepare-effect-proof.identity.v1"
)

#: Opaque fixed prefix of every derived prepare effect-proof id.
SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX = "drspepp_"

_HEX_DIGITS = frozenset("0123456789abcdef")

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "proof source; no prepare effect proof can be minted"
)

_PREPARE_INTENT_PREFIX_TEXT = (
    "the occurrence prefix is not the exact sequence-1 prepare intent "
    "under current running ownership; no late proof after the chain "
    "advanced"
)

_BINDING_TEXT = (
    "the request does not equal the persisted prepare intent binding; "
    "the durable facts win"
)

_SOURCE_FAILURE_TEXT = (
    "the proof source failed; no prepare effect proof can be minted"
)

_INEXACT_SOURCE_TEXT = (
    "the proof source returned an inexact value; no prepare effect "
    "proof can be minted"
)

_ABSENT_MANIFEST_TEXT = (
    "no committed prepare manifest record exists for this occurrence; "
    "no prepare effect proof can be minted"
)

_DUPLICATE_MANIFEST_TEXT = (
    "more than one committed prepare manifest record exists; "
    "conflicting durable facts cannot prove one prepare effect"
)

_MANIFEST_BINDING_TEXT = (
    "the committed prepare manifest does not bind the exact durable "
    "prepare scene; the durable facts win"
)

_OWNERSHIP_FENCE_TEXT = (
    "the committed prepare manifest record fails the current ownership "
    "or time fences; the durable facts win"
)

_EXPECTED_MANIFEST_TEXT = (
    "the expected prepare manifest identity does not equal the "
    "committed manifest; the durable facts win"
)

_ABSENT_EVIDENCE_TEXT = (
    "the bounded prepare effect evidence bundle is absent from this "
    "proof source; no prepare effect proof can be minted"
)

_REPLAY_TEXT = (
    "the authoritative prepare producers rejected the replay; no "
    "prepare effect proof can be minted"
)

_MANIFEST_INEQUALITY_TEXT = (
    "the reconstructed prepare manifest does not equal the committed "
    "manifest in full; the durable facts win"
)

_NOT_GENUINE_PROOF_TEXT = (
    "the supplied value is not an exact genuine prepare effect proof "
    "minted by the verifier over proven durable facts"
)


class SidecarPrepareEffectVerifierIdentity(StrEnum):
    """Closed identity of one supported prepare effect verifier.

    One member today: the replay verifier proving that the committed
    C1 manifest of one exact sequence-1 PREPARE INTENT scene is the
    deterministic c3a-plus-c2a reconstruction over the bounded
    evidence bundle. Adding a member requires a new reviewed
    authority boundary and contract version, never a silent
    reinterpretation of this one.
    """

    PREPARE_C3A_C2A_C1_REPLAY = "prepare.c3a-c2a-c1-replay"


class SidecarPrepareEffectProofRejection(Exception):
    """One typed fixed-secret-safe fail-closed proof outcome.

    The fixed message text names only the failure category: a
    rejected source value, ref, hash, path, payload, claim token, or
    source exception text is never echoed, and ``from None`` at every
    raise site suppresses exception chaining so no value-bearing
    failure can travel into any traceback or log rendering.
    """


@dataclass(frozen=True, slots=True)
class VerifySidecarPrepareEffectRequest:
    """One immutable prepare effect verification request.

    Every field is an expected binding the verifier independently
    proves against the exact persisted sequence-1 PREPARE INTENT,
    its parent occurrence, and the one committed C1 manifest: the
    exact contract/verifier version and prepare verifier identity,
    the occurrence id, the exact parent ``JobIdentity`` and
    fingerprint, the exact INTENT checkpoint id/fingerprint, the
    exact ``PREPARE`` phase, the INTENT operation/idempotency keys,
    the exact ordered non-empty evidence tuple, and the expected
    manifest identity/fingerprint. No field can carry a fact set, an
    assembly result, a manifest value, capture bytes, a digest to
    trust, a mapping, boolean, path, free text, gateway/process/
    runtime object, or success flag.
    """

    proof_contract_version: int
    verifier_identity: SidecarPrepareEffectVerifierIdentity
    verifier_version: int
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    intent_checkpoint_id: str
    intent_fingerprint: str
    phase: SidecarPhase
    intent_idempotency_key: str
    operation_key: str
    evidence: tuple[SidecarEvidenceRef, ...]
    expected_manifest_id: str
    expected_manifest_fingerprint: str

    def __post_init__(self) -> None:
        _require_exact_version(
            "proof_contract_version",
            self.proof_contract_version,
            SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        )
        if type(self.verifier_identity) is not (
            SidecarPrepareEffectVerifierIdentity
        ):
            _reject("verifier_identity must be a verifier identity member")
        if (
            self.verifier_identity
            is not SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
        ):
            _reject("verifier_identity must be the prepare replay verifier")
        _require_exact_version(
            "verifier_version",
            self.verifier_version,
            SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        )
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.parent_job_identity) is not JobIdentity:
            _reject("parent_job_identity must be a JobIdentity")
        _require_bounded_identity(self.parent_job_identity)
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        if type(self.phase) is not SidecarPhase:
            _reject("phase must be a SidecarPhase member")
        if self.phase is not SidecarPhase.PREPARE:
            _reject("phase must be the exact prepare phase")
        _require_text("intent_idempotency_key", self.intent_idempotency_key)
        _require_text("operation_key", self.operation_key)
        _require_evidence(self.evidence)
        _require_text("expected_manifest_id", self.expected_manifest_id)
        _require_hex64(
            "expected_manifest_fingerprint", self.expected_manifest_fingerprint
        )


@dataclass(frozen=True, slots=True)
class SidecarPrepareEffectEvidence:
    """One immutable strict bounded evidence bundle.

    The original c3a production input set of exactly one intent: the
    original ``source_inventory`` tuple, the ``captures`` tuple
    (whose ``content_bytes`` stay ``repr``-excluded), and the exact
    lowercase 40-hex ``code_revision`` the original assembly carried.
    The constructor enforces only exact-class/shape rules — non-empty
    tuples, exact item classes, unique source ids, bounded
    identities, lowercase hex digests, and the exact 40-hex revision;
    inventory/capture coverage and digest authentication are proven
    by the genuine c3a replay, never by the source or here.
    """

    source_inventory: tuple[PrepareSourceInventoryEntry, ...]
    captures: tuple[PrepareCapturedSource, ...]
    code_revision: str

    def __post_init__(self) -> None:
        if type(self.source_inventory) is not tuple or not self.source_inventory:
            _reject(
                "source_inventory must be a non-empty tuple of inventory entries"
            )
        inventory_ids: set[str] = set()
        for entry in self.source_inventory:
            if type(entry) is not PrepareSourceInventoryEntry:
                _reject(
                    "source_inventory items must be "
                    "PrepareSourceInventoryEntry values"
                )
            if entry.source_id in inventory_ids:
                _reject("source ids must be unique within the evidence inventory")
            inventory_ids.add(entry.source_id)
        if type(self.captures) is not tuple or not self.captures:
            _reject("captures must be a non-empty tuple of captured sources")
        capture_ids: set[str] = set()
        for capture in self.captures:
            if type(capture) is not PrepareCapturedSource:
                _reject("captures items must be PrepareCapturedSource values")
            if capture.source_id in capture_ids:
                _reject("source ids must be unique within the evidence captures")
            capture_ids.add(capture.source_id)
        _require_code_revision("code_revision", self.code_revision)


class SidecarPrepareEffectProofSource(Protocol):
    """The narrow read-only proof-source protocol (V3-04V3c3b).

    One trusted strict durable read boundary exposing exactly three
    reads: the strictly reconstructed sidecar occurrence, the exact
    tuple of committed C1 prepare manifest records for one
    occurrence, and the one bounded evidence bundle of one intent
    checkpoint. ``get_prepare_manifests`` deliberately returns an
    exact tuple — not a single record or ``None`` — so multiplicity
    is visible: zero records is absence, two or more are duplicate or
    conflicting durable facts, and both reject rather than being
    hidden behind a collapsed read. It returns only the existing
    immutable public value classes — never mappings, booleans, status
    strings, raw rows, arbitrary objects, or proof values — and
    raises no value-bearing error the verifier would surface. This
    module defines no concrete adapter: a later adapter must prove
    these reads come from one validated isolated V3 store/snapshot
    without widening this API.
    """

    def get_occurrence(
        self, occurrence_id: str
    ) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def get_prepare_manifests(
        self, occurrence_id: str
    ) -> tuple[SidecarPrepareManifestRecord, ...]:
        """Return every exact committed manifest record of one occurrence."""
        ...

    def get_prepare_effect_evidence(
        self, intent_checkpoint_id: str
    ) -> SidecarPrepareEffectEvidence | None:
        """Return the one bounded evidence bundle of one intent, or ``None``."""
        ...


@dataclass(frozen=True, slots=True)
class SidecarPrepareSourceEffectFact:
    """One immutable derived per-source effect fact of the proof.

    The one new derived record because no existing value binds, for
    one source, the original captured digest, the derived cutoff-safe
    decision-source digest (which equals ``manifest_input_sha256``),
    and the committed manifest input identity/ref. One fact exists
    per inventory source in the c3a canonical sorted-source order,
    which is exactly the committed manifest's ordered input order.
    """

    source_id: str
    captured_sha256: str
    decision_source_sha256: str
    manifest_input_id: str
    manifest_input_ref: str
    manifest_input_sha256: str

    def __post_init__(self) -> None:
        _require_text("source_id", self.source_id)
        _require_hex64("captured_sha256", self.captured_sha256)
        _require_hex64("decision_source_sha256", self.decision_source_sha256)
        _require_text("manifest_input_id", self.manifest_input_id)
        _require_text("manifest_input_ref", self.manifest_input_ref)
        _require_hex64("manifest_input_sha256", self.manifest_input_sha256)
        if self.decision_source_sha256 != self.manifest_input_sha256:
            _reject(
                "the decision-source digest must equal the committed "
                "manifest input digest"
            )


class _ProofMintToken:
    """Module-private construction token for the verifier capability."""

    __slots__ = ()


_PROOF_MINT_TOKEN = _ProofMintToken()


class _ProofCapability:
    """Module-private verifier capability minted only by this module.

    Bound by object identity to the complete immutable semantics of
    exactly one original :class:`SidecarPrepareEffectProof` — every
    public field — and to that one proof object, so a capability
    replayed against a second equal-semantics value, an exact-class
    clone, or a reflectively mutated field carries no proof. The one
    genuine construction performs the first and only bind;
    revalidating that same original object is a no-op; every other
    object rejects. A subclass never claims the binding and is
    already rejected by every exact-class gate. It is immutable
    under ordinary supported Python operations: attribute assignment
    and deletion reject with fixed text. It has no public
    constructor, factory, or export; like every authority boundary
    here this is a supported-Python-API marker, not a sandbox
    against reflection.
    """

    __slots__ = (
        "_proof_contract_version",
        "_verifier_identity",
        "_verifier_version",
        "_occurrence_id",
        "_parent_job_identity",
        "_parent_job_fingerprint",
        "_intent_checkpoint_id",
        "_intent_fingerprint",
        "_phase",
        "_intent_idempotency_key",
        "_operation_key",
        "_evidence",
        "_manifest",
        "_authorized_attempt_count",
        "_accepted_at",
        "_recorded_at",
        "_fact_set_fingerprint",
        "_artifact_set_fingerprint",
        "_source_effect_facts",
        "_candidates",
        "_code_revision",
        "_proof",
    )

    def __init__(
        self,
        token: _ProofMintToken,
        *,
        proof_contract_version: int,
        verifier_identity: SidecarPrepareEffectVerifierIdentity,
        verifier_version: int,
        occurrence_id: str,
        parent_job_identity: JobIdentity,
        parent_job_fingerprint: str,
        intent_checkpoint_id: str,
        intent_fingerprint: str,
        phase: SidecarPhase,
        intent_idempotency_key: str,
        operation_key: str,
        evidence: tuple[SidecarEvidenceRef, ...],
        manifest: DailyReviewSidecarPrepareManifest,
        authorized_attempt_count: int,
        accepted_at: datetime,
        recorded_at: datetime,
        fact_set_fingerprint: str,
        artifact_set_fingerprint: str,
        source_effect_facts: tuple[SidecarPrepareSourceEffectFact, ...],
        candidates: tuple[PrepareCandidateFact, ...],
        code_revision: str,
    ) -> None:
        if token is not _PROOF_MINT_TOKEN:
            _reject("the proof capability is minted only by the verifier")
        object.__setattr__(self, "_proof_contract_version", proof_contract_version)
        object.__setattr__(self, "_verifier_identity", verifier_identity)
        object.__setattr__(self, "_verifier_version", verifier_version)
        object.__setattr__(self, "_occurrence_id", occurrence_id)
        object.__setattr__(self, "_parent_job_identity", parent_job_identity)
        object.__setattr__(self, "_parent_job_fingerprint", parent_job_fingerprint)
        object.__setattr__(self, "_intent_checkpoint_id", intent_checkpoint_id)
        object.__setattr__(self, "_intent_fingerprint", intent_fingerprint)
        object.__setattr__(self, "_phase", phase)
        object.__setattr__(self, "_intent_idempotency_key", intent_idempotency_key)
        object.__setattr__(self, "_operation_key", operation_key)
        object.__setattr__(self, "_evidence", evidence)
        object.__setattr__(self, "_manifest", manifest)
        object.__setattr__(self, "_authorized_attempt_count", authorized_attempt_count)
        object.__setattr__(self, "_accepted_at", accepted_at)
        object.__setattr__(self, "_recorded_at", recorded_at)
        object.__setattr__(self, "_fact_set_fingerprint", fact_set_fingerprint)
        object.__setattr__(self, "_artifact_set_fingerprint", artifact_set_fingerprint)
        object.__setattr__(self, "_source_effect_facts", source_effect_facts)
        object.__setattr__(self, "_candidates", candidates)
        object.__setattr__(self, "_code_revision", code_revision)
        object.__setattr__(self, "_proof", None)

    def _bind_proof(self, proof: SidecarPrepareEffectProof) -> None:
        """Claim this capability for exactly one genuine proof object."""

        bound = self._proof
        if bound is None:
            object.__setattr__(self, "_proof", proof)
        elif bound is not proof:
            _reject(
                "the prepare effect-proof capability is bound to exactly "
                "one genuine proof"
            )

    def _matches(self, proof: SidecarPrepareEffectProof) -> bool:
        """Whether every proof field still equals the bound snapshot."""

        return (
            self._proof_contract_version == proof.proof_contract_version
            and self._verifier_identity == proof.verifier_identity
            and self._verifier_version == proof.verifier_version
            and self._occurrence_id == proof.occurrence_id
            and self._parent_job_identity == proof.parent_job_identity
            and self._parent_job_fingerprint == proof.parent_job_fingerprint
            and self._intent_checkpoint_id == proof.intent_checkpoint_id
            and self._intent_fingerprint == proof.intent_fingerprint
            and self._phase == proof.phase
            and self._intent_idempotency_key == proof.intent_idempotency_key
            and self._operation_key == proof.operation_key
            and self._evidence == proof.evidence
            and self._manifest == proof.manifest
            and self._authorized_attempt_count == proof.authorized_attempt_count
            and self._accepted_at == proof.accepted_at
            and self._recorded_at == proof.recorded_at
            and self._fact_set_fingerprint == proof.fact_set_fingerprint
            and self._artifact_set_fingerprint == proof.artifact_set_fingerprint
            and self._source_effect_facts == proof.source_effect_facts
            and self._candidates == proof.candidates
            and self._code_revision == proof.code_revision
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the proof capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the proof capability is immutable")

    def __reduce__(self) -> NoReturn:
        _reject("the proof capability is not serializable")


@dataclass(frozen=True, slots=True)
class SidecarPrepareEffectProof:
    """One immutable content-addressed prepare effect proof.

    Carries the exact verifier contract/version/identity, the derived
    proof id and fingerprint, the complete occurrence/parent/INTENT
    binding, the exact INTENT evidence tuple, the exact committed C1
    manifest, the three durable record metadata values
    (``authorized_attempt_count``, ``accepted_at``, and the
    store-observed ``recorded_at`` — never an input to manifest
    semantics), both c3a fingerprints, the ordered derived source
    effect facts, the ordered genuine replayed candidate facts with
    their nested packet facts, and the code revision. Construction
    re-derives the canonical fingerprint — covering every proof
    semantic except the id and fingerprint themselves — and the
    separately domain-separated proof id from the exact intent
    checkpoint id plus that fingerprint, independently re-proves the
    exact manifest's complete frozen semantics through the manifest
    class's own constructor invariants (the fingerprint addresses the
    manifest only through its content address, so a tampered nested
    manifest field must fail the manifest's own re-proof), and
    requires the
    module-private verifier capability bound to exactly those
    semantics: wrong, missing, reconstructed, subclass, or
    duck-typed capabilities reject, and only the exact proof class
    claims the one-object binding, so no caller value can masquerade
    as a minted proof. The capability is excluded from ``repr``,
    equality, and hash. A valid proof asserts only the narrow
    replay-equivalence contract of this module — nothing about
    global completeness, fairness, run health, a ``COMPLETED``
    checkpoint, or delivery.
    """

    proof_contract_version: int
    verifier_identity: SidecarPrepareEffectVerifierIdentity
    verifier_version: int
    proof_id: str
    proof_fingerprint: str
    occurrence_id: str
    parent_job_identity: JobIdentity
    parent_job_fingerprint: str
    intent_checkpoint_id: str
    intent_fingerprint: str
    phase: SidecarPhase
    intent_idempotency_key: str
    operation_key: str
    evidence: tuple[SidecarEvidenceRef, ...]
    manifest: DailyReviewSidecarPrepareManifest
    authorized_attempt_count: int
    accepted_at: datetime
    recorded_at: datetime
    fact_set_fingerprint: str
    artifact_set_fingerprint: str
    source_effect_facts: tuple[SidecarPrepareSourceEffectFact, ...]
    candidates: tuple[PrepareCandidateFact, ...]
    code_revision: str
    _capability: _ProofCapability | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    def __post_init__(self) -> None:
        _require_exact_version(
            "proof_contract_version",
            self.proof_contract_version,
            SIDECAR_PREPARE_EFFECT_PROOF_CONTRACT_VERSION,
        )
        if type(self.verifier_identity) is not (
            SidecarPrepareEffectVerifierIdentity
        ):
            _reject("verifier_identity must be a verifier identity member")
        if (
            self.verifier_identity
            is not SidecarPrepareEffectVerifierIdentity.PREPARE_C3A_C2A_C1_REPLAY
        ):
            _reject("verifier_identity must be the prepare replay verifier")
        _require_exact_version(
            "verifier_version",
            self.verifier_version,
            SIDECAR_PREPARE_REPLAY_VERIFIER_VERSION,
        )
        _require_proof_id("proof_id", self.proof_id)
        _require_hex64("proof_fingerprint", self.proof_fingerprint)
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.parent_job_identity) is not JobIdentity:
            _reject("parent_job_identity must be a JobIdentity")
        _require_bounded_identity(self.parent_job_identity)
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        if type(self.phase) is not SidecarPhase:
            _reject("phase must be a SidecarPhase member")
        if self.phase is not SidecarPhase.PREPARE:
            _reject("phase must be the exact prepare phase")
        _require_text("intent_idempotency_key", self.intent_idempotency_key)
        _require_text("operation_key", self.operation_key)
        _require_evidence(self.evidence)
        if type(self.manifest) is not DailyReviewSidecarPrepareManifest:
            _reject("manifest must be a DailyReviewSidecarPrepareManifest")
        # Independently re-prove the exact committed manifest's complete
        # frozen semantics through the manifest class's own single
        # source of truth. The proof fingerprint covers the manifest
        # only through its content address — the manifest id and
        # fingerprint, which transitively cover the ordered semantics
        # of an untampered value, plus the explicit work-plan digest —
        # so a reflectively mutated nested input/work-item/task/route/
        # blind-packet/output field would otherwise hide behind the
        # unchanged content-address strings (the capability snapshot
        # shares the manifest object and cannot notice either).
        # Re-running the frozen manifest invariants recomputes the
        # canonical payload and every derived identity there, never
        # duplicating the codec formula here; a structural failure
        # stays the manifest's own fixed ``ValueError`` at direct
        # construction, and the private handoff normalizes every
        # failure — including a raw error raised by a malformed nested
        # value — to the one typed fixed-secret-safe rejection.
        DailyReviewSidecarPrepareManifest.__post_init__(self.manifest)
        if (
            type(self.authorized_attempt_count) is not int
            or self.authorized_attempt_count < 1
        ):
            _reject("authorized_attempt_count must be a positive integer")
        _require_utc("accepted_at", self.accepted_at)
        _require_utc("recorded_at", self.recorded_at)
        if self.recorded_at < self.accepted_at:
            _reject(
                "recorded_at must not precede accepted_at; the store "
                "commit time never predates the acceptance it records"
            )
        _require_hex64("fact_set_fingerprint", self.fact_set_fingerprint)
        _require_hex64("artifact_set_fingerprint", self.artifact_set_fingerprint)
        if (
            type(self.source_effect_facts) is not tuple
            or not self.source_effect_facts
        ):
            _reject(
                "source_effect_facts must be a non-empty tuple of "
                "source effect facts"
            )
        source_ids: set[str] = set()
        input_ids: set[str] = set()
        input_refs: set[str] = set()
        for fact in self.source_effect_facts:
            if type(fact) is not SidecarPrepareSourceEffectFact:
                _reject("source_effect_facts items must be source effect facts")
            if fact.source_id in source_ids:
                _reject("source effect facts must not repeat a source id")
            if fact.manifest_input_id in input_ids:
                _reject("source effect facts must not repeat a manifest input id")
            if fact.manifest_input_ref in input_refs:
                _reject("source effect facts must not repeat a manifest input ref")
            source_ids.add(fact.source_id)
            input_ids.add(fact.manifest_input_id)
            input_refs.add(fact.manifest_input_ref)
        if type(self.candidates) is not tuple:
            _reject("candidates must be a tuple of candidate facts")
        candidate_ids: set[str] = set()
        packet_digests: set[str] = set()
        for ordinal, candidate in enumerate(self.candidates):
            if type(candidate) is not PrepareCandidateFact:
                _reject("candidates items must be candidate facts")
            if candidate.ordinal != ordinal:
                _reject(
                    "candidate ordinals must be the contiguous tuple order 0..N-1"
                )
            if candidate.candidate_id in candidate_ids:
                _reject("candidate ids must be unique within the proof")
            candidate_ids.add(candidate.candidate_id)
            for packet in candidate.blind_packets:
                if packet.packet_sha256 in packet_digests:
                    _reject(
                        "blind packet digests must be unique across the "
                        "entire proof; equal packets are duplicate work"
                    )
                packet_digests.add(packet.packet_sha256)
        _require_code_revision("code_revision", self.code_revision)
        if (
            _sha256_hex(
                _canonical_dumps(
                    _proof_fingerprint_payload(
                        proof_contract_version=self.proof_contract_version,
                        verifier_identity=self.verifier_identity,
                        verifier_version=self.verifier_version,
                        occurrence_id=self.occurrence_id,
                        parent_job_identity=self.parent_job_identity,
                        parent_job_fingerprint=self.parent_job_fingerprint,
                        intent_checkpoint_id=self.intent_checkpoint_id,
                        intent_fingerprint=self.intent_fingerprint,
                        phase=self.phase,
                        intent_idempotency_key=self.intent_idempotency_key,
                        operation_key=self.operation_key,
                        evidence=self.evidence,
                        manifest=self.manifest,
                        authorized_attempt_count=self.authorized_attempt_count,
                        accepted_at=self.accepted_at,
                        recorded_at=self.recorded_at,
                        fact_set_fingerprint=self.fact_set_fingerprint,
                        artifact_set_fingerprint=self.artifact_set_fingerprint,
                        source_effect_facts=self.source_effect_facts,
                        candidates=self.candidates,
                        code_revision=self.code_revision,
                    )
                )
            )
            != self.proof_fingerprint
        ):
            _reject("proof_fingerprint must match the proof semantics")
        if (
            _derive_proof_id(self.intent_checkpoint_id, self.proof_fingerprint)
            != self.proof_id
        ):
            _reject(
                "proof_id must be derived from the checkpoint id and fingerprint"
            )
        if type(self._capability) is not _ProofCapability:
            _reject(
                "a proof is minted only by the verifier over proven durable "
                "facts"
            )
        capability = self._capability
        if not capability._matches(self):
            _reject(
                "the proof capability does not match this proof's complete "
                "semantics"
            )
        # The final invariant: the capability is claimed by exactly this
        # one proof object, so an exact-class clone replaying it cannot
        # construct or revalidate, while the original re-proves
        # unchanged. Only the exact proof class claims the binding: a
        # subclass constructs unbound exactly as before and remains
        # rejected by every exact-class gate downstream.
        if type(self) is SidecarPrepareEffectProof:
            capability._bind_proof(self)


def _validate_genuine_prepare_effect_proof(
    proof: SidecarPrepareEffectProof,
) -> None:
    """Module-private genuine-proof validation handoff (V3-04V3c3b).

    The minimum private handoff the separately contracted future
    prepare sequence-2 boundary consumes before any durable read or
    append attempt. It is not exported from ``trader.application``
    and is not a second constructor. It requires the exact
    :class:`SidecarPrepareEffectProof` class — never a subclass,
    tuple, mapping, or duck type — and then re-runs the complete
    frozen proof-value invariants from their single source of truth,
    the proof class's own ``__post_init__``, over the supplied
    value's current fields: every field shape, the canonical
    fingerprint re-derivation, the separately domain-separated
    proof-id re-derivation, the exact manifest's complete frozen
    semantics re-proved through the manifest class's own constructor
    invariants (so a reflectively tampered nested manifest field
    cannot masquerade), and the private verifier capability bound
    to exactly those semantics and exactly that one object. Every
    validation failure — including a reflectively tampered field that
    would raise a raw type or attribute error inside the derivation —
    is normalized to the one typed fixed-secret-safe rejection with
    suppressed cause and context, so no source message, value, ref,
    hash, token, or secret can leak. It mints nothing and adds no
    completion behavior.
    """

    if type(proof) is not SidecarPrepareEffectProof:
        _reject_typed(_NOT_GENUINE_PROOF_TEXT)
    try:
        # The single source of truth for every proof-value invariant,
        # canonical fingerprint/proof-id derivation, and the exact
        # private capability binding, re-run over the current field
        # values of the already constructed instance.
        SidecarPrepareEffectProof.__post_init__(proof)
    except Exception:
        _reject_typed(_NOT_GENUINE_PROOF_TEXT)


class SidecarPrepareEffectVerifier:
    """The one deterministic read-only prepare verifier (V3-04V3c3b).

    Constructed over one injected
    :class:`SidecarPrepareEffectProofSource`. One
    ``verify_prepare_effect`` invocation performs the bounded flow of
    the frozen contract: strict request validation, one occurrence
    read, the exact sequence-1 PREPARE INTENT prefix and current
    ``RUNNING`` continuation-cell requirement, every request binding
    compared against the durable record and parent, one manifest
    tuple read requiring exactly one committed C1 record, the record/
    manifest scene binding and current ownership/time fences, the
    expected committed manifest identity, one bounded evidence bundle
    read, one genuine c3a production replay over the loaded
    occurrence and the bundle's exact inventory/captures, one genuine
    c2a assembly replay over that fact set with the loaded parent's
    current claim token, the record's attempt count and accepted
    time, and the bundle's code revision, the full reconstructed-to-
    committed manifest identity requirement, and — only if everything
    proves — the ordered derived source effect facts, the canonical
    proof fingerprint and separately derived proof id, and one minted
    proof through the module-private capability. There is no loop
    other than the bounded traversal of the persisted tuples, no
    retry, no mutation, no current clock, and no filesystem
    inspection; bundle iteration order cannot change semantics while
    the persisted INTENT evidence order and the canonical
    sorted-source order do.
    """

    def __init__(self, source: SidecarPrepareEffectProofSource) -> None:
        for name in (
            "get_occurrence",
            "get_prepare_manifests",
            "get_prepare_effect_evidence",
        ):
            if not callable(getattr(source, name, None)):
                raise TypeError(
                    "SidecarPrepareEffectVerifier requires a source "
                    f"exposing {name}"
                ) from None
        self._source = source

    def verify_prepare_effect(
        self, request: VerifySidecarPrepareEffectRequest
    ) -> SidecarPrepareEffectProof:
        """Prove one exact committed PREPARE manifest replay, or fail closed."""

        if type(request) is not VerifySidecarPrepareEffectRequest:
            raise TypeError(
                "verify_prepare_effect requires a "
                "VerifySidecarPrepareEffectRequest"
            ) from None
        occurrence = self._read_occurrence(request.occurrence_id)
        intent = _require_running_prepare_intent_prefix(occurrence)
        if (
            occurrence.occurrence_id != request.occurrence_id
            or occurrence.parent_job.identity != request.parent_job_identity
            or occurrence.parent_job_fingerprint != request.parent_job_fingerprint
            or intent.checkpoint_id != request.intent_checkpoint_id
            or intent.semantic_fingerprint != request.intent_fingerprint
            or intent.phase is not request.phase
            or intent.kind is not SidecarCheckpointKind.INTENT
            or intent.idempotency_key != request.intent_idempotency_key
            or intent.operation_key != request.operation_key
            or intent.evidence != request.evidence
        ):
            _reject_typed(_BINDING_TEXT)
        record = self._read_one_manifest_record(request.occurrence_id)
        _require_record_scene_and_fences(occurrence, intent, record, request)
        bundle = self._read_evidence(intent.checkpoint_id)
        production = _replay_production(occurrence, bundle)
        result = _replay_assembly(occurrence, record, bundle, production)
        _require_replay_identity(result, record, occurrence)
        source_effect_facts = _derive_source_effect_facts(record, bundle, production)
        fingerprint = _sha256_hex(
            _canonical_dumps(
                _proof_fingerprint_payload(
                    proof_contract_version=request.proof_contract_version,
                    verifier_identity=request.verifier_identity,
                    verifier_version=request.verifier_version,
                    occurrence_id=request.occurrence_id,
                    parent_job_identity=request.parent_job_identity,
                    parent_job_fingerprint=request.parent_job_fingerprint,
                    intent_checkpoint_id=request.intent_checkpoint_id,
                    intent_fingerprint=request.intent_fingerprint,
                    phase=request.phase,
                    intent_idempotency_key=request.intent_idempotency_key,
                    operation_key=request.operation_key,
                    evidence=request.evidence,
                    manifest=record.manifest,
                    authorized_attempt_count=record.authorized_attempt_count,
                    accepted_at=record.accepted_at,
                    recorded_at=record.recorded_at,
                    fact_set_fingerprint=production.fact_set.fact_set_fingerprint,
                    artifact_set_fingerprint=production.artifact_set_fingerprint,
                    source_effect_facts=source_effect_facts,
                    candidates=production.fact_set.candidates,
                    code_revision=bundle.code_revision,
                )
            )
        )
        proof_id = _derive_proof_id(request.intent_checkpoint_id, fingerprint)
        return SidecarPrepareEffectProof(
            proof_contract_version=request.proof_contract_version,
            verifier_identity=request.verifier_identity,
            verifier_version=request.verifier_version,
            proof_id=proof_id,
            proof_fingerprint=fingerprint,
            occurrence_id=request.occurrence_id,
            parent_job_identity=request.parent_job_identity,
            parent_job_fingerprint=request.parent_job_fingerprint,
            intent_checkpoint_id=request.intent_checkpoint_id,
            intent_fingerprint=request.intent_fingerprint,
            phase=request.phase,
            intent_idempotency_key=request.intent_idempotency_key,
            operation_key=request.operation_key,
            evidence=request.evidence,
            manifest=record.manifest,
            authorized_attempt_count=record.authorized_attempt_count,
            accepted_at=record.accepted_at,
            recorded_at=record.recorded_at,
            fact_set_fingerprint=production.fact_set.fact_set_fingerprint,
            artifact_set_fingerprint=production.artifact_set_fingerprint,
            source_effect_facts=source_effect_facts,
            candidates=production.fact_set.candidates,
            code_revision=bundle.code_revision,
            _capability=_ProofCapability(
                _PROOF_MINT_TOKEN,
                proof_contract_version=request.proof_contract_version,
                verifier_identity=request.verifier_identity,
                verifier_version=request.verifier_version,
                occurrence_id=request.occurrence_id,
                parent_job_identity=request.parent_job_identity,
                parent_job_fingerprint=request.parent_job_fingerprint,
                intent_checkpoint_id=request.intent_checkpoint_id,
                intent_fingerprint=request.intent_fingerprint,
                phase=request.phase,
                intent_idempotency_key=request.intent_idempotency_key,
                operation_key=request.operation_key,
                evidence=request.evidence,
                manifest=record.manifest,
                authorized_attempt_count=record.authorized_attempt_count,
                accepted_at=record.accepted_at,
                recorded_at=record.recorded_at,
                fact_set_fingerprint=production.fact_set.fact_set_fingerprint,
                artifact_set_fingerprint=production.artifact_set_fingerprint,
                source_effect_facts=source_effect_facts,
                candidates=production.fact_set.candidates,
                code_revision=bundle.code_revision,
            ),
        )

    def _read_occurrence(
        self, occurrence_id: str
    ) -> DailyReviewSidecarOccurrence:
        occurrence = self._call_source(
            lambda source: source.get_occurrence(occurrence_id)
        )
        if occurrence is None:
            _reject_typed(_ABSENT_OCCURRENCE_TEXT)
        if type(occurrence) is not DailyReviewSidecarOccurrence:
            _reject_typed(_INEXACT_SOURCE_TEXT)
        return occurrence

    def _read_one_manifest_record(
        self, occurrence_id: str
    ) -> SidecarPrepareManifestRecord:
        records = self._call_source(
            lambda source: source.get_prepare_manifests(occurrence_id)
        )
        if type(records) is not tuple:
            _reject_typed(_INEXACT_SOURCE_TEXT)
        if not records:
            _reject_typed(_ABSENT_MANIFEST_TEXT)
        if len(records) > 1:
            _reject_typed(_DUPLICATE_MANIFEST_TEXT)
        record = records[0]
        if type(record) is not SidecarPrepareManifestRecord:
            _reject_typed(_INEXACT_SOURCE_TEXT)
        return record

    def _read_evidence(
        self, intent_checkpoint_id: str
    ) -> SidecarPrepareEffectEvidence:
        bundle = self._call_source(
            lambda source: source.get_prepare_effect_evidence(
                intent_checkpoint_id
            )
        )
        if bundle is None:
            _reject_typed(_ABSENT_EVIDENCE_TEXT)
        if type(bundle) is not SidecarPrepareEffectEvidence:
            _reject_typed(_INEXACT_SOURCE_TEXT)
        return bundle

    def _call_source(self, read):
        """Run one source read; suppress every source exception text."""

        try:
            return read(self._source)
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)


def _require_running_prepare_intent_prefix(
    occurrence: DailyReviewSidecarOccurrence,
):
    """Require the exact sequence-1 PREPARE INTENT under running ownership.

    The checkpoint prefix must be exactly the one sequence-1 PREPARE
    INTENT row — an empty chain, a longer chain, or any other boundary
    rejects, so no late proof after the chain advanced — and the
    V3-04V3a prefix-1 projection must be the current ``RUNNING``
    reconciliation cell exactly as the c2a assembler requires: a
    scheduled/claimed/terminal parent fails closed here and a proof
    is not a projection that could advance the prefix.
    """

    checkpoints = occurrence.checkpoints
    if len(checkpoints) != 1:
        _reject_typed(_PREPARE_INTENT_PREFIX_TEXT)
    intent = checkpoints[0]
    if (
        intent.sequence != 1
        or intent.phase is not SidecarPhase.PREPARE
        or intent.kind is not SidecarCheckpointKind.INTENT
    ):
        _reject_typed(_PREPARE_INTENT_PREFIX_TEXT)
    projection = project_daily_review_sidecar_continuation(occurrence)
    if (
        projection.progress is not SidecarCheckpointProgress.PREPARE_INTENT_COMMITTED
        or projection.operational_prerequisite
        is not SidecarOperationalPrerequisite.NONE
    ):
        _reject_typed(_PREPARE_INTENT_PREFIX_TEXT)
    return intent


def _require_record_scene_and_fences(
    occurrence: DailyReviewSidecarOccurrence,
    intent,
    record: SidecarPrepareManifestRecord,
    request: VerifySidecarPrepareEffectRequest,
) -> None:
    """Bind the committed record to the scene and current ownership fences.

    The manifest must bind the same occurrence, parent
    identity/fingerprint, and every sequence-1 intent binding
    (checkpoint id/fingerprint, operation/idempotency keys, ordered
    evidence); re-expressed against the loaded current parent, the
    parent must be currently ``RUNNING``, the record's authorized
    attempt must be the current attempt, the accepted time must sit
    inside the scheduled/lease/deadline window at or after the intent
    time, and the store-observed ``recorded_at`` must not precede
    ``accepted_at``. The request's expected manifest identity must
    equal the committed manifest's exact identity.
    """

    manifest = record.manifest
    parent = occurrence.parent_job
    if (
        manifest.occurrence_id != occurrence.occurrence_id
        or manifest.parent_job_identity != occurrence.parent_job.identity
        or manifest.parent_job_fingerprint != occurrence.parent_job_fingerprint
        or manifest.intent_checkpoint_id != intent.checkpoint_id
        or manifest.intent_fingerprint != intent.semantic_fingerprint
        or manifest.intent_operation_key != intent.operation_key
        or manifest.intent_idempotency_key != intent.idempotency_key
        or manifest.intent_evidence != intent.evidence
    ):
        _reject_typed(_MANIFEST_BINDING_TEXT)
    if parent.status is not JobStatus.RUNNING:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if record.authorized_attempt_count != parent.attempt_count:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if record.accepted_at < parent.scheduled_at:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if parent.lease_until is None or record.accepted_at >= parent.lease_until:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if record.accepted_at >= parent.deadline_at:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if record.accepted_at < intent.occurred_at:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if record.recorded_at < record.accepted_at:
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    if (
        request.expected_manifest_id != manifest.manifest_id
        or request.expected_manifest_fingerprint != manifest.manifest_fingerprint
    ):
        _reject_typed(_EXPECTED_MANIFEST_TEXT)


def _replay_production(occurrence, bundle):
    """Replay the genuine unchanged c3a producer exactly once.

    Every envelope lineage, digest authentication, bounded inventory
    completeness, hindsight fence, disposition, and ordinal/cutoff/
    deadline decision is re-made by the producer over the loaded
    occurrence and the bundle's exact inventory/captures; any
    production failure — including its typed rejection — normalizes
    to the one typed verifier rejection with no cause or context.
    """

    try:
        return produce_daily_review_prepare_facts(
            ProduceDailyReviewPrepareFactsRequest(
                producer_contract_version=(
                    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                source_inventory=bundle.source_inventory,
                captures=bundle.captures,
            )
        )
    except Exception:
        _reject_typed(_REPLAY_TEXT)


def _replay_assembly(occurrence, record, bundle, production):
    """Replay the genuine unchanged c2a assembler exactly once.

    The replayed assembly receives the loaded current occurrence, the
    loaded parent's current claim token (read once here, passed only
    into the c2a request whose field is ``repr``-excluded, never
    recorded in the proof or echoed in any error or ``repr``), the
    record's authorized attempt count, the record's accepted time,
    and the bundle's code revision. Any assembly failure — including
    its typed rejection and a non-text current claim token —
    normalizes to the one typed verifier rejection.
    """

    claim_token = occurrence.parent_job.claim_token
    if type(claim_token) is not str or not claim_token.strip():
        _reject_typed(_OWNERSHIP_FENCE_TEXT)
    try:
        return assemble_sidecar_prepare_manifest(
            AssembleSidecarPrepareManifestRequest(
                assembler_contract_version=(
                    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
                ),
                occurrence=occurrence,
                facts=production.fact_set,
                expected_attempt_count=record.authorized_attempt_count,
                occurred_at=record.accepted_at,
                claim_token=claim_token,
                code_revision=bundle.code_revision,
            )
        )
    except Exception:
        _reject_typed(_REPLAY_TEXT)


def _require_replay_identity(
    result, record: SidecarPrepareManifestRecord, occurrence
) -> None:
    """Require the reconstructed and committed manifests to be one value.

    The exact C2a manifest must equal the committed C1 manifest in
    full — including ``manifest_id``, ``manifest_fingerprint``, the
    work-plan ``plan_id``/``ref``/``sha256``, the ordered inputs, and
    every ordered work item/task/route/blind-packet/output
    expectation — and the manifest/command identities must agree with
    the committed record: the command binds exactly the reconstructed
    manifest, this occurrence, that attempt count, and that accepted
    time. Any inequality is the one typed verifier rejection.
    """

    reconstructed = result.manifest
    committed = record.manifest
    if (
        reconstructed != committed
        or reconstructed.manifest_id != committed.manifest_id
        or reconstructed.manifest_fingerprint != committed.manifest_fingerprint
        or result.work_plan_sha256 != committed.work_plan.sha256
        or reconstructed.work_plan.plan_id != committed.work_plan.plan_id
        or reconstructed.work_plan.ref != committed.work_plan.ref
        or reconstructed.inputs != committed.inputs
        or reconstructed.work_items != committed.work_items
    ):
        _reject_typed(_MANIFEST_INEQUALITY_TEXT)
    command = result.accept_command
    if (
        command.manifest is not reconstructed
        or command.occurrence_id != occurrence.occurrence_id
        or command.expected_attempt_count != record.authorized_attempt_count
        or command.occurred_at != record.accepted_at
    ):
        _reject_typed(_MANIFEST_INEQUALITY_TEXT)


def _derive_source_effect_facts(record, bundle, production):
    """Derive the ordered per-source effect facts one-to-one with the inputs.

    One fact per inventory source in the c3a canonical sorted-source
    order — exactly the committed manifest's ordered input order —
    binding the original captured digest from the loaded bundle, the
    derived cutoff-safe decision-source digest, and the committed
    manifest input identity/ref. Iteration follows the canonical
    order, never the bundle's tuple order.
    """

    captured_by_source = {
        entry.source_id: entry.captured_sha256
        for entry in bundle.source_inventory
    }
    source_facts = production.fact_set.source_facts
    inputs = record.manifest.inputs
    if len(source_facts) != len(inputs):
        _reject_typed(_MANIFEST_INEQUALITY_TEXT)
    facts = []
    for fact, manifest_input in zip(source_facts, inputs):
        if fact.source_sha256 != manifest_input.sha256:
            _reject_typed(_MANIFEST_INEQUALITY_TEXT)
        facts.append(
            SidecarPrepareSourceEffectFact(
                source_id=fact.source_id,
                captured_sha256=captured_by_source[fact.source_id],
                decision_source_sha256=fact.source_sha256,
                manifest_input_id=manifest_input.input_id,
                manifest_input_ref=manifest_input.ref,
                manifest_input_sha256=manifest_input.sha256,
            )
        )
    return tuple(facts)


def _proof_fingerprint_payload(
    *,
    proof_contract_version: int,
    verifier_identity: SidecarPrepareEffectVerifierIdentity,
    verifier_version: int,
    occurrence_id: str,
    parent_job_identity: JobIdentity,
    parent_job_fingerprint: str,
    intent_checkpoint_id: str,
    intent_fingerprint: str,
    phase: SidecarPhase,
    intent_idempotency_key: str,
    operation_key: str,
    evidence: tuple[SidecarEvidenceRef, ...],
    manifest: DailyReviewSidecarPrepareManifest,
    authorized_attempt_count: int,
    accepted_at: datetime,
    recorded_at: datetime,
    fact_set_fingerprint: str,
    artifact_set_fingerprint: str,
    source_effect_facts: tuple[SidecarPrepareSourceEffectFact, ...],
    candidates: tuple[PrepareCandidateFact, ...],
    code_revision: str,
) -> dict:
    """The domain-separated canonical proof semantics payload.

    Covers every proof semantic except the derived proof id and
    fingerprint: the verifier contract/version/identity, the complete
    occurrence/parent/INTENT binding, the ordered intent evidence,
    the committed manifest's exact content address (whose
    ``manifest_fingerprint`` transitively covers the complete ordered
    manifest semantics) plus the explicit work-plan digest, the
    durable record metadata (authorized attempt count, accepted
    time, and the store-observed recorded time), both c3a
    fingerprints, every ordered source effect fact, every ordered
    candidate fact with its nested packet facts, and the code
    revision. Ordered arrays preserve the exact tuple orders;
    ``json.dumps`` with sorted keys provides the canonical object
    spelling, never delimiter concatenation.
    """

    return {
        "$schema": SIDECAR_PREPARE_EFFECT_PROOF_FINGERPRINT_SCHEMA,
        "accepted_at": accepted_at.isoformat(),
        "artifact_set_fingerprint": artifact_set_fingerprint,
        "authorized_attempt_count": authorized_attempt_count,
        "candidates": [_candidate_payload(candidate) for candidate in candidates],
        "code_revision": code_revision,
        "evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in evidence
        ],
        "fact_set_fingerprint": fact_set_fingerprint,
        "intent_checkpoint_id": intent_checkpoint_id,
        "intent_fingerprint": intent_fingerprint,
        "intent_idempotency_key": intent_idempotency_key,
        "manifest_content_address": {
            "manifest_fingerprint": manifest.manifest_fingerprint,
            "manifest_id": manifest.manifest_id,
            "work_plan_sha256": manifest.work_plan.sha256,
        },
        "occurrence_id": occurrence_id,
        "operation_key": operation_key,
        "parent_job_fingerprint": parent_job_fingerprint,
        "parent_job_identity": {
            "idempotency_key": parent_job_identity.idempotency_key,
            "job_id": parent_job_identity.job_id,
            "job_type": parent_job_identity.job_type,
            "subject_id": parent_job_identity.subject_id,
            "subject_type": parent_job_identity.subject_type.value,
        },
        "phase": phase.value,
        "proof_contract_version": proof_contract_version,
        "recorded_at": recorded_at.isoformat(),
        "source_effect_facts": [
            {
                "captured_sha256": fact.captured_sha256,
                "decision_source_sha256": fact.decision_source_sha256,
                "manifest_input_id": fact.manifest_input_id,
                "manifest_input_ref": fact.manifest_input_ref,
                "manifest_input_sha256": fact.manifest_input_sha256,
                "source_id": fact.source_id,
            }
            for fact in source_effect_facts
        ],
        "verifier_identity": verifier_identity.value,
        "verifier_version": verifier_version,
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


def _derive_proof_id(intent_checkpoint_id: str, proof_fingerprint: str) -> str:
    """Derive the deterministic opaque proof id.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact intent checkpoint id and the proof fingerprint, carrying an
    opaque fixed prefix. The tuple is canonical JSON, never delimiter
    concatenation, so the id and digest boundaries can never alias,
    and the fingerprint and proof-id derivations use separate domain
    separators.
    """

    payload = {
        "$schema": SIDECAR_PREPARE_EFFECT_PROOF_ID_SCHEMA,
        "intent_checkpoint_id": intent_checkpoint_id,
        "proof_fingerprint": proof_fingerprint,
    }
    return SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX + _sha256_hex(
        _canonical_dumps(payload)
    )


def _canonical_dumps(payload: object) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_exact_version(name: str, value: int, expected: int) -> None:
    if type(value) is not int or value != expected:
        _reject(f"{name} must be exactly {expected}")


def _require_text(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > SIDECAR_IDENTIFIER_MAX_LENGTH
    ):
        _reject(f"{name} must be bounded non-empty text")


def _require_bounded_identity(identity: JobIdentity) -> None:
    """Revalidate every embedded parent-identity field exactly.

    The legacy ``JobIdentity`` constructor accepts str subclasses and
    unbounded text, so each embedded field is revalidated under this
    contract's exact bounded rules, mirroring the C1 manifest's own
    embedded revalidation.
    """

    _require_text("parent_job_identity.job_id", identity.job_id)
    _require_text("parent_job_identity.job_type", identity.job_type)
    _require_text("parent_job_identity.subject_id", identity.subject_id)
    _require_text(
        "parent_job_identity.idempotency_key", identity.idempotency_key
    )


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


def _require_utc(name: str, value: datetime) -> None:
    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _require_evidence(evidence: tuple[SidecarEvidenceRef, ...]) -> None:
    if type(evidence) is not tuple or not evidence:
        _reject("evidence must be a non-empty tuple of evidence refs")
    seen: set[str] = set()
    for item in evidence:
        if type(item) is not SidecarEvidenceRef:
            _reject("evidence items must be SidecarEvidenceRef values")
        if item.ref in seen:
            _reject("evidence refs must not repeat")
        seen.add(item.ref)


def _require_proof_id(name: str, value: str) -> None:
    prefix = SIDECAR_PREPARE_EFFECT_PROOF_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived prepare effect-proof id")


def _reject_typed(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe proof rejection."""

    raise SidecarPrepareEffectProofRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None
