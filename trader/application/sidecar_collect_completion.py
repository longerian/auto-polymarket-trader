"""V3-04V3b2b application one-step proof-gated COLLECT completion.

This module owns exactly one new application authority boundary (the
Codex-approved contract
``docs/architecture/v3-04v3b2b-proof-gated-collect-completion-plan.md``
is authoritative; this docstring maps it to code): one application
service accepts only an exact genuine V3-04V3b2a
``SidecarPhaseEffectProof`` for COLLECT plus the caller's current
ownership capability, independently reloads the occurrence, proves that
the current durable prefix still ends at the exact sequence-5 COLLECT
``INTENT`` bound by the proof, deterministically constructs the sole
matching sequence-6 COLLECT ``COMPLETED`` command, and submits at most
one call to the existing V3-04V1 ``append_checkpoint()`` atomic
boundary. The service performs no phase effect, re-runs no external
proof verifier, calls no Agent/Gateway/backend/transport, finalizes no
parent, appends no ``INTENT``, loops across no phase, retries no
append, reconciles no #260 global completeness, authorizes no delivery,
and claims no semantic GREEN.

The genuine proof is consumed, never reconstructed: the proof module's
minimum private validation handoff re-runs the exact proof-class,
contract/verifier version, canonical fingerprint/id, private
mint-capability, and collect-phase checks over the supplied value, so a
subclass, direct construction, copied/wrong capability, mapping,
tuple, duck type, fake proof, wrong verifier identity/version, gateway
outcome, process status, bare agent-result value, or route-only
observation cannot pass — at request construction and again at service
entry. The frozen :class:`CompleteSidecarCollectRequest` carries only
that exact genuine proof and the current ownership capability — the
exact positive attempt count, the exact UTC occurrence time, and the
secret claim token (excluded from ``repr``). The caller cannot supply
or override
occurrence/job/phase/kind/sequence, predecessor, operation or
idempotency key, checkpoint evidence, proof identity, projection,
checkpoint record, completion boolean, retry bit, repository, clock,
backend, path, or IO handle.

The service receives a narrow :class:`SidecarCollectCompletionPort`
Protocol exposing only the existing strict ``get(occurrence_id)`` and
``append_checkpoint(command)`` repository semantics; the concrete
isolated V3 sidecar repository satisfies it without a wrapper store,
and the service never reaches into a connection or private repository
interior. Genuine does not mean current: on every call the service
independently re-proves the exact occurrence id and complete parent
identity/fingerprint, the exact sequence-5 COLLECT INTENT binding
(checkpoint id/fingerprint, intent idempotency/operation keys, ordered
evidence), the prefix-5 V3-04V3a projection cell, and the parent
operational status, each as a separate fail-closed fact.

The command's semantic fields are caller-inaccessible and entirely
derived. The operation key is the exact persisted COLLECT INTENT
operation key (V3-04V1 freezes phase intent/completion operation-key
equality; this slice invents no new key). The completion-specific
identity is the service-minted idempotency key — an opaque prefix plus
SHA-256 over domain-separated, versioned canonical JSON binding the
occurrence and immutable parent identity/fingerprint, the complete
exact sequence-5 INTENT facts (checkpoint id/fingerprint, keys,
occurred time, predecessor pair, authorized attempt, ordered evidence),
the exact proof contract/verifier identity/version, proof id and
fingerprint, the complete ordered proof receipt/publication fact
semantics, and the target phase/kind/sequence/predecessor — plus the
minimal checkpoint evidence of exactly one ``SidecarEvidenceRef`` whose
ref is the proof id and whose digest is the proof fingerprint. Owner,
claim token, attempt, and occurrence time are deliberately absent from
the derivation, so a reclaim completes the same exact INTENT and proof
under rotated ownership with the identical completion identity. No
delimiter concatenation or ``repr`` is used, and the domain separator
is distinct from every pre-existing proof/checkpoint identity.

The frozen disposition vocabulary distinguishes a proven
``committed`` append or exact repository replay from a stale genuine
proof (``proof_or_state_mismatch``), a prefix before the COLLECT INTENT
(``not_at_collect_intent``), an observed sequence-6+ advancement
(``already_advanced``), an advancement observed only by the one
post-failure resolution read (``current_state_changed``), missing
running ownership at the exact prefix-5 cell
(``running_ownership_required``), a terminal parent
(``terminal_parent``), an unchanged prefix under a stale owner or
crossed lease/deadline fence (``ownership_or_time_fence_rejected``,
equality at either boundary rejects with no grace window), and every
other changed current state. The frozen
:class:`SidecarCollectCompletionResult` carries the exact occurrence
id, the genuine proof, the disposition, the current (zero-write
dispositions) or original (committed) V3-04V3a projection, and a
checkpoint exactly for ``committed``; direct construction re-runs the
genuine-proof handoff, binds the proof's exact occurrence id for every
disposition, and proves the complete committed-record binding matrix
together with the module-private committed-result capability bound to
the complete result semantics, so a foreign occurrence, phase, record,
slot, predecessor, proof, same-shape key, evidence, or a copied,
subclass, or duck-typed capability can never be attached to a
committed result.

Invalid/fake input is a typed fixed-text rejection before any port
call. Durable corruption and store unavailability propagate as their
exact existing typed persistence failures and are never normalized,
shortened, or turned into a state outcome. Unresolved commit
uncertainty is the one new typed fixed-text failure
:class:`SidecarCollectCommitUnknown`: after a ``SidecarStoreError`` the
service performs exactly one strict resolution read and returns
``committed`` only if the exact originally minted sequence-6 record is
proven — even when a later owner already appended sequence 7 — and
otherwise never guesses a fence rejection, absence, or success. No fixed failure
or ``repr`` includes claim tokens, refs, hashes, proof facts, SQLite
text, source exception text, paths, or secret sentinels. This module
imports only the standard library, the public pure ``trader.jobs``
contracts/projector, the genuine proof value and its private validator,
and the public persistence error taxonomy; it touches no Agent/backend/
route/transport/runtime/scheduler/filesystem/network/V2/strategy/CLI/
Web surface, owns no completeness (#260), fairness, or capacity (#229)
policy, and grants no production authority (V2 remains production
until V3-10).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.application.sidecar_collect_effect_proof import (
    SidecarPhaseEffectProof,
    _validate_genuine_collect_proof,
)
from trader.jobs import (
    DailyReviewSidecarContinuationProjection,
    DailyReviewSidecarOccurrence,
    JobStatus,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarContinuationAction,
    SidecarOperationalPrerequisite,
    SidecarPhase,
    project_daily_review_sidecar_continuation,
)
from trader.jobs.daily_review_sidecar import (
    SIDECAR_IDENTIFIER_MAX_LENGTH,
    SidecarEvidenceRef,
)
from trader.persistence.errors import (
    SidecarCheckpointConflict,
    SidecarCheckpointRejection,
    SidecarStoreError,
)

#: Domain-separation tag of the canonical completion idempotency-key
#: payload; distinct from every pre-existing proof/checkpoint identity.
SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.collect-completion.idempotency.v1"
)

#: Opaque fixed prefix of every minted completion idempotency key.
SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX = "drsccik_"

#: Domain-separation tag of the canonical committed-result semantics the
#: module-private result capability binds; distinct from the completion
#: idempotency identity and every pre-existing proof/checkpoint identity.
_RESULT_SEMANTICS_SCHEMA = (
    "v3.daily-review-sidecar.collect-completion.result.v1"
)

#: The fixed checkpoint sequence of the one COLLECT INTENT boundary.
_COLLECT_INTENT_SEQUENCE = 5

#: The fixed checkpoint sequence of the one COLLECT COMPLETED boundary.
_COLLECT_COMPLETION_SEQUENCE = 6

#: The parent statuses whose only missing operational fact is running
#: ownership at the exact prefix-5 collect cell.
_OWNERSHIP_PENDING_STATUSES = (JobStatus.SCHEDULED, JobStatus.CLAIMED)

#: The parent statuses that are operationally terminal.
_TERMINAL_PARENT_STATUSES = (
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.EXPIRED,
)

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no collect completion can be appended"
)

_UNPROVEN_RECORD_TEXT = (
    "the append outcome does not reconstruct the minted collect "
    "completion identity; no committed result is returned"
)


class SidecarCollectCompletionDisposition(StrEnum):
    """Typed closed disposition of one completion invocation.

    ``committed`` deliberately covers both a fresh append and a proven
    exact replay: the unchanged repository returns the same record for
    both and exposes no insert-versus-replay flag, so the result proves
    the one exact minted completion exists at sequence 6 instead of
    claiming which physical transaction inserted it. Every other member
    is a zero-write outcome of the current durable facts.
    """

    COMMITTED = "committed"
    PROOF_OR_STATE_MISMATCH = "proof_or_state_mismatch"
    NOT_AT_COLLECT_INTENT = "not_at_collect_intent"
    ALREADY_ADVANCED = "already_advanced"
    RUNNING_OWNERSHIP_REQUIRED = "running_ownership_required"
    TERMINAL_PARENT = "terminal_parent"
    OWNERSHIP_OR_TIME_FENCE_REJECTED = "ownership_or_time_fence_rejected"
    CURRENT_STATE_CHANGED = "current_state_changed"


class SidecarCollectCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved commit-uncertainty failure.

    Raised only after a ``SidecarStoreError`` when the one strict
    resolution read does not prove the exact originally minted
    sequence-6 record: the outcome is never guessed as a fence
    rejection or a success, and durable state must be resolved by exact
    replay or read. The fixed text names only the failure category, and
    raise sites suppress exception chaining so no value-bearing failure
    can travel into any traceback or log rendering.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the collect completion append outcome is unknown and the exact "
        "minted sequence-6 record is not proven; no success or fence "
        "outcome is returned; durable state must be resolved by exact "
        "replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


@dataclass(frozen=True, slots=True)
class CompleteSidecarCollectRequest:
    """One immutable proof-gated collect completion request; fail-closed.

    The caller supplies only the exact genuine
    ``SidecarPhaseEffectProof`` value and the current ownership
    capability: the exact positive attempt count, the exact UTC
    occurrence time, and the secret claim token (never rendered).
    Construction re-runs the proof module's private genuine-proof
    handoff over the supplied value — the exact proof class, the frozen
    contract/verifier identity/version, the exact collect phase, the
    canonical fingerprint/proof-id re-derivations, and the
    module-private mint capability — so a subclass, mapping, tuple,
    duck type, tampered exact-class copy, wrong verifier
    identity/version, or unbound mint capability rejects with the typed
    fixed-secret-safe proof rejection before the request value exists.
    The service independently re-validates the same handoff at entry as
    defense in depth. No field can name an occurrence, job, phase,
    kind, sequence, predecessor, key, evidence, projection, checkpoint
    record, completion boolean, retry bit, or any runtime/persistence
    object. Rejections are fixed text with suppressed exception
    chaining, so a malformed secret-bearing payload cannot leak into
    logs.
    """

    proof: SidecarPhaseEffectProof
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.proof) is not SidecarPhaseEffectProof:
            _reject("proof must be a SidecarPhaseEffectProof")
        _validate_genuine_collect_proof(self.proof)
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)


class _ResultMintToken:
    """Module-private construction token for the result capability."""

    __slots__ = ()


_RESULT_MINT_TOKEN = _ResultMintToken()


class _ResultMint:
    """Module-private committed-result capability (V3-04V3b2b).

    Minted only by this module's completion service over one proven
    committed result and bound to the domain-separated canonical
    fingerprint of that result's complete semantics — the occurrence
    binding, the proof identity, the committed disposition, the exact
    projection cell, and every semantic field of the exact minted
    sequence-6 record — so a capability replayed against any other
    result, record, key, slot, projection, or proof carries no
    authority. It has no public constructor, factory, or export: the
    class and its token are reachable only outside the supported
    Python API, and like every authority boundary here this is not a
    sandbox against reflection. The binding is immutable under
    ordinary supported Python operations and never renders the
    semantics it binds.
    """

    __slots__ = ("_result_fingerprint",)

    def __init__(
        self,
        token: _ResultMintToken,
        *,
        result_fingerprint: str,
    ) -> None:
        if token is not _RESULT_MINT_TOKEN:
            _reject(
                "the committed-result capability is created only by the "
                "completion service"
            )
        object.__setattr__(self, "_result_fingerprint", result_fingerprint)

    def proves(self, result_fingerprint: str) -> bool:
        """Whether this capability binds exactly this result semantics."""

        return self._result_fingerprint == result_fingerprint

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject("the committed-result capability is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        _reject("the committed-result capability is immutable")

    def __reduce__(self) -> NoReturn:
        _reject("the committed-result capability is not serializable")


@dataclass(frozen=True, slots=True)
class SidecarCollectCompletionResult:
    """One immutable typed completion outcome; fail-closed on forging.

    ``checkpoint`` is present exactly for the ``committed``
    disposition, whose record must be the exact sequence-6 COLLECT
    ``COMPLETED`` row of the proof's occurrence and parent, bound to
    the exact sequence-5 predecessor the proof names, carrying the
    persisted COLLECT operation key, the service-minted completion
    idempotency-key shape, and the minimal proof-id/fingerprint
    evidence — and the module-private committed-result capability
    bound to the complete result semantics, so a same-shape foreign
    key, a swapped record, slot, projection, or proof, a copied or
    duck-typed capability, or a bare direct construction can never
    forge a committed result: the exact minted completion identity is
    proven, not merely its shape. Every disposition additionally binds
    the proof's exact occurrence id. The projection is the current
    cell for every zero-write disposition and the original (or
    current, when the durable chain already carried the completion)
    cell for ``committed``; direct construction re-runs the
    genuine-proof handoff and the projection/state matrix for the
    carried disposition. The service additionally proves the request's
    authorized attempt/time semantics on every record it returns. The
    capability is excluded from ``repr``, equality, and hash.
    """

    occurrence_id: str
    proof: SidecarPhaseEffectProof
    disposition: SidecarCollectCompletionDisposition
    projection: DailyReviewSidecarContinuationProjection
    checkpoint: SidecarCheckpointRecord | None
    _mint: _ResultMint | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        _require_text("occurrence_id", self.occurrence_id)
        _validate_genuine_collect_proof(self.proof)
        if type(self.disposition) is not SidecarCollectCompletionDisposition:
            _reject(
                "disposition must be a "
                "SidecarCollectCompletionDisposition member"
            )
        if type(self.projection) is not (
            DailyReviewSidecarContinuationProjection
        ):
            _reject(
                "projection must be a "
                "DailyReviewSidecarContinuationProjection"
            )
        if self.checkpoint is not None and (
            type(self.checkpoint) is not SidecarCheckpointRecord
        ):
            _reject("checkpoint must be a SidecarCheckpointRecord")
        if self.occurrence_id != self.proof.occurrence_id:
            _reject("a result binds the proof's exact occurrence id")
        if self.disposition is SidecarCollectCompletionDisposition.COMMITTED:
            self._prove_committed()
            return
        if self.checkpoint is not None:
            _reject("only the committed disposition carries a checkpoint")
        if self._mint is not None:
            _reject("only the committed disposition carries a capability")
        self._prove_zero_write_matrix()

    def _prove_committed(self) -> None:
        proof = self.proof
        record = self.checkpoint
        if record is None:
            _reject(
                "the committed disposition carries exactly one checkpoint "
                "record"
            )
        projection = self.projection
        if projection.checkpoint_count < _COLLECT_INTENT_SEQUENCE or (
            projection.checkpoint_count == _COLLECT_INTENT_SEQUENCE
            and not _is_completion_cell(projection)
        ):
            _reject(
                "the committed disposition requires the completion-eligible "
                "cell or a later durable prefix"
            )
        if record.occurrence_id != proof.occurrence_id:
            _reject(
                "the committed record must carry the proof's exact "
                "occurrence id"
            )
        if record.parent_job_id != proof.parent_job_identity.job_id:
            _reject(
                "the committed record must bind the proof's exact parent "
                "job"
            )
        if (
            record.sequence != _COLLECT_COMPLETION_SEQUENCE
            or record.phase is not SidecarPhase.COLLECT
            or record.kind is not SidecarCheckpointKind.COMPLETED
        ):
            _reject(
                "the committed record must occupy the exact sequence-6 "
                "COLLECT COMPLETED boundary"
            )
        if (
            record.predecessor_checkpoint_id != proof.intent_checkpoint_id
            or record.predecessor_fingerprint != proof.intent_fingerprint
        ):
            _reject(
                "the committed record must bind the proof's exact "
                "sequence-5 predecessor"
            )
        if record.operation_key != proof.operation_key:
            _reject(
                "the committed record must carry the persisted COLLECT "
                "operation key"
            )
        prefix = SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX
        idempotency_key = record.idempotency_key
        if (
            type(idempotency_key) is not str
            or not idempotency_key.startswith(prefix)
            or len(idempotency_key) != len(prefix) + 64
            or any(
                char not in "0123456789abcdef"
                for char in idempotency_key[len(prefix) :]
            )
        ):
            _reject(
                "the committed record must carry the service-minted "
                "completion idempotency key"
            )
        if record.evidence != (
            SidecarEvidenceRef(
                ref=proof.proof_id, sha256=proof.proof_fingerprint
            ),
        ):
            _reject(
                "the committed record must carry the minimal proof "
                "id/fingerprint evidence"
            )
        if (
            type(self._mint) is not _ResultMint
            or not self._mint.proves(
                _result_fingerprint(
                    occurrence_id=self.occurrence_id,
                    proof=proof,
                    disposition=self.disposition,
                    projection=projection,
                    checkpoint=record,
                )
            )
        ):
            _reject(
                "a committed result is minted only by the completion "
                "service over proven durable facts"
            )

    def _prove_zero_write_matrix(self) -> None:
        projection = self.projection
        disposition = self.disposition
        if disposition is (
            SidecarCollectCompletionDisposition.NOT_AT_COLLECT_INTENT
        ):
            if projection.checkpoint_count >= _COLLECT_INTENT_SEQUENCE:
                _reject(
                    "the not-at-collect disposition requires a durable "
                    "prefix before the sequence-5 COLLECT INTENT"
                )
        elif disposition is SidecarCollectCompletionDisposition.ALREADY_ADVANCED:
            if projection.checkpoint_count < _COLLECT_COMPLETION_SEQUENCE:
                _reject(
                    "the already-advanced disposition requires the "
                    "sequence-6 boundary or later"
                )
        elif disposition is (
            SidecarCollectCompletionDisposition.CURRENT_STATE_CHANGED
        ):
            if projection.checkpoint_count < _COLLECT_COMPLETION_SEQUENCE:
                _reject(
                    "the current-state-changed disposition requires the "
                    "sequence-6 boundary or later"
                )
        elif disposition is (
            SidecarCollectCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED
        ):
            if not (
                projection.checkpoint_count == _COLLECT_INTENT_SEQUENCE
                and projection.parent_status in _OWNERSHIP_PENDING_STATUSES
            ):
                _reject(
                    "the running-ownership disposition requires the "
                    "ownership-pending parent at the exact prefix-5 cell"
                )
        elif disposition is SidecarCollectCompletionDisposition.TERMINAL_PARENT:
            if not (
                projection.checkpoint_count == _COLLECT_INTENT_SEQUENCE
                and projection.parent_status in _TERMINAL_PARENT_STATUSES
            ):
                _reject(
                    "the terminal-parent disposition requires the terminal "
                    "parent at the exact prefix-5 cell"
                )
        elif disposition is (
            SidecarCollectCompletionDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED
        ):
            if not _is_completion_cell(projection):
                _reject(
                    "the fence disposition requires the unchanged "
                    "completion-eligible cell"
                )
        # proof_or_state_mismatch: a genuine proof that does not equal
        # the durable binding can disagree with any current projection
        # cell, so the mismatch disposition carries no narrower matrix.


class SidecarCollectCompletionPort(Protocol):
    """The narrow persistence surface one completion may use.

    Exactly the existing strict V3-04V1 repository semantics: one
    read-only ``get(occurrence_id)`` returning the strictly decoded
    occurrence or ``None``, and one transactional
    ``append_checkpoint(command)`` returning only a committed record.
    The concrete isolated V3 sidecar repository satisfies this Protocol
    structurally; no wrapper store, shadow ledger, connection, or
    private repository interior is reachable through it.
    """

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ) -> SidecarCheckpointRecord:
        """Append one exact checkpoint row under the one transaction."""
        ...


@dataclass(frozen=True, slots=True)
class _MintedCompletion:
    """The complete identity the service mints for one append attempt."""

    occurrence_id: str
    idempotency_key: str
    operation_key: str
    predecessor_checkpoint_id: str
    predecessor_fingerprint: str
    evidence: tuple[SidecarEvidenceRef, ...]
    parent_job_id: str


class SidecarCollectCompletionService:
    """The one application one-step proof-gated COLLECT completion service.

    Constructed over one injected
    :class:`SidecarCollectCompletionPort`. One ``complete_collect``
    invocation performs the exact bounded flow: strict request and
    genuine-proof validation, one strict occurrence read, the complete
    durable proof-binding re-proof, the current-prefix classification,
    zero or one append attempt of the sole sequence-6 COLLECT
    ``COMPLETED`` command whose identity the service alone mints, a
    proof that a returned record reconstructs the minted identity, and
    — only after a typed rejection, conflict, or unknown store outcome
    — at most one further strict read to report the proven typed state.
    There is no loop, recursion, sleep, backoff, retry, reclaim,
    renewal, requeue, start, next-phase iteration, parent
    finalization, FINALIZE issuance, or second append call.
    """

    def __init__(self, port: SidecarCollectCompletionPort) -> None:
        if not callable(getattr(port, "get", None)) or not callable(
            getattr(port, "append_checkpoint", None)
        ):
            raise TypeError(
                "SidecarCollectCompletionService requires a port exposing "
                "get and append_checkpoint"
            ) from None
        self._port = port

    def complete_collect(
        self, request: CompleteSidecarCollectRequest
    ) -> SidecarCollectCompletionResult:
        """Append at most one proof-gated sequence-6 COLLECT completion."""
        if type(request) is not CompleteSidecarCollectRequest:
            raise TypeError(
                "complete_collect requires a CompleteSidecarCollectRequest"
            ) from None
        proof = request.proof
        _validate_genuine_collect_proof(proof)
        occurrence = self._port.get(proof.occurrence_id)
        if occurrence is None:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        if _occurrence_binding_mismatch(occurrence, proof):
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.PROOF_OR_STATE_MISMATCH,
                occurrence,
            )
        checkpoints = occurrence.checkpoints
        if len(checkpoints) < _COLLECT_INTENT_SEQUENCE:
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.NOT_AT_COLLECT_INTENT,
                occurrence,
            )
        intent = checkpoints[_COLLECT_INTENT_SEQUENCE - 1]
        if _intent_binding_mismatch(intent, proof):
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.PROOF_OR_STATE_MISMATCH,
                occurrence,
            )
        if len(checkpoints) >= _COLLECT_COMPLETION_SEQUENCE:
            minted = _mint_completion(occurrence, intent, proof)
            slot = checkpoints[_COLLECT_COMPLETION_SEQUENCE - 1]
            if _proves_minted_completion(slot, minted, request):
                return _committed_result(
                    proof=proof,
                    projection=project_daily_review_sidecar_continuation(
                        occurrence
                    ),
                    checkpoint=slot,
                )
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.ALREADY_ADVANCED,
                occurrence,
            )
        projection = project_daily_review_sidecar_continuation(occurrence)
        status = projection.parent_status
        if status in _OWNERSHIP_PENDING_STATUSES:
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED,
                occurrence,
                projection,
            )
        if status in _TERMINAL_PARENT_STATUSES:
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.TERMINAL_PARENT,
                occurrence,
                projection,
            )
        minted = _mint_completion(occurrence, intent, proof)
        command = SidecarCheckpointCommand(
            occurrence_id=proof.occurrence_id,
            phase=SidecarPhase.COLLECT,
            kind=SidecarCheckpointKind.COMPLETED,
            idempotency_key=minted.idempotency_key,
            operation_key=minted.operation_key,
            expected_attempt_count=request.expected_attempt_count,
            occurred_at=request.occurred_at,
            claim_token=request.claim_token,
            predecessor_checkpoint_id=minted.predecessor_checkpoint_id,
            evidence=minted.evidence,
        )
        try:
            record = self._port.append_checkpoint(command)
        except SidecarStoreError:
            return self._resolve_unknown_commit(
                request, proof, minted, projection
            )
        except (SidecarCheckpointRejection, SidecarCheckpointConflict):
            return self._resolve_after_rejection(
                request, proof, minted, projection
            )
        if not _proves_minted_completion(record, minted, request):
            raise SidecarCheckpointConflict(_UNPROVEN_RECORD_TEXT) from None
        return _committed_result(
            proof=proof,
            projection=projection,
            checkpoint=record,
        )

    def _zero_write(
        self,
        proof: SidecarPhaseEffectProof,
        disposition: SidecarCollectCompletionDisposition,
        occurrence: DailyReviewSidecarOccurrence,
        projection: DailyReviewSidecarContinuationProjection | None = None,
    ) -> SidecarCollectCompletionResult:
        """Assemble one zero-write outcome over the current cell."""

        return SidecarCollectCompletionResult(
            occurrence_id=proof.occurrence_id,
            proof=proof,
            disposition=disposition,
            projection=(
                project_daily_review_sidecar_continuation(occurrence)
                if projection is None
                else projection
            ),
            checkpoint=None,
        )

    def _resolve_current(
        self,
        proof: SidecarPhaseEffectProof,
        *,
        absent_is_unknown: bool = False,
    ) -> DailyReviewSidecarOccurrence | None:
        """The one post-failure strict read shared by both resolutions.

        Never a second append: the exact durable facts decide. A read
        failure or corruption propagates as its exact typed category;
        it is never turned into a state outcome. A successful ``None``
        read keeps its ordinary typed absence rejection for the
        proved-no-write resolution, while the unknown-outcome
        resolution asks for — and classifies — the unresolved commit
        outcome instead: the store already reported an unknown result,
        so a returned absence proves nothing and is never guessed as
        an absence rejection, fence, or success.
        """

        occurrence = self._port.get(proof.occurrence_id)
        if occurrence is None and not absent_is_unknown:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        return occurrence

    def _resolve_after_rejection(
        self,
        request: CompleteSidecarCollectRequest,
        proof: SidecarPhaseEffectProof,
        minted: _MintedCompletion,
        original: DailyReviewSidecarContinuationProjection,
    ) -> SidecarCollectCompletionResult:
        """One strict read-only resolution after a proved no-write.

        The repository transaction already proved this invocation
        inserted nothing, so the current durable facts map to the typed
        zero-write outcome: the exact minted record — when a concurrent
        equal invocation committed it, even under later appended
        checkpoints — proves ``committed``; a sequence-6+ prefix the
        initial read did not observe is the changed current state; an
        unchanged prefix-5 cell maps by the parent status, so a stale
        owner or crossed lease/deadline is the fence outcome, never a
        retry.
        """

        current = self._resolve_current(proof)
        if _occurrence_binding_mismatch(current, proof):
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.PROOF_OR_STATE_MISMATCH,
                current,
            )
        checkpoints = current.checkpoints
        if len(checkpoints) < _COLLECT_INTENT_SEQUENCE:
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.NOT_AT_COLLECT_INTENT,
                current,
            )
        intent = checkpoints[_COLLECT_INTENT_SEQUENCE - 1]
        if _intent_binding_mismatch(intent, proof):
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.PROOF_OR_STATE_MISMATCH,
                current,
            )
        if len(checkpoints) >= _COLLECT_COMPLETION_SEQUENCE:
            slot = checkpoints[_COLLECT_COMPLETION_SEQUENCE - 1]
            if _proves_minted_completion(slot, minted, request):
                return _committed_result(
                    proof=proof,
                    projection=original,
                    checkpoint=slot,
                )
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.CURRENT_STATE_CHANGED,
                current,
            )
        projection = project_daily_review_sidecar_continuation(current)
        status = projection.parent_status
        if status in _OWNERSHIP_PENDING_STATUSES:
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED,
                current,
                projection,
            )
        if status in _TERMINAL_PARENT_STATUSES:
            return self._zero_write(
                proof,
                SidecarCollectCompletionDisposition.TERMINAL_PARENT,
                current,
                projection,
            )
        return self._zero_write(
            proof,
            SidecarCollectCompletionDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED,
            current,
            projection,
        )

    def _resolve_unknown_commit(
        self,
        request: CompleteSidecarCollectRequest,
        proof: SidecarPhaseEffectProof,
        minted: _MintedCompletion,
        original: DailyReviewSidecarContinuationProjection,
    ) -> SidecarCollectCompletionResult:
        """One strict read-only resolution of an unknown commit outcome.

        The store outcome is unknown, so no fence rejection, absence
        rejection, or success is guessed: ``committed`` is returned
        only when the exact originally minted sequence-6 record for
        this request is proven by the one strict read — the exact
        original slot, even when a later owner already appended
        sequence 7 — and every other successful read outcome, including
        a returned absence, is the typed fixed-text
        :class:`SidecarCollectCommitUnknown`. A read that is itself
        unavailable or corrupt propagates that exact category.
        """

        current = self._resolve_current(proof, absent_is_unknown=True)
        if current is None:
            raise SidecarCollectCommitUnknown() from None
        checkpoints = current.checkpoints
        if (
            not _occurrence_binding_mismatch(current, proof)
            and len(checkpoints) >= _COLLECT_COMPLETION_SEQUENCE
            and not _intent_binding_mismatch(
                checkpoints[_COLLECT_INTENT_SEQUENCE - 1], proof
            )
            and _proves_minted_completion(
                checkpoints[_COLLECT_COMPLETION_SEQUENCE - 1], minted, request
            )
        ):
            return _committed_result(
                proof=proof,
                projection=original,
                checkpoint=checkpoints[_COLLECT_COMPLETION_SEQUENCE - 1],
            )
        raise SidecarCollectCommitUnknown() from None


def _committed_result(
    *,
    proof: SidecarPhaseEffectProof,
    projection: DailyReviewSidecarContinuationProjection,
    checkpoint: SidecarCheckpointRecord,
) -> SidecarCollectCompletionResult:
    """Assemble the one committed result mint, capability included.

    The single construction site authority for a committed result: the
    capability is minted over exactly the semantics being returned, so
    the result that leaves the service always reconstructs its own
    committed identity.
    """

    return SidecarCollectCompletionResult(
        occurrence_id=proof.occurrence_id,
        proof=proof,
        disposition=SidecarCollectCompletionDisposition.COMMITTED,
        projection=projection,
        checkpoint=checkpoint,
        _mint=_ResultMint(
            _RESULT_MINT_TOKEN,
            result_fingerprint=_result_fingerprint(
                occurrence_id=proof.occurrence_id,
                proof=proof,
                disposition=SidecarCollectCompletionDisposition.COMMITTED,
                projection=projection,
                checkpoint=checkpoint,
            ),
        ),
    )


def _result_fingerprint(
    *,
    occurrence_id: str,
    proof: SidecarPhaseEffectProof,
    disposition: SidecarCollectCompletionDisposition,
    projection: DailyReviewSidecarContinuationProjection,
    checkpoint: SidecarCheckpointRecord,
) -> str:
    """The domain-separated canonical committed-result semantics digest.

    Covers the complete result semantics the capability binds: the
    occurrence binding, the proof identity, the committed disposition,
    the exact projection cell, and every semantic field of the exact
    record — its derived id and semantic fingerprint, both keys, the
    authorized attempt, the occurrence time, the predecessor pair, the
    complete evidence tuple, and the fixed boundary. Only the
    store-observed ``recorded_at`` (which never carries semantics) is
    deliberately absent. Canonical JSON with sorted keys, never
    delimiter concatenation or ``repr``, so no two distinct result
    semantics can alias.
    """

    payload = {
        "$schema": _RESULT_SEMANTICS_SCHEMA,
        "checkpoint": {
            "authorized_attempt_count": checkpoint.authorized_attempt_count,
            "checkpoint_id": checkpoint.checkpoint_id,
            "evidence": [
                {"ref": item.ref, "sha256": item.sha256}
                for item in checkpoint.evidence
            ],
            "idempotency_key": checkpoint.idempotency_key,
            "kind": checkpoint.kind.value,
            "occurred_at": _utc_text(checkpoint.occurred_at),
            "occurrence_id": checkpoint.occurrence_id,
            "operation_key": checkpoint.operation_key,
            "parent_job_id": checkpoint.parent_job_id,
            "phase": checkpoint.phase.value,
            "predecessor": {
                "checkpoint_id": checkpoint.predecessor_checkpoint_id,
                "fingerprint": checkpoint.predecessor_fingerprint,
            },
            "semantic_fingerprint": checkpoint.semantic_fingerprint,
            "sequence": checkpoint.sequence,
        },
        "disposition": disposition.value,
        "occurrence_id": occurrence_id,
        "proof_fingerprint": proof.proof_fingerprint,
        "proof_id": proof.proof_id,
        "projection": {
            "checkpoint_count": projection.checkpoint_count,
            "parent_status": projection.parent_status.value,
        },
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


def _occurrence_binding_mismatch(
    occurrence: DailyReviewSidecarOccurrence,
    proof: SidecarPhaseEffectProof,
) -> bool:
    """Whether the durable occurrence/parent binding differs from the proof."""

    return (
        occurrence.occurrence_id != proof.occurrence_id
        or occurrence.parent_job.identity != proof.parent_job_identity
        or occurrence.parent_job_fingerprint != proof.parent_job_fingerprint
    )


def _intent_binding_mismatch(
    intent: SidecarCheckpointRecord,
    proof: SidecarPhaseEffectProof,
) -> bool:
    """Whether the durable sequence-5 INTENT differs from the proof."""

    return (
        intent.phase is not SidecarPhase.COLLECT
        or intent.checkpoint_id != proof.intent_checkpoint_id
        or intent.semantic_fingerprint != proof.intent_fingerprint
        or intent.idempotency_key != proof.intent_idempotency_key
        or intent.operation_key != proof.operation_key
        or intent.evidence != proof.evidence
    )


def _mint_completion(
    occurrence: DailyReviewSidecarOccurrence,
    intent: SidecarCheckpointRecord,
    proof: SidecarPhaseEffectProof,
) -> _MintedCompletion:
    """Derive the one proof-bound completion identity for this boundary.

    The idempotency key is the opaque prefix plus SHA-256 over the
    domain-separated, versioned canonical JSON payload below — sorted
    keys and no whitespace, never delimiter concatenation or ``repr`` —
    binding the occurrence and immutable parent identity/fingerprint,
    the complete exact sequence-5 INTENT facts, the exact proof
    contract/verifier identity/version and proof id/fingerprint, the
    complete ordered proof receipt/publication fact semantics, and the
    target phase/kind/sequence/predecessor. Owner, claim token,
    attempt, and occurrence time are deliberately absent, so reclaim
    with rotated ownership re-derives the identical key for the same
    exact INTENT and proof.
    """

    identity = occurrence.parent_job.identity
    payload = {
        "$schema": SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
        "intent": {
            "authorized_attempt_count": intent.authorized_attempt_count,
            "checkpoint_id": intent.checkpoint_id,
            "evidence": [
                {"ref": item.ref, "sha256": item.sha256}
                for item in intent.evidence
            ],
            "fingerprint": intent.semantic_fingerprint,
            "idempotency_key": intent.idempotency_key,
            "occurred_at": _utc_text(intent.occurred_at),
            "operation_key": intent.operation_key,
            "predecessor": {
                "checkpoint_id": intent.predecessor_checkpoint_id,
                "fingerprint": intent.predecessor_fingerprint,
            },
        },
        "occurrence_id": occurrence.occurrence_id,
        "parent_job_fingerprint": occurrence.parent_job_fingerprint,
        "parent_job_identity": {
            "idempotency_key": identity.idempotency_key,
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_id": identity.subject_id,
            "subject_type": identity.subject_type.value,
        },
        "proof": {
            "proof_contract_version": proof.proof_contract_version,
            "proof_fingerprint": proof.proof_fingerprint,
            "proof_id": proof.proof_id,
            "receipt_facts": [
                {
                    "publications": [
                        {
                            "committed_at": _utc_text(
                                publication.committed_at
                            ),
                            "output_ref": publication.output_ref,
                            "output_sha256": publication.output_sha256,
                            "prepared_at": _utc_text(
                                publication.prepared_at
                            ),
                            "publication_commit_digest": (
                                publication.publication_commit_digest
                            ),
                            "publication_id": publication.publication_id,
                            "publication_intent_fingerprint": (
                                publication.publication_intent_fingerprint
                            ),
                            "receipt_fingerprint": (
                                publication.receipt_fingerprint
                            ),
                            "receipt_id": publication.receipt_id,
                            "target_identity": publication.target_identity,
                        }
                        for publication in fact.publications
                    ],
                    "receipt_fingerprint": fact.receipt_fingerprint,
                    "receipt_id": fact.receipt_id,
                    "recorded_at": _utc_text(fact.recorded_at),
                }
                for fact in proof.receipt_facts
            ],
            "verifier_identity": proof.verifier_identity.value,
            "verifier_version": proof.verifier_version,
        },
        "target": {
            "checkpoint_kind": SidecarCheckpointKind.COMPLETED.value,
            "phase": SidecarPhase.COLLECT.value,
            "predecessor": {
                "checkpoint_id": intent.checkpoint_id,
                "fingerprint": intent.semantic_fingerprint,
            },
            "sequence": _COLLECT_COMPLETION_SEQUENCE,
        },
    }
    digest = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    return _MintedCompletion(
        occurrence_id=proof.occurrence_id,
        idempotency_key=(
            SIDECAR_COLLECT_COMPLETION_IDEMPOTENCY_KEY_PREFIX + digest
        ),
        operation_key=intent.operation_key,
        predecessor_checkpoint_id=intent.checkpoint_id,
        predecessor_fingerprint=intent.semantic_fingerprint,
        evidence=(
            SidecarEvidenceRef(
                ref=proof.proof_id, sha256=proof.proof_fingerprint
            ),
        ),
        parent_job_id=identity.job_id,
    )


def _proves_minted_completion(
    record: object,
    minted: _MintedCompletion,
    request: CompleteSidecarCollectRequest,
) -> bool:
    """Prove one record reconstructs the complete minted identity.

    Success is never inferred from the phase/kind slot being occupied:
    every minted identity and semantic fact available in the record —
    occurrence and parent binding, the exact sequence-6 COLLECT
    COMPLETED boundary, both keys, the request's authorized attempt
    and occurrence time, both predecessor fields, and the complete
    minimal evidence tuple — must equal the minted command's.
    """

    return (
        type(record) is SidecarCheckpointRecord
        and record.occurrence_id == minted.occurrence_id
        and record.parent_job_id == minted.parent_job_id
        and record.sequence == _COLLECT_COMPLETION_SEQUENCE
        and record.phase is SidecarPhase.COLLECT
        and record.kind is SidecarCheckpointKind.COMPLETED
        and record.idempotency_key == minted.idempotency_key
        and record.operation_key == minted.operation_key
        and record.authorized_attempt_count == request.expected_attempt_count
        and record.occurred_at == request.occurred_at
        and record.predecessor_checkpoint_id
        == minted.predecessor_checkpoint_id
        and record.predecessor_fingerprint == minted.predecessor_fingerprint
        and record.evidence == minted.evidence
    )


def _is_completion_cell(
    projection: DailyReviewSidecarContinuationProjection,
) -> bool:
    """Whether the projection is the exact prefix-5 completion cell."""

    return (
        projection.parent_status is JobStatus.RUNNING
        and projection.checkpoint_count == _COLLECT_INTENT_SEQUENCE
        and projection.action
        is SidecarContinuationAction.RECONCILE_OR_PROVE_CURRENT_PHASE_EFFECT
        and projection.phase is SidecarPhase.COLLECT
        and projection.target_checkpoint_kind is SidecarCheckpointKind.COMPLETED
        and projection.operational_prerequisite
        is SidecarOperationalPrerequisite.NONE
    )


def _utc_text(moment: datetime) -> str:
    """Canonical UTC text of one exact UTC datetime."""

    return moment.isoformat().replace("+00:00", "Z")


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


def _reject(message: str) -> None:
    """Raise the one fixed secret-safe rejection used by every check."""

    raise ValueError(message) from None
