"""V3-04V3c4c2 current-parent-fenced SPAWN completion.

One isolated application service over the frozen contract
``docs/architecture/2026-10-09-v3-04v3c4c2-spawn-completion-plan.md``:
it consumes exactly one genuine V3-04V3c4c1
``SidecarSpawnTerminalInventory`` plus the caller's current ownership
capability, independently reloads and re-proves the durable
occurrence/prefix/terminal-evidence scene, and appends at most one
sequence-4 SPAWN ``COMPLETED`` checkpoint through the unchanged
V3-04V1 ``append_checkpoint()`` transaction. Policy is closed: only
NONEMPTY ``all_accepted`` inventories are eligible; any
``rejected_units`` inventory returns ``rejected_units_blocked`` and a
genuine ``empty`` inventory returns ``empty_inventory_blocked``, both
with zero port IO. This completes only the descriptor-relative
acceptance boundary: it never proves child execution or
agent-result/output validity, global completeness (#260), run GREEN,
or #229 fairness, performs no provider query or spawn call, creates
no child ``DomainJob``, finalizes no parent, and retries no append.

The genuine inventory is consumed, never reconstructed: request
construction and service entry both rerun every request invariant and
the c4c1 module-private ``_validate_genuine_spawn_terminal_inventory``
handoff, so a forged, copied, replaced, subclassed, serialized,
nested-mutated, or drifted inventory rejects before any port call.
For an eligible inventory the service reads the occurrence once,
requires the exact constructor-valid occurrence/parent/checkpoint
scene with independently recomputed parent and per-record checkpoint
fingerprints and ids, binds the complete expected sequence-1/2/3
prefix exactly as c4c1 does (the sequence-1 recorded time is not an
anchored expectation; sequences 2 and 3 equal the complete carried
records including recorded times), and — at exact prefix 3 or at a
candidate replay prefix 4 — reruns the unchanged c4b3b verifier once
per canonical inventory proof over this same port requiring complete
equality including durable recorded times and history. These separate
reads are advisory observations, not an atomic snapshot; the append
transaction alone fences races, reclaim, expiry, and advancement.

The completion identity is entirely service-minted: the operation key
is the exact persisted sequence-3 SPAWN INTENT operation key
(unchanged phase-pair rule), and the idempotency key is an opaque
prefix plus SHA-256 over domain-separated versioned canonical JSON
binding the inventory contract/verifier versions, id, fingerprint and
classification, the exact occurrence and immutable parent, the
complete carried sequence-3 record, the descriptor
contract/id/fingerprint, the target phase/kind/sequence/predecessor,
and the fixed three-entry evidence (inventory id/fingerprint,
descriptor id/fingerprint, sequence-3 checkpoint id/fingerprint).
Owner, claim token, current attempt, and occurrence time are absent
from the stable key, so a valid reclaim re-derives the identical key
under fresh ownership; only the actual new attempt/time can replay
the resulting row. Every record returned by the port must
independently reconstruct all command fields, its semantic
fingerprint, and its derived id, with nested constructors and
recorded time revalidated.

The frozen disposition vocabulary separates a proven ``committed``
append or exact prefix-4 replay from the policy blockers, a stale or
foreign scene (``inventory_or_state_mismatch``), a short prefix
(``not_at_spawn_intent``), a conflicting head 4
(``spawn_completion_conflict``), advancement (``already_advanced``
initially, ``current_state_changed`` on any later observation),
missing running ownership, a terminal parent, and the crossed
ownership/time fence. Commitment is bounded by one final strict
occurrence read after every proven append receipt and after the
prefix-4 replay candidate's proof reverification — the unchanged
writer replays a recorded key even under a later advanced head, so
only a current head 4 whose complete record equals the candidate
record including recorded metadata mints ``committed``, a head 5+ is
the changed current state never a historical success, and a returned
absence raises the fixed commit unknown. After a typed proved-no-write
rejection or
conflict, or a ``SidecarStoreError``/unexpected append failure, the
service performs exactly one further strict resolution read and no
second append: only the exact originally minted head-4 record and
full prefix prove ``committed``, every other successful unknown-path
read raises the fixed ``SidecarSpawnCompletionCommitUnknown``, and a
failed or corrupt read keeps its exact distinct typed persistence
category — unavailable versus corrupt occurrence versus corrupt
checkpoint chain versus the corrupt parent truths the unchanged real
reader propagates (``JobSnapshotCorruption``/``JobEventCorruption``,
durable corruption never relabeled as unexpected failure or commit
uncertainty), at the initial read, the resolution read, and the
append alike — re-raised with fresh fixed messages and suppressed
chaining, while unexpected source errors remain the one fixed
application rejection. A malformed port-returned occurrence structure
is likewise the explicit occurrence- or checkpoint-level corruption
category, never a state disposition. The
committed result is minted only by the service over a canonical
immutable snapshot of all result semantics — the complete checkpoint
metadata and recorded time and the validated inventory content
address — bound to one module-private one-object capability, and the
module-private genuine-result handoff accepts exactly that committed
original — never a zero-write disposition, a stripped mutation, or a
clone — so no
direct construction, copy, replacement, or reused capability can
forge authority. Every rejection is fixed, value-free, and
chained-suppressed; the claim token is never persisted, hashed,
rendered, or evidence. This module imports only the standard library,
public ``trader.jobs`` values/projector, the c4c1 and c4b3b public
contracts plus their module-private genuine-value handoffs, the
public pure checkpoint identity/chain helpers, and the public
persistence error taxonomy and record contracts.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import NoReturn, Protocol

from trader.application.sidecar_spawn_effect_proof import (
    SidecarSpawnEffectVerifier,
    VerifySidecarSpawnEffectRequest,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    SidecarSpawnTerminalInventory,
    SidecarSpawnTerminalInventoryClassification,
    _validate_genuine_spawn_terminal_inventory,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DailyReviewSidecarOccurrence,
    DomainJob,
    ErrorClassification,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointCommand,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    project_daily_review_sidecar_continuation,
)
from trader.jobs.daily_review_sidecar import SIDECAR_IDENTIFIER_MAX_LENGTH
from trader.persistence.errors import (
    JobEventCorruption,
    JobSnapshotCorruption,
    SidecarCheckpointConflict,
    SidecarCheckpointCorruption,
    SidecarCheckpointRejection,
    SidecarOccurrenceCorruption,
    SidecarStoreError,
)
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    derive_sidecar_checkpoint_id,
    sidecar_checkpoint_semantic_fingerprint,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderOutcomeRecord,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SidecarSpawnProviderReconciliationObservationRecord,
)

#: Domain-separation tag of the canonical completion idempotency-key
#: payload; distinct from every pre-existing inventory/proof/checkpoint
#: identity.
SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA = (
    "v3.daily-review-sidecar.spawn-completion.idempotency.v1"
)

#: Opaque fixed prefix of every minted completion idempotency key.
SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX = "drsscik_"

#: Domain-separation tag of the canonical committed-result semantics the
#: module-private result capability binds; distinct from the completion
#: idempotency identity and every pre-existing identity.
_RESULT_SEMANTICS_SCHEMA = "v3.daily-review-sidecar.spawn-completion.result.v1"

#: The fixed checkpoint sequence of the one SPAWN INTENT boundary.
_SPAWN_INTENT_SEQUENCE = 3

#: The fixed checkpoint sequence of the one SPAWN COMPLETED boundary.
_SPAWN_COMPLETION_SEQUENCE = 4

#: The parent statuses whose only missing operational fact is running
#: ownership at the exact prefix-3 spawn cell.
_OWNERSHIP_PENDING_STATUSES = (JobStatus.SCHEDULED, JobStatus.CLAIMED)

#: The parent statuses that are operationally terminal.
_TERMINAL_PARENT_STATUSES = (
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.EXPIRED,
)

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no spawn completion can be appended"
)

_UNPROVEN_RECORD_TEXT = (
    "the append outcome does not reconstruct the minted spawn "
    "completion identity; no committed result is returned"
)

_SOURCE_FAILURE_TEXT = (
    "the spawn completion port failed; no spawn completion can be decided"
)

_PORT_INTERFACE_TEXT = (
    "the spawn completion port interface failed; no spawn completion can be decided"
)

_READ_UNAVAILABLE_TEXT = (
    "the spawn completion occurrence read is unavailable; no spawn "
    "completion outcome is decided and durable state must be resolved "
    "by exact replay or read"
)

_READ_OCCURRENCE_CORRUPT_TEXT = (
    "the spawn completion occurrence read decoded a corrupt occurrence "
    "scene; no spawn completion outcome is decided"
)

_READ_CHECKPOINT_CORRUPT_TEXT = (
    "the spawn completion occurrence read decoded a corrupt checkpoint "
    "chain; no spawn completion outcome is decided"
)

_READ_PARENT_SNAPSHOT_CORRUPT_TEXT = (
    "the spawn completion occurrence read decoded a corrupt parent job "
    "snapshot; no spawn completion outcome is decided"
)

_READ_PARENT_EVENT_CORRUPT_TEXT = (
    "the spawn completion occurrence read decoded a corrupt parent job "
    "event chain; no spawn completion outcome is decided"
)

_SCENE_OCCURRENCE_CORRUPT_TEXT = (
    "the port-returned occurrence scene is malformed; no spawn "
    "completion can be decided"
)

_SCENE_CHECKPOINT_CORRUPT_TEXT = (
    "the port-returned checkpoint records are malformed; no spawn "
    "completion can be decided"
)

_SCENE_MISMATCH_TEXT = (
    "a durable checkpoint does not reconstruct its recomputed "
    "semantics; no spawn completion can be decided"
)

_UNPROVEN_EVIDENCE_TEXT = (
    "an inventory terminal proof does not re-verify against this "
    "port; no spawn completion is attempted"
)

_REPLAY_MISMATCH_TEXT = (
    "the freshly verified terminal proof does not equal the inventory "
    "proof in complete semantics; no spawn completion is attempted"
)

_APPEND_OCCURRENCE_CORRUPT_TEXT = (
    "the spawn completion append decoded a corrupt occurrence; no "
    "committed result is returned"
)

_APPEND_CHECKPOINT_CORRUPT_TEXT = (
    "the spawn completion append decoded a corrupt checkpoint chain; "
    "no committed result is returned"
)

_APPEND_PARENT_SNAPSHOT_CORRUPT_TEXT = (
    "the spawn completion append decoded a corrupt parent job "
    "snapshot; no committed result is returned"
)

_APPEND_PARENT_EVENT_CORRUPT_TEXT = (
    "the spawn completion append decoded a corrupt parent job event "
    "chain; no committed result is returned"
)

_NOT_GENUINE_REQUEST_TEXT = (
    "complete_spawn requires a CompleteSidecarSpawnRequest carrying "
    "one genuine spawn terminal inventory and the current ownership "
    "capability"
)

_NOT_GENUINE_RESULT_TEXT = (
    "the supplied value is not an exact genuine committed spawn "
    "completion result minted by the completion service over proven "
    "durable facts"
)

_NOT_GENUINE_COMMITTED_RESULT_TEXT = (
    "the genuine-result handoff requires the service-minted committed "
    "spawn completion result; zero-write dispositions and unbound "
    "values carry no authority"
)

_RESULT_MINT_TEXT = (
    "a committed spawn completion result is minted only by the "
    "completion service over proven durable facts"
)

_RESULT_CAPABILITY_MATCH_TEXT = (
    "the committed-result capability does not match this result's complete semantics"
)

_RESULT_CAPABILITY_BIND_TEXT = (
    "the committed-result capability is bound to exactly one genuine result"
)

_RESULT_CAPABILITY_IMMUTABLE_TEXT = "the committed-result capability is immutable"

_RESULT_CAPABILITY_NOT_SERIALIZABLE_TEXT = (
    "the committed-result capability is not serializable"
)


class SidecarSpawnCompletionDisposition(StrEnum):
    """Typed closed disposition of one completion invocation.

    ``committed`` deliberately covers both a fresh append and a proven
    exact prefix-4 replay: the unchanged repository exposes no
    insert-versus-replay flag, so the result proves the one exact
    minted completion exists at sequence 4 instead of claiming which
    physical transaction inserted it. Every other member is a
    zero-write outcome of the current durable facts or of the closed
    inventory policy.
    """

    COMMITTED = "committed"
    REJECTED_UNITS_BLOCKED = "rejected_units_blocked"
    EMPTY_INVENTORY_BLOCKED = "empty_inventory_blocked"
    INVENTORY_OR_STATE_MISMATCH = "inventory_or_state_mismatch"
    NOT_AT_SPAWN_INTENT = "not_at_spawn_intent"
    SPAWN_COMPLETION_CONFLICT = "spawn_completion_conflict"
    ALREADY_ADVANCED = "already_advanced"
    RUNNING_OWNERSHIP_REQUIRED = "running_ownership_required"
    TERMINAL_PARENT = "terminal_parent"
    OWNERSHIP_OR_TIME_FENCE_REJECTED = "ownership_or_time_fence_rejected"
    CURRENT_STATE_CHANGED = "current_state_changed"


class SidecarSpawnCompletionRejection(Exception):
    """One typed fixed-secret-safe fail-closed completion failure.

    The fixed message text names only the failure category — invalid
    input, a failed port, a malformed durable scene, or unproven
    terminal evidence. No rejected value, handle, id, fingerprint,
    key, token, payload, or source exception text is ever echoed, and
    ``from None`` at every raise site suppresses exception chaining.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


class SidecarSpawnCompletionCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved commit-uncertainty failure.

    Raised only after a ``SidecarStoreError`` or unexpected append
    failure when the one strict resolution read does not prove the
    exact originally minted head-4 record and complete prefix: the
    outcome is never guessed as a fence rejection, absence, or
    success, and durable state must be resolved by exact replay or
    read. Raise sites suppress exception chaining so no value-bearing
    failure can travel into any traceback or log rendering.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the spawn completion append outcome is unknown and the exact "
        "minted sequence-4 record is not proven; no success or fence "
        "outcome is returned; durable state must be resolved by exact "
        "replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


@dataclass(frozen=True, slots=True, repr=False)
class CompleteSidecarSpawnRequest:
    """One immutable inventory-gated spawn completion request.

    The caller supplies only the exact genuine
    ``SidecarSpawnTerminalInventory`` value and the current ownership
    capability: the exact positive attempt count, the exact UTC
    occurrence time, and the secret claim token (never rendered).
    Construction re-runs the c4c1 module-private genuine-inventory
    handoff over the supplied value and every scalar invariant, so a
    subclass, mapping, tuple, duck type, tampered exact-class copy, or
    drifted inventory rejects with fixed secret-safe text before the
    request value exists. The service independently re-validates the
    same matrix at entry as defense in depth. No field can name an
    occurrence, job, phase, kind, sequence, predecessor, key,
    evidence, checkpoint record, or any runtime/persistence object,
    and no retry bit exists. The fixed ``repr`` carries no
    value-bearing text.
    """

    inventory: SidecarSpawnTerminalInventory
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str = field(repr=False)

    _REPR_TEXT = "<sidecar spawn completion request>"

    def __post_init__(self) -> None:
        if type(self.inventory) is not SidecarSpawnTerminalInventory:
            _reject("inventory must be a SidecarSpawnTerminalInventory")
        _validate_genuine_spawn_terminal_inventory(self.inventory)
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 1
        ):
            _reject("expected_attempt_count must be a positive integer")
        _require_utc("occurred_at", self.occurred_at)
        _require_text("claim_token", self.claim_token)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarSpawnCompletionPort(Protocol):
    """The narrow persistence surface one spawn completion may use.

    Exactly the existing strict repository semantics: the read-only
    occurrence read, the three strict c4b2/c4b3a reads the unchanged
    c4b3b verifier consumes, and the one transactional
    ``append_checkpoint(command)`` returning only a committed record.
    The concrete isolated V3 sidecar repository satisfies this
    Protocol structurally; no separate read/write store, wrapper,
    connection, raw row, SQL, provider port, or clock is reachable
    through it.
    """

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def get_spawn_provider_attempt(
        self, provider_idempotency_key: str
    ) -> SidecarSpawnProviderAttemptRecord | None:
        """Return the strictly decoded authorization, or ``None``."""
        ...

    def get_spawn_provider_outcome(
        self, authorization_id: str
    ) -> SidecarSpawnProviderOutcomeRecord | None:
        """Return the strictly decoded original outcome, or ``None``."""
        ...

    def list_spawn_provider_reconciliations(
        self, authorization_id: str
    ) -> tuple[SidecarSpawnProviderReconciliationObservationRecord, ...]:
        """Return the complete bounded observation history."""
        ...

    def append_checkpoint(
        self, command: SidecarCheckpointCommand
    ) -> SidecarCheckpointRecord:
        """Append one exact checkpoint row under the one transaction."""
        ...


