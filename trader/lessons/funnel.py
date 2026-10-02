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
- ``valid_proposals``: proposals whose TYPED (validated) lesson refs
  passed the deterministic budget-validator dereference (recorded via
  ``record_proposal`` with citation_kind "validated"), i.e. proposals
  that could create a shadow experiment through the fail-closed
  firewall. Observational backfill citations (P2-2, PR #355 review)
  are counted separately in ``observational_backfill_proposals`` and
  are NOT valid proposals — they are historical truth records for
  already-run experiments, not firewall-validated evidence;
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
    typed_valid_proposals: set[str] = set()
    observational_proposals: set[str] = set()
    for r in records:
        if r["record_type"] != "proposal_cited_lessons":
            continue
        # P2-2 (PR #355 review): only typed (validated) citations count
        # as valid proposals — observational backfills are separate.
        kinds = {
            ref.get("citation_kind", "validated")
            for ref in r["lesson_refs"]
        }
        if "observational" in kinds:
            observational_proposals.add(r["proposal_id"])
        else:
            typed_valid_proposals.add(r["proposal_id"])
    valid_proposals = typed_valid_proposals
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
        "generated_proposals": len(
            typed_valid_proposals | observational_proposals | rejected_proposals
        ),
        "budget_rejected_proposals": len(rejected_proposals),
        "valid_proposals": len(valid_proposals),
        "observational_backfill_proposals": len(observational_proposals),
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
            "generated_proposals = typed-valid ∪ observational-backfill ∪ "
            "budget-rejected; only valid proposals (TYPED lesson refs "
            "dereferenced OK) can create shadow experiments "
            "(fail-closed). Observational backfills (#353) are counted "
            "separately and never count as valid proposals."
        ),
    }
