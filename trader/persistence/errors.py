"""Typed failures for the isolated V3 candidate persistence package.

Every error message is built only from ids, paths, table/column names,
and typed reasons, so it is safe to persist and surface in diagnostics.
"""

from __future__ import annotations


class PersistenceError(RuntimeError):
    """Base class for isolated V3 candidate-store failures."""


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
