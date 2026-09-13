"""Typed failures for the isolated V3 persistence package.

Every error message is built only from ids, paths, table/column names,
and typed reasons, so it is safe to persist and surface in diagnostics.
The job-store and agent-acceptance failures additionally use fixed
secret-safe text that never echoes job or task ids, idempotency keys,
refs, tokens, hashes, arbitrary values, or SQLite text.
"""

from __future__ import annotations


class PersistenceError(RuntimeError):
    """Base class for isolated V3 store failures."""


class V3StorePathError(PersistenceError):
    """The caller-supplied path is not an isolated store path.

    Raised for the canonical live V2 ``data/trader.db`` path (including
    symlink aliases) in every mode, not only under pytest.
    """


class V3StoreIdentityError(PersistenceError):
    """The file at the caller-supplied path is not this V3 store."""

    def __init__(self, message: str, *, reason: str) -> None:
        self.reason = reason
        super().__init__(message)


class CandidateNotFound(PersistenceError):
    """No candidate aggregate exists for the referenced id."""


class CandidateIdentityConflict(PersistenceError):
    """Native create collided on candidate_id or legacy key identity."""


class CandidateIdempotencyConflict(PersistenceError):
    """Same candidate/idempotency key replayed with different semantics."""


class LegacyExportConflict(PersistenceError):
    """A legacy source ref was replayed with changed export content."""


class ImportedCandidateTradeForbidden(PersistenceError):
    """An imported lineage can never reach trade-authority states."""


class JobCreateRejection(PersistenceError):
    """create() received a snapshot that is not an initial scheduled job."""


class JobCreateConflict(PersistenceError):
    """create() collided on job_id or the job-level idempotency key."""


class JobSnapshotCorruption(PersistenceError):
    """A persisted job row does not reconstruct as a valid DomainJob."""


class JobNotFound(PersistenceError):
    """No job projection exists for the referenced job id."""


class JobTransitionConflict(PersistenceError):
    """Same job/command key replayed with different semantic content."""


class JobProjectionConflict(PersistenceError):
    """The job projection changed before a transition could commit."""


class JobEventCorruption(PersistenceError):
    """A persisted transition event or its chain does not reconstruct."""


class JobDueSelectionConflict(PersistenceError):
    """Same selection key replayed with different semantic content.

    Also raised when a new selection's key already exists as a command
    key on the selected job's event chain: the selection surface cannot
    attest a second transition under it.
    """


class JobDueSelectionCorruption(PersistenceError):
    """A persisted due-selection row does not reconstruct canonically."""


class AgentAcceptanceRejection(PersistenceError):
    """accept() received evidence the trusted gateway did not mint.

    A bare bundle or result, a backend self-report, a rejected or
    forged outcome, a mutated private marker, or an invalid
    idempotency key is rejected before any database write. The read
    handoff raises the same fixed-text rejection for a malformed
    lookup identifier, also before any SQL runs.
    """


class AgentAcceptanceConflict(PersistenceError):
    """Same acceptance key replayed with different semantic content."""


class AgentAcceptanceCorruption(PersistenceError):
    """A persisted acceptance receipt does not reconstruct canonically."""


class AgentAcceptanceStoreError(PersistenceError):
    """An acceptance commit's outcome is unknown; no receipt is returned.

    The failure may sit exactly at the commit boundary, so durable
    state is never reported as unrecorded: the caller resolves it only
    by replaying the exact acceptance or reading the committed row.
    """
