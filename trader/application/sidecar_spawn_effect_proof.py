"""V3-04V3c4b3b terminal per-unit spawn-effect proof.

This module owns exactly one new application authority boundary (the
Codex-approved frozen contract
``docs/architecture/2026-10-07-v3-04v3c4b3b-terminal-spawn-effect-proof-plan.md``
is authoritative; this docstring maps it to code): one isolated
read-only verifier that may mint one immutable content-addressed
per-unit spawn-effect proof only from terminal durable truth. The
verifier independently strict-reads one exact durable c4b2 provider
authorization, its one exact original c4b2 outcome, and the complete
bounded c4b3a reconciliation history of that authorization — each
exactly once and in that order — and mints a proof only from one of
two terminal truth forms: ``terminal_original`` (an immutable original
``ACCEPTED``/``REJECTED`` c4b2 outcome with exactly empty history) or
``terminal_reconciled`` (an original ``UNKNOWN`` whose canonically
ordered immutable history ends in exactly one terminal observation
after zero or more ``UNKNOWN`` observations).

An ``accepted`` proof proves only that the exact provider request for
the exact selected spawn unit was accepted, with the exact external
handle justified by the terminal durable evidence. A ``rejected``
proof is the distinct terminal proof that the exact provider request
for that unit was rejected and therefore carries no external handle.
``UNKNOWN``, absence, malformed, mismatched, aliased, ambiguous,
conflicting, unavailable, or commit-uncertain evidence never mints a
proof. The verifier never trusts a c4b3a application result, a caller
boolean, a provider return, or a reconstructed history, and performs
no provider query, spawn call, mutation, append, retry, current-time
read, external IO, or sequence-4 transition.

The frozen :class:`VerifySidecarSpawnEffectRequest` carries only two
pure expectations with zero authority — the exact expected durable
c4b2 authorization record and the exact expected durable c4b2 original
outcome record. Request construction and verifier entry independently
require the exact classes, rerun both complete constructors, and
re-prove the complete c4b2 pair binding; a direct equal reconstruction
of either record grants nothing unless all three source reads prove
the same durable scene. The narrow read-only
:class:`SidecarSpawnEffectProofReadSource` Protocol (the closed
proof-source vocabulary :class:`SidecarSpawnEffectProofSource` belongs
to the proof contract, so the Protocol carries the read-source name)
exposes exactly the existing strict c4b2 attempt read, c4b2 outcome
read, and bounded c4b3a history read; the existing isolated V3
sidecar repository already satisfies these semantics and no
repository or schema change exists here. The c4b2/c4b3a codecs remain
the sole hostile-byte boundary; this module adds no decoder or
normalization path and revalidates the complete pair and the complete
history through the public pure predecessor builders and predicates.

Direct construction of a usable proof is impossible: the exact
:class:`SidecarSpawnEffectProof` requires one module-private
capability snapshot bound to every public semantic and to exactly one
original proof object, excluded from equality, hash, fingerprint, and
``repr``; the proof constructor reruns the complete pair and complete
history validation and the terminal source/effect/observation/handle
matrix from one private single source of truth, rejects any
caller-selected final semantics, and reruns every nested predecessor
constructor so reflective mutation cannot hide behind unchanged
content-address strings. A private, non-exported
``_validate_genuine_spawn_effect_proof`` handoff for a future
separately reviewed sequence-4 slice reruns the complete proof
constructor and object binding; it mints nothing and performs no read
or write. Exact durable replay through a new verifier invocation mints
a new genuine proof object with the same content address — read-only
replay, not duplicate spawn or checkpoint authority.

Every rejection is the one typed fixed-secret-safe
:class:`SidecarSpawnEffectProofRejection` or the fixed secret-safe
constructor ``ValueError``: absence, store failure, corruption,
reported commit uncertainty, inexact durable values, malformed or
conflicting history, and absent terminal truth remain distinct
fail-closed fixed-text outcomes (L-012/L-013), exception chaining is
suppressed, and no payload JSON, provider request content,
route/packet/output content, handle, id/fingerprint/idempotency key,
source exception text, SQL, path, URL, environment, credential,
prompt, session, claim token, or hostile value is rendered (L-010).
This module imports only the standard library and public pure
contracts from
``trader.persistence.sidecar_spawn_provider_outcome`` and
``trader.persistence.sidecar_spawn_provider_reconciliation``; it
grants no sequence-4, child-job, agent-result, completeness (#260),
fairness (#229), GREEN, Product Control, runtime, V2, production, or
trading authority.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import NamedTuple, NoReturn, Protocol

from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    SidecarSpawnProviderAttemptRecord,
    SidecarSpawnProviderOutcomeRecord,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    SidecarSpawnProviderReconciliationObservationRecord,
    build_sidecar_spawn_provider_reconciliation_binding,
    build_sidecar_spawn_provider_reconciliation_request,
    sidecar_spawn_provider_outcome_record_binds_attempt,
    sidecar_spawn_provider_reconciliation_request_binds_pair,
)

#: Exact contract version of this terminal spawn effect-proof family.
SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION = 1

#: Exact closed version of the terminal c4b2/c4b3a spawn verifier.
SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION = 1

#: Domain-separation tag of the canonical proof-fingerprint payload.
SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA = (
    "v3.daily-review-sidecar.spawn-effect-proof.fingerprint.v1"
)

#: Domain-separation tag of the canonical proof-id payload.
SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA = (
    "v3.daily-review-sidecar.spawn-effect-proof.identity.v1"
)

#: Opaque fixed prefix of every derived terminal spawn effect-proof id.
SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX = "drssepp_"

_HEX_DIGITS = frozenset("0123456789abcdef")

_NOT_GENUINE_PAIR_TEXT = (
    "the expected c4b2 attempt/outcome pair must be two exact "
    "constructor-valid records whose complete bindings reconstruct "
    "against each other"
)

_NOT_GENUINE_REQUEST_TEXT = (
    "verify_spawn_effect requires a VerifySidecarSpawnEffectRequest "
    "carrying one genuine c4b2 attempt/outcome expectation pair"
)

_SOURCE_FAILURE_TEXT = (
    "the spawn-effect proof source failed; no spawn effect proof can "
    "be minted"
)

_ABSENT_ATTEMPT_TEXT = (
    "the durable c4b2 provider authorization is absent from this "
    "proof source; no spawn effect proof can be minted"
)

_ABSENT_OUTCOME_TEXT = (
    "the durable c4b2 provider original outcome is absent from this "
    "proof source; no spawn effect proof can be minted"
)

_UNPROVEN_PAIR_TEXT = (
    "the durable c4b2 attempt/outcome pair does not equal the exact "
    "expected pair; the durable facts win and no spawn effect proof "
    "is minted"
)

_CANONICAL_REQUEST_TEXT = (
    "the canonical reconciliation request of this durable pair does "
    "not reconstruct; no spawn effect proof is minted"
)

_HISTORY_MALFORMED_TEXT = (
    "the read reconciliation observation history is not the exact "
    "bounded tuple of constructor-valid observations in canonical "
    "strict order with unique ids; no spawn effect proof is minted"
)

_HISTORY_REQUEST_TEXT = (
    "a reconciliation observation history row does not carry the "
    "exact canonical reconciliation request of this durable c4b2 "
    "pair; foreign history never justifies a spawn effect"
)

_HISTORY_TERMINAL_CONFLICT_TEXT = (
    "the reconciliation observation history carries contradictory "
    "terminal truth; a terminal observation is the immutable last "
    "row and nothing may follow it"
)

_HISTORY_FOR_TERMINAL_ORIGINAL_TEXT = (
    "a terminal original provider outcome admits exactly one empty "
    "reconciliation history; any observation row is impossible under "
    "the c4b3a contract and rejects"
)

_UNRESOLVED_TERMINAL_TRUTH_TEXT = (
    "the original provider outcome remains unknown with no terminal "
    "reconciliation observation; terminal truth is absent and no "
    "spawn effect proof is minted"
)

_HANDLE_TRUTH_TEXT = (
    "the terminal truth does not justify the closed state/handle "
    "matrix; accepted truth requires the exact terminal external "
    "handle and rejected truth requires none"
)

_PROOF_SEMANTICS_TEXT = (
    "the carried terminal spawn-effect semantics do not equal the "
    "terminal truth of the carried durable scene; caller-selected "
    "final semantics never construct"
)

_PROOF_MINT_TEXT = (
    "a spawn effect proof is minted only by the verifier over proven "
    "durable facts"
)

_PROOF_CAPABILITY_MATCH_TEXT = (
    "the spawn effect-proof capability does not match this proof's "
    "complete semantics"
)

_PROOF_CAPABILITY_BIND_TEXT = (
    "the spawn effect-proof capability is bound to exactly one "
    "genuine proof"
)

_PROOF_CAPABILITY_IMMUTABLE_TEXT = "the proof capability is immutable"

_PROOF_CAPABILITY_NOT_SERIALIZABLE_TEXT = (
    "the proof capability is not serializable"
)

_NOT_GENUINE_PROOF_TEXT = (
    "the supplied value is not an exact genuine spawn effect proof "
    "minted by the verifier over proven durable facts"
)


class SidecarSpawnEffectVerifierIdentity(StrEnum):
    """Closed identity of one supported terminal spawn verifier.

    One member today: the terminal verifier proving, from the three
    strict durable reads alone, the terminal provider disposition of
    exactly one authorized c4b2 spawn unit — an original terminal
    c4b2 outcome with empty history, or an original ``UNKNOWN``
    closed by exactly one terminal c4b3a observation. Adding a member
    requires a new reviewed authority boundary and contract version,
    never a silent reinterpretation of this one.
    """

    SPAWN_C4B2_C4B3A_TERMINAL = "spawn.c4b2-c4b3a-terminal"


class SidecarSpawnEffectProofSource(StrEnum):
    """The closed proof-source vocabulary of one terminal truth form.

    ``terminal_original`` is the immutable original c4b2 outcome
    itself as terminal evidence; ``terminal_reconciled`` is the one
    terminal c4b3a observation that closed an original ``UNKNOWN``.
    The final proof disposition never changes, replaces, or hides the
    original outcome or any earlier observation.
    """

    TERMINAL_ORIGINAL = "terminal_original"
    TERMINAL_RECONCILED = "terminal_reconciled"


class SidecarSpawnEffectDisposition(StrEnum):
    """The closed final-effect vocabulary of one terminal proof.

    ``accepted`` proves only that the exact provider request for the
    exact selected spawn unit was accepted; ``rejected`` is the
    distinct terminal proof that it was rejected and therefore
    carries no external handle.
    """

    ACCEPTED = "accepted"
    REJECTED = "rejected"


class SidecarSpawnEffectProofRejection(Exception):
    """One typed fixed-secret-safe fail-closed proof outcome.

    The fixed message text names only the failure category: a
    rejected source value, handle, id, fingerprint, payload, claim
    token, or source exception text is never echoed, and ``from
    None`` at every raise site suppresses exception chaining so no
    value-bearing failure can travel into any traceback or log
    rendering.
    """


@dataclass(frozen=True, slots=True, repr=False)
class VerifySidecarSpawnEffectRequest:
    """One immutable terminal spawn-effect verification request.

    Every field is a pure expectation with zero authority: the exact
    expected durable c4b2 authorization record and the exact expected
    durable c4b2 original outcome record. Construction requires the
    exact record classes, reruns both complete frozen constructors,
    and re-proves the complete c4b2 pair binding, so a subclass, a
    mapping/tuple/duck value, a reflectively mutated record, or a
    pair whose bindings drift rejects before any read. A direct equal
    reconstruction grants nothing: the verifier still independently
    strict-reads the durable scene and requires exact equality. The
    fixed ``repr`` carries no value-bearing text.
    """

    attempt_record: SidecarSpawnProviderAttemptRecord
    outcome_record: SidecarSpawnProviderOutcomeRecord

    _REPR_TEXT = "<sidecar spawn-effect verification request>"

    def __post_init__(self) -> None:
        if type(self.attempt_record) is not SidecarSpawnProviderAttemptRecord:
            _reject(
                "attempt_record must be a SidecarSpawnProviderAttemptRecord"
            )
        if type(self.outcome_record) is not SidecarSpawnProviderOutcomeRecord:
            _reject(
                "outcome_record must be a SidecarSpawnProviderOutcomeRecord"
            )
        try:
            SidecarSpawnProviderAttemptRecord.__post_init__(
                self.attempt_record
            )
            SidecarSpawnProviderOutcomeRecord.__post_init__(
                self.outcome_record
            )
            if not sidecar_spawn_provider_outcome_record_binds_attempt(
                self.outcome_record, self.attempt_record
            ):
                raise ValueError("the expectation pair does not bind")
        except Exception:
            _reject(_NOT_GENUINE_PAIR_TEXT)

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarSpawnEffectProofReadSource(Protocol):
    """The narrow read-only terminal proof-source protocol
    (V3-04V3c4b3b).

    One trusted strict durable read boundary exposing exactly the
    three existing repository semantics: the strict c4b2 authorization
    read by provider idempotency key, the strict c4b2 original
    outcome read by authorization id, and the complete bounded c4b3a
    observation history read by authorization id. There is no write,
    raw row, SQL, connection, generic lookup, handle lookup, provider
    port, clock, or second store on this surface; the concrete
    isolated V3 sidecar repository already satisfies it structurally.
    It returns only the existing immutable public record classes —
    never mappings, booleans, raw rows, or proof values — and the
    verifier invokes each method exactly once, in the declared order,
    failing closed on the first exception.
    """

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


class _TerminalTruth(NamedTuple):
    """The one derived terminal truth of one complete durable scene."""

    proof_source: SidecarSpawnEffectProofSource
    effect_disposition: SidecarSpawnEffectDisposition
    terminal_observation_id: str | None
    terminal_observation_fingerprint: str | None
    justified_external_handle: str | None


def _derive_terminal_truth(
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
    history: tuple[SidecarSpawnProviderReconciliationObservationRecord, ...],
) -> _TerminalTruth:
    """Derive the terminal truth of one complete scene; fail closed.

    The one private single source of truth shared by the verifier and
    the proof constructor. Independently revalidates the complete
    c4b2 pair (exact classes, complete constructors, and the public
    pair-binding predicate) and the complete bounded history under the
    frozen c4b3a rules — the exact tuple within the frozen
    maximum-history bound, every record exact-class and
    constructor-valid, every embedded request exactly the canonically
    derived request of this durable pair, strict canonical
    ``(provider_observed_at, observation_id)`` order, unique ids, at
    most one terminal observation, and a terminal observation only as
    the last row — then derives the closed terminal source/effect/
    observation/handle matrix. Every failure raises the fixed
    secret-safe ``ValueError`` of this module; nothing is normalized,
    inferred, or repaired.
    """

    if type(attempt_record) is not SidecarSpawnProviderAttemptRecord:
        _reject(_UNPROVEN_PAIR_TEXT)
    if type(outcome_record) is not SidecarSpawnProviderOutcomeRecord:
        _reject(_UNPROVEN_PAIR_TEXT)
    try:
        SidecarSpawnProviderAttemptRecord.__post_init__(attempt_record)
        SidecarSpawnProviderOutcomeRecord.__post_init__(outcome_record)
        if not sidecar_spawn_provider_outcome_record_binds_attempt(
            outcome_record, attempt_record
        ):
            raise ValueError("the durable pair does not bind")
    except Exception:
        _reject(_UNPROVEN_PAIR_TEXT)
    if type(history) is not tuple or (
        len(history) > SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
    ):
        _reject(_HISTORY_MALFORMED_TEXT)
    outcome = outcome_record.outcome
    if outcome.state != SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE:
        # An original terminal outcome is proof source
        # terminal_original: the history must be the exact empty
        # tuple, because any row is impossible under the c4b3a
        # contract — it rejects rather than being ignored — and no
        # reconciliation value is invented or attached.
        if history:
            _reject(_HISTORY_FOR_TERMINAL_ORIGINAL_TEXT)
        if outcome.state == SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE:
            handle = outcome.external_handle
            if type(handle) is not str or not handle:
                _reject(_HANDLE_TRUTH_TEXT)
            return _TerminalTruth(
                proof_source=(
                    SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
                ),
                effect_disposition=(
                    SidecarSpawnEffectDisposition.ACCEPTED
                ),
                terminal_observation_id=None,
                terminal_observation_fingerprint=None,
                justified_external_handle=handle,
            )
        if (
            outcome.state != SIDECAR_SPAWN_PROVIDER_REJECTED_STATE
            or outcome.external_handle is not None
        ):
            _reject(_HANDLE_TRUTH_TEXT)
        return _TerminalTruth(
            proof_source=SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL,
            effect_disposition=SidecarSpawnEffectDisposition.REJECTED,
            terminal_observation_id=None,
            terminal_observation_fingerprint=None,
            justified_external_handle=None,
        )
    # An original UNKNOWN is closed only by exactly one terminal
    # c4b3a observation: derive the one canonical reconciliation
    # binding and request from the durable c4b2 pair itself, so every
    # history row is proven to carry exactly this scene's request.
    try:
        binding = build_sidecar_spawn_provider_reconciliation_binding(
            spawn_provider_binding=(
                attempt_record.authorization.provider_request.binding
            )
        )
        canonical_request = (
            build_sidecar_spawn_provider_reconciliation_request(
                binding=binding,
                attempt_record=attempt_record,
                outcome_record=outcome_record,
            )
        )
    except Exception:
        _reject(_CANONICAL_REQUEST_TEXT)
    terminal = None
    seen_observation_ids: set[str] = set()
    previous_key: tuple | None = None
    for record in history:
        if type(record) is not (
            SidecarSpawnProviderReconciliationObservationRecord
        ):
            _reject(_HISTORY_MALFORMED_TEXT)
        try:
            SidecarSpawnProviderReconciliationObservationRecord.__post_init__(
                record
            )
        except Exception:
            _reject(_HISTORY_MALFORMED_TEXT)
        observation = record.observation
        if observation.request != canonical_request:
            _reject(_HISTORY_REQUEST_TEXT)
        if not sidecar_spawn_provider_reconciliation_request_binds_pair(
            observation.request, attempt_record, outcome_record
        ):
            _reject(_HISTORY_REQUEST_TEXT)
        observation_id = observation.observation_id
        if observation_id in seen_observation_ids:
            _reject(_HISTORY_MALFORMED_TEXT)
        seen_observation_ids.add(observation_id)
        key = (observation.provider_observed_at, observation_id)
        if previous_key is not None and key <= previous_key:
            _reject(_HISTORY_MALFORMED_TEXT)
        previous_key = key
        # The immutable terminal fence: once a terminal observation
        # exists, every later row — a second terminal of either
        # polarity or any post-terminal UNKNOWN — contradicts the
        # c4b3a contract and rejects.
        if terminal is not None:
            _reject(_HISTORY_TERMINAL_CONFLICT_TEXT)
        if (
            observation.state
            != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        ):
            terminal = observation
    if terminal is None:
        _reject(_UNRESOLVED_TERMINAL_TRUTH_TEXT)
    if (
        terminal.state
        == SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
    ):
        handle = terminal.external_handle
        if type(handle) is not str or not handle:
            _reject(_HANDLE_TRUTH_TEXT)
        return _TerminalTruth(
            proof_source=(
                SidecarSpawnEffectProofSource.TERMINAL_RECONCILED
            ),
            effect_disposition=SidecarSpawnEffectDisposition.ACCEPTED,
            terminal_observation_id=terminal.observation_id,
            terminal_observation_fingerprint=terminal.observation_fingerprint,
            justified_external_handle=handle,
        )
    if (
        terminal.state
        != SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE
        or terminal.external_handle is not None
    ):
        _reject(_HANDLE_TRUTH_TEXT)
    return _TerminalTruth(
        proof_source=SidecarSpawnEffectProofSource.TERMINAL_RECONCILED,
        effect_disposition=SidecarSpawnEffectDisposition.REJECTED,
        terminal_observation_id=terminal.observation_id,
        terminal_observation_fingerprint=terminal.observation_fingerprint,
        justified_external_handle=None,
    )


# -- the module-private verifier capability ----------------------------------------


class _ProofMintToken:
    """Module-private construction token for the verifier capability."""

    __slots__ = ()


_PROOF_MINT_TOKEN = _ProofMintToken()


class _ProofCapability:
    """Module-private verifier capability minted only by this module.

    Bound by object identity to the complete immutable semantics of
    exactly one original :class:`SidecarSpawnEffectProof` — every
    public field including the derived proof id and fingerprint — and
    to that one proof object, so a capability replayed against a
    second equal-semantics value, an exact-class clone, a
    ``dataclasses.replace`` reconstruction, or a reflectively mutated
    field carries no proof. The one genuine construction performs the
    first and only bind; revalidating that same original object is a
    no-op; every other object rejects. A subclass never claims the
    binding and is already rejected by every exact-class gate. It is
    immutable under ordinary supported Python operations:
    attribute assignment and deletion reject with fixed text, and it
    is non-serializable. It has no public constructor, factory, or
    export; like every authority boundary here this is a
    supported-Python-API marker, not a sandbox against reflection.
    """

    __slots__ = (
        "_proof_contract_version",
        "_verifier_identity",
        "_verifier_version",
        "_proof_id",
        "_proof_fingerprint",
        "_attempt_record",
        "_outcome_record",
        "_reconciliation_history",
        "_proof_source",
        "_effect_disposition",
        "_terminal_observation_id",
        "_terminal_observation_fingerprint",
        "_justified_external_handle",
        "_proof",
    )

    def __init__(
        self,
        token: _ProofMintToken,
        *,
        proof_contract_version: int,
        verifier_identity: SidecarSpawnEffectVerifierIdentity,
        verifier_version: int,
        proof_id: str,
        proof_fingerprint: str,
        attempt_record: SidecarSpawnProviderAttemptRecord,
        outcome_record: SidecarSpawnProviderOutcomeRecord,
        reconciliation_history: tuple[
            SidecarSpawnProviderReconciliationObservationRecord, ...
        ],
        proof_source: SidecarSpawnEffectProofSource,
        effect_disposition: SidecarSpawnEffectDisposition,
        terminal_observation_id: str | None,
        terminal_observation_fingerprint: str | None,
        justified_external_handle: str | None,
    ) -> None:
        if token is not _PROOF_MINT_TOKEN:
            _reject(_PROOF_MINT_TEXT)
        object.__setattr__(
            self, "_proof_contract_version", proof_contract_version
        )
        object.__setattr__(self, "_verifier_identity", verifier_identity)
        object.__setattr__(self, "_verifier_version", verifier_version)
        object.__setattr__(self, "_proof_id", proof_id)
        object.__setattr__(self, "_proof_fingerprint", proof_fingerprint)
        object.__setattr__(self, "_attempt_record", attempt_record)
        object.__setattr__(self, "_outcome_record", outcome_record)
        object.__setattr__(
            self, "_reconciliation_history", reconciliation_history
        )
        object.__setattr__(self, "_proof_source", proof_source)
        object.__setattr__(self, "_effect_disposition", effect_disposition)
        object.__setattr__(
            self, "_terminal_observation_id", terminal_observation_id
        )
        object.__setattr__(
            self,
            "_terminal_observation_fingerprint",
            terminal_observation_fingerprint,
        )
        object.__setattr__(
            self, "_justified_external_handle", justified_external_handle
        )
        object.__setattr__(self, "_proof", None)

    def _bind_proof(self, proof: SidecarSpawnEffectProof) -> None:
        """Claim this capability for exactly one genuine proof object."""

        bound = self._proof
        if bound is None:
            object.__setattr__(self, "_proof", proof)
        elif bound is not proof:
            _reject(_PROOF_CAPABILITY_BIND_TEXT)

    def _matches(self, proof: SidecarSpawnEffectProof) -> bool:
        """Whether every public proof field still equals the snapshot."""

        return (
            self._proof_contract_version
            == proof.proof_contract_version
            and self._verifier_identity == proof.verifier_identity
            and self._verifier_version == proof.verifier_version
            and self._proof_id == proof.proof_id
            and self._proof_fingerprint == proof.proof_fingerprint
            and self._attempt_record == proof.attempt_record
            and self._outcome_record == proof.outcome_record
            and self._reconciliation_history
            == proof.reconciliation_history
            and self._proof_source == proof.proof_source
            and self._effect_disposition == proof.effect_disposition
            and self._terminal_observation_id
            == proof.terminal_observation_id
            and self._terminal_observation_fingerprint
            == proof.terminal_observation_fingerprint
            and self._justified_external_handle
            == proof.justified_external_handle
        )

    def __setattr__(self, name: str, value: object) -> NoReturn:
        _reject(_PROOF_CAPABILITY_IMMUTABLE_TEXT)

    def __delattr__(self, name: str) -> NoReturn:
        _reject(_PROOF_CAPABILITY_IMMUTABLE_TEXT)

    def __reduce__(self) -> NoReturn:
        _reject(_PROOF_CAPABILITY_NOT_SERIALIZABLE_TEXT)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarSpawnEffectProof:
    """One immutable content-addressed terminal per-unit spawn-effect
    proof.

    Carries the exact verifier contract/version/identity, the derived
    proof id and fingerprint, the complete durable c4b2 attempt/outcome
    pair, the complete exact reconciliation history tuple (empty for
    original truth), the closed terminal proof source, the final
    effect disposition, the terminal observation identity exactly when
    the truth is reconciled, and the justified external handle exactly
    when the disposition is accepted. Construction reruns the complete
    pair and complete history validation and the terminal matrix from
    the one private single source of truth, re-derives the canonical
    fingerprint over every proof semantic and the separately
    domain-separated proof id, and requires the module-private
    verifier capability bound to exactly those semantics and exactly
    one original object: wrong, missing, reconstructed, subclass, or
    duck-typed capabilities reject, so no caller value — and no
    caller-selected final disposition, terminal observation, or handle
    — can masquerade as a minted proof. The capability is excluded
    from ``repr``, equality, and hash. A valid proof asserts only the
    narrow terminal spawn-effect contract of this module — nothing
    about a child ``DomainJob``, agent-result validity, sequence-4
    completion, global completeness (#260), fairness (#229), run
    health, GREEN, or delivery.
    """

    proof_contract_version: int
    verifier_identity: SidecarSpawnEffectVerifierIdentity
    verifier_version: int
    proof_id: str
    proof_fingerprint: str
    attempt_record: SidecarSpawnProviderAttemptRecord
    outcome_record: SidecarSpawnProviderOutcomeRecord
    reconciliation_history: tuple[
        SidecarSpawnProviderReconciliationObservationRecord, ...
    ]
    proof_source: SidecarSpawnEffectProofSource
    effect_disposition: SidecarSpawnEffectDisposition
    terminal_observation_id: str | None
    terminal_observation_fingerprint: str | None
    justified_external_handle: str | None
    _capability: _ProofCapability | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    _REPR_TEXT = "<genuine sidecar spawn-effect proof>"

    def __post_init__(self) -> None:
        if (
            type(self.proof_contract_version) is not int
            or self.proof_contract_version
            != SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION
        ):
            _reject(
                "proof_contract_version must be the exact spawn "
                "effect-proof contract version"
            )
        if type(self.verifier_identity) is not (
            SidecarSpawnEffectVerifierIdentity
        ):
            _reject("verifier_identity must be a verifier identity member")
        if (
            self.verifier_identity
            is not SidecarSpawnEffectVerifierIdentity.SPAWN_C4B2_C4B3A_TERMINAL
        ):
            _reject("verifier_identity must be the terminal spawn verifier")
        if (
            type(self.verifier_version) is not int
            or self.verifier_version
            != SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION
        ):
            _reject(
                "verifier_version must be the exact terminal spawn "
                "verifier version"
            )
        _require_proof_id("proof_id", self.proof_id)
        _require_hex64("proof_fingerprint", self.proof_fingerprint)
        if type(self.proof_source) is not SidecarSpawnEffectProofSource:
            _reject("proof_source must be a proof-source member")
        if type(self.effect_disposition) is not (
            SidecarSpawnEffectDisposition
        ):
            _reject("effect_disposition must be an effect member")
        # The complete pair, complete history, and the terminal
        # matrix re-derived from the one private single source of
        # truth: any caller-selected final semantics rejects here.
        truth = _derive_terminal_truth(
            self.attempt_record,
            self.outcome_record,
            self.reconciliation_history,
        )
        if (
            self.proof_source is not truth.proof_source
            or self.effect_disposition is not truth.effect_disposition
            or self.terminal_observation_id
            != truth.terminal_observation_id
            or self.terminal_observation_fingerprint
            != truth.terminal_observation_fingerprint
            or self.justified_external_handle
            != truth.justified_external_handle
        ):
            _reject(_PROOF_SEMANTICS_TEXT)
        if (
            _sha256_hex(
                _canonical_dumps(
                    _proof_fingerprint_payload(
                        proof_contract_version=(
                            self.proof_contract_version
                        ),
                        verifier_identity=self.verifier_identity,
                        verifier_version=self.verifier_version,
                        attempt_record=self.attempt_record,
                        outcome_record=self.outcome_record,
                        reconciliation_history=self.reconciliation_history,
                        proof_source=self.proof_source,
                        effect_disposition=self.effect_disposition,
                        terminal_observation_id=(
                            self.terminal_observation_id
                        ),
                        terminal_observation_fingerprint=(
                            self.terminal_observation_fingerprint
                        ),
                        justified_external_handle=(
                            self.justified_external_handle
                        ),
                    )
                )
            )
            != self.proof_fingerprint
        ):
            _reject("proof_fingerprint must match the proof semantics")
        if (
            _derive_proof_id(
                authorization_id=(
                    self.attempt_record.authorization.authorization_id
                ),
                original_outcome_id=self.outcome_record.outcome.outcome_id,
                proof_source=self.proof_source,
                terminal_evidence_id=(
                    self.outcome_record.outcome.outcome_id
                    if self.proof_source
                    is SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
                    else self.terminal_observation_id
                ),
                effect_disposition=self.effect_disposition,
                proof_fingerprint=self.proof_fingerprint,
            )
            != self.proof_id
        ):
            _reject(
                "proof_id must be derived from the exact terminal "
                "spawn scene"
            )
        if type(self._capability) is not _ProofCapability:
            _reject(_PROOF_MINT_TEXT)
        capability = self._capability
        if not capability._matches(self):
            _reject(_PROOF_CAPABILITY_MATCH_TEXT)
        # The final invariant: the capability is claimed by exactly
        # this one proof object, so an exact-class clone or a
        # ``dataclasses.replace`` reconstruction replaying it cannot
        # construct or revalidate, while the original re-proves
        # unchanged. Only the exact proof class claims the binding: a
        # subclass constructs unbound exactly as before and remains
        # rejected by every exact-class gate downstream.
        if type(self) is SidecarSpawnEffectProof:
            capability._bind_proof(self)

    def __repr__(self) -> str:
        return self._REPR_TEXT


def _validate_genuine_spawn_effect_proof(
    proof: SidecarSpawnEffectProof,
) -> None:
    """Module-private genuine-proof validation handoff
    (V3-04V3c4b3b).

    The minimum private handoff the separately reviewed future
    sequence-4 boundary consumes before any durable read or append
    attempt. It is not exported from ``trader.application`` and is not
    a second constructor. It requires the exact
    :class:`SidecarSpawnEffectProof` class — never a subclass, tuple,
    mapping, or duck type — and then re-runs the complete frozen proof
    invariants from their single source of truth, the proof class's
    own ``__post_init__``, over the supplied value's current fields:
    every field shape, the complete pair and complete history
    revalidation with the canonical reconciliation request
    re-derivation, the terminal source/effect/observation/handle
    matrix, the canonical fingerprint re-derivation, the separately
    domain-separated proof-id re-derivation, and the private verifier
    capability bound to exactly those semantics and exactly that one
    object. Every validation failure — including a reflectively
    tampered field, an exact-class clone, a ``dataclasses.replace``
    reconstruction, a copied or reused capability, or a raw error
    raised by a malformed nested value — is normalized to the one
    typed fixed-secret-safe rejection with suppressed cause and
    context, so no handle, id, fingerprint, payload, token, or secret
    can leak. It mints nothing and adds no completion behavior.
    """

    if type(proof) is not SidecarSpawnEffectProof:
        _reject_typed(_NOT_GENUINE_PROOF_TEXT)
    try:
        # The single source of truth for every proof-value invariant,
        # canonical fingerprint/proof-id derivation, and the exact
        # private capability binding, re-run over the current field
        # values of the already constructed instance.
        SidecarSpawnEffectProof.__post_init__(proof)
    except Exception:
        _reject_typed(_NOT_GENUINE_PROOF_TEXT)


# -- the one read-only verifier -----------------------------------------------------


class SidecarSpawnEffectVerifier:
    """The one read-only terminal spawn verifier (V3-04V3c4b3b).

    Constructed over one injected
    :class:`SidecarSpawnEffectProofReadSource`. One
    ``verify_spawn_effect`` invocation performs the bounded flow of
    the frozen contract: strict request validation, the one strict
    c4b2 attempt read (by the expected outcome's provider idempotency
    key) with exact-class, complete-constructor, and exact-value
    equality against the expected attempt record, the one strict c4b2
    outcome read (by the expected attempt's authorization id) with
    the same equality proof and the public complete pair-binding
    predicate over the two durable values, the one strict bounded
    c4b3a history read — always, including for a terminal original
    outcome — the complete history validation and deterministic
    terminal classification from the one private single source of
    truth, rejection if terminal truth is absent or conflicting, and
    only then the canonical proof fingerprint, the separately derived
    proof id, the module-private capability mint, the proof
    construction, and one final complete self-revalidation. There is
    no loop other than the bounded traversal of the history tuple, no
    recursion, sleep, retry, second read, provider query, spawn call,
    current-time read, append, or external mutation.
    """

    def __init__(self, source: SidecarSpawnEffectProofReadSource) -> None:
        for name in (
            "get_spawn_provider_attempt",
            "get_spawn_provider_outcome",
            "list_spawn_provider_reconciliations",
        ):
            if not callable(getattr(source, name, None)):
                raise TypeError(
                    "SidecarSpawnEffectVerifier requires a source "
                    f"exposing {name}"
                ) from None
        self._source = source

    def verify_spawn_effect(
        self, request: VerifySidecarSpawnEffectRequest
    ) -> SidecarSpawnEffectProof:
        """Prove one exact terminal spawn effect, or fail closed."""

        if type(request) is not VerifySidecarSpawnEffectRequest:
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        try:
            VerifySidecarSpawnEffectRequest.__post_init__(request)
        except Exception:
            raise TypeError(_NOT_GENUINE_REQUEST_TEXT) from None
        attempt_record = request.attempt_record
        outcome_record = request.outcome_record
        # Steps 2-3: the two strict c4b2 reads, each exactly once and
        # in order; any failure stops immediately with no later read.
        durable_attempt = self._read_attempt(
            outcome_record.outcome.provider_idempotency_key
        )
        if type(durable_attempt) is not SidecarSpawnProviderAttemptRecord:
            _reject_typed(_UNPROVEN_PAIR_TEXT)
        try:
            SidecarSpawnProviderAttemptRecord.__post_init__(durable_attempt)
        except Exception:
            _reject_typed(_UNPROVEN_PAIR_TEXT)
        if durable_attempt != attempt_record:
            _reject_typed(_UNPROVEN_PAIR_TEXT)
        durable_outcome = self._read_outcome(
            attempt_record.authorization.authorization_id
        )
        if type(durable_outcome) is not SidecarSpawnProviderOutcomeRecord:
            _reject_typed(_UNPROVEN_PAIR_TEXT)
        try:
            SidecarSpawnProviderOutcomeRecord.__post_init__(durable_outcome)
            if not sidecar_spawn_provider_outcome_record_binds_attempt(
                durable_outcome, durable_attempt
            ):
                raise ValueError("the durable pair does not bind")
        except Exception:
            _reject_typed(_UNPROVEN_PAIR_TEXT)
        if durable_outcome != outcome_record:
            _reject_typed(_UNPROVEN_PAIR_TEXT)
        # Step 4: the one strict bounded history read — always, even
        # for a terminal original outcome — then steps 5-7: complete
        # history validation and deterministic terminal classification
        # from the one private single source of truth, rejecting when
        # terminal truth is absent or conflicting.
        history = self._read_history(
            attempt_record.authorization.authorization_id
        )
        try:
            truth = _derive_terminal_truth(
                durable_attempt, durable_outcome, history
            )
        except ValueError as error:
            _reject_typed(str(error))
        # Step 8: canonical proof derivation, private capability mint,
        # proof construction, and one final complete self-revalidation.
        fingerprint = _sha256_hex(
            _canonical_dumps(
                _proof_fingerprint_payload(
                    proof_contract_version=(
                        SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION
                    ),
                    verifier_identity=(
                        SidecarSpawnEffectVerifierIdentity
                        .SPAWN_C4B2_C4B3A_TERMINAL
                    ),
                    verifier_version=SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
                    attempt_record=durable_attempt,
                    outcome_record=durable_outcome,
                    reconciliation_history=history,
                    proof_source=truth.proof_source,
                    effect_disposition=truth.effect_disposition,
                    terminal_observation_id=truth.terminal_observation_id,
                    terminal_observation_fingerprint=(
                        truth.terminal_observation_fingerprint
                    ),
                    justified_external_handle=(
                        truth.justified_external_handle
                    ),
                )
            )
        )
        proof_id = _derive_proof_id(
            authorization_id=(
                durable_attempt.authorization.authorization_id
            ),
            original_outcome_id=durable_outcome.outcome.outcome_id,
            proof_source=truth.proof_source,
            terminal_evidence_id=(
                durable_outcome.outcome.outcome_id
                if truth.proof_source
                is SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
                else truth.terminal_observation_id
            ),
            effect_disposition=truth.effect_disposition,
            proof_fingerprint=fingerprint,
        )
        proof = SidecarSpawnEffectProof(
            proof_contract_version=(
                SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION
            ),
            verifier_identity=(
                SidecarSpawnEffectVerifierIdentity.SPAWN_C4B2_C4B3A_TERMINAL
            ),
            verifier_version=SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
            proof_id=proof_id,
            proof_fingerprint=fingerprint,
            attempt_record=durable_attempt,
            outcome_record=durable_outcome,
            reconciliation_history=history,
            proof_source=truth.proof_source,
            effect_disposition=truth.effect_disposition,
            terminal_observation_id=truth.terminal_observation_id,
            terminal_observation_fingerprint=(
                truth.terminal_observation_fingerprint
            ),
            justified_external_handle=truth.justified_external_handle,
            _capability=_ProofCapability(
                _PROOF_MINT_TOKEN,
                proof_contract_version=(
                    SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION
                ),
                verifier_identity=(
                    SidecarSpawnEffectVerifierIdentity
                    .SPAWN_C4B2_C4B3A_TERMINAL
                ),
                verifier_version=SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
                proof_id=proof_id,
                proof_fingerprint=fingerprint,
                attempt_record=durable_attempt,
                outcome_record=durable_outcome,
                reconciliation_history=history,
                proof_source=truth.proof_source,
                effect_disposition=truth.effect_disposition,
                terminal_observation_id=truth.terminal_observation_id,
                terminal_observation_fingerprint=(
                    truth.terminal_observation_fingerprint
                ),
                justified_external_handle=truth.justified_external_handle,
            ),
        )
        # One final complete self-revalidation of the minted proof.
        SidecarSpawnEffectProof.__post_init__(proof)
        return proof

    def _read_attempt(
        self, provider_idempotency_key: str
    ) -> SidecarSpawnProviderAttemptRecord:
        durable_attempt = self._call_source(
            lambda source: source.get_spawn_provider_attempt(
                provider_idempotency_key
            )
        )
        if durable_attempt is None:
            _reject_typed(_ABSENT_ATTEMPT_TEXT)
        return durable_attempt

    def _read_outcome(
        self, authorization_id: str
    ) -> SidecarSpawnProviderOutcomeRecord:
        durable_outcome = self._call_source(
            lambda source: source.get_spawn_provider_outcome(
                authorization_id
            )
        )
        if durable_outcome is None:
            _reject_typed(_ABSENT_OUTCOME_TEXT)
        return durable_outcome

    def _read_history(
        self, authorization_id: str
    ) -> tuple[SidecarSpawnProviderReconciliationObservationRecord, ...]:
        """Run the one strict bounded history read; fail closed.

        The return is validated as a whole by the single source of
        truth; this helper only performs the one read, so a hostile
        non-tuple value reaches the same fixed fail-closed rejection
        as every other malformed history shape.
        """

        return self._call_source(
            lambda source: source.list_spawn_provider_reconciliations(
                authorization_id
            )
        )

    def _call_source(self, read):
        """Run one source read; suppress every source exception text."""

        try:
            return read(self._source)
        except Exception:
            _reject_typed(_SOURCE_FAILURE_TEXT)


# -- canonical payload and identity derivation -------------------------------------


def _proof_fingerprint_payload(
    *,
    proof_contract_version: int,
    verifier_identity: SidecarSpawnEffectVerifierIdentity,
    verifier_version: int,
    attempt_record: SidecarSpawnProviderAttemptRecord,
    outcome_record: SidecarSpawnProviderOutcomeRecord,
    reconciliation_history: tuple[
        SidecarSpawnProviderReconciliationObservationRecord, ...
    ],
    proof_source: SidecarSpawnEffectProofSource,
    effect_disposition: SidecarSpawnEffectDisposition,
    terminal_observation_id: str | None,
    terminal_observation_fingerprint: str | None,
    justified_external_handle: str | None,
) -> dict:
    """The domain-separated canonical proof semantics payload.

    Covers every proof semantic except the derived proof id and
    fingerprint: the verifier contract/version/identity, the complete
    nested c4b2 authorization/provider-request/unit scene (bound
    through the exact content addresses whose preimages cover every
    ordered semantic, plus the explicit provider/occurrence/parent/
    intent/descriptor/unit identities and the store-recorded commit
    time), the complete original outcome including its exact content
    address, state, handle, observed time, and store-recorded commit
    time, every complete c4b3a observation in canonical order — each
    bound through its exact content address with the explicit state,
    handle, provider-observed time, and store-recorded commit time —
    the terminal source, the final disposition, the terminal
    observation identity exactly when present, and the justified
    handle. Optional identities are explicit ``null``s in the
    canonical object, never ambiguous omissions; ``json.dumps`` with
    sorted keys provides the canonical spelling, never delimiter
    concatenation, ``repr``, or caller serialization.
    """

    authorization = attempt_record.authorization
    provider_request = authorization.provider_request
    outcome = outcome_record.outcome
    return {
        "$schema": SIDECAR_SPAWN_EFFECT_PROOF_FINGERPRINT_SCHEMA,
        "proof_contract_version": proof_contract_version,
        "verifier_identity": verifier_identity.value,
        "verifier_version": verifier_version,
        "spawn_authorization": {
            "authorization_id": authorization.authorization_id,
            "authorization_fingerprint": (
                authorization.authorization_fingerprint
            ),
            "provider_binding": {
                "provider_id": provider_request.binding.provider_id,
                "adapter_id": provider_request.binding.adapter_id,
                "binding_fingerprint": (
                    provider_request.binding.binding_fingerprint
                ),
            },
            "provider_request_id": (
                provider_request.provider_request_id
            ),
            "provider_request_fingerprint": (
                provider_request.provider_request_fingerprint
            ),
            "provider_idempotency_key": (
                provider_request.provider_idempotency_key
            ),
            "occurrence_id": provider_request.occurrence_id,
            "parent_job_id": provider_request.parent_job_identity.job_id,
            "parent_job_fingerprint": (
                provider_request.parent_job_fingerprint
            ),
            "intent_checkpoint_id": (
                provider_request.spawn_intent_checkpoint_id
            ),
            "intent_fingerprint": provider_request.spawn_intent_fingerprint,
            "descriptor_id": provider_request.descriptor_id,
            "descriptor_fingerprint": (
                provider_request.descriptor_fingerprint
            ),
            "unit_id": provider_request.unit_id,
            "unit_fingerprint": provider_request.unit_fingerprint,
            "dispatch_at": provider_request.dispatch_at.isoformat(),
            "recorded_at": attempt_record.recorded_at.isoformat(),
        },
        "original_outcome": {
            "outcome_id": outcome.outcome_id,
            "outcome_fingerprint": outcome.outcome_fingerprint,
            "state": outcome.state,
            "external_handle": outcome.external_handle,
            "observed_at": outcome.observed_at.isoformat(),
            "recorded_at": outcome_record.recorded_at.isoformat(),
        },
        "reconciliation_history": [
            {
                "observation_id": row.observation.observation_id,
                "observation_fingerprint": (
                    row.observation.observation_fingerprint
                ),
                "state": row.observation.state,
                "external_handle": row.observation.external_handle,
                "provider_observed_at": (
                    row.observation.provider_observed_at.isoformat()
                ),
                "recorded_at": row.recorded_at.isoformat(),
            }
            for row in reconciliation_history
        ],
        "proof_source": proof_source.value,
        "effect_disposition": effect_disposition.value,
        "terminal_observation_id": terminal_observation_id,
        "terminal_observation_fingerprint": terminal_observation_fingerprint,
        "justified_external_handle": justified_external_handle,
    }


def _derive_proof_id(
    *,
    authorization_id: str,
    original_outcome_id: str,
    proof_source: SidecarSpawnEffectProofSource,
    terminal_evidence_id: str,
    effect_disposition: SidecarSpawnEffectDisposition,
    proof_fingerprint: str,
) -> str:
    """Derive the deterministic opaque terminal proof id.

    SHA-256 over a separate domain-separated canonical object binding
    the exact authorization id, the original outcome id, the terminal
    source, the terminal evidence id (the original outcome id or the
    terminal observation id), the final disposition, and the proof
    fingerprint, carrying an opaque fixed prefix. The object is
    canonical JSON, never delimiter concatenation, and the
    fingerprint and proof-id derivations use separate domain
    separators, so exact durable replay produces the same id and any
    occurrence, unit, request, outcome, history, source, disposition,
    or handle change produces a different or invalid proof.
    """

    payload = {
        "$schema": SIDECAR_SPAWN_EFFECT_PROOF_ID_SCHEMA,
        "authorization_id": authorization_id,
        "original_outcome_id": original_outcome_id,
        "proof_source": proof_source.value,
        "terminal_evidence_id": terminal_evidence_id,
        "effect_disposition": effect_disposition.value,
        "proof_fingerprint": proof_fingerprint,
    }
    return SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX + _sha256_hex(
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


def _require_hex64(name: str, value: str) -> None:
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in _HEX_DIGITS for char in value)
    ):
        _reject(f"{name} must be a lowercase SHA-256 hex digest")


def _require_proof_id(name: str, value: str) -> None:
    prefix = SIDECAR_SPAWN_EFFECT_PROOF_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived spawn effect-proof id")


def _reject_typed(message: str) -> NoReturn:
    """Raise the typed fixed-secret-safe proof rejection."""

    raise SidecarSpawnEffectProofRejection(message) from None


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe value rejection."""

    raise ValueError(message) from None
