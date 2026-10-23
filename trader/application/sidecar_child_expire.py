"""V3-04V3d4c7c exact registered-child never-STARTed EXPIRE entry.

One isolated application module over the frozen contract
``docs/architecture/2026-10-23-v3-04v3d4c7c-expire-never-started-
child-adr.md``: ``expire_sidecar_child_job(store, root,
completion, parent_job, policy, command)`` accepts exactly one
genuine original or reconciled V3-04V3c4c2 ``COMMITTED``
completion, the exact durable daily-review sidecar parent
``DomainJob`` of that completion's occurrence, the matching d4c1
policy result derived from those inputs, an already-open isolated V3
store, an explicit initialized d4b2b1 child-input root, and one
explicit ``SidecarChildExpireCommand`` naming one exact registered
``child_job_id`` — and nothing else as authority. The policy result
is re-derived inside through the unchanged d4c1 policy over the same
genuine source; a caller-constructed, modified, stale-version, or
foreign candidate never equals the fresh derivation and rejects
before any publication verification or SQL. The active policy
version is fixed by the implementation and is never a caller
argument.

The expire command carries exactly three fields — the exact
registered ``child_job_id``, the per-job ``idempotency_key``, and
the explicit UTC ``occurred_at`` — and nothing else: no attempt
override, lease owner/until, claim token, old lease projection,
task, route, profile, proof/source/batch/publication override,
runtime reference, output, error classification, scheduler hint, or
retry decision. The complete V3-02 ``EXPIRE`` command is derived
inside the locked transaction — never here, never by the caller —
from the strictly decoded current child's attempt count, the exact
named key/time, and the one fixed
``ErrorClassification(DEADLINE_EXPIRED, TASK)`` the implementation
chooses, so the caller controls neither the classification nor any
transition input besides those three fields. The command asserts no
external runtime fact and is never a due-selection, scheduling, or
dispatch authority: it is a request to expire exactly one named
proven-never-started child at or after its hard deadline under the
unchanged V3-02 expire rules.

Before any database write — and before any replay decision — the
exact complete expected batch is re-derived from the genuine source
through the unchanged d4c2 derivation helper and proven
structurally, and every unit's source-bound d4b2b2b publication is
independently verified in canonical descriptor order through the
narrow read-only persistence verifier: exact d3b bytes/ref/digest
and publication identity are rederived from the genuine source —
never accepted from the caller — and the exact canonical intent and
commit records, their relation, and the canonical content leaf's
exact bytes/size/digest and regular, private, single-link identity
are proven from the explicit isolated root. A failed or missing unit
publication rejects the entire expire before any SQL mutation.

The single ``BEGIN IMMEDIATE`` transaction then lives in the private
writer seam: strict reload of the persisted parent, its event chain,
the occurrence binding, the exact c4c2 source checkpoint and complete
checkpoint chain, the complete persisted v14 binding batch, and every
child projection with its complete anchored event chain; the
requested child id resolves to exactly one unit of the exact complete
batch; a recorded expire command key with matching semantic
fingerprint — itself proven one EXPIRE from a scheduled-or-claimed
prior snapshot with exactly ``DEADLINE_EXPIRED + TASK`` at or after
the deadline and no earlier START in its prefix — returns the
originally recorded result read-only with no second event, while the
same key with different semantics is one typed fixed conflict; a new
key first passes the locked state gate — the selected child
currently ``SCHEDULED`` or ``CLAIMED`` with no START event anywhere
in its validated anchored history, so a currently ``RUNNING`` child,
every terminal status, and a child that started and later returned
to either allowed status are all refused before the kernel — then
the hard-deadline gate requiring ``occurred_at`` at or after the
current ``deadline_at`` so nothing is ever written before the
deadline, and only then the unchanged V3-02 ``EXPIRE`` kernel
applies to the proven current head, persisting exactly one event row
and one fenced compare-and-swapped projection update before the one
commit: the status becomes ``expired``, the attempt counter stays
unchanged, the lease triple clears, and no sibling, binding, parent,
or checkpoint row changes. The operation returns only a redacted
immutable expire receipt with a closed disposition — ``EXPIRED`` or
``EXACT_REPLAY``. That receipt proves the one deadline expiry only.
It is not a dispatch credential: it grants no execution or runtime
result, provider/Agent outcome, claim, renew, reclaim, retry,
scheduling, due-selection, child-success, parent-finish, aggregate,
GREEN, Product Control, approval, or trading authority, and no
selection, scan, or fairness decision ever follows from it.

Every failure is a fixed value-free typed outcome with suppressed
exception chaining: no source value, handle, payload, ref, hash,
path, SQL, or hostile exception text is ever exposed through a repr,
error, or log. This module imports only the standard library, the
public pure predecessor values and codecs, the public pure V3-02 job
values, the unchanged d4c2 derivation helper of the registration
module, and the module-private persistence seams of this slice; it
must not be imported by any scheduler, runtime, Agent, Product
Control, CLI, UI, V2, or trading module, and importing the
``trader.application`` package must never load it. The predecessor
seams keep their own typed families: the d4c1 policy, d3b codec,
publication verifier, shared derivation helper, and writer failures
propagate unchanged with their fixed value-free texts.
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
    JobTransitionResult,
)
from trader.persistence.sidecar_child_expire_store import (
    SidecarChildExpireDisposition,
    SidecarChildExpireStoreOutcome,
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
from trader.persistence.store import CandidateStore

_ENTRY_ARGUMENT_TEXT = (
    "the exact child expire requires one already-open isolated "
    "V3 store, one explicit child input root, one genuine committed "
    "spawn completion, its exact durable parent DomainJob, the "
    "matching child envelope policy result, and one explicit expire "
    "command"
)

_POLICY_MISMATCH_TEXT = (
    "the supplied child envelope policy result is not the exact "
    "candidate batch freshly derived from this genuine source under "
    "the one active policy version; a caller-constructed, modified, "
    "or stale candidate is never expire authority"
)

_MALFORMED_COMMAND_TEXT = (
    "the expire command requires bounded non-empty child job id and "
    "idempotency key values and one exact UTC-aware occurrence "
    "instant, and carries no other field"
)

_RECEIPT_INVALID_TEXT = (
    "the expire outcome of the genuine completion does not "
    "reconstruct as one valid expire receipt of the named child"
)

_IDENTIFIER_MAX_LENGTH = 256


class SidecarChildExpireRejection(Exception):
    """One typed fixed-secret-safe fail-closed expire failure.

    The fixed message text names only the failure category — a
    malformed entry argument, a policy result that is not the fresh
    derivation of the genuine source, or an outcome that does not
    reconstruct as one valid expire receipt. No rejected value,
    handle, id, token, fingerprint, payload, path, or source
    exception text is ever echoed, and ``from None`` at every raise
    site suppresses exception chaining. The predecessor seams keep
    their own typed families: the d4c1 policy, d3b codec, publication
    verifier, shared d4c2 derivation helper, and writer failures
    propagate unchanged with their fixed value-free texts.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildExpireCommand:
    """One explicit named-child EXPIRE command of exactly three fields.

    Carries the exact registered ``child_job_id``, the per-job
    ``idempotency_key``, and the explicit UTC ``occurred_at`` — and
    nothing else. It carries no attempt override, lease owner, claim
    token, or lease projection, no task, route, or profile fact, no
    proof/source/batch/publication override, no runtime reference,
    output, error classification, scheduler hint, or retry decision,
    and asserts no external runtime fact: the attempt count and the
    fixed ``DEADLINE_EXPIRED + TASK`` classification are derived
    inside the locked transaction from the strictly decoded current
    snapshot, never accepted from the caller. The fixed redacted
    ``repr`` renders no value.
    """

    child_job_id: str
    idempotency_key: str
    occurred_at: datetime

    _REPR_TEXT = "<sidecar child expire command>"

    def __post_init__(self) -> None:
        for name in ("child_job_id", "idempotency_key"):
            value = getattr(self, name)
            if (
                type(value) is not str
                or not value.strip()
                or len(value) > _IDENTIFIER_MAX_LENGTH
            ):
                raise ValueError(_MALFORMED_COMMAND_TEXT) from None
        if (
            type(self.occurred_at) is not datetime
            or self.occurred_at.utcoffset() != timedelta(0)
        ):
            raise ValueError(_MALFORMED_COMMAND_TEXT) from None

    def __repr__(self) -> str:
        return self._REPR_TEXT


