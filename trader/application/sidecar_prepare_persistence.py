"""V3-04V3c2b application one-step PREPARE persistence.

This module owns exactly one new application authority boundary (the
Codex-approved contract
``docs/architecture/2026-09-30-v3-04v3c2b-prepare-persistence-application-plan.md``
is authoritative; this docstring maps it to code): one narrow
application service accepts only an exact genuine V3-04V3c2a
``SidecarPrepareAssemblyResult``, revalidates that genuine handoff,
performs one strict read of the named occurrence, and submits the
result's exact existing ``AcceptSidecarPrepareManifestCommand`` at most
once to the unchanged V3-04V3c1 ``accept_prepare_manifest()``
transaction. It returns only the exact strictly reconstructed C1
``SidecarPrepareManifestRecord``. If the accept call has an unknown
store outcome, it performs at most one strict C1 manifest read and
returns success only when that read proves the exact c2a manifest;
otherwise it fails closed as unresolved commit uncertainty. The service
builds, copies, normalizes, reinterprets, and mutates no c2a fact,
work-plan byte string, digest, manifest, acceptance command, or
identity; it owns no second persistence truth and adds no row, table,
schema, manifest, command, receipt, checkpoint, or persisted
disposition. It never appends or authorizes a checkpoint, advances no
continuation, transitions and finalizes no parent, spawns or executes
no task, calls no Agent/Gateway/backend/transport, reconciles no #260
completeness, owns no #229 fairness/capacity policy, and grants no
proof, completion, or production authority (V2 remains production
until V3-10).

The genuine result is consumed, never reconstructed: the c2a module's
minimum private validation handoff
``_validate_genuine_prepare_assembly_result`` re-runs the exact
result-class check and the complete frozen ``__post_init__`` invariants
— the closed assembler version, exact work-plan bytes and digest,
fact-set fingerprint shape, exact C1 manifest and command classes,
command-to-manifest identity binding, manifest-to-plan digest binding,
occurrence binding, and the module-private assembler capability bound
to exactly those objects and semantics and to exactly the one original
result object it was minted for — over the supplied value's
current fields, so a subclass, direct construction, mapping, tuple,
duck type, fake manifest/command pair, copied or wrong capability, or
reflectively tampered field rejects with the one typed fixed-secret-safe
``SidecarPrepareAssemblyRejection`` before any port call: a fake or
tampered result performs zero durable reads and zero accept calls.
Genuine means minted by and still equal to c2a's complete assembly
semantics; it does not mean current, persisted, effective, completed,
or globally complete.

The service receives a narrow :class:`SidecarPreparePersistencePort`
Protocol exposing only the existing strict V3-04V1/V3-04V3c1 repository
semantics ``get(occurrence_id)``, ``accept_prepare_manifest(command)``,
and ``get_prepare_manifest(occurrence_id)``; the concrete
private-capability ``DailyReviewSidecarRepository`` satisfies it
structurally with no wrapper repository, adapter store, second
connection owner, callback, transaction handle, or generic command
port, and the service never reaches into a repository interior. The
successful return value is the existing exact C1 record — this module
defines no success/result dataclass, disposition enum, registration
mirror, or persistence receipt; the record is the one durable truth.
The initial occurrence read is a deterministic source-health and
presence check only, never an acceptance decision: it must not and does
not reject an exact replay merely because ownership rotated, the parent
became terminal, or the checkpoint prefix advanced after the original
registration — C1's replay-first transaction remains the sole authority
for that distinction, and the adapter always submits the exact c2a
command so C1 alone decides a new authorized row, an exact replay
returning the original record even after reclaim or advancement, or a
changed-semantic conflict. Repeated calls with the same genuine result
stay deterministic and idempotent because C1 owns the one-row
uniqueness and replay rule; two services over separate connections may
race and still each call C1 at most once, with no lock, mutex, ledger,
or winner selection here.

The one :meth:`SidecarPreparePersistenceService.persist_prepare`
invocation performs exactly the bounded frozen algorithm: genuine-result
validation; one strict occurrence read whose ``None`` is the existing
typed C1 rejection and whose strict store/corruption failures propagate
unchanged; at most one ``accept_prepare_manifest`` call passing the
exact command object by identity (never a copied or rebuilt command,
manifest, or field); on a returned record the exact C1 record class
plus exact semantic manifest equality — including the same manifest id
and fingerprint — before returning that record unchanged, with the
original acceptance metadata retained rather than rewritten or rejected
on a legitimate C1 replay after reclaim; existing typed rejection,
conflict, corruption, and non-accept read failures propagating
unchanged with no fallback, coercion, normalization, or retry; and only
on a ``SidecarStoreError``, one strict ``get_prepare_manifest`` read
that proves success only by the exact content-addressed c2a manifest —
``None``, a different valid manifest, or a wrong return type is the one
typed fixed-text :class:`SidecarPrepareCommitUnknown`, never a guessed
fence rejection, absence, or success, while a resolution read's own
typed store or corruption failure propagates its own category. The
resolution read is evidence, not a retry: a later caller may explicitly
re-invoke with a genuine c2a result and C1 replay then resolves the
durable truth. There is no loop, automatic retry, sleep, backoff,
second accept call, reassembly, result mint, checkpoint append, parent
transition, phase execution, clock read, or external IO.

Every fixed failure and ``repr`` is secret-safe: no claim token, ref,
hash, payload, path, SQL text, or source exception text is ever
echoed, and claim tokens stay unpersisted. This module imports only
the standard library, the exact c2a result and its private validator,
public pure ``trader.jobs`` occurrence/manifest record contracts, and
the existing public C1 persistence error taxonomy; it touches no
concrete repository/store/SQLite/schema/codec, Agent, Gateway, backend,
route, transport, V2, filesystem, environment, runtime, scheduler,
Product Control, CLI, Web, prompt, cron, config, strategy, risk,
approval, execution, trading, proof, or completion surface.
"""

