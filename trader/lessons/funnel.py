"""Self-evolution funnel metrics (追加裁定 §7).

Renders the full observability funnel::

    raw observations
    → frozen hypotheses
    → supported lessons
    → actionable lessons
    → generated proposals
    → valid proposals
    → shadow experiments
    → statistically positive experiments
    → promoted versions

Counts are deterministic given the lesson registry (SSOT for lesson
truth) plus the intervention lineage store (SSOT for proposal /
experiment / outcome). Read-only: this module never mutates state.

Definitions:

- ``raw_observations``: lessons registered in the event log (every
  registry lesson originates from a raw observation);
- ``frozen_hypotheses``: registered lessons with a deterministic
  hypothesis fingerprint (== registration; both numbers are shown so
  an unfrozen observation backlog would be visible immediately);
- ``supported_lessons``: ``support_status == supported`` regardless of
  freshness (support is orthogonal to freshness, §6);
- ``actionable_lessons``: supported AND carrying non-empty
  ``actionability`` metadata;
- ``generated_proposals``: distinct proposals the lineage store ever
  saw (accepted or rejected);
- ``valid_proposals``: proposals whose typed lesson refs passed the
  deterministic budget-validator dereference (recorded via
  ``record_proposal``);
- ``shadow_experiments``: distinct experiments created from those
  proposals;
- ``statistically_positive_experiments``: experiments whose recorded
  outcome is statistically positive (paired forward evidence);
- ``promoted_versions``: experiments whose outcome is ``promoted``.
"""
from __future__ import annotations

from typing import Any

from trader.lessons.lineage import LineageStore
from trader.lessons.registry import LessonRegistry

FUNNEL_STAGES = (
    "raw_observations",
    "frozen_hypotheses",
    "supported_lessons",
    "actionable_lessons",
    "generated_proposals",
    "valid_proposals",
    "shadow_experiments",
    "statistically_positive_experiments",
    "promoted_versions",
)


def funnel_report(
    registry: LessonRegistry,
    lineage: LineageStore,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """Compute the self-evolution funnel (read-only, deterministic)."""
    entries = registry.lesson_entries(now=now)

    supported = [
        e for e in entries if e["support_status"] == "supported"
    ]
    actionable = [
        e for e in supported
        if e.get("actionability")
        and (
            e["actionability"].get("strategy_keys")
            or e["actionability"].get("candidate_parameters")
        )
    ]

    records = lineage.all_records()
    valid_proposals = {
        r["proposal_id"] for r in records
        if r["record_type"] == "proposal_cited_lessons"
    }
    rejected_proposals = {
        r["proposal_id"] for r in records
        if r["record_type"] == "proposal_budget_rejected"
    }
    experiments = {
        r["experiment_id"] for r in records
        if r["record_type"] == "experiment_created"
    }
    outcome_records = [
        r for r in records if r["record_type"] == "experiment_outcome"
    ]
    positive = {
        r["experiment_id"] for r in outcome_records
        if r["statistically_positive"]
    }
    promoted = {
        r["experiment_id"] for r in outcome_records if r["outcome"] == "promoted"
    }

    counts = {
        "raw_observations": len(entries),
        "frozen_hypotheses": sum(
            1 for e in entries if e.get("hypothesis_fingerprint")
        ),
        "supported_lessons": len(supported),
        "actionable_lessons": len(actionable),
        "generated_proposals": len(valid_proposals | rejected_proposals),
        "budget_rejected_proposals": len(rejected_proposals),
        "valid_proposals": len(valid_proposals),
        "shadow_experiments": len(experiments),
        "statistically_positive_experiments": len(positive),
        "promoted_versions": len(promoted),
    }
    # conversion ratios (None when a stage is empty)
    ratios: dict[str, float | None] = {}
    for prev, cur in zip(FUNNEL_STAGES, FUNNEL_STAGES[1:]):
        p, c = counts[prev], counts[cur]
        ratios[f"{prev}_to_{cur}"] = round(c / p, 4) if p else None
    return {
        "stages": FUNNEL_STAGES,
        "counts": counts,
        "conversion_ratios": ratios,
        "negative_interventions_recorded": len(lineage.negative_interventions()),
        "note": (
            "generated_proposals = valid ∪ budget-rejected; only valid "
            "proposals (typed lesson refs dereferenced OK) can create "
            "shadow experiments (fail-closed)."
        ),
    }
