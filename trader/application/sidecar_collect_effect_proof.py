"""V3-04V3b2a deterministic collect phase-effect proof foundation.

This module owns exactly one new application authority boundary (the
Codex-approved contract
``docs/architecture/v3-04v3b2a-collect-phase-effect-proof-foundation-plan.md``
is authoritative; this docstring maps it to code): one deterministic
read-only verifier may mint one strict immutable content-addressed
proof that every ordered C2a ``AgentAcceptanceReceipt`` output
pre-bound by one already persisted COLLECT ``INTENT`` checkpoint has an
exact C2b ``COMMITTED`` immutable publication. The verifier consumes
only the strictly reconstructed V3-04V1 sidecar occurrence/checkpoint
chain, same-authority C2a receipts, and their C2b publication records
through one narrow read-only
:class:`SidecarPhaseEffectProofSource` Protocol. Every request field is
an expected binding, never authority by assertion: the verifier
independently reloads the occurrence and requires every value to equal
the exact persisted COLLECT INTENT at the fixed sequence 5.

The proof proves only that narrow effect contract. It does not prove
that the receipt set is the globally expected judge/spawn set (#260 is
explicitly not consumed), that a run is complete or GREEN, that
finalization occurred, that delivery is authorized, or that a
``COMPLETED`` checkpoint exists or may be appended (V3-04V3b2b owns a
future proof-gated completion append): this module appends nothing,
executes no phase, invokes no Agent/Gateway/backend, writes no
file/database/network, and decides no completeness, fairness (#229),
semantic-health, Product Control, or delivery question.

The frozen :class:`VerifySidecarCollectEffectRequest` carries only
expected bindings — the exact contract/verifier version and identity,
the occurrence id, the exact parent ``JobIdentity``/fingerprint, the
exact INTENT checkpoint id/fingerprint, the exact ``COLLECT`` phase,
the INTENT operation/idempotency keys, and the exact ordered evidence
tuple (each evidence ref binding one C2a receipt id plus its semantic
fingerprint) — never a ``GatewayOutcome``, bundle, result, boolean,
process status, route-only evidence, free text, mapping, or
duck-typed proof value. The frozen derived evidence facts
(:class:`SidecarCollectPublicationFact`,
:class:`SidecarCollectReceiptFact`) and the proof
(:class:`SidecarPhaseEffectProof`) are strict, non-coercing, and
hashable; the publication commit digest is a deterministic projection
of the existing public C2b commit fact, and the proof fingerprint and
separately domain-separated proof id preserve the exact INTENT
evidence/receipt/output order. Direct construction cannot mint a
usable proof: the exact proof class requires the module-private
verifier capability bound to the complete proof semantics, and like
the existing Gateway/routing authorities this is a supported-Python-API
boundary, not a sandbox against reflection.

Every rejection is the one typed fixed-secret-safe
:class:`SidecarPhaseEffectProofRejection`: absence, source failure,
inexact source values, corrupt/inconsistent facts, and semantic
rejections remain distinct fail-closed fixed-text outcomes (L-012/
L-013), exception chaining is suppressed, and no source value, ref,
hash, path, payload, exception text, or secret sentinel appears in any
error or ``repr``. This module imports only the standard library, the
public pure ``trader.jobs`` sidecar contracts, and the public C2a/C2b
immutable persistence values; it defines no concrete database adapter
or composition root — a later adapter must prove these reads come from
one validated isolated V3 store/snapshot without widening this API.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.jobs import JobIdentity, SidecarPhase
from trader.jobs.daily_review_sidecar import (
    SIDECAR_IDENTIFIER_MAX_LENGTH,
    DailyReviewSidecarOccurrence,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
)
from trader.persistence.agent_publication import (
    AgentPublicationCommit,
    AgentPublicationRecord,
    AgentPublicationState,
    encode_publication_commit_payload,
)
from trader.persistence.agent_receipt import AgentAcceptanceReceipt

#: Exact contract version of this phase-effect proof family.
SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION = 1

#: Exact closed version of the collect C2a/C2b publications verifier.
SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION = 1

#: Domain-separation tag of the canonical proof-fingerprint payload.
SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.collect-proof.fingerprint.v1"
)

#: Domain-separation tag of the canonical proof-id payload.
SIDECAR_COLLECT_PROOF_ID_SCHEMA = (
    "v3.daily-review-sidecar.collect-proof.identity.v1"
)

#: Domain-separation tag of the canonical publication commit digest.
SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA = (
    "v3.daily-review-sidecar.collect-proof.commit-digest.v1"
)

#: Opaque fixed prefix of every derived phase-effect proof id.
SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX = "drspep_"

#: The fixed checkpoint sequence of the one COLLECT INTENT boundary.
_COLLECT_INTENT_SEQUENCE = 5

#: Maximum canonical target-identity text, mirroring the public C2b
#: commit contract (root identity plus one separator plus target path).
_TARGET_IDENTITY_MAX_LENGTH = 1281

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "proof source; no collect phase-effect proof can be minted"
)

_NO_COLLECT_INTENT_TEXT = (
    "the occurrence carries no persisted COLLECT INTENT at the fixed "
    "sequence; no collect phase-effect proof can be minted"
)

_BINDING_TEXT = (
    "the request does not equal the persisted COLLECT INTENT binding; "
    "the durable facts win"
)

_SOURCE_FAILURE_TEXT = (
    "the proof source failed; no collect phase-effect proof can be "
    "minted"
)

_INEXACT_SOURCE_TEXT = (
    "the proof source returned an inexact value; no collect "
    "phase-effect proof can be minted"
)

_ABSENT_RECEIPT_TEXT = (
    "a bound acceptance receipt is absent from the proof source; no "
    "collect phase-effect proof can be minted"
)

_RECEIPT_JOIN_TEXT = (
    "an acceptance receipt does not reconstruct its bound evidence "
    "digest; the durable facts win"
)

_RECEIPT_RECORDED_LATE_TEXT = (
    "an acceptance receipt was recorded after the COLLECT INTENT; a "
    "later receipt cannot be selected"
)

_ABSENT_PUBLICATION_TEXT = (
    "a bound acceptance receipt has no publication records in this "
    "proof source; no collect phase-effect proof can be minted"
)

_NOT_COMMITTED_TEXT = (
    "a publication record is not COMMITTED; PREPARED is never the "
    "collect effect"
)

_CROSS_RECEIPT_TEXT = (
    "a publication record does not bind its acceptance receipt; "
    "cross-receipt records cannot prove a collect effect"
)

_RECEIPT_FINGERPRINT_TEXT = (
    "a publication record does not bind the acceptance receipt "
    "fingerprint; the durable facts win"
)

_SOURCE_SET_TEXT = (
    "a publication record does not bind the complete ordered receipt "
    "outputs; the durable facts win"
)

_SELECTED_OUTPUT_TEXT = (
    "a publication record selects an output the receipt does not "
    "carry; the durable facts win"
)

_DUPLICATE_PUBLICATION_TEXT = (
    "publication records repeat a publication identity; no collect "
    "phase-effect proof can be minted"
)

_REPEATED_CLAIM_TEXT = (
    "publication records repeat one receipt output claim; every output "
    "is published exactly once"
)

_CONFLICTING_TARGET_TEXT = (
    "publication records conflict on one target identity; no collect "
    "phase-effect proof can be minted"
)

_UNCOVERED_OUTPUT_TEXT = (
    "a receipt output has no COMMITTED publication; the collect effect "
    "is not complete"
)

_COMMITTED_EARLY_TEXT = (
    "a publication committed before the COLLECT INTENT; a pre-existing "
    "publication is not the authorized collect effect"
)

_NOT_GENUINE_PROOF_TEXT = (
    "the supplied value is not an exact genuine collect phase-effect "
    "proof minted by the verifier over proven durable facts"
)


class SidecarPhaseEffectVerifierIdentity(StrEnum):
    """Closed identity of one supported phase-effect verifier.

    One member today: the collect verifier proving the C2a-receipt to
    C2b-COMMITTED-publication effect. Adding a member requires a new
    reviewed authority boundary and contract version, never a silent
    reinterpretation of this one.
    """

    COLLECT_C2A_C2B_PUBLICATIONS = "collect.c2a-c2b-publications"


class SidecarPhaseEffectProofRejection(Exception):
    """One typed fixed-secret-safe fail-closed proof outcome.

    The fixed message text names only the failure category: a rejected
    source value, ref, hash, path, payload, exception text, or secret
    is never echoed, and ``from None`` at every raise site suppresses
    exception chaining so no value-bearing failure can travel into any
    traceback or log rendering.
    """


@dataclass(frozen=True, slots=True)
class VerifySidecarCollectEffectRequest:
    """One immutable collect phase-effect verification request.

    Every field is an expected binding the verifier independently
    proves against the exact persisted COLLECT INTENT: the exact
    contract/verifier version and identity, the occurrence id, the
    exact parent ``JobIdentity`` and fingerprint, the exact INTENT
    checkpoint id/fingerprint, the exact ``COLLECT`` phase, the INTENT
    operation/idempotency keys, and the exact ordered non-empty
    evidence tuple. No field can carry a capability, outcome, boolean,
    gateway result, route evidence, snapshot, repository, clock, or
    runtime object.
    """

    proof_contract_version: int
    verifier_identity: SidecarPhaseEffectVerifierIdentity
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

    def __post_init__(self) -> None:
        _require_exact_version(
            "proof_contract_version",
            self.proof_contract_version,
            SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION,
        )
        if type(self.verifier_identity) is not (
            SidecarPhaseEffectVerifierIdentity
        ):
            _reject("verifier_identity must be a verifier identity member")
        _require_exact_version(
            "verifier_version",
            self.verifier_version,
            SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION,
        )
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.parent_job_identity) is not JobIdentity:
            _reject("parent_job_identity must be a JobIdentity")
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        if type(self.phase) is not SidecarPhase:
            _reject("phase must be a SidecarPhase member")
        if self.phase is not SidecarPhase.COLLECT:
            _reject("phase must be the exact collect phase")
        _require_text("intent_idempotency_key", self.intent_idempotency_key)
        _require_text("operation_key", self.operation_key)
        _require_evidence(self.evidence)


@dataclass(frozen=True, slots=True)
class SidecarCollectPublicationFact:
    """One immutable derived COMMITTED publication evidence fact.

    A strict projection of one exact C2b ``AgentPublicationRecord`` in
    ``COMMITTED`` state: the publication/intent/receipt identities and
    fingerprints, the one selected receipt output ref/hash, the
    canonical target identity, the PREPARED/COMMITTED times, and the
    deterministic commit digest. It is derived evidence only — it
    carries no path permission, bytes, claim token, credential, or
    downstream authority.
    """

    publication_id: str
    publication_intent_fingerprint: str
    receipt_id: str
    receipt_fingerprint: str
    output_ref: str
    output_sha256: str
    target_identity: str
    prepared_at: datetime
    committed_at: datetime
    publication_commit_digest: str

    def __post_init__(self) -> None:
        _require_text("publication_id", self.publication_id)
        _require_hex64(
            "publication_intent_fingerprint", self.publication_intent_fingerprint
        )
        _require_text("receipt_id", self.receipt_id)
        _require_hex64("receipt_fingerprint", self.receipt_fingerprint)
        _require_text("output_ref", self.output_ref)
        _require_hex64("output_sha256", self.output_sha256)
        _require_target_identity("target_identity", self.target_identity)
        _require_utc("prepared_at", self.prepared_at)
        _require_utc("committed_at", self.committed_at)
        _require_hex64(
            "publication_commit_digest", self.publication_commit_digest
        )


@dataclass(frozen=True, slots=True)
class SidecarCollectReceiptFact:
    """One immutable derived C2a receipt evidence fact.

    The exact receipt id/fingerprint/recorded time plus the exact
    ordered tuple of its publication facts in the receipt's own
    durable output order — never caller or source order. Construction
    rejects an empty tuple, inexact items, repeated publication ids or
    output claims, and any fact bound to a different receipt.
    """

    receipt_id: str
    receipt_fingerprint: str
    recorded_at: datetime
    publications: tuple[SidecarCollectPublicationFact, ...]

    def __post_init__(self) -> None:
        _require_text("receipt_id", self.receipt_id)
        _require_hex64("receipt_fingerprint", self.receipt_fingerprint)
        _require_utc("recorded_at", self.recorded_at)
        if type(self.publications) is not tuple or not self.publications:
            _reject("publications must be a non-empty tuple of facts")
        publication_ids: set[str] = set()
        output_refs: set[str] = set()
        for publication in self.publications:
            if type(publication) is not SidecarCollectPublicationFact:
                _reject("publications items must be publication facts")
            if publication.receipt_id != self.receipt_id:
                _reject(
                    "publication facts must bind the receipt fact identity"
                )
            if publication.publication_id in publication_ids:
                _reject("publication facts must not repeat a publication id")
            if publication.output_ref in output_refs:
                _reject("publication facts must not repeat an output claim")
            publication_ids.add(publication.publication_id)
            output_refs.add(publication.output_ref)


class _ProofMintToken:
    """Module-private construction token for the verifier capability."""

    __slots__ = ()


_PROOF_MINT_TOKEN = _ProofMintToken()


class _ProofMint:
    """Module-private verifier capability bound to one proof semantics.

    Minted only by this module's verifier success path — after every
    durable binding, receipt join, publication coverage, ordering, and
    time check — and bound to the exact derived proof fingerprint and
    proof id, so a capability replayed against different proof
    semantics carries no authority. It has no public constructor,
    factory, or export: the class and its token are reachable only
    outside the supported Python API, and like every authority
    boundary here this is not a sandbox against reflection. The
    binding is immutable under ordinary supported Python operations
    and never renders the semantics it binds.
    """

    __slots__ = ("_proof_fingerprint", "_proof_id")

    def __init__(
        self,
        token: _ProofMintToken,
        *,
        proof_fingerprint: str,
        proof_id: str,
    ) -> None:
        if token is not _PROOF_MINT_TOKEN:
            _reject("the proof mint capability is created only by the verifier")
        object.__setattr__(self, "_proof_fingerprint", proof_fingerprint)
        object.__setattr__(self, "_proof_id", proof_id)

    def proves(self, proof_fingerprint: str, proof_id: str) -> bool:
        """Whether this capability binds exactly this proof identity."""

        return (
            self._proof_fingerprint == proof_fingerprint
            and self._proof_id == proof_id
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the proof mint capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the proof mint capability is immutable")

    def __reduce__(self) -> NoReturn:
        _reject("the proof mint capability is not serializable")


@dataclass(frozen=True, slots=True)
class SidecarPhaseEffectProof:
    """One immutable content-addressed collect phase-effect proof.

    Carries the exact verifier contract/version/identity, the derived
    proof id and fingerprint, the complete occurrence/parent/INTENT
    binding, the exact INTENT evidence tuple, and the ordered receipt
    and publication facts. Construction re-derives the canonical
    fingerprint — covering every proof semantic except the id and
    fingerprint themselves — and the separately domain-separated proof
    id from the exact intent checkpoint id plus that fingerprint, and
    requires the module-private verifier capability bound to exactly
    those semantics: wrong, missing, reconstructed, subclass, or
    duck-typed capabilities reject, and no caller value can masquerade
    as a minted proof. The capability is excluded from ``repr``,
    equality, and hash. A valid proof asserts only the narrow effect
    contract of this module — nothing about global completeness,
    run health, completion, or delivery.
    """

    proof_contract_version: int
    verifier_identity: SidecarPhaseEffectVerifierIdentity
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
    receipt_facts: tuple[SidecarCollectReceiptFact, ...]
    _mint: _ProofMint = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        _require_exact_version(
            "proof_contract_version",
            self.proof_contract_version,
            SIDECAR_PHASE_EFFECT_PROOF_CONTRACT_VERSION,
        )
        if type(self.verifier_identity) is not (
            SidecarPhaseEffectVerifierIdentity
        ):
            _reject("verifier_identity must be a verifier identity member")
        if (
            self.verifier_identity
            is not SidecarPhaseEffectVerifierIdentity.COLLECT_C2A_C2B_PUBLICATIONS
        ):
            _reject("verifier_identity must be the collect verifier")
        _require_exact_version(
            "verifier_version",
            self.verifier_version,
            SIDECAR_COLLECT_PUBLICATION_VERIFIER_VERSION,
        )
        _require_proof_id("proof_id", self.proof_id)
        _require_hex64("proof_fingerprint", self.proof_fingerprint)
        _require_text("occurrence_id", self.occurrence_id)
        if type(self.parent_job_identity) is not JobIdentity:
            _reject("parent_job_identity must be a JobIdentity")
        _require_hex64("parent_job_fingerprint", self.parent_job_fingerprint)
        _require_text("intent_checkpoint_id", self.intent_checkpoint_id)
        _require_hex64("intent_fingerprint", self.intent_fingerprint)
        if type(self.phase) is not SidecarPhase:
            _reject("phase must be a SidecarPhase member")
        if self.phase is not SidecarPhase.COLLECT:
            _reject("phase must be the exact collect phase")
        _require_text("intent_idempotency_key", self.intent_idempotency_key)
        _require_text("operation_key", self.operation_key)
        _require_evidence(self.evidence)
        if type(self.receipt_facts) is not tuple or not self.receipt_facts:
            _reject("receipt_facts must be a non-empty tuple of receipt facts")
        receipt_ids: set[str] = set()
        publication_ids: set[str] = set()
        output_claims: set[tuple[str, str]] = set()
        target_identities: set[str] = set()
        for fact in self.receipt_facts:
            if type(fact) is not SidecarCollectReceiptFact:
                _reject("receipt_facts items must be receipt facts")
            if fact.receipt_id in receipt_ids:
                _reject("receipt facts must not repeat a receipt id")
            receipt_ids.add(fact.receipt_id)
            for publication in fact.publications:
                if publication.publication_id in publication_ids:
                    _reject("receipt facts must not repeat a publication id")
                claim = (fact.receipt_id, publication.output_ref)
                if claim in output_claims:
                    _reject("receipt facts must not repeat an output claim")
                if publication.target_identity in target_identities:
                    _reject("receipt facts must not repeat a target identity")
                publication_ids.add(publication.publication_id)
                output_claims.add(claim)
                target_identities.add(publication.target_identity)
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
                        receipt_facts=self.receipt_facts,
                    )
                )
            )
            != self.proof_fingerprint
        ):
            _reject("proof_fingerprint must match the proof semantics")
        if (
            _derive_proof_id(
                self.intent_checkpoint_id, self.proof_fingerprint
            )
            != self.proof_id
        ):
            _reject("proof_id must be derived from the checkpoint id and fingerprint")
        if type(self._mint) is not _ProofMint or not self._mint.proves(
            self.proof_fingerprint, self.proof_id
        ):
            _reject(
                "a proof is minted only by the verifier over proven durable "
                "facts"
            )


def _validate_genuine_collect_proof(
    proof: SidecarPhaseEffectProof,
) -> None:
    """Module-private genuine-proof validation handoff (V3-04V3b2b).

    The minimum private handoff the one sibling application completion
    service consumes before any durable read or append attempt. It
    requires the exact proof class (never a subclass, mapping, tuple,
    duck type, or scalar) and then re-runs the complete frozen
    proof-value invariants from their single source of truth — the
    proof class's own ``__post_init__`` — over the supplied value's
    current fields: every exact field shape (so an equal-valued
    subclass of the parent identity, an evidence ref, a receipt fact,
    or any text/tuple field rejects exactly as at construction), the
    frozen proof contract version, the collect verifier identity and
    version, the exact collect phase, the canonical fingerprint
    re-derivation over the complete proof semantics, the separately
    domain-separated proof-id re-derivation, and the module-private
    mint capability bound to exactly those semantics. Every validation
    failure — including a reflectively tampered malformed field that
    would raise a raw type or attribute error inside the derivation —
    is normalized to the one typed fixed-secret-safe rejection with
    suppressed cause and context, so no source message, value, ref,
    hash, or secret can leak. It mints nothing, creates no proof,
    source, receipt, or public alternate constructor, and changes no
    public constructor validation taxonomy.
    """

    if type(proof) is not SidecarPhaseEffectProof:
        _reject_typed(_NOT_GENUINE_PROOF_TEXT)
    try:
        # The single source of truth for every proof-value invariant,
        # canonical fingerprint/proof-id derivation, and the exact
        # private mint-capability binding, re-run over the current
        # field values of the already constructed instance.
        SidecarPhaseEffectProof.__post_init__(proof)
    except Exception:
        _reject_typed(_NOT_GENUINE_PROOF_TEXT)


class SidecarPhaseEffectProofSource(Protocol):
    """The narrow read-only proof-source protocol (V3-04V3b2a).

    One trusted strict durable read boundary exposing exactly three
    reads: the strictly reconstructed sidecar occurrence, the exact C2a
    acceptance receipt, and the exact tuple of C2b publication records
    for one receipt. It returns only the existing immutable public
    value classes — never mappings, booleans, status strings, raw
    rows, arbitrary objects, or proof values — and raises no
    value-bearing error the verifier would surface. This module
    defines no concrete adapter: a later adapter must prove these
    reads come from one validated isolated V3 store/snapshot without
    widening this API.
    """

    def get_occurrence(
        self, occurrence_id: str
    ) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def get_acceptance_receipt(
        self, receipt_id: str
    ) -> AgentAcceptanceReceipt | None:
        """Return the exact committed acceptance receipt, or ``None``."""
        ...

    def get_publications_for_receipt(
        self, receipt_id: str
    ) -> tuple[AgentPublicationRecord, ...]:
        """Return every exact publication record bound to one receipt."""
        ...


class SidecarCollectPublicationVerifier:
    """The one deterministic read-only collect verifier (V3-04V3b2a).

    Constructed over one injected
    :class:`SidecarPhaseEffectProofSource`. One
    ``verify_collect_effect`` invocation performs the bounded flow of
    the frozen contract: strict request validation, one occurrence
    read, exact sequence-5 COLLECT INTENT identification, every
    request binding compared against the durable record and parent,
    per-receipt C2a joins with the recorded-time fence, per-receipt
    C2b COMMITTED coverage with no absent/duplicate/extra/PREPARED/
    cross-receipt/conflicting fact, exact INTENT-time commit fences,
    cross-receipt identity uniqueness, and — only if everything
    proves — one minted proof. There is no loop other than the
    bounded traversal of the persisted evidence tuples, no retry, no
    mutation, no current clock, and no filesystem inspection; source
    order cannot change semantics while the persisted INTENT evidence
    order does.
    """

    def __init__(self, source: SidecarPhaseEffectProofSource) -> None:
        for name in (
            "get_occurrence",
            "get_acceptance_receipt",
            "get_publications_for_receipt",
        ):
            if not callable(getattr(source, name, None)):
                raise TypeError(
                    "SidecarCollectPublicationVerifier requires a source "
                    f"exposing {name}"
                ) from None
        self._source = source

    def verify_collect_effect(
        self, request: VerifySidecarCollectEffectRequest
    ) -> SidecarPhaseEffectProof:
        """Prove one exact persisted COLLECT INTENT effect, or fail closed."""

        if type(request) is not VerifySidecarCollectEffectRequest:
            raise TypeError(
                "verify_collect_effect requires a "
                "VerifySidecarCollectEffectRequest"
            ) from None
        occurrence = self._read_occurrence(request.occurrence_id)
        intent = _collect_intent_at_fixed_sequence(occurrence)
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
        receipt_facts: list[SidecarCollectReceiptFact] = []
        publication_ids: set[str] = set()
        output_claims: set[tuple[str, str]] = set()
        target_identities: set[str] = set()
        for evidence_ref in intent.evidence:
            receipt_facts.append(
                self._verify_receipt(
                    evidence_ref,
                    intent.occurred_at,
                    publication_ids,
                    output_claims,
                    target_identities,
                )
            )
        facts = tuple(receipt_facts)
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
                    receipt_facts=facts,
                )
            )
        )
        proof_id = _derive_proof_id(request.intent_checkpoint_id, fingerprint)
        return SidecarPhaseEffectProof(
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
            receipt_facts=facts,
            _mint=_ProofMint(
                _PROOF_MINT_TOKEN,
                proof_fingerprint=fingerprint,
                proof_id=proof_id,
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

    def _verify_receipt(
        self,
        evidence_ref: SidecarEvidenceRef,
        intent_occurred_at: datetime,
        publication_ids: set[str],
        output_claims: set[tuple[str, str]],
        target_identities: set[str],
    ) -> SidecarCollectReceiptFact:
        """Prove one bound receipt and derive its ordered fact tuple."""

        receipt = self._call_source(
            lambda source: source.get_acceptance_receipt(evidence_ref.ref)
        )
        if receipt is None:
            _reject_typed(_ABSENT_RECEIPT_TEXT)
        if type(receipt) is not AgentAcceptanceReceipt:
            _reject_typed(_INEXACT_SOURCE_TEXT)
        if (
            receipt.receipt_id != evidence_ref.ref
            or receipt.semantic_fingerprint != evidence_ref.sha256
        ):
            _reject_typed(_RECEIPT_JOIN_TEXT)
        if receipt.recorded_at > intent_occurred_at:
            _reject_typed(_RECEIPT_RECORDED_LATE_TEXT)
        publications = self._call_source(
            lambda source: source.get_publications_for_receipt(receipt.receipt_id)
        )
        if type(publications) is not tuple:
            _reject_typed(_INEXACT_SOURCE_TEXT)
        if not publications:
            _reject_typed(_ABSENT_PUBLICATION_TEXT)
        selected_by_ref: dict[str, AgentPublicationRecord] = {}
        receipt_outputs = {
            output.ref: output.sha256 for output in receipt.outputs
        }
        for record in publications:
            if type(record) is not AgentPublicationRecord:
                _reject_typed(_INEXACT_SOURCE_TEXT)
            if record.publication_id in publication_ids:
                _reject_typed(_DUPLICATE_PUBLICATION_TEXT)
            if record.intent.receipt_id != receipt.receipt_id:
                _reject_typed(_CROSS_RECEIPT_TEXT)
            if record.intent.receipt_fingerprint != receipt.semantic_fingerprint:
                _reject_typed(_RECEIPT_FINGERPRINT_TEXT)
            if record.state is not AgentPublicationState.COMMITTED:
                _reject_typed(_NOT_COMMITTED_TEXT)
            commit = record.commit
            if commit is None:
                _reject_typed(_NOT_COMMITTED_TEXT)
            if tuple(
                (bound.output_ref, bound.sha256)
                for bound in record.intent.sources
            ) != tuple(
                (output.ref, output.sha256) for output in receipt.outputs
            ):
                _reject_typed(_SOURCE_SET_TEXT)
            if (
                receipt_outputs.get(record.intent.selected_output_ref)
                != record.intent.selected_output_sha256
            ):
                _reject_typed(_SELECTED_OUTPUT_TEXT)
            claim = (receipt.receipt_id, record.intent.selected_output_ref)
            if claim in output_claims:
                _reject_typed(_REPEATED_CLAIM_TEXT)
            if commit.target_identity in target_identities:
                _reject_typed(_CONFLICTING_TARGET_TEXT)
            publication_ids.add(record.publication_id)
            output_claims.add(claim)
            target_identities.add(commit.target_identity)
            selected_by_ref[record.intent.selected_output_ref] = record
        if len(selected_by_ref) != len(receipt.outputs):
            _reject_typed(_UNCOVERED_OUTPUT_TEXT)
        ordered_facts: list[SidecarCollectPublicationFact] = []
        for output in receipt.outputs:
            record = selected_by_ref[output.ref]
            commit = record.commit
            if commit is None:
                _reject_typed(_NOT_COMMITTED_TEXT)
            if commit.committed_at < intent_occurred_at:
                _reject_typed(_COMMITTED_EARLY_TEXT)
            ordered_facts.append(
                SidecarCollectPublicationFact(
                    publication_id=record.publication_id,
                    publication_intent_fingerprint=(
                        record.intent.semantic_fingerprint
                    ),
                    receipt_id=receipt.receipt_id,
                    receipt_fingerprint=receipt.semantic_fingerprint,
                    output_ref=output.ref,
                    output_sha256=output.sha256,
                    target_identity=commit.target_identity,
                    prepared_at=record.intent.prepared_at,
                    committed_at=commit.committed_at,
                    publication_commit_digest=_publication_commit_digest(
                        commit
                    ),
                )
            )
        return SidecarCollectReceiptFact(
            receipt_id=receipt.receipt_id,
            receipt_fingerprint=receipt.semantic_fingerprint,
            recorded_at=receipt.recorded_at,
            publications=tuple(ordered_facts),
        )

    def _call_source(self, read):
        """Run one source read; suppress every source exception text."""

        try:
            return read(self._source)
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)


def _collect_intent_at_fixed_sequence(
    occurrence: DailyReviewSidecarOccurrence,
) -> SidecarCheckpointRecord:
    """Identify the exact COLLECT INTENT at the fixed sequence 5."""

    checkpoints = occurrence.checkpoints
    if len(checkpoints) < _COLLECT_INTENT_SEQUENCE:
        _reject_typed(_NO_COLLECT_INTENT_TEXT)
    intent = checkpoints[_COLLECT_INTENT_SEQUENCE - 1]
    if (
        intent.sequence != _COLLECT_INTENT_SEQUENCE
        or intent.phase is not SidecarPhase.COLLECT
        or intent.kind is not SidecarCheckpointKind.INTENT
    ):
        _reject_typed(_NO_COLLECT_INTENT_TEXT)
    return intent


def _proof_fingerprint_payload(
    *,
    proof_contract_version: int,
    verifier_identity: SidecarPhaseEffectVerifierIdentity,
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
    receipt_facts: tuple[SidecarCollectReceiptFact, ...],
) -> dict:
    """The domain-separated canonical proof semantics payload.

    Covers every proof semantic except the derived proof id and
    fingerprint: the verifier contract/version/identity, the complete
    occurrence/parent/INTENT binding, and the complete ordered
    evidence/receipt/publication derivation. Ordered arrays preserve
    the exact INTENT evidence order, each receipt's durable output
    order, and the receipt fact order; ``json.dumps`` with sorted keys
    provides the canonical object spelling, never delimiter
    concatenation.
    """

    return {
        "$schema": SIDECAR_COLLECT_PROOF_FINGERPRINT_SCHEMA,
        "evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in evidence
        ],
        "intent_checkpoint_id": intent_checkpoint_id,
        "intent_fingerprint": intent_fingerprint,
        "intent_idempotency_key": intent_idempotency_key,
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
        "receipt_facts": [
            {
                "publications": [
                    {
                        "committed_at": _utc_text(
                            publication.committed_at
                        ),
                        "output_ref": publication.output_ref,
                        "output_sha256": publication.output_sha256,
                        "prepared_at": _utc_text(publication.prepared_at),
                        "publication_commit_digest": (
                            publication.publication_commit_digest
                        ),
                        "publication_id": publication.publication_id,
                        "publication_intent_fingerprint": (
                            publication.publication_intent_fingerprint
                        ),
                        "receipt_fingerprint": publication.receipt_fingerprint,
                        "receipt_id": publication.receipt_id,
                        "target_identity": publication.target_identity,
                    }
                    for publication in fact.publications
                ],
                "receipt_fingerprint": fact.receipt_fingerprint,
                "receipt_id": fact.receipt_id,
                "recorded_at": _utc_text(fact.recorded_at),
            }
            for fact in receipt_facts
        ],
        "verifier_identity": verifier_identity.value,
        "verifier_version": verifier_version,
    }


def _derive_proof_id(intent_checkpoint_id: str, proof_fingerprint: str) -> str:
    """Derive the deterministic opaque proof id.

    SHA-256 over a separate domain-separated canonical tuple of the
    exact intent checkpoint id and the proof fingerprint, carrying an
    opaque fixed prefix. The tuple is canonical JSON, never delimiter
    concatenation, so the id and digest boundaries can never alias.
    """

    payload = {
        "$schema": SIDECAR_COLLECT_PROOF_ID_SCHEMA,
        "intent_checkpoint_id": intent_checkpoint_id,
        "proof_fingerprint": proof_fingerprint,
    }
    return SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX + _sha256_hex(
        _canonical_dumps(payload)
    )


def _publication_commit_digest(commit: AgentPublicationCommit) -> str:
    """The deterministic digest of one exact C2b commit fact.

    SHA-256 over domain-separated canonical JSON embedding the public
    C2b canonical commit payload text — the serialization authority's
    own spelling of every strict public commit field: schema version,
    publication/intent/receipt bindings, selected output, root/target
    identities, byte count, filesystem identity, and committed time.
    A deterministic projection of the existing commit fact, never a
    new persisted authority.
    """

    payload = {
        "$schema": SIDECAR_COLLECT_COMMIT_DIGEST_SCHEMA,
        "commit": encode_publication_commit_payload(commit),
    }
    return _sha256_hex(_canonical_dumps(payload))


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


def _utc_text(moment: datetime) -> str:
    """Canonical UTC text of one exact UTC datetime."""

    return moment.isoformat().replace("+00:00", "Z")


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


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_target_identity(name: str, value: str) -> None:
    if (
        type(value) is not str
        or not value
        or len(value) > _TARGET_IDENTITY_MAX_LENGTH
        or "\\" in value
        or any(char < " " or char == "\x7f" for char in value)
    ):
        _reject(f"{name} must be a canonical target identity text")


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
    prefix = SIDECAR_PHASE_EFFECT_PROOF_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in "0123456789abcdef" for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived phase-effect proof id")


def _reject_typed(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe proof rejection."""

    raise SidecarPhaseEffectProofRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection used by every check."""

    raise ValueError(message) from None