# -- the module-private committed-result capability ---------------------------------


class _ResultMintToken:
    """Module-private construction token for the result capability."""

    __slots__ = ()


_RESULT_MINT_TOKEN = _ResultMintToken()


class _ResultCapability:
    """Module-private committed-result capability (V3-04V3c4c2).

    Minted only by this module's completion service and bound by
    object identity to the complete immutable semantics of exactly
    one original :class:`SidecarSpawnCompletionResult` — the derived
    occurrence binding, the validated inventory content address, the
    committed disposition, and the complete canonical checkpoint
    record including its recorded time — and to that one result
    object. The one genuine construction performs the first and only
    bind; revalidating that same original object is a no-op; every
    other object — a second equal-semantics value, an exact-class
    clone, a ``dataclasses.replace`` reconstruction, or a reflectively
    mutated field — carries no authority. Immutable under ordinary
    supported Python operations and non-serializable; like every
    boundary here this is a supported-Python-API marker, not a
    sandbox against reflection.
    """

    __slots__ = (
        "_occurrence_id",
        "_inventory_id",
        "_inventory_fingerprint",
        "_classification",
        "_disposition",
        "_result_fingerprint",
        "_result",
    )

    def __init__(
        self,
        token: _ResultMintToken,
        *,
        occurrence_id: str,
        inventory: SidecarSpawnTerminalInventory,
        disposition: SidecarSpawnCompletionDisposition,
        result_fingerprint: str,
    ) -> None:
        if token is not _RESULT_MINT_TOKEN:
            _reject(_RESULT_MINT_TEXT)
        object.__setattr__(self, "_occurrence_id", occurrence_id)
        object.__setattr__(self, "_inventory_id", inventory.inventory_id)
        object.__setattr__(
            self, "_inventory_fingerprint", inventory.inventory_fingerprint
        )
        object.__setattr__(self, "_classification", inventory.classification.value)
        object.__setattr__(self, "_disposition", disposition.value)
        object.__setattr__(self, "_result_fingerprint", result_fingerprint)
        object.__setattr__(self, "_result", None)

    def _bind_result(self, result: SidecarSpawnCompletionResult) -> None:
        """Claim this capability for exactly one genuine result."""

        bound = self._result
        if bound is None:
            object.__setattr__(self, "_result", result)
        elif bound is not result:
            _reject(_RESULT_CAPABILITY_BIND_TEXT)

    def _matches(self, result: SidecarSpawnCompletionResult) -> bool:
        """Whether every bound semantic still equals the result's."""

        checkpoint = result.checkpoint
        return (
            self._occurrence_id == result.occurrence_id
            and self._inventory_id == result.inventory.inventory_id
            and self._inventory_fingerprint == result.inventory.inventory_fingerprint
            and self._classification == result.inventory.classification.value
            and self._disposition == result.disposition.value
            and checkpoint is not None
            and self._result_fingerprint
            == _result_fingerprint(
                occurrence_id=result.occurrence_id,
                inventory=result.inventory,
                disposition=result.disposition,
                checkpoint=checkpoint,
            )
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_RESULT_CAPABILITY_IMMUTABLE_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_RESULT_CAPABILITY_IMMUTABLE_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_RESULT_CAPABILITY_NOT_SERIALIZABLE_TEXT)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarSpawnCompletionResult:
    """One immutable typed spawn-completion outcome.

    Carries the derived and validated occurrence id, the exact genuine
    inventory, and the disposition; ``checkpoint`` is present exactly
    for the ``committed`` disposition and must be the exact
    sequence-4 SPAWN ``COMPLETED`` row of the inventory's occurrence
    and parent, bound to the exact sequence-3 predecessor and
    operation key, carrying the service-minted completion idempotency
    key and the fixed three-entry inventory/descriptor/intent
    evidence, reconstructing its semantic fingerprint and derived id,
    and holding the module-private one-object capability bound to the
    complete result semantics including the recorded time. Direct
    construction re-runs the genuine-inventory handoff and the
    complete committed matrix, so a foreign record, slot, predecessor,
    key, evidence, copied or reused capability, clone, replacement, or
    reflectively mutated value can never forge a committed result.
    Noncommitted dispositions carry no checkpoint and no capability.
    The capability is excluded from ``repr``, equality, and hash, and
    no mutable parent projection is carried.
    """

    occurrence_id: str
    inventory: SidecarSpawnTerminalInventory
    disposition: SidecarSpawnCompletionDisposition
    checkpoint: SidecarCheckpointRecord | None
    _capability: _ResultCapability | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    _REPR_TEXT = "<sidecar spawn completion result>"

    def __post_init__(self) -> None:
        if type(self.inventory) is not SidecarSpawnTerminalInventory:
            _reject("inventory must be a SidecarSpawnTerminalInventory")
        _validate_genuine_spawn_terminal_inventory(self.inventory)
        _require_text("occurrence_id", self.occurrence_id)
        if (
            self.occurrence_id
            != self.inventory.spawn_intent_result.descriptor.occurrence_id
        ):
            _reject("a result binds the inventory's exact occurrence id")
        if type(self.disposition) is not SidecarSpawnCompletionDisposition:
            _reject("disposition must be a SidecarSpawnCompletionDisposition member")
        if self.checkpoint is not None and (
            type(self.checkpoint) is not SidecarCheckpointRecord
        ):
            _reject("checkpoint must be a SidecarCheckpointRecord")
        if self.disposition is SidecarSpawnCompletionDisposition.COMMITTED:
            self._prove_committed()
            return
        if self.checkpoint is not None:
            _reject("only the committed disposition carries a checkpoint")
        if self._capability is not None:
            _reject("only the committed disposition carries a capability")

    def _prove_committed(self) -> None:
        record = self.checkpoint
        if record is None:
            _reject("the committed disposition carries exactly one checkpoint record")
        if not _proves_minted_record(record, _mint_completion(self.inventory)):
            _reject(
                "the committed record must reconstruct the complete "
                "minted completion identity"
            )
        if type(self._capability) is not _ResultCapability:
            _reject(_RESULT_MINT_TEXT)
        if not self._capability._matches(self):
            _reject(_RESULT_CAPABILITY_MATCH_TEXT)
        # The one-object bind: only the exact result class claims the
        # binding; a subclass constructs unbound exactly as before and
        # stays rejected by every exact-class gate downstream.
        if type(self) is SidecarSpawnCompletionResult:
            self._capability._bind_result(self)

    def __repr__(self) -> str:
        return self._REPR_TEXT


