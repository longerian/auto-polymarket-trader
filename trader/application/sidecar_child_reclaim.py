"""V3-04V3d4c7b exact registered-child pre-START RECLAIM entry.

One isolated application module over the frozen contract
``docs/architecture/2026-10-23-v3-04v3d4c7b-prestart-claimed-child-
reclaim-adr.md``: ``reclaim_sidecar_child_job(store, root,
completion, parent_job, policy, command)`` accepts exactly one
genuine original or reconciled V3-04V3c4c2 ``COMMITTED``
completion, the exact durable daily-review sidecar parent
``DomainJob`` of that completion's occurrence, the matching d4c1
policy result derived from those inputs, an already-open isolated V3
store, an explicit initialized d4b2b1 child-input root, and one
explicit ``SidecarChildReclaimCommand`` naming one exact registered
``child_job_id`` and carrying the explicit V3-02 RECLAIM inputs — and
nothing else as authority. The policy result is re-derived inside
through the unchanged d4c1 policy over the same genuine source; a
caller-constructed, modified, stale-version, or foreign candidate
never equals the fresh derivation and rejects before any publication
verification or SQL. The active policy version is fixed by the
implementation and is never a caller argument.

The reclaim command's owner, token, and requested expiry are the
credentials of the fresh lease this recovery installs, never a
request to claim, renew, start, schedule, or derive a lease and
never an assertion of any external runtime fact: it carries no old
owner token or old lease projection at all — recovery authority
begins only when the unchanged V3-02 kernel finds the persisted
lease already expired — and the kernel evaluates every freshness
relation from the explicit command time, so no clock reading
participates in any reclaim decision; the one wall-clock value the
write path persists is the existing V3-02 ``recorded_at`` event
metadata, never an authority input. The rotated claim token is
persisted only in the existing V3-02 job/event evidence, never
rendered or logged. The command carries no runtime reference,
output, error, route/profile override, scheduler hint, or
retry/backoff decision. The bounded RECLAIM edge recovers exactly one
previously registered child proven never started — currently
``CLAIMED``, positive unconsumed attempt, complete expired lease —
and performs no claim, renew, dispatch, or start, mints no
capability, refreshes or consumes no c6b observation, and reaches no
Gateway or Agent surface.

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
entire reclaim before any SQL mutation.

The single ``BEGIN IMMEDIATE`` transaction then lives in the private
writer seam: strict reload of the persisted parent, its event chain,
the occurrence binding, the exact c4c2 source checkpoint and complete
checkpoint chain, the complete persisted v14 binding batch, and every
child projection with its complete anchored event chain; the
requested child id resolves to exactly one unit of the exact complete
batch; a recorded reclaim command key with matching semantic
fingerprint — itself proven one RECLAIM from a claimed prior snapshot
with no earlier START in its prefix — returns the originally recorded
result read-only with no second event, even after later child
advancement, while the same key with different semantics is one typed
fixed conflict; a new key first passes the locked state gate — the
selected child currently ``CLAIMED`` with a positive unconsumed
attempt, a complete current lease, and no START event anywhere in its
validated anchored history, so a currently ``RUNNING`` child or a
child that started and later returned to ``claimed`` is refused
before the kernel — and only then the unchanged V3-02 ``RECLAIM``
kernel applies to the proven current head, persisting exactly one
event row and one lease-fenced compare-and-swapped projection update
before the one commit: the attempt increments exactly once, the
status stays ``claimed``, the lease triple rotates, and no sibling,
binding, parent, or checkpoint row changes. The operation returns
only a redacted immutable reclaim receipt with a closed disposition —
``RECLAIMED`` or ``EXACT_REPLAY``. That receipt proves the one
pre-start lease recovery only. It is not a dispatch credential: it
grants no execution or runtime result, provider/Agent outcome, claim,
renew, retry, scheduling, due-selection, child-success,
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
from trader.persistence.sidecar_child_reclaim_store import (
    SidecarChildReclaimDisposition,
    SidecarChildReclaimStoreOutcome,
)
from trader.persistence.sidecar_child_registration_store import (
    SidecarChildRegistrationBatch,
)
from trader.persistence.store import CandidateStore

_ENTRY_ARGUMENT_TEXT = (
    "the exact child reclaim requires one already-open isolated "
    "V3 store, one explicit child input root, one genuine committed "
    "spawn completion, its exact durable parent DomainJob, the "
    "matching child envelope policy result, and one explicit reclaim "
    "command"
)

_POLICY_MISMATCH_TEXT = (
    "the supplied child envelope policy result is not the exact "
    "candidate batch freshly derived from this genuine source under "
    "the one active policy version; a caller-constructed, modified, "
    "or stale candidate is never reclaim authority"
)

_MALFORMED_COMMAND_TEXT = (
    "the reclaim command requires bounded non-empty child job id, "
    "idempotency key, lease owner, and claim token values, a "
    "nonnegative exact built-in attempt count, and exact UTC-aware "
    "command and requested lease-until instants the unchanged V3-02 "
    "reclaim command contract accepts"
)

_RECEIPT_INVALID_TEXT = (
    "the reclaim outcome of the genuine completion does not "
    "reconstruct as one valid reclaim receipt of the named child"
)

_IDENTIFIER_MAX_LENGTH = 256


class SidecarChildReclaimRejection(Exception):
    """One typed fixed-secret-safe fail-closed reclaim failure.

    The fixed message text names only the failure category — a
    malformed entry argument or reclaim command, a policy result that is
    not the fresh derivation of the genuine source, or an outcome that
    does not reconstruct as one valid reclaim receipt. No rejected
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
class SidecarChildReclaimCommand:
    """One explicit named-child pre-START RECLAIM command with the
    V3-02 inputs.

    Carries the exact registered ``child_job_id``, the per-command
    idempotency key, the exact current ``expected_attempt_count``
    stale-command guard, the UTC command ``occurred_at``, and the
    complete new ``lease_owner``, ``claim_token``, and ``lease_until``
    triple the recovery installs — and nothing else. It carries no old
    owner token or old lease projection, no runtime reference, output,
    error, route/profile override, or scheduler hint and asserts no
    external runtime fact: it is a request to recover exactly one
    proven-never-started child's expired lease under the unchanged
    V3-02 reclaim rules — never a claim, renew, start, scheduling, or
    lease-derivation authority — and the fixed redacted ``repr``
    never renders the claim token.
    """

    child_job_id: str
    idempotency_key: str
    expected_attempt_count: int
    occurred_at: datetime
    lease_owner: str
    claim_token: str
    lease_until: datetime

    _REPR_TEXT = "<sidecar child reclaim command>"

    def __post_init__(self) -> None:
        for name in ("child_job_id", "idempotency_key", "lease_owner", "claim_token"):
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
        for name in ("occurred_at", "lease_until"):
            value = getattr(self, name)
            if type(value) is not datetime or value.utcoffset() != timedelta(0):
                raise ValueError(_MALFORMED_COMMAND_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildReclaimReceipt:
    """One redacted immutable receipt of the one named-child RECLAIM.

    Carries the closed disposition, the occurrence, the named child
    job id, and the exact ``JobTransitionResult`` of the applied or
    replayed V3-02 RECLAIM. It proves the one pre-start lease
    recovery only: it is not a dispatch credential, and it grants no
    execution or runtime result, provider/Agent outcome, claim, renew,
    retry, scheduling, due-selection, child-success, parent-finish,
    aggregate, GREEN, Product Control, approval, or trading
    authority; its fixed redacted ``repr`` exposes no claim token or
    source value.
    """

    disposition: SidecarChildReclaimDisposition
    occurrence_id: str
    child_job_id: str
    result: JobTransitionResult

    _REPR_TEXT = "<sidecar child reclaim receipt>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildReclaimDisposition:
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


# -- the one public reclaim entry ----------------------------------------------


def reclaim_sidecar_child_job(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    command: SidecarChildReclaimCommand,
) -> SidecarChildReclaimReceipt:
    """Reclaim or exactly replay one explicitly named registered
    never-started child's expired lease.

    Re-derives the policy result and the exact complete expected batch
    from the genuine source inside, independently verifies every
    unit's source-bound d4b2b2b publication from the explicit isolated
    root before any SQL, and delegates the one ``BEGIN IMMEDIATE``
    transaction to the private writer seam over the already-open
    isolated V3 store. Returns the redacted receipt of the one RECLAIM
    — ``RECLAIMED`` for a fresh commit of exactly one event and one
    lease-fenced projection update, ``EXACT_REPLAY`` for the
    originally recorded result under the same command key and
    semantics with zero writes. Any failure raises one fixed
    value-free typed outcome before or within the transaction; an
    uncertain commit outcome raises the one fixed outcome-unknown
    failure resolved only by a fresh strict read or an exact replay
    of the reclaim command.
    """

    if (
        type(store) is not CandidateStore
        or not isinstance(root, (str, Path))
        or type(completion) is not SidecarSpawnCompletionResult
        or type(parent_job) is not DomainJob
        or type(policy) is not SidecarChildEnvelopePolicyResult
        or type(command) is not SidecarChildReclaimCommand
    ):
        # A hostile ``Path`` subclass is refused deeper by the
        # verifier seam's own exact concrete-type root fence; the
        # entry accepts only the plain built-in path flavors, and the
        # reclaim command is exactly the frozen value — anything else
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
    # The explicit V3-02 RECLAIM inputs become one reclaim transition
    # inside; a command the unchanged contract refuses never reaches
    # the verifier or the store, and the typed failure is raised in
    # normal flow so no value-bearing construction rejection survives
    # as a hidden cause or context.
    transition = None
    try:
        transition = JobTransition(
            kind=JobTransitionKind.RECLAIM,
            idempotency_key=command.idempotency_key,
            expected_attempt_count=command.expected_attempt_count,
            occurred_at=command.occurred_at,
            lease_owner=command.lease_owner,
            claim_token=command.claim_token,
            lease_until=command.lease_until,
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
    # The pre-write structural proof: the exact batch the reclaim is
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
    # accessor for the reclaim repository — the frozen d3c-family
    # surface guards hold ``CandidateStore``'s public names free of
    # every child-reclaim seam token — so this seam consumes the
    # store's private, once-per-open construction directly.
    outcome = store._child_reclaim_repository.reclaim_sidecar_child_job(
        batch, command.child_job_id, transition
    )
    return _receipt(outcome)


# -- the one redacted receipt ---------------------------------------------------


def _receipt(
    outcome: SidecarChildReclaimStoreOutcome,
) -> SidecarChildReclaimReceipt:
    """Assemble the one redacted receipt of a proven outcome.

    The typed failure is raised only after the handler has finished,
    so neither ``__cause__`` nor ``__context__`` can carry a
    value-bearing construction rejection.
    """

    try:
        receipt = SidecarChildReclaimReceipt(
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
    """Raise the typed fixed-secret-safe reclaim rejection."""

    raise SidecarChildReclaimRejection(message) from None