from __future__ import annotations

from typing import Protocol

from trader.application.sidecar_prepare_assembler import (
    SidecarPrepareAssemblyResult,
    _validate_genuine_prepare_assembly_result,
)
from trader.jobs import (
    AcceptSidecarPrepareManifestCommand,
    DailyReviewSidecarOccurrence,
    DailyReviewSidecarPrepareManifest,
    SidecarPrepareManifestRecord,
)
from trader.persistence.errors import (
    SidecarPrepareManifestConflict,
    SidecarPrepareManifestRejection,
    SidecarStoreError,
)

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no prepare manifest can be persisted"
)

_UNPROVEN_RECORD_TEXT = (
    "the acceptance outcome does not reconstruct the exact assembled "
    "prepare manifest; no record is returned and nothing is adopted, "
    "rewritten, or normalized"
)


class SidecarPrepareCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved commit-uncertainty failure.

    Raised only after the C1 accept call reported ``SidecarStoreError``
    and the one permitted strict resolution read failed to prove the
    exact c2a manifest: the outcome is never guessed as a fence
    rejection, an absence rejection, or a success, and durable state
    must be resolved by exact replay or read. It carries no command,
    record, token, path, digest, payload, SQL text, or source
    exception, is never persisted, and grants no retry authority. Raise
    sites suppress exception chaining so no value-bearing failure can
    travel into any traceback or log rendering.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the prepare manifest acceptance outcome is unknown and the "
        "exact assembled manifest is not proven; no success or fence "
        "outcome is returned; durable state must be resolved by exact "
        "replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


class SidecarPreparePersistencePort(Protocol):
    """The narrow persistence surface one application call may use.

    Exactly the existing strict repository semantics: one read-only
    ``get(occurrence_id)`` returning the strictly decoded occurrence or
    ``None``, the one transactional C1
    ``accept_prepare_manifest(command)`` returning only a committed
    record, and the one strict ``get_prepare_manifest(occurrence_id)``
    read returning the strictly reconstructed record or ``None``. The
    concrete isolated V3 sidecar repository satisfies this Protocol
    structurally; no wrapper store, shadow ledger, connection, or
    private repository interior is reachable through it.
    """

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def accept_prepare_manifest(
        self, command: AcceptSidecarPrepareManifestCommand
    ) -> SidecarPrepareManifestRecord:
        """Accept exactly one manifest command under the one C1 transaction."""
        ...

    def get_prepare_manifest(
        self, occurrence_id: str
    ) -> SidecarPrepareManifestRecord | None:
        """Return the strictly decoded manifest record, or ``None``."""
        ...


