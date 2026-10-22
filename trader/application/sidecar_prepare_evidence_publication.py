"""V3-04V3d4c5b application one-step task-binding evidence publication.

This module owns exactly one narrow application service over the
frozen d4c5b ADR: one publication call accepts only an exact genuine
V3-04V3c2a ``SidecarPrepareAssemblyResult`` — revalidated through the
existing module-private c2a genuine-result handoff before any port
call — performs one strict read of the named occurrence, and submits
the result's exact existing acceptance command together with the
result's exact immutable task-binding evidence batch at most once to
the one d4c5b repository transaction that commits the first manifest
acceptance and the complete evidence batch atomically. It returns only
the exact strictly reconstructed evidence record. If the accept call
has an unknown store outcome, it performs at most one strict evidence
read and returns success only when that read proves both the exact
manifest and the exact complete evidence batch; otherwise it fails
closed as unresolved commit uncertainty. The service builds, copies,
normalizes, reinterprets, and mutates no c2a fact, evidence batch,
manifest, command, or identity, and never publishes evidence for a
legacy manifest-only row. It never appends or authorizes a checkpoint,
projects no AgentTask, invokes no Agent/backend/provider/runtime, and
grants no proof, completion, or production authority.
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
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskBindingEvidenceRecord,
)
from trader.persistence.errors import (
    SidecarPrepareManifestConflict,
    SidecarPrepareManifestRejection,
    SidecarPrepareTaskBindingEvidenceRejection,
    SidecarStoreError,
)

_ABSENT_OCCURRENCE_TEXT = (
    "the daily-review sidecar occurrence is not registered in this "
    "store; no prepare manifest or task-binding evidence can be "
    "published"
)

_UNPROVEN_RECORD_TEXT = (
    "the acceptance outcome does not reconstruct the exact assembled "
    "prepare manifest and task-binding evidence; no record is returned "
    "and nothing is adopted, rewritten, or normalized"
)


class SidecarPrepareEvidenceCommitUnknown(Exception):
    """One typed fixed-secret-safe unresolved commit-uncertainty failure.

    Raised only after the evidence acceptance call reported
    ``SidecarStoreError`` and the one permitted strict resolution read
    failed to prove both the exact c2a manifest and the exact complete
    c2a evidence batch: the outcome is never guessed as a fence
    rejection, an absence rejection, a legacy rejection, or a success,
    and durable state must be resolved by exact replay or read. Raise
    sites suppress exception chaining so no value-bearing failure can
    travel into any traceback or log rendering.
    """

    COMMIT_UNKNOWN_TEXT = (
        "the prepare manifest and task-binding evidence acceptance "
        "outcome is unknown and the exact assembled pair is not proven; "
        "no success or fence outcome is returned; durable state must be "
        "resolved by exact replay or read"
    )

    def __init__(self) -> None:
        super().__init__(self.COMMIT_UNKNOWN_TEXT)


class SidecarPrepareEvidencePublicationPort(Protocol):
    """The narrow persistence surface one publication call may use.

    Exactly the existing strict repository semantics: one read-only
    ``get(occurrence_id)`` returning the strictly decoded occurrence or
    ``None``, the one transactional d4c5b
    ``accept_prepare_manifest_with_task_binding_evidence(command,
    evidence)`` returning only a committed evidence record, and the one
    strict ``get_prepare_task_binding_evidence(occurrence_id)`` read
    returning the strictly reconstructed record, the typed legacy
    rejection for an evidence-missing manifest, or ``None``.
    """

    def get(self, occurrence_id: str) -> DailyReviewSidecarOccurrence | None:
        """Return the strictly reconstructed occurrence, or ``None``."""
        ...

    def accept_prepare_manifest_with_task_binding_evidence(
        self,
        command: AcceptSidecarPrepareManifestCommand,
        evidence: SidecarPrepareTaskBindingEvidenceBatch,
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """Accept one manifest and evidence batch under one transaction."""
        ...

    def get_prepare_task_binding_evidence(
        self, occurrence_id: str
    ) -> SidecarPrepareTaskBindingEvidenceRecord | None:
        """Return the strictly decoded evidence record, or ``None``."""
        ...


class SidecarPrepareEvidencePublicationService:
    """The one application one-step evidence publication service.

    Constructed over one injected
    :class:`SidecarPrepareEvidencePublicationPort`; the constructor
    requires the three exact callable operations and exposes no
    repository interior. One ``publish_prepare_with_task_binding_evidence``
    invocation performs exactly the bounded frozen flow described in
    the module docstring. There is no loop, retry, sleep, backoff,
    second accept call, reassembly, evidence rebuild, checkpoint
    append, parent transition, phase execution, clock read, or
    external IO.
    """

    def __init__(self, port: SidecarPrepareEvidencePublicationPort) -> None:
        for operation in (
            "get",
            "accept_prepare_manifest_with_task_binding_evidence",
            "get_prepare_task_binding_evidence",
        ):
            if not callable(getattr(port, operation, None)):
                raise TypeError(
                    "SidecarPrepareEvidencePublicationService requires a "
                    "port exposing get, "
                    "accept_prepare_manifest_with_task_binding_evidence, "
                    "and get_prepare_task_binding_evidence"
                ) from None
        self._port = port

    def publish_prepare_with_task_binding_evidence(
        self, result: SidecarPrepareAssemblyResult
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """Apply at most one exact genuine assembled evidence acceptance.

        Accepts only an exact genuine V3-04V3c2a assembly result —
        validated through the unchanged c2a module-private handoff
        before any port call — reads the named occurrence once, submits
        the result's exact existing acceptance command and exact
        evidence batch by identity at most once to the one atomic
        transaction, proves a returned record reconstructs the exact
        c2a manifest and evidence before returning it unchanged, and
        resolves an unknown store outcome with at most one strict
        evidence read that proves success only by the exact pair.
        """

        _validate_genuine_prepare_assembly_result(result)
        manifest = result.manifest
        if self._port.get(manifest.occurrence_id) is None:
            raise SidecarPrepareManifestRejection(
                _ABSENT_OCCURRENCE_TEXT
            ) from None
        try:
            record = self._port.accept_prepare_manifest_with_task_binding_evidence(
                result.accept_command, result.task_binding_evidence
            )
        except SidecarStoreError:
            return self._resolve_unknown_commit(result)
        if not _proves_assembled_pair(record, result):
            raise SidecarPrepareManifestConflict(
                _UNPROVEN_RECORD_TEXT
            ) from None
        return record

    def _resolve_unknown_commit(
        self, result: SidecarPrepareAssemblyResult
    ) -> SidecarPrepareTaskBindingEvidenceRecord:
        """One strict read-only resolution of an unknown commit outcome.

        Success is returned only when the one strict evidence read
        proves both the exact content-addressed c2a manifest and the
        exact complete c2a evidence batch. A legacy manifest-only row
        is the typed evidence rejection and resolves as unknown, never
        as success; every other non-proving read result is the typed
        fixed-text commit-unknown failure. It is never a retry: no
        second accept call exists on any path.
        """

        try:
            record = self._port.get_prepare_task_binding_evidence(
                result.manifest.occurrence_id
            )
        except SidecarPrepareTaskBindingEvidenceRejection:
            raise SidecarPrepareEvidenceCommitUnknown() from None
        if _proves_assembled_pair(record, result):
            return record
        raise SidecarPrepareEvidenceCommitUnknown() from None


def _proves_assembled_pair(
    record: object, result: SidecarPrepareAssemblyResult
) -> bool:
    """Whether one returned record proves the exact assembled pair.

    Success is never inferred from the record's shape or slot alone:
    the value must be the exact evidence record class, its manifest
    must be exactly semantically equal to the assembled c2a manifest
    — including the same manifest id and fingerprint — and its
    evidence batch must be exactly semantically equal to the result's
    captured evidence batch, with the record's own acceptance
    metadata left untouched, since a legitimate replay after reclaim
    legitimately carries the original acceptance metadata.
    """

    return (
        type(record) is SidecarPrepareTaskBindingEvidenceRecord
        and record.manifest == result.manifest
        and record.manifest.manifest_id == result.manifest.manifest_id
        and record.manifest.manifest_fingerprint
        == result.manifest.manifest_fingerprint
        and record.evidence == result.task_binding_evidence
    )
