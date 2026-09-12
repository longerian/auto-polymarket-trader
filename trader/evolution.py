"""Issue #104: evolution event record for variant lineage + decisions.

DGM-style harness evolution requires durable answers to "which variant
did this one evolve from, what mutation was applied, and why was it
accepted or rejected". Rejected proposals are first-class records —
the archive of negative results is what makes later backtests able to
avoid re-proposing failed mutations.

This module defines the record shape only; persistence goes through
:meth:`trader.storage.Storage.record_evolution_event` into the additive
``evolution_events`` table. No trading/risk/execution authority.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EvolutionEvent:
    """One harness/prompt/rubric/config mutation proposal or decision.

    ``parent_revision`` / ``child_revision`` are git SHAs (or explicit
    ``unavailable:*`` markers when capture failed — never silently
    empty). ``fitness_before`` / ``fitness_after`` are comparable
    scalars from the eval harness (None when the proposal was rejected
    before evaluation). Rejected events carry ``accepted=False`` and a
    non-empty ``rejection_reason``.
    """

    parent_revision: str
    child_revision: str
    mutation_description: str
    proposer_trace_id: str | None = None
    fitness_before: float | None = None
    fitness_after: float | None = None
    accepted: bool = False
    rejection_reason: str | None = None
    #: PR #180 review P2-4: content-level dedup key (hash of
    #: parent_revision + variant content). Optional for callers using
    #: hand-built lineage rows; the harness loop always sets it.
    variant_content_key: str | None = None

    def __post_init__(self) -> None:
        if not self.parent_revision or not self.child_revision:
            raise ValueError(
                "evolution events require explicit parent/child revisions "
                "(use an 'unavailable:*' marker, never an empty string)"
            )
        if not self.mutation_description.strip():
            raise ValueError("mutation_description must be non-empty")
        if not self.accepted and not (self.rejection_reason or "").strip():
            raise ValueError(
                "rejected evolution events require a rejection_reason "
                "(issue #104: negative results are first-class records)"
            )

    def to_row(self) -> dict[str, object]:
        return {
            "parent_revision": self.parent_revision,
            "child_revision": self.child_revision,
            "mutation_description": self.mutation_description,
            "proposer_trace_id": self.proposer_trace_id,
            "fitness_before": self.fitness_before,
            "fitness_after": self.fitness_after,
            "accepted": int(self.accepted),
            "rejection_reason": self.rejection_reason,
            "variant_content_key": self.variant_content_key,
        }