def _validate_genuine_spawn_completion_result(
    result: SidecarSpawnCompletionResult,
) -> None:
    """Module-private genuine committed-result validation handoff
    (V3-04V3c4c2).

    Promises exactly the service-minted committed result: the exact
    :class:`SidecarSpawnCompletionResult` class carrying the
    ``committed`` disposition and the module-private one-object
    capability originally bound to exactly that result, before the
    complete frozen invariants re-run from their single source of
    truth, the class's own ``__post_init__``, over the supplied
    value's current fields. Every noncommitted disposition — including
    a genuine zero-write service result — and every committed shape
    without the original bound capability (none, a stripped mutation,
    a clone, or a reused one) rejects, so pure zero-write construction
    stays legal while never passing this authority handoff. Every
    validation failure normalizes to the one typed fixed-secret-safe
    rejection with suppressed chaining. It mints nothing and adds no
    behavior.
    """

    if type(result) is not SidecarSpawnCompletionResult:
        _reject_typed(_NOT_GENUINE_RESULT_TEXT)
    if result.disposition is not SidecarSpawnCompletionDisposition.COMMITTED:
        _reject_typed(_NOT_GENUINE_COMMITTED_RESULT_TEXT)
    capability = result._capability
    if type(capability) is not _ResultCapability or capability._result is not result:
        _reject_typed(_NOT_GENUINE_RESULT_TEXT)
    try:
        SidecarSpawnCompletionResult.__post_init__(result)
    except Exception:
        _reject_typed(_NOT_GENUINE_RESULT_TEXT)


# -- the one completion service -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class _MintedCompletion:
    """The complete identity the service mints for one append."""

    occurrence_id: str
    idempotency_key: str
    operation_key: str
    predecessor_checkpoint_id: str
    predecessor_fingerprint: str
    evidence: tuple[SidecarEvidenceRef, ...]
    parent_job_id: str


