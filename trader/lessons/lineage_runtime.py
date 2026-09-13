"""Runtime hooks wiring the intervention lineage into the REAL
authority points (P1-2, final review of PR #216).

The Lesson→Proposal→Experiment→Outcome chain is only meaningful if
the terminal outcome events come from the actual evaluators /
promotion executor — never hand-injected. This module adapts those
authority outputs into ``LineageStore.record_outcome`` calls:

- ``apply_promotion.py`` (human-governed terminal action):
  promote → ``promoted`` / keep_shadow → ``inconclusive`` /
  retire → ``rejected``;
- ``sync_experiment_report.py`` (#40 paired gate REJECT): the
  statistical rejection is terminal evidence — ``rejected`` with a
  non-positive flag.

All hooks are idempotent (replays never duplicate events) and
best-effort at the call sites: a lineage write failure is reported as
a warning string and must not break the main workflow.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.lessons.lineage import LineageStore
from trader.lessons.registry import DEFAULT_REGISTRY_ROOT


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _paired_eval_stats_positive(paired_eval: dict[str, Any] | None) -> bool | None:
    """Derive statistical positivity from the ACTUAL paired gate output.

    Returns None when no paired evidence is available (the caller
    then records statistically_positive=False with the honest caveat
    in evidence).
    """
    if not isinstance(paired_eval, dict):
        return None
    checks = paired_eval.get("checks") or {}
    outcome = paired_eval.get("outcome")
    if outcome == "READY_FOR_HUMAN_REVIEW":
        return True
    if outcome == "REJECT":
        return False
    # fall back: all regression checks passed with enough pairs
    pair_count = paired_eval.get("pair_count") or 0
    if pair_count and checks and all(bool(v) for v in checks.values()):
        return True
    return False


def record_outcome_from_promotion_action(
    *,
    experiment_id: str,
    proposal_id: str,
    human_action: str,
    paired_eval: dict[str, Any] | None,
    decision: dict[str, Any],
    lineage_root: str | Path = DEFAULT_REGISTRY_ROOT,
) -> str | None:
    """Hook for ``apply_promotion.py`` after the executor succeeds.

    Evidence comes from the actual promotion-decision record + paired
    evaluation payload — never hand-injected numbers.
    """
    outcome_map = {
        "promote": "promoted",
        "keep_shadow": "inconclusive",
        "retire": "rejected",
    }
    outcome = outcome_map.get(human_action)
    if outcome is None:
        return f"lineage-outcome: unknown human action {human_action!r}"
    positive = _paired_eval_stats_positive(paired_eval)
    evidence = {
        "source": "apply_promotion",
        "decision_id": decision.get("decision_id"),
        "human_action": human_action,
        "rationale": decision.get("rationale"),
        "paired_eval": (
            {
                "outcome": (paired_eval or {}).get("outcome"),
                "pair_count": (paired_eval or {}).get("pair_count"),
                "checks": (paired_eval or {}).get("checks"),
            }
            if isinstance(paired_eval, dict)
            else None
        ),
    }
    try:
        LineageStore(lineage_root).record_outcome(
            experiment_id,
            outcome=outcome,
            statistically_positive=bool(positive),
            evidence=evidence,
            at=_now(),
        )
        return None
    except Exception as exc:  # noqa: BLE001
        return f"lineage-outcome: {type(exc).__name__}: {exc}"


def record_outcome_from_paired_rejection(
    *,
    experiment_id: str,
    report: dict[str, Any],
    lineage_root: str | Path = DEFAULT_REGISTRY_ROOT,
) -> str | None:
    """Hook for ``sync_experiment_report.py`` when the #40 paired gate
    concludes REJECT — a terminal statistical rejection whose evidence
    is the evaluator's own output."""
    gate = report.get("promotion_gate", {}) or {}
    bundle = report.get("evidence_bundle", {}) or {}
    paired = gate.get("paired_evaluation", {}) or {}
    evidence = {
        "source": "sync_experiment_report",
        "gate_outcome": gate.get("outcome"),
        "pair_count": gate.get("paired_evaluation", {}).get("pair_count")
        or bundle.get("pair_count"),
        "delta_hit_rate": (bundle.get("paired_metrics", {}) or {}).get(
            "overall", {}
        ).get("delta_hit_rate"),
        "checks": gate.get("checks"),
        "reasons": gate.get("reasons"),
    }
    _ = paired
    try:
        LineageStore(lineage_root).record_outcome(
            experiment_id,
            outcome="rejected",
            statistically_positive=False,
            evidence=evidence,
            at=_now(),
        )
        return None
    except Exception as exc:  # noqa: BLE001
        return f"lineage-outcome: {type(exc).__name__}: {exc}"
