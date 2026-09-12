"""Issue #107: harness-level self-evolution loop wiring.

Evolution objects here are **harness-level** artifacts — prompt
templates, rubrics, review gates, harness code — NOT strategy
parameters.  Strategy-parameter evolution stays in the existing
shadow loop (``scripts/run_evolution_review.py`` /
``submit_proposal.py``) and must never write ``evolution_events``
(issue #107 hard boundary).

Every accept/reject decision point goes through
``Storage.record_evolution_event`` so the lineage ledger
(``evolution_events``, schema v5 / issue #104) is the single source
of truth for harness evolution history — including rejected
proposals (negative results are first-class records).

Default-off: the whole loop is gated by a sentinel file
``data/evolution/harness-loop.enabled`` (same activation-safety
pattern as the strategy shadow loop's ``data/evolution/.enabled``).
A separate sentinel lets the two loops be activated independently;
absence = disabled = zero writes.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from trader.evolution import EvolutionEvent
from trader.storage import Storage

# ── Activation-safety sentinel (default-off) ───────────────────────
# Distinct from the strategy shadow-loop sentinel
# (``data/evolution/.enabled``) so the two loops stay independently
# switchable; harness evolution is OFF unless this file exists.
HARNESS_LOOP_SENTINEL = Path("data/evolution/harness-loop.enabled")

#: Mutation targets allowed in this loop. Strategy targets are a
#: hard semantic boundary (issue #107 scope item 3).
HARNESS_MUTATION_TARGETS = frozenset({"prompt", "rubric", "harness"})


def is_harness_loop_enabled(sentinel: Path | None = None) -> bool:
    """True only when the harness evolution sentinel file exists."""
    return (sentinel or HARNESS_LOOP_SENTINEL).exists()


def current_revision(repo: Path | None = None) -> str:
    """Current git HEAD SHA; explicit ``unavailable:*`` marker on failure.

    Never silently empty (matches ``EvolutionEvent`` contract).
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return out.stdout.strip()
    except Exception:
        return "unavailable:no-git"