class SidecarSpawnCompletionService:
    """The one application one-step inventory-gated SPAWN completion.

    Constructed over one injected :class:`SidecarSpawnCompletionPort`
    whose five method attributes are captured under a fixed exception
    boundary. One ``complete_spawn`` invocation performs the exact
    bounded flow: strict request and genuine-inventory validation, the
    closed policy gates before any IO, one strict occurrence read with
    the complete structural scene proof, the prefix classification,
    the per-unit c4b3b durable-evidence reverification at exact
    prefix 3 or candidate prefix 4, zero or one append attempt of the
    sole sequence-4 SPAWN ``COMPLETED`` command whose identity the
    service alone mints, a proof that a returned record reconstructs
    the minted identity, one final strict occurrence read confirming
    the current head 4 equals the complete candidate record, and —
    only after a typed rejection, conflict, or unknown store outcome —
    at most one further strict read to report the proven typed state.
    No path exceeds two occurrence reads or one append. There is no
    loop, recursion, sleep,
    backoff, retry, provider query, spawn call, child-job creation,
    next-phase iteration, or parent finalization.
    """

    def __init__(self, port: SidecarSpawnCompletionPort) -> None:
        # The interface capture itself is a hostile boundary: a port
        # attribute may be any raising property, so every capture
        # failure is normalized to the one fixed suppressed error
        # before any source text can travel.
        try:
            captured = {
                name: callable(getattr(port, name, None))
                for name in (
                    "get",
                    "get_spawn_provider_attempt",
                    "get_spawn_provider_outcome",
                    "list_spawn_provider_reconciliations",
                    "append_checkpoint",
                )
            }
        except Exception:
            raise TypeError(_PORT_INTERFACE_TEXT) from None
        for name, is_callable in captured.items():
            if not is_callable:
                raise TypeError(
                    f"SidecarSpawnCompletionService requires a port exposing {name}"
                ) from None
        self._port = port

    def complete_spawn(
        self, request: CompleteSidecarSpawnRequest
    ) -> SidecarSpawnCompletionResult:
        """Append at most one inventory-gated sequence-4 SPAWN
        completion."""
        if type(request) is not CompleteSidecarSpawnRequest:
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        try:
            CompleteSidecarSpawnRequest.__post_init__(request)
        except Exception:
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        inventory = request.inventory
        classification = inventory.classification
        if classification is (
            SidecarSpawnTerminalInventoryClassification.REJECTED_UNITS
        ):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.REJECTED_UNITS_BLOCKED,
            )
        if classification is (SidecarSpawnTerminalInventoryClassification.EMPTY):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.EMPTY_INVENTORY_BLOCKED,
            )
        occurrence = self._read_occurrence(inventory)
        if occurrence is None:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        _validate_occurrence_scene(occurrence)
        checkpoints = occurrence.checkpoints
        if not _scene_binds(inventory, occurrence):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH,
            )
        if len(checkpoints) < _SPAWN_INTENT_SEQUENCE:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.NOT_AT_SPAWN_INTENT,
            )
        if not _expected_prefix_binds(inventory, checkpoints):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH,
            )
        if len(checkpoints) > _SPAWN_COMPLETION_SEQUENCE:
            # An advancement observed on the initial read is never a
            # historical replay of the old sequence-4 slot.
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.ALREADY_ADVANCED,
            )
        minted = _mint_completion(inventory)
        if len(checkpoints) == _SPAWN_COMPLETION_SEQUENCE:
            slot = checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1]
            if not _proves_minted_completion(slot, minted, request):
                return self._no_checkpoint(
                    inventory,
                    SidecarSpawnCompletionDisposition.SPAWN_COMPLETION_CONFLICT,
                )
            # Exact prefix-4 replay candidate: fresh durable proof
            # verification, no new write, and no currently valid lease
            # required — then the one bounded final-head confirmation.
            self._reverify_durable_evidence(inventory)
            return self._confirm_final_head(inventory, slot)
        # Exact prefix 3: prove the terminal evidence first, then the
        # current ownership classification, then the one append.
        self._reverify_durable_evidence(inventory)
        parent = occurrence.parent_job
        if parent.status in _OWNERSHIP_PENDING_STATUSES:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED,
            )
        if parent.status in _TERMINAL_PARENT_STATUSES:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.TERMINAL_PARENT,
            )
        command = SidecarCheckpointCommand(
            occurrence_id=minted.occurrence_id,
            phase=SidecarPhase.SPAWN,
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
        except (
            SidecarCheckpointRejection,
            SidecarCheckpointConflict,
        ):
            return self._resolve_after_rejection(request, inventory, minted)
        except SidecarOccurrenceCorruption:
            # A typed occurrence corruption proved the transaction
            # rolled back; it keeps its exact category and fixed
            # message with no resolution read.
            raise SidecarOccurrenceCorruption(_APPEND_OCCURRENCE_CORRUPT_TEXT) from None
        except SidecarCheckpointCorruption:
            # A typed checkpoint-chain corruption likewise keeps its
            # exact category; neither is ever relabeled as the other
            # or as an unknown commit outcome.
            raise SidecarCheckpointCorruption(_APPEND_CHECKPOINT_CORRUPT_TEXT) from None
        except JobSnapshotCorruption:
            # The two parent-truth corruption classes the unchanged
            # locked reader propagates are durable corruption too —
            # the transaction rolled back — so they keep their exact
            # categories with no resolution read and are never treated
            # as unexpected failures or commit-uncertainty evidence.
            raise JobSnapshotCorruption(_APPEND_PARENT_SNAPSHOT_CORRUPT_TEXT) from None
        except JobEventCorruption:
            raise JobEventCorruption(_APPEND_PARENT_EVENT_CORRUPT_TEXT) from None
        except SidecarStoreError:
            # The typed unknown store outcome resolves through exactly
            # one strict read.
            return self._resolve_unknown_commit(request, inventory, minted)
        except Exception:
            # Every unexpected failure shares the same one fail-closed
            # unknown-outcome resolution; the source exception is
            # discarded and never rendered or retried.
            return self._resolve_unknown_commit(request, inventory, minted)
        if not _proves_minted_completion(record, minted, request):
            raise SidecarCheckpointConflict(_UNPROVEN_RECORD_TEXT) from None
        return self._confirm_final_head(inventory, record)

    def _read_occurrence(
        self, inventory: SidecarSpawnTerminalInventory
    ) -> DailyReviewSidecarOccurrence | None:
        """Run the one strict occurrence read; fail closed by category.

        The five known persistence failure classes of this read keep
        their exact distinct categories — unavailable versus corrupt
        occurrence versus corrupt checkpoint chain versus the two
        corrupt parent truths the unchanged real reader propagates
        (``JobSnapshotCorruption``/``JobEventCorruption``, which do not
        inherit the sidecar corruption classes and are durable
        corruption, not unexpected runtime failures) — each re-raised
        with this module's own fresh fixed message and suppressed
        chaining, so no hostile source text travels while the category
        stays provable. Every unexpected source error remains the one
        fixed application rejection.
        """

        try:
            return self._port.get(
                inventory.spawn_intent_result.descriptor.occurrence_id
            )
        except SidecarOccurrenceCorruption:
            raise SidecarOccurrenceCorruption(_READ_OCCURRENCE_CORRUPT_TEXT) from None
        except SidecarCheckpointCorruption:
            raise SidecarCheckpointCorruption(_READ_CHECKPOINT_CORRUPT_TEXT) from None
        except JobSnapshotCorruption:
            raise JobSnapshotCorruption(_READ_PARENT_SNAPSHOT_CORRUPT_TEXT) from None
        except JobEventCorruption:
            raise JobEventCorruption(_READ_PARENT_EVENT_CORRUPT_TEXT) from None
        except SidecarStoreError:
            raise SidecarStoreError(_READ_UNAVAILABLE_TEXT) from None
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)

    def _confirm_final_head(
        self,
        inventory: SidecarSpawnTerminalInventory,
        candidate: SidecarCheckpointRecord,
    ) -> SidecarSpawnCompletionResult:
        """The one bounded final strict occurrence read (R1 addendum).

        A proven append receipt or prefix-4 replay candidate alone is
        not commit authority: the unchanged writer replays a recorded
        key even when a rival already advanced the head to sequence 5,
        returning the historical slot-4 record. After the receipt
        reconstructs the exact minted command — and, on the replay
        path, after the per-unit proof reverification — exactly one
        further strict occurrence read re-proves the complete
        structural scene and expected prefix, and only a current head
        4 whose complete record equals the candidate record including
        its recorded metadata mints ``committed``. This proves head 4
        at the last strict observation; it does not promise the head
        can never advance after return. A valid head 5+ is the changed
        current state — never a historical success — a differing head
        4 is the completion conflict, a foreign or short valid scene
        returns the corresponding classification, and a returned
        absence after a proven candidate raises the fixed commit
        unknown instead of inferring noncommit. Corrupt or unavailable
        final reads keep their fixed distinct categories. No path
        exceeds two occurrence reads or one append.
        """

        current = self._read_occurrence(inventory)
        if current is None:
            raise SidecarSpawnCompletionCommitUnknown() from None
        _validate_occurrence_scene(current)
        checkpoints = current.checkpoints
        if not _scene_binds(inventory, current):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH,
            )
        if len(checkpoints) < _SPAWN_INTENT_SEQUENCE:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.NOT_AT_SPAWN_INTENT,
            )
        if not _expected_prefix_binds(inventory, checkpoints):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH,
            )
        if len(checkpoints) != _SPAWN_COMPLETION_SEQUENCE:
            # A head 5+ is the changed current state, never a
            # historical success; an unchanged prefix 3 contradicts
            # the proven head-4 candidate the same way — under the
            # append-only truth the observed head changed.
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.CURRENT_STATE_CHANGED,
            )
        slot = checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1]
        if slot != candidate:
            # Full record equality including the store-observed
            # recorded metadata: a same-semantics receipt whose
            # recorded time drifted from the durable row is a
            # conflict, never a mint.
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.SPAWN_COMPLETION_CONFLICT,
            )
        return _committed_result(inventory=inventory, checkpoint=slot)

    def _reverify_durable_evidence(
        self, inventory: SidecarSpawnTerminalInventory
    ) -> None:
        """Rerun the unchanged c4b3b verifier once per canonical proof.

        Each unit reads its attempt, outcome, and history exactly once
        and in order through this same port; any failure stops
        immediately, and only complete semantic equality — durable
        recorded times and history included — with the inventory's
        genuine proof accepts.
        """

        # The delegated c4b3b verifier re-captures the same port
        # interface at its own construction; that repeated capture is
        # wrapped here too, so a raising port property can never leak
        # through the delegated constructor either.
        try:
            verifier = SidecarSpawnEffectVerifier(self._port)
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)
        for proof in inventory.proofs:
            try:
                fresh = verifier.verify_spawn_effect(
                    VerifySidecarSpawnEffectRequest(
                        attempt_record=proof.attempt_record,
                        outcome_record=proof.outcome_record,
                    )
                )
            except Exception:
                _reject_typed(_UNPROVEN_EVIDENCE_TEXT)
            if fresh != proof:
                _reject_typed(_REPLAY_MISMATCH_TEXT)

    def _no_checkpoint(
        self,
        inventory: SidecarSpawnTerminalInventory,
        disposition: SidecarSpawnCompletionDisposition,
    ) -> SidecarSpawnCompletionResult:
        """Assemble one zero-write or policy-blocked outcome."""

        return SidecarSpawnCompletionResult(
            occurrence_id=(inventory.spawn_intent_result.descriptor.occurrence_id),
            inventory=inventory,
            disposition=disposition,
            checkpoint=None,
        )

    def _resolve_after_rejection(
        self,
        request: CompleteSidecarSpawnRequest,
        inventory: SidecarSpawnTerminalInventory,
        minted: _MintedCompletion,
    ) -> SidecarSpawnCompletionResult:
        """One strict read-only resolution after a proved no-write.

        The repository transaction already proved this invocation
        inserted nothing, so the current durable facts map to the
        typed zero-write outcome: the exact minted head-4 record —
        with this request's original attempt and time — proves
        ``committed`` with no further proof read; a prefix-5+ chain
        the initial read did not observe is the changed current state;
        an unchanged prefix-3 cell maps by the parent status, so a
        stale owner or crossed lease/deadline is the fence outcome,
        never a retry.
        """

        current = self._read_occurrence(inventory)
        if current is None:
            raise SidecarCheckpointRejection(_ABSENT_OCCURRENCE_TEXT) from None
        _validate_occurrence_scene(current)
        checkpoints = current.checkpoints
        if not _scene_binds(inventory, current):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH,
            )
        if len(checkpoints) < _SPAWN_INTENT_SEQUENCE:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.NOT_AT_SPAWN_INTENT,
            )
        if not _expected_prefix_binds(inventory, checkpoints):
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.INVENTORY_OR_STATE_MISMATCH,
            )
        if len(checkpoints) > _SPAWN_COMPLETION_SEQUENCE:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.CURRENT_STATE_CHANGED,
            )
        if len(checkpoints) == _SPAWN_COMPLETION_SEQUENCE:
            slot = checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1]
            if _proves_minted_completion(slot, minted, request):
                # Proofs were already reverified on this invocation's
                # initial read; no further proof read happens here.
                return _committed_result(inventory=inventory, checkpoint=slot)
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.SPAWN_COMPLETION_CONFLICT,
            )
        parent = current.parent_job
        if parent.status in _OWNERSHIP_PENDING_STATUSES:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.RUNNING_OWNERSHIP_REQUIRED,
            )
        if parent.status in _TERMINAL_PARENT_STATUSES:
            return self._no_checkpoint(
                inventory,
                SidecarSpawnCompletionDisposition.TERMINAL_PARENT,
            )
        return self._no_checkpoint(
            inventory,
            SidecarSpawnCompletionDisposition.OWNERSHIP_OR_TIME_FENCE_REJECTED,
        )

    def _resolve_unknown_commit(
        self,
        request: CompleteSidecarSpawnRequest,
        inventory: SidecarSpawnTerminalInventory,
        minted: _MintedCompletion,
    ) -> SidecarSpawnCompletionResult:
        """One strict read-only resolution of an unknown commit outcome.

        The store outcome is unknown, so no fence rejection, absence
        rejection, or success is guessed: ``committed`` is returned
        only when the exact originally minted head-4 record for this
        request is proven by the one strict read together with the
        complete expected prefix — the chain must still end at
        exactly sequence 4 — and every other successful read outcome,
        including a returned absence, is the typed fixed-text
        :class:`SidecarSpawnCompletionCommitUnknown`. A read that is
        itself unavailable or corrupt propagates that exact category.
        """

        current = self._read_occurrence(inventory)
        if current is None:
            raise SidecarSpawnCompletionCommitUnknown() from None
        _validate_occurrence_scene(current)
        checkpoints = current.checkpoints
        if (
            len(checkpoints) == _SPAWN_COMPLETION_SEQUENCE
            and _scene_binds(inventory, current)
            and _expected_prefix_binds(inventory, checkpoints)
            and _proves_minted_completion(
                checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1], minted, request
            )
        ):
            return _committed_result(
                inventory=inventory,
                checkpoint=checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1],
            )
        raise SidecarSpawnCompletionCommitUnknown() from None


