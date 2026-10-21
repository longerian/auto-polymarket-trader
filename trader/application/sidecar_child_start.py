"""V3-04V3d4c4 exact registered-child START entry.

One isolated application module over the frozen contract
``docs/architecture/2026-10-21-v3-04v3d4c4-exact-child-start-adr.md``:
``start_sidecar_child_job(store, root, completion, parent_job,
policy, command)`` accepts exactly one genuine original or reconciled
V3-04V3c4c2 ``COMMITTED`` completion, the exact durable daily-review
sidecar parent ``DomainJob`` of that completion's occurrence, the
matching d4c1 policy result derived from those inputs, an already-open
isolated V3 store, an explicit initialized d4b2b1 child-input root,
and one explicit ``SidecarChildStartCommand`` naming one exact
registered ``child_job_id`` and carrying the explicit V3-02 START
inputs — and nothing else as authority. The policy result is
re-derived inside through the unchanged d4c1 policy over the same
genuine source; a caller-constructed, modified, stale-version, or
foreign candidate never equals the fresh derivation and rejects
before any publication verification or SQL. The active policy version
is fixed by the implementation and is never a caller argument.

The start command's claim token and command time are credentials of
the existing claim being started under, never a request to renew,
reclaim, schedule, or derive a lease and never an assertion of any
external runtime fact: the unchanged V3-02 kernel evaluates every
freshness relation from the explicit command time, no clock is read,
the attempt count and active lease pass through unchanged, and the
claim token is never persisted outside the existing V3-02 job/event
evidence, rendered, or logged. The command carries no lease, output,
error, or runtime reference.

Before any database write — and before any replay decision — the
exact complete expected batch is re-derived from the genuine source
through the unchanged d4c2 derivation helper and proven structurally,
and every unit's source-bound d4b2b2b publication is independently
verified in canonical descriptor order through the narrow read-only
persistence verifier: exact d3b bytes/ref/digest and publication
identity are rederived from the genuine source — never accepted from
the caller — and the exact canonical intent and commit records, their
relation, and the canonical content leaf's exact bytes/size/digest and
regular, private, single-link identity are proven from the explicit
isolated root. A failed or missing unit publication rejects the
entire start before any SQL mutation.

The single ``BEGIN IMMEDIATE`` transaction then lives in the private
writer seam: strict reload of the persisted parent, its event chain,
the occurrence binding, the exact c4c2 source checkpoint and complete
checkpoint chain, the complete persisted v14 binding batch, and every
child projection with its complete anchored event chain; the
requested child id resolves to exactly one unit of the exact complete
batch; a recorded start command key with matching semantic fingerprint
returns the originally recorded START result read-only with no second
event — even after later child advancement — while the same key with
different semantics is one typed fixed conflict; a new key applies the
unchanged V3-02 ``START`` kernel to the proven current head and
persists exactly one event row and one compare-and-swapped projection
update before the one commit, touching no sibling, binding, parent,
or checkpoint row. The operation returns only a redacted immutable
start receipt with a closed disposition — ``STARTED`` or
``EXACT_REPLAY``. That receipt proves the one START only. It grants
no execution or runtime result, provider/Agent outcome, renewal,
reclaim, retry, scheduling, due-selection, child-success,
parent-finish, aggregate, GREEN, Product Control, approval, or
trading authority.

Every failure is a fixed value-free typed outcome with suppressed
exception chaining: no source value, handle, payload, ref, hash,
path, claim token, SQL, or hostile exception text is ever exposed
through a repr, error, or log. This module imports only the standard
library, the public pure predecessor values and codecs, the public
pure V3-02 job values and transition contract, the unchanged d4c2
derivation helper of the registration module, and the module-private
persistence seams of this slice; it must not be imported by any
scheduler, runtime, Agent, Product Control, CLI, UI, V2, or trading
module, and importing the ``trader.application`` package must never
load it. The predecessor seams keep their own typed families: the d4c1
policy, d3b codec, publication verifier, shared derivation helper,
and writer failures propagate unchanged with their fixed value-free
texts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import NoReturn

from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_binding_source_payload,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_envelope_policy import (
    SidecarChildEnvelopePolicyResult,
    derive_sidecar_child_envelope_policy,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.application.sidecar_child_registration import (
    _DERIVATION_TEXT,
    _derived_unit,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
)
from trader.jobs import (
    DomainJob,
    JobTransition,
    JobTransitionKind,
    JobTransitionResult,
)
from trader.persistence.sidecar_child_input_publication_read import (
    _verify_private_sidecar_child_input_publication,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _derive_publication_id,
)
from trader.persistence.sidecar_child_registration_store import (
    SidecarChildRegistrationBatch,
)
from trader.persistence.sidecar_child_start_store import (
    SidecarChildStartDisposition,
    SidecarChildStartStoreOutcome,
)
from trader.persistence.store import CandidateStore

_ENTRY_ARGUMENT_TEXT = (
    "the exact child start requires one already-open isolated V3 "
    "store, one explicit child input root, one genuine committed "
    "spawn completion, its exact durable parent DomainJob, the "
    "matching child envelope policy result, and one explicit start "
    "command"
)

_POLICY_MISMATCH_TEXT = (
    "the supplied child envelope policy result is not the exact "
    "candidate batch freshly derived from this genuine source under "
    "the one active policy version; a caller-constructed, modified, "
    "or stale candidate is never start authority"
)

_MALFORMED_COMMAND_TEXT = (
    "the start command requires bounded non-empty child job id, "
    "idempotency key, and claim token values, a nonnegative exact "
    "built-in attempt count, and one exact UTC-aware occurred_at "
    "instant the unchanged V3-02 start command contract accepts"
)

_RECEIPT_INVALID_TEXT = (
    "the start outcome of the genuine completion does not "
    "reconstruct as one valid start receipt of the named child"
)

_IDENTIFIER_MAX_LENGTH = 256


class SidecarChildStartRejection(Exception):
    """One typed fixed-secret-safe fail-closed start failure.

    The fixed message text names only the failure category — a
    malformed entry argument or start command, a policy result that is
    not the fresh derivation of the genuine source, or an outcome that
    does not reconstruct as one valid start receipt. No rejected
    value, handle, id, token, fingerprint, payload, path, or source
    exception text is ever echoed, and ``from None`` at every raise
    site suppresses exception chaining. The predecessor seams keep
    their own typed families: the d4c1 policy, d3b codec, publication
    verifier, shared d4c2 derivation helper, and writer failures
    propagate unchanged with their fixed value-free texts.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildStartCommand:
    """One explicit named-child START command with the V3-02 inputs.

    Carries the exact registered ``child_job_id``, the per-command
    idempotency key, the exact current ``expected_attempt_count``
    stale-command guard, the UTC command ``occurred_at``, and the
    current ``claim_token`` of the claim being started under — and
    nothing else. It carries no lease, output, error, or runtime
    reference and asserts no external runtime fact: it is a request to
    make exactly one START under the unchanged V3-02 start rules —
    never a renewal, reclaim, scheduling, or lease-derivation
    authority — and the fixed redacted ``repr`` never renders the
    claim token.
    """

    child_job_id: str
    idempotency_key: str
    expected_attempt_count: int
    occurred_at: datetime
    claim_token: str

    _REPR_TEXT = "<sidecar child start command>"

    def __post_init__(self) -> None:
        for name in ("child_job_id", "idempotency_key", "claim_token"):
            value = getattr(self, name)
            if (
                type(value) is not str
                or not value.strip()
                or len(value) > _IDENTIFIER_MAX_LENGTH
            ):
                raise ValueError(_MALFORMED_COMMAND_TEXT) from None
        if (
            type(self.expected_attempt_count) is not int
            or self.expected_attempt_count < 0
        ):
            raise ValueError(_MALFORMED_COMMAND_TEXT) from None
        if type(
            self.occurred_at
        ) is not datetime or self.occurred_at.utcoffset() != timedelta(0):
            raise ValueError(_MALFORMED_COMMAND_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildStartReceipt:
    """One redacted immutable receipt of the one named-child START.

    Carries the closed disposition, the occurrence, the named child
    job id, and the exact ``JobTransitionResult`` of the applied or
    replayed V3-02 START. It proves the one START only: it grants no
    execution or runtime result, provider/Agent outcome, renewal,
    reclaim, retry, scheduling, due-selection, child-success,
    parent-finish, aggregate, GREEN, Product Control, approval, or
    trading authority, and its fixed redacted ``repr`` exposes no
    claim token or source value.
    """

    disposition: SidecarChildStartDisposition
    occurrence_id: str
    child_job_id: str
    result: JobTransitionResult

    _REPR_TEXT = "<sidecar child start receipt>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildStartDisposition:
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        for name in ("occurrence_id", "child_job_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        if type(self.result) is not JobTransitionResult:
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None
        if self.result.job.identity.job_id != self.child_job_id:
            raise ValueError(_ENTRY_ARGUMENT_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


# -- the one public start entry ------------------------------------------------


def start_sidecar_child_job(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    command: SidecarChildStartCommand,
) -> SidecarChildStartReceipt:
    """Start or exactly replay one explicitly named registered child.

    Re-derives the policy result and the exact complete expected batch
    from the genuine source inside, independently verifies every
    unit's source-bound d4b2b2b publication from the explicit isolated
    root before any SQL, and delegates the one ``BEGIN IMMEDIATE``
    transaction to the private writer seam over the already-open
    isolated V3 store. Returns the redacted receipt of the one START —
    ``STARTED`` for a fresh commit of exactly one event and one
    projection update, ``EXACT_REPLAY`` for the originally recorded
    START result under the same command key and semantics with zero
    writes. Any failure raises one fixed value-free typed outcome
    before or within the transaction; an uncertain commit outcome
    raises the one fixed outcome-unknown failure resolved only by a
    fresh strict read or an exact replay of the start command.
    """

    if (
        type(store) is not CandidateStore
        or not isinstance(root, (str, Path))
        or type(completion) is not SidecarSpawnCompletionResult
        or type(parent_job) is not DomainJob
        or type(policy) is not SidecarChildEnvelopePolicyResult
        or type(command) is not SidecarChildStartCommand
    ):
        # A hostile ``Path`` subclass is refused deeper by the
        # verifier seam's own exact concrete-type root fence; the
        # entry accepts only the plain built-in path flavors, and the
        # start command is exactly the frozen value — anything else
        # rejects before one publication byte or SQL statement is
        # ever touched.
        _reject(_ENTRY_ARGUMENT_TEXT)
    # The one authority gate: the supplied policy result must be the
    # exact batch freshly derived from this genuine source and parent
    # under the one active policy version — equality over the frozen
    # immutable value — before anything is verified or written.
    derived = derive_sidecar_child_envelope_policy(completion, parent_job)
    if policy != derived:
        _reject(_POLICY_MISMATCH_TEXT)
    # The explicit V3-02 START inputs become one start transition
    # inside; a command the unchanged contract refuses never reaches
    # the verifier or the store, and the typed failure is raised in
    # normal flow so no value-bearing construction rejection survives
    # as a hidden cause or context.
    transition = None
    try:
        transition = JobTransition(
            kind=JobTransitionKind.START,
            idempotency_key=command.idempotency_key,
            expected_attempt_count=command.expected_attempt_count,
            occurred_at=command.occurred_at,
            claim_token=command.claim_token,
        )
    except Exception:
        transition = None
    if transition is None:
        _reject(_MALFORMED_COMMAND_TEXT)
    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    units = tuple(
        _derived_unit(spec, candidate, source, len(specs))
        for spec, candidate in zip(specs, derived.candidates)
    )
    # The pre-write structural proof: the exact batch the start is
    # authorized by is the genuine d3b structure of this source.
    if (
        validate_sidecar_child_binding_evidence_rows(
            completion, [unit.row for unit in units]
        )
        is None
    ):
        _reject(_DERIVATION_TEXT)
    for unit in units:
        content = derive_sidecar_child_input_content(
            completion, unit.row["unit_ordinal"]
        )
        _verify_private_sidecar_child_input_publication(
            root,
            content.payload,
            content.sha256,
            _derive_publication_id(
                source.sha256, unit.row["unit_ordinal"], content.sha256
            ),
            source.sha256,
            unit.row["unit_ordinal"],
            content.ref,
        )
    head = specs[0]
    batch = SidecarChildRegistrationBatch(
        occurrence_id=derived.occurrence_id,
        parent_job_id=head.parent_job_identity.job_id,
        parent_job_fingerprint=head.parent_job_fingerprint,
        source_checkpoint=completion.checkpoint,
        units=units,
    )
    # The one writer handoff: the store deliberately exposes no public
    # accessor for the start repository — the frozen d3c-family
    # surface guards hold ``CandidateStore``'s public names free of
    # every child-start seam token — so this seam consumes the
    # store's private, once-per-open construction directly.
    outcome = store._child_start_repository.start_sidecar_child_job(
        batch, command.child_job_id, transition
    )
    return _receipt(outcome)


# -- the one redacted receipt ---------------------------------------------------


def _receipt(outcome: SidecarChildStartStoreOutcome) -> SidecarChildStartReceipt:
    """Assemble the one redacted receipt of a proven outcome.

    The typed failure is raised only after the handler has finished,
    so neither ``__cause__`` nor ``__context__`` can carry a
    value-bearing construction rejection.
    """

    try:
        receipt = SidecarChildStartReceipt(
            disposition=outcome.disposition,
            occurrence_id=outcome.occurrence_id,
            child_job_id=outcome.child_job_id,
            result=outcome.result,
        )
    except ValueError:
        receipt = None
    if receipt is None:
        _reject(_RECEIPT_INVALID_TEXT)
    return receipt


def _reject(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe start rejection."""

    raise SidecarChildStartRejection(message) from None