def variant_revision(parent_revision: str, child_variant: Any) -> str:
    """Stable synthetic revision id for an (uncommitted) variant snapshot.

    MVP: variants are proposed as content snapshots, not commits, so
    the child revision is ``variant:<content-hash>`` derived from the
    parent SHA + variant content.  Once accepted variants are applied
    as real commits, the caller may pass the resulting git SHA as
    ``child_revision`` explicitly instead of using this helper.
    """
    payload = json.dumps(
        {"parent": parent_revision, "variant": child_variant},
        sort_keys=True,
        default=str,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"variant:{digest}"


@dataclass(frozen=True)
class HarnessProposal:
    """One harness/prompt/rubric mutation proposal (variant snapshot)."""

    target: str  # one of HARNESS_MUTATION_TARGETS
    mutation_description: str
    child_variant: Any  # full variant snapshot (prompt text, rubric, …)
    proposer_trace_id: str | None = None
    #: Evaluated scores; MVP loop reads them from the paired-eval
    #: provenance attached to the proposal (comparability guaranteed
    #: by #104 evaluator/rubric provenance on the traces).
    fitness_before: float | None = None
    fitness_after: float | None = None


def stored_description(proposal: HarnessProposal) -> str:
    """Canonical stored form of a proposal's mutation description."""
    return f"[{proposal.target}] {proposal.mutation_description}"


class ProposalEvaluator(Protocol):
    """Paired evaluator: comparable scalars for before/after variants."""

    def __call__(self, proposal: HarnessProposal) -> tuple[float | None, float | None]:
        ...


@dataclass(frozen=True)
class StaticPairedEvaluator:
    """Default MVP evaluator: use scores embedded in the proposal.

    The scores must come from a paired eval run whose evaluator /
    rubric provenance (#104) makes them cross-version comparable.
    Injection point for a live evaluator (research-bench re-run) in
    later iterations.
    """

    def __call__(self, proposal: HarnessProposal) -> tuple[float | None, float | None]:
        return proposal.fitness_before, proposal.fitness_after


@dataclass
class ProposalOutcome:
    """Result of one propose→evaluate→decide cycle."""

    status: str  # "accepted" | "rejected" | "skipped-disabled"
    event: EvolutionEvent | None = None
    child_revision: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


class HarnessEvolutionLoop:
    """Minimal complete harness evolution cycle.

    propose → evaluate (paired, comparable scalars) → decide, with
    **every** decision point persisted via
    ``Storage.record_evolution_event``.
    """

    def __init__(
        self,
        storage: Storage,
        *,
        evaluator: ProposalEvaluator | None = None,
        min_improvement: float = 0.0,
        enabled: bool | None = None,
        revision_fn: Callable[[], str] = current_revision,
        sentinel: Path | None = None,
    ) -> None:
        self.storage = storage
        self.evaluator = evaluator or StaticPairedEvaluator()
        self.min_improvement = min_improvement
        self.enabled = (
            is_harness_loop_enabled(sentinel) if enabled is None else enabled
        )
        self.revision_fn = revision_fn

    # ── propose → evaluate → decide ────────────────────────────────
    def run_proposal(self, proposal: HarnessProposal) -> ProposalOutcome:
        """Run one full cycle. Always persists one event (unless the
        loop is disabled — then zero writes by contract)."""
        if not self.enabled:
            return ProposalOutcome(status="skipped-disabled")

        parent_revision = self.revision_fn()

        # Semantic boundary: strategy mutations never enter this loop.
        if proposal.target not in HARNESS_MUTATION_TARGETS:
            return self._record(
                proposal,
                parent_revision,
                child_revision=parent_revision,
                accepted=False,
                rejection_reason=(
                    f"semantic boundary (issue #107): target "
                    f"'{proposal.target}' is not a harness-level "
                    f"mutation; strategy-parameter evolution stays in "
                    f"the shadow loop"
                ),
                status="rejected",
            )

        # Rejection-history dedup: never re-propose an already-rejected
        # mutation (DGM-style negative-result memory).
        dup = find_rejected_by_description(
            self.storage, stored_description(proposal)
        )
        if dup is not None:
            return self._record(
                proposal,
                parent_revision,
                child_revision=parent_revision,
                accepted=False,
                rejection_reason=(
                    f"duplicate of previously rejected mutation "
                    f"(event #{dup['id']}): {dup['rejection_reason']}"
                ),
                status="rejected",
            )

        child_revision = variant_revision(
            parent_revision, proposal.child_variant
        )

        # Paired evaluation: comparable scalars, same evaluator on both
        # sides (comparability per #104 evaluator/rubric provenance).
        fitness_before, fitness_after = self.evaluator(proposal)

        accepted, reason = self._decide(fitness_before, fitness_after)
        return self._record(
            proposal,
            parent_revision,
            child_revision=child_revision if accepted else parent_revision,
            accepted=accepted,
            rejection_reason=reason,
            status="accepted" if accepted else "rejected",
            fitness_before=fitness_before,
            fitness_after=fitness_after,
        )

    def _decide(
        self, fitness_before: float | None, fitness_after: float | None
    ) -> tuple[bool, str | None]:
        if fitness_before is None or fitness_after is None:
            return False, (
                "not evaluated: paired fitness scores unavailable "
                "(proposal rejected before evaluation)"
            )
        if fitness_after > fitness_before + self.min_improvement:
            return True, None
        return False, (
            f"fitness regression / below improvement threshold "
            f"(before={fitness_before}, after={fitness_after}, "
            f"min_improvement={self.min_improvement})"
        )

    def _record(
        self,
        proposal: HarnessProposal,
        parent_revision: str,
        *,
        child_revision: str,
        accepted: bool,
        rejection_reason: str | None,
        status: str,
        fitness_before: float | None = None,
        fitness_after: float | None = None,
    ) -> ProposalOutcome:
        from datetime import UTC, datetime

        event = EvolutionEvent(
            parent_revision=parent_revision,
            child_revision=child_revision,
            mutation_description=stored_description(proposal),
            proposer_trace_id=proposal.proposer_trace_id,
            fitness_before=fitness_before,
            fitness_after=fitness_after,
            accepted=accepted,
            rejection_reason=rejection_reason,
        )
        self.storage.record_evolution_event(event, datetime.now(tz=UTC))
        return ProposalOutcome(
            status=status,
            event=event,
            child_revision=child_revision,
        )


# ── Consumer-side queries (lineage / dedup) ────────────────────────


def find_rejected_by_description(
    storage: Storage, mutation_description: str
) -> dict[str, Any] | None:
    """Latest rejected event matching this exact mutation description.

    Used for rejection-history dedup: a mutation that already failed
    must not be re-proposed blindly.
    """
    rows = storage.fetch_evolution_events(accepted=False)
    for row in reversed(rows):
        if row["mutation_description"] == mutation_description:
            return dict(row)
    return None


def lineage_chain(
    storage: Storage, child_revision: str
) -> list[dict[str, Any]]:
    """Reconstruct the full ancestor chain ending at ``child_revision``.

    Walks parent → child links (``parent_revision`` of each event must
    equal the ``child_revision`` of its ancestor) from the given
    variant back to the root, returned root-first.  Cycles are cut at
    first revisit (append-only ledger makes genuine cycles a data bug,
    but the reader stays robust).
    """
    by_child = {
        row["child_revision"]: dict(row)
        for row in storage.fetch_evolution_events()
    }
    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    rev: str | None = child_revision
    while rev is not None and rev in by_child and rev not in seen:
        seen.add(rev)
        event = by_child[rev]
        chain.append(event)
        rev = event["parent_revision"]
    chain.reverse()
    return chain