# -- committed-result construction and seal -----------------------------------------


def _committed_result(
    *,
    inventory: SidecarSpawnTerminalInventory,
    checkpoint: SidecarCheckpointRecord,
) -> SidecarSpawnCompletionResult:
    """Assemble the one committed result mint, capability included.

    The single construction-site authority for a committed result:
    the capability is minted over exactly the semantics being
    returned, so the result that leaves the service always
    reconstructs its own committed identity.
    """

    return SidecarSpawnCompletionResult(
        occurrence_id=(inventory.spawn_intent_result.descriptor.occurrence_id),
        inventory=inventory,
        disposition=SidecarSpawnCompletionDisposition.COMMITTED,
        checkpoint=checkpoint,
        _capability=_ResultCapability(
            _RESULT_MINT_TOKEN,
            occurrence_id=(inventory.spawn_intent_result.descriptor.occurrence_id),
            inventory=inventory,
            disposition=SidecarSpawnCompletionDisposition.COMMITTED,
            result_fingerprint=_result_fingerprint(
                occurrence_id=(inventory.spawn_intent_result.descriptor.occurrence_id),
                inventory=inventory,
                disposition=SidecarSpawnCompletionDisposition.COMMITTED,
                checkpoint=checkpoint,
            ),
        ),
    )


def _result_fingerprint(
    *,
    occurrence_id: str,
    inventory: SidecarSpawnTerminalInventory,
    disposition: SidecarSpawnCompletionDisposition,
    checkpoint: SidecarCheckpointRecord,
) -> str:
    """The domain-separated canonical committed-result semantics digest.

    Covers the complete result semantics the capability binds: the
    derived occurrence binding, the validated inventory content
    address, the committed disposition, and every field of the exact
    record — its derived id and semantic fingerprint, both keys, the
    authorized attempt, the occurrence time, the store-observed
    recorded time, the predecessor pair, the complete evidence tuple,
    and the fixed boundary. Canonical JSON with sorted keys, never
    delimiter concatenation or ``repr``, so no two distinct result
    semantics can alias.
    """

    payload = {
        "$schema": _RESULT_SEMANTICS_SCHEMA,
        "occurrence_id": occurrence_id,
        "inventory": {
            "classification": inventory.classification.value,
            "inventory_fingerprint": inventory.inventory_fingerprint,
            "inventory_id": inventory.inventory_id,
        },
        "disposition": disposition.value,
        "checkpoint": _checkpoint_record_payload(checkpoint),
    }
    return _sha256_hex(_canonical_dumps(payload))


def _checkpoint_record_payload(record: SidecarCheckpointRecord) -> dict:
    """The complete canonical payload of one carried checkpoint record."""

    return {
        "checkpoint_id": record.checkpoint_id,
        "schema_version": record.schema_version,
        "occurrence_id": record.occurrence_id,
        "parent_job_id": record.parent_job_id,
        "sequence": record.sequence,
        "phase": record.phase.value,
        "kind": record.kind.value,
        "idempotency_key": record.idempotency_key,
        "operation_key": record.operation_key,
        "semantic_fingerprint": record.semantic_fingerprint,
        "authorized_attempt_count": record.authorized_attempt_count,
        "occurred_at": record.occurred_at.isoformat(),
        "recorded_at": record.recorded_at.isoformat(),
        "predecessor_checkpoint_id": record.predecessor_checkpoint_id,
        "predecessor_fingerprint": record.predecessor_fingerprint,
        "evidence": [
            {"ref": item.ref, "sha256": item.sha256} for item in record.evidence
        ],
    }


# -- minted identity and record proof ------------------------------------------------