class SidecarPreparePersistenceService:
    """The one application one-step PREPARE persistence service.

    Constructed over one injected
    :class:`SidecarPreparePersistencePort`; the constructor requires
    the three exact callable operations and exposes no repository
    interior. One ``persist_prepare`` invocation performs exactly the
    bounded frozen flow described in the module docstring. There is no
    loop, retry, sleep, backoff, second accept call, reassembly,
    result mint, checkpoint append, parent transition, phase
    execution, clock read, or external IO.
    """

    def __init__(self, port: SidecarPreparePersistencePort) -> None:
        for operation in (
            "get",
            "accept_prepare_manifest",
            "get_prepare_manifest",
        ):
            if not callable(getattr(port, operation, None)):
                raise TypeError(
                    "SidecarPreparePersistenceService requires a port "
                    "exposing get, accept_prepare_manifest, and "
                    "get_prepare_manifest"
                ) from None
        self._port = port

    def persist_prepare(
        self, result: SidecarPrepareAssemblyResult
    ) -> SidecarPrepareManifestRecord:
        """Apply at most one exact genuine assembled PREPARE acceptance.

        Accepts only an exact genuine V3-04V3c2a assembly result —
        validated through the c2a module-private handoff before any
        port call — reads the named occurrence once, submits the
        result's exact existing acceptance command by identity at most
        once to the unchanged C1 transaction, proves a returned record
        reconstructs the exact c2a manifest before returning it
        unchanged, propagates every existing typed C1 failure
        unchanged, and resolves an unknown store outcome with at most
        one strict manifest read that proves success only by the exact
        content-addressed c2a manifest.
        """

        _validate_genuine_prepare_assembly_result(result)
        manifest = result.manifest
        if self._port.get(manifest.occurrence_id) is None:
            raise SidecarPrepareManifestRejection(
                _ABSENT_OCCURRENCE_TEXT
            ) from None
        try:
            record = self._port.accept_prepare_manifest(result.accept_command)
        except SidecarStoreError:
            return self._resolve_unknown_commit(result)
        if not _proves_assembled_manifest(record, manifest):
            raise SidecarPrepareManifestConflict(
                _UNPROVEN_RECORD_TEXT
            ) from None
        return record

    def _resolve_unknown_commit(
        self, result: SidecarPrepareAssemblyResult
    ) -> SidecarPrepareManifestRecord:
        """One strict read-only resolution of an unknown commit outcome.

        The store outcome is unknown, so no fence rejection, absence
        rejection, or success is guessed: success is returned only when
        the one strict C1 manifest read proves the exact
        content-addressed c2a manifest, and every other successful read
        result — a returned absence, a different valid manifest, or a
        wrong return type — is the typed fixed-text
        :class:`SidecarPrepareCommitUnknown`. A resolution read that is
        itself unavailable or corrupt propagates that exact typed
        category rather than being masked. It is never a retry: no
        second accept call exists on any path.
        """

        record = self._port.get_prepare_manifest(result.manifest.occurrence_id)
        if _proves_assembled_manifest(record, result.manifest):
            return record
        raise SidecarPrepareCommitUnknown() from None


def _proves_assembled_manifest(
    record: object, manifest: DailyReviewSidecarPrepareManifest
) -> bool:
    """Whether one returned record proves the exact c2a manifest.

    Success is never inferred from the record's shape or slot alone:
    the value must be the exact C1 record class and its manifest must
    be exactly semantically equal to the assembled c2a manifest —
    including the same manifest id and fingerprint — with the record's
    own acceptance metadata left untouched, since a legitimate C1
    replay after reclaim legitimately carries the original acceptance
    metadata rather than the incoming command's.
    """

    return (
        type(record) is SidecarPrepareManifestRecord
        and record.manifest == manifest
        and record.manifest.manifest_id == manifest.manifest_id
        and record.manifest.manifest_fingerprint == manifest.manifest_fingerprint
    )