@dataclass(frozen=True, slots=True, repr=False)
class SidecarChildExpireReceipt:
    """One redacted immutable receipt of the one named-child EXPIRE.

    Carries the closed disposition, the occurrence, the named child
    job id, and the exact ``JobTransitionResult`` of the applied or
    replayed V3-02 EXPIRE. It proves the one deadline expiry only: it
    is not a dispatch or selection credential, and it grants no
    execution or runtime result, provider/Agent outcome, retry,
    scheduling, due-selection, child-success, parent-finish,
    aggregate, GREEN, Product Control, approval, or trading
    authority; its fixed redacted ``repr`` exposes no source value.
    """

    disposition: SidecarChildExpireDisposition
    occurrence_id: str
    child_job_id: str
    result: JobTransitionResult

    _REPR_TEXT = "<sidecar child expire receipt>"

    def __post_init__(self) -> None:
        if type(self.disposition) is not SidecarChildExpireDisposition:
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


# -- the one public expire entry ----------------------------------------------


def expire_sidecar_child_job(
    store: CandidateStore,
    root: str | Path,
    completion: SidecarSpawnCompletionResult,
    parent_job: DomainJob,
    policy: SidecarChildEnvelopePolicyResult,
    command: SidecarChildExpireCommand,
) -> SidecarChildExpireReceipt:
    """Expire or exactly replay one explicitly named registered
    never-started child at or after its hard deadline.

    Re-derives the policy result and the exact complete expected batch
    from the genuine source inside, independently verifies every
    unit's source-bound d4b2b2b publication from the explicit isolated
    root before any SQL, and delegates the one ``BEGIN IMMEDIATE``
    transaction to the private writer seam over the already-open
    isolated V3 store; the complete V3-02 EXPIRE command — the
    current attempt count as the stale guard and the fixed
    ``DEADLINE_EXPIRED + TASK`` classification — is derived inside
    that locked transaction, never from this caller. Returns the
    redacted receipt of the one EXPIRE — ``EXPIRED`` for a fresh
    commit of exactly one event and one fenced projection update,
    ``EXACT_REPLAY`` for the originally recorded result under the
    same command key and semantics with zero writes. Any failure
    raises one fixed value-free typed outcome before or within the
    transaction; an uncertain commit outcome raises the one fixed
    outcome-unknown failure resolved only by a fresh strict read or
    an exact replay of the expire command.
    """

    if (
        type(store) is not CandidateStore
        or not isinstance(root, (str, Path))
        or type(completion) is not SidecarSpawnCompletionResult
        or type(parent_job) is not DomainJob
        or type(policy) is not SidecarChildEnvelopePolicyResult
        or type(command) is not SidecarChildExpireCommand
    ):
        # A hostile ``Path`` subclass is refused deeper by the
        # verifier seam's own exact concrete-type root fence; the
        # entry accepts only the plain built-in path flavors, and the
        # expire command is exactly the frozen three-field value —
        # anything else rejects before one publication byte or SQL
        # statement is ever touched.
        _reject(_ENTRY_ARGUMENT_TEXT)
    # The one authority gate: the supplied policy result must be the
    # exact batch freshly derived from this genuine source and parent
    # under the one active policy version — equality over the frozen
    # immutable value — before anything is verified or written.
    derived = derive_sidecar_child_envelope_policy(completion, parent_job)
    if policy != derived:
        _reject(_POLICY_MISMATCH_TEXT)
    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    units = tuple(
        _derived_unit(spec, candidate, source, len(specs))
        for spec, candidate in zip(specs, derived.candidates)
    )
    # The pre-write structural proof: the exact batch the expire is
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
    # accessor for the expire repository — the frozen d3c-family
    # surface guards hold ``CandidateStore``'s public names free of
    # every child-expire seam token — so this seam consumes the
    # store's private, once-per-open construction directly. The
    # complete V3-02 EXPIRE command is derived inside that lock from
    # the named key/time, the strictly decoded current attempt count,
    # and the fixed DEADLINE_EXPIRED + TASK classification.
    outcome = store._child_expire_repository.expire_sidecar_child_job(
        batch,
        command.child_job_id,
        command.idempotency_key,
        command.occurred_at,
    )
    return _receipt(outcome)


# -- the one redacted receipt ---------------------------------------------------


def _receipt(
    outcome: SidecarChildExpireStoreOutcome,
) -> SidecarChildExpireReceipt:
    """Assemble the one redacted receipt of a proven outcome.

    The typed failure is raised only after the handler has finished,
    so neither ``__cause__`` nor ``__context__`` can carry a
    value-bearing construction rejection.
    """

    try:
        receipt = SidecarChildExpireReceipt(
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
    """Raise the typed fixed-secret-safe expire rejection."""

    raise SidecarChildExpireRejection(message) from None