def _mint_completion(
    inventory: SidecarSpawnTerminalInventory,
) -> _MintedCompletion:
    """Derive the one inventory-bound completion identity.

    The idempotency key is the opaque prefix plus SHA-256 over the
    domain-separated, versioned canonical JSON payload below — sorted
    keys and no whitespace, never delimiter concatenation or ``repr``
    — binding the inventory contract/verifier versions, id,
    fingerprint and classification, the exact occurrence and immutable
    parent identity/fingerprint, the complete carried sequence-3
    record, the descriptor contract/id/fingerprint, the target
    phase/kind/sequence/predecessor, and the fixed evidence. Owner,
    claim token, current attempt, and occurrence time are deliberately
    absent, so reclaim with rotated ownership re-derives the identical
    key for the same exact inventory; the validated inventory
    fingerprint transitively binds the full canonical ordered
    unit/proof/handle relation and PREPARE lineage.
    """

    result = inventory.spawn_intent_result
    descriptor = result.descriptor
    intent = result.checkpoint
    identity = descriptor.parent_job_identity
    evidence = (
        SidecarEvidenceRef(
            ref=inventory.inventory_id,
            sha256=inventory.inventory_fingerprint,
        ),
        SidecarEvidenceRef(
            ref=descriptor.descriptor_id,
            sha256=descriptor.descriptor_fingerprint,
        ),
        SidecarEvidenceRef(
            ref=intent.checkpoint_id,
            sha256=intent.semantic_fingerprint,
        ),
    )
    payload = {
        "$schema": SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_SCHEMA,
        "inventory": {
            "inventory_contract_version": (inventory.inventory_contract_version),
            "verifier_version": inventory.verifier_version,
            "inventory_id": inventory.inventory_id,
            "inventory_fingerprint": inventory.inventory_fingerprint,
            "classification": inventory.classification.value,
        },
        "occurrence_id": descriptor.occurrence_id,
        "parent_job_fingerprint": descriptor.parent_job_fingerprint,
        "parent_job_identity": {
            "job_id": identity.job_id,
            "job_type": identity.job_type,
            "subject_type": identity.subject_type.value,
            "subject_id": identity.subject_id,
            "idempotency_key": identity.idempotency_key,
        },
        "spawn_intent_checkpoint": _checkpoint_record_payload(intent),
        "descriptor": {
            "descriptor_contract_version": (descriptor.descriptor_contract_version),
            "descriptor_id": descriptor.descriptor_id,
            "descriptor_fingerprint": descriptor.descriptor_fingerprint,
        },
        "target": {
            "checkpoint_kind": SidecarCheckpointKind.COMPLETED.value,
            "phase": SidecarPhase.SPAWN.value,
            "predecessor": {
                "checkpoint_id": intent.checkpoint_id,
                "fingerprint": intent.semantic_fingerprint,
            },
            "sequence": _SPAWN_COMPLETION_SEQUENCE,
        },
        "evidence": [{"ref": item.ref, "sha256": item.sha256} for item in evidence],
    }
    digest = _sha256_hex(_canonical_dumps(payload))
    return _MintedCompletion(
        occurrence_id=descriptor.occurrence_id,
        idempotency_key=(SIDECAR_SPAWN_COMPLETION_IDEMPOTENCY_KEY_PREFIX + digest),
        operation_key=intent.operation_key,
        predecessor_checkpoint_id=intent.checkpoint_id,
        predecessor_fingerprint=intent.semantic_fingerprint,
        evidence=evidence,
        parent_job_id=identity.job_id,
    )


def _proves_minted_record(
    record: object,
    minted: _MintedCompletion,
) -> bool:
    """Prove one record reconstructs the minted record identity.

    Success is never inferred from the phase/kind slot being occupied
    or a superficially matching opaque digest: the exact record class
    and its nested evidence constructors are rerun, and every minted
    identity available in the record — occurrence and parent binding,
    the exact sequence-4 SPAWN COMPLETED boundary, both keys, both
    predecessor fields, and the complete three-entry evidence tuple —
    must equal the minted command's, with the semantic fingerprint
    and derived checkpoint id independently recomputed through the
    public pure helpers.
    """

    if type(record) is not SidecarCheckpointRecord:
        return False
    try:
        SidecarCheckpointRecord.__post_init__(record)
        for item in record.evidence:
            SidecarEvidenceRef.__post_init__(item)
        semantic_fingerprint = sidecar_checkpoint_semantic_fingerprint(
            occurrence_id=record.occurrence_id,
            parent_job_id=record.parent_job_id,
            sequence=record.sequence,
            phase=record.phase,
            kind=record.kind,
            operation_key=record.operation_key,
            authorized_attempt_count=record.authorized_attempt_count,
            occurred_at=record.occurred_at,
            predecessor_checkpoint_id=record.predecessor_checkpoint_id,
            predecessor_fingerprint=record.predecessor_fingerprint,
            evidence=record.evidence,
        )
        derived_id = derive_sidecar_checkpoint_id(
            record.occurrence_id, record.idempotency_key, semantic_fingerprint
        )
    except Exception:
        return False
    return (
        semantic_fingerprint == record.semantic_fingerprint
        and derived_id == record.checkpoint_id
        and record.occurrence_id == minted.occurrence_id
        and record.parent_job_id == minted.parent_job_id
        and record.sequence == _SPAWN_COMPLETION_SEQUENCE
        and record.phase is SidecarPhase.SPAWN
        and record.kind is SidecarCheckpointKind.COMPLETED
        and record.idempotency_key == minted.idempotency_key
        and record.operation_key == minted.operation_key
        and record.predecessor_checkpoint_id == minted.predecessor_checkpoint_id
        and record.predecessor_fingerprint == minted.predecessor_fingerprint
        and record.evidence == minted.evidence
    )


def _proves_minted_completion(
    record: object,
    minted: _MintedCompletion,
    request: CompleteSidecarSpawnRequest,
) -> bool:
    """Prove one record reconstructs the complete minted command.

    Extends the record-identity proof with the request's authorized
    attempt and occurrence time, so changed attempt/time facts can
    never alias an exact replay of the one minted completion.
    """

    return _proves_minted_record(record, minted) and (
        record.authorized_attempt_count == request.expected_attempt_count
        and record.occurred_at == request.occurred_at
    )


# -- durable scene validation --------------------------------------------------------


def _validate_occurrence_scene(
    occurrence: DailyReviewSidecarOccurrence,
) -> None:
    """Prove the structural durable scene; fail closed by category.

    Requires the exact occurrence class and constructor, the exact
    nested parent ``DomainJob`` constructor plus the complete exact
    nested parent-identity value contract — ``DomainJob`` only
    requires an identity *instance* and ``JobIdentity``'s own text
    checks are ``isinstance``-based, so an equal-content scalar
    impostor (for example a ``str`` subclass subject id) survives
    every content comparison, the canonical parent fingerprint, and
    both predecessor constructors; this boundary reruns the public
    pure identity constructor and then requires every nested scalar's
    exact class, so impostors reject before any policy, evidence
    read, or append — and, symmetrically, the exact optional nested
    parent ``ErrorClassification`` value with its constructor rerun,
    so a reflectively malformed ``error_class``/``error_scope`` never
    passes as durable terminal truth — exact-class
    constructor-valid checkpoint records and evidence, the complete
    ordered chain validation, and per-record checkpoint
    semantic-fingerprint and checkpoint-id recomputation through the
    public pure helpers, so a replaced authorized attempt count,
    occurrence time, idempotency key, recorded time, or predecessor
    pair never survives beside a stale digest or id, plus a
    reconstructing canonical continuation projection. Occurrence-level
    malformation stays the distinct typed occurrence-corruption
    category and checkpoint-level malformation the distinct typed
    checkpoint-corruption category; neither is ever relabeled as a
    state disposition or a generic application rejection. The
    checkpoint container is exact-type-checked and count-bounded
    before any constructor or validator traverses it.
    """

    if type(occurrence) is not DailyReviewSidecarOccurrence:
        _corrupt_occurrence()
    checkpoints = occurrence.checkpoints
    if type(checkpoints) is not tuple or len(checkpoints) > len(
        SIDECAR_CHECKPOINT_SEQUENCE
    ):
        _corrupt_occurrence()
    try:
        DailyReviewSidecarOccurrence.__post_init__(occurrence)
        DomainJob.__post_init__(occurrence.parent_job)
        _require_exact_parent_identity(occurrence.parent_job.identity)
        _require_exact_parent_error(occurrence.parent_job)
    except Exception:
        _corrupt_occurrence()
    try:
        for record in checkpoints:
            SidecarCheckpointRecord.__post_init__(record)
            for evidence in record.evidence:
                SidecarEvidenceRef.__post_init__(evidence)
        validate_sidecar_checkpoint_chain(
            checkpoints,
            occurrence_id=occurrence.occurrence_id,
            parent_job_id=occurrence.parent_job.identity.job_id,
            parent_job=occurrence.parent_job,
        )
    except Exception:
        _corrupt_checkpoint()
    for record in checkpoints:
        try:
            semantic_fingerprint = sidecar_checkpoint_semantic_fingerprint(
                occurrence_id=record.occurrence_id,
                parent_job_id=record.parent_job_id,
                sequence=record.sequence,
                phase=record.phase,
                kind=record.kind,
                operation_key=record.operation_key,
                authorized_attempt_count=record.authorized_attempt_count,
                occurred_at=record.occurred_at,
                predecessor_checkpoint_id=record.predecessor_checkpoint_id,
                predecessor_fingerprint=record.predecessor_fingerprint,
                evidence=record.evidence,
            )
            derived_id = derive_sidecar_checkpoint_id(
                record.occurrence_id,
                record.idempotency_key,
                semantic_fingerprint,
            )
        except Exception:
            _corrupt_checkpoint()
        if (
            semantic_fingerprint != record.semantic_fingerprint
            or derived_id != record.checkpoint_id
        ):
            _corrupt_checkpoint(_SCENE_MISMATCH_TEXT)
    try:
        projection = project_daily_review_sidecar_continuation(occurrence)
    except Exception:
        _corrupt_occurrence()
    if projection.checkpoint_count != len(checkpoints):
        _corrupt_checkpoint()


def _require_exact_parent_identity(identity: object) -> None:
    """Require the exact nested parent-identity value contract.

    ``DomainJob.__post_init__`` only requires an identity *instance*
    and ``JobIdentity``'s own text checks are ``isinstance``-based, so
    an equal-content scalar impostor — for example a ``str`` subclass
    ``subject_id`` — compares equal to the inventory's descriptor
    identity, re-serializes to the identical canonical parent
    fingerprint, and passes both predecessor constructors. This
    boundary therefore reruns the public pure identity constructor and
    then requires every nested scalar's exact built-in class — the
    c4c1 preflight idiom — so the impostor rejects as occurrence-level
    corruption before any binding comparison, policy classification,
    evidence read, or append attempt.
    """

    if type(identity) is not JobIdentity:
        _corrupt_occurrence()
    try:
        JobIdentity.__post_init__(identity)
    except Exception:
        _corrupt_occurrence()
    if (
        type(identity.job_id) is not str
        or type(identity.job_type) is not str
        or type(identity.subject_type) is not JobSubjectType
        or type(identity.subject_id) is not str
        or type(identity.idempotency_key) is not str
    ):
        _corrupt_occurrence()


def _require_exact_parent_error(job: DomainJob) -> None:
    """Require the exact optional nested parent error classification.

    ``DomainJob.__post_init__`` checks the optional
    ``error_classification`` only by object class, so a reflectively
    malformed nested value — an ``error_class`` or ``error_scope``
    that is no longer its real enum member, for example a plain
    ``"not-an-error-enum"`` string — still passes the parent
    constructor and every content comparison. This boundary requires
    the exact public :class:`ErrorClassification` value whenever one
    is present and reruns its public constructor — which holds both
    fields to their real enum members — normalizing every failure to
    the fixed occurrence-level corruption category. A genuinely
    terminal parent carrying a well-formed classification stays valid
    durable truth; only malformed nested error values reject.
    """

    error_classification = job.error_classification
    if error_classification is None:
        return
    if type(error_classification) is not ErrorClassification:
        _corrupt_occurrence()
    try:
        ErrorClassification.__post_init__(error_classification)
    except Exception:
        _corrupt_occurrence()


def _scene_binds(
    inventory: SidecarSpawnTerminalInventory,
    occurrence: DailyReviewSidecarOccurrence,
) -> bool:
    """Whether the durable occurrence/parent binding equals the scene.

    The immutable parent fingerprint is **reconstructed** from the
    parent snapshot through the public pure helper, so a repeated
    fingerprint string over a mutated parent job never binds.
    """

    descriptor = inventory.spawn_intent_result.descriptor
    return (
        occurrence.occurrence_id == descriptor.occurrence_id
        and occurrence.parent_job.identity == descriptor.parent_job_identity
        and occurrence.parent_job_fingerprint == descriptor.parent_job_fingerprint
        and daily_review_sidecar_parent_fingerprint(occurrence.parent_job)
        == occurrence.parent_job_fingerprint
    )


def _expected_prefix_binds(
    inventory: SidecarSpawnTerminalInventory,
    checkpoints: tuple[SidecarCheckpointRecord, ...],
) -> bool:
    """Whether the complete expected sequence-1/2/3 prefix binds.

    Binds the prefix exactly as c4c1 does: the sequence-1 PREPARE
    intent matches the carried proof's id/fingerprint/keys/evidence
    and the already-recomputed semantics — its store-observed
    recorded time is not carried by the c3b proof and is never claimed
    as an anchored expectation — while the complete sequence-2 and
    sequence-3 records, recorded times included, equal the exact
    carried predecessor records.
    """

    result = inventory.spawn_intent_result
    completion = result.prepare_completion
    completion_proof = completion.proof
    intent = checkpoints[0]
    if (
        intent.phase is not SidecarPhase.PREPARE
        or intent.kind is not SidecarCheckpointKind.INTENT
        or intent.checkpoint_id != completion_proof.intent_checkpoint_id
        or intent.semantic_fingerprint != completion_proof.intent_fingerprint
        or intent.idempotency_key != completion_proof.intent_idempotency_key
        or intent.operation_key != completion_proof.operation_key
        or intent.evidence != completion_proof.evidence
    ):
        return False
    completed = checkpoints[_SPAWN_INTENT_SEQUENCE - 2]
    if (
        completed.sequence != _SPAWN_INTENT_SEQUENCE - 1
        or completed.phase is not SidecarPhase.PREPARE
        or completed.kind is not SidecarCheckpointKind.COMPLETED
        or completed != completion.checkpoint
    ):
        return False
    spawn_intent = checkpoints[_SPAWN_INTENT_SEQUENCE - 1]
    if (
        spawn_intent.sequence != _SPAWN_INTENT_SEQUENCE
        or spawn_intent.phase is not SidecarPhase.SPAWN
        or spawn_intent.kind is not SidecarCheckpointKind.INTENT
        or spawn_intent != result.checkpoint
    ):
        return False
    return True


# -- shared fixed helpers ------------------------------------------------------------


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


def _reject_typed(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe completion rejection."""

    raise SidecarSpawnCompletionRejection(message) from None


def _corrupt_occurrence(message: str = _SCENE_OCCURRENCE_CORRUPT_TEXT) -> NoReturn:
    """Re-raise the exact occurrence-corruption category, fresh text.

    The distinct known corruption category is preserved — never
    relabeled as a state disposition, a generic application rejection,
    or the other corruption class — while the fresh fixed message and
    suppressed chaining keep every hostile source value out of any
    rendered failure.
    """

    raise SidecarOccurrenceCorruption(message) from None


def _corrupt_checkpoint(message: str = _SCENE_CHECKPOINT_CORRUPT_TEXT) -> NoReturn:
    """Re-raise the exact checkpoint-corruption category, fresh text."""

    raise SidecarCheckpointCorruption(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None
