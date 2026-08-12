"""Evolution notification logic (issue #41).

Determines when and what to notify humans about evolution experiments.

Policy:
- READY_FOR_HUMAN_REVIEW → send a dedicated notification (once per evidence change)
- HOLD / REJECT → report in daily review, no separate ping
- Safety conditions (material regression) → urgent notification
- READY→HOLD/REJECT regression → safety alert (urgent context)

All READY notifications must include:
- hypothesis + parameter diff + versions
- paired sample count/tier + performance delta
- subgroup caveats + Eval/Veto evidence
- evidence gaps + mutation_performed=false
- choices (PROMOTE / KEEP SHADOW / RETIRE)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from trader.experiment_tracker import (
    ExperimentRecord,
    READY_FOR_HUMAN_REVIEW,
    HOLD,
    REJECTED,
    check_ready_notification_spam,
    compute_evidence_hash,
    load_experiment,
    update_experiment_status,
)

# Re-export for convenience
READY = READY_FOR_HUMAN_REVIEW


@dataclass(frozen=True)
class NotificationDecision:
    """Decision on whether to send a notification."""

    should_send: bool
    kind: str  # "ready_for_human_review" | "safety_alert" | "regression_alert" | "none"
    message: str
    payload: dict[str, Any] | None = None


def should_notify(
    experiment: ExperimentRecord,
    evaluation: dict[str, Any],
    *,
    tracker_dir: Any = None,
    previous_status: str | None = None,
) -> NotificationDecision:
    """Determine if a notification should be sent.

    Sends for:
    - READY_FOR_HUMAN_REVIEW with new evidence (not previously notified)
    - Safety alerts (material regression detected while READY)
    - READY→HOLD/REJECT regression (urgent context change)

    HOLD/REJECT from non-READY states do not trigger separate notifications.

    Args:
        experiment: The experiment record (pre-sync state).
        evaluation: The evaluation dict from the synced tracker.
        tracker_dir: Optional tracker directory override.
        previous_status: The experiment status BEFORE sync overwrote it.
            If provided, this is used for regression detection instead
            of experiment.status (which may already be overwritten).
    """
    outcome = evaluation.get("outcome", "")
    # Normalise: promotion gate returns uppercase, tracker uses lowercase
    outcome_lower = outcome.lower()
    evidence_hash = compute_evidence_hash(evaluation)

    # Use previous_status if provided (pre-sync), else experiment.status
    effective_status = previous_status if previous_status is not None else experiment.status

    # ── READY→HOLD/REJECT regression: urgent alert ────────────────────
    # If previous status was READY and new status is HOLD/REJECT, this is
    # a significant regression that needs immediate attention.
    # Handle both gate outcome ("reject") and tracker status ("rejected")
    reject_outcomes = (HOLD, REJECTED, "reject")
    if (
        effective_status == READY
        and outcome_lower in reject_outcomes
    ):
        return NotificationDecision(
            should_send=True,
            kind="regression_alert",
            message=(
                f"experiment {experiment.experiment_id} REGRESSED "
                f"from READY to {outcome_lower.upper()}"
            ),
            payload=build_ready_notification(experiment, evaluation),
        )

    # ── READY_FOR_HUMAN_REVIEW ────────────────────────────────────────
    if outcome_lower == READY:
        if check_ready_notification_spam(
            experiment.experiment_id, evidence_hash, tracker_dir
        ):
            return NotificationDecision(
                should_send=False,
                kind="none",
                message="suppressed: unchanged READY evidence",
            )
        return NotificationDecision(
            should_send=True,
            kind="ready_for_human_review",
            message=f"experiment {experiment.experiment_id} ready for human review",
            payload=build_ready_notification(experiment, evaluation),
        )

    # ── Safety alert: material regression while READY ─────────────────
    checks = evaluation.get("checks", {})
    if isinstance(checks, dict):
        material_regressions = [
            name for name, passed in checks.items()
            if not passed and "regression" in name
        ]
        if material_regressions and effective_status == READY:
            return NotificationDecision(
                should_send=True,
                kind="safety_alert",
                message=(
                    f"material regression in experiment "
                    f"{experiment.experiment_id}: "
                    f"{', '.join(material_regressions)}"
                ),
                payload=build_ready_notification(experiment, evaluation),
            )

    # HOLD/REJECT: no separate notification
    return NotificationDecision(
        should_send=False,
        kind="none",
        message=f"outcome {outcome_lower}: reported in daily review",
    )


def record_notification_sent(
    experiment_id: str,
    evaluation: dict[str, Any] | None = None,
    *,
    tracker_dir: Any = None,
) -> None:
    """Record that a notification was actually sent.

    Updates ``last_notification`` timestamp AND ``last_notified_hash`` on
    the experiment record. This closes the notification lifecycle so the
    same evidence doesn't trigger repeat notifications.

    Must be called AFTER actually sending a notification (not before).
    The hash is computed from the tracker's ``last_evaluation`` (the same
    source used by spam check), ensuring consistency.
    """
    # Load experiment to get the canonical last_evaluation from tracker
    record = load_experiment(experiment_id, tracker_dir)
    if record is None:
        return

    # Use tracker's last_evaluation (same source as spam check)
    eval_to_hash = record.last_evaluation if record.last_evaluation else (evaluation or {})
    evidence_hash = compute_evidence_hash(eval_to_hash)

    update_experiment_status(
        experiment_id,
        last_notification=datetime.now(timezone.utc).isoformat(),
        last_notified_hash=evidence_hash,
        tracker_dir=tracker_dir,
        _machine_derived=True,
    )


def build_ready_notification(
    experiment: ExperimentRecord,
    evaluation: dict[str, Any],
) -> dict[str, Any]:
    """Build a complete READY_FOR_HUMAN_REVIEW notification payload.

    Includes all required fields per issue #41 specification:
    - hypothesis + parameter diff + versions
    - paired sample count/tier + performance delta
    - subgroup caveats + Eval/Veto evidence
    - evidence gaps + mutation_performed=false
    - choices (PROMOTE / KEEP_SHADOW / RETIRE)
    """
    # The evaluation dict now carries the full payload from sync (P0-5 fix),
    # including baseline_eval, candidate_eval, researchbench_metrics, and subgroups.
    paired_metrics = evaluation.get("paired_metrics", evaluation)
    overall = evaluation.get("overall", paired_metrics.get("overall", {}))
    evidence_gaps = evaluation.get("evidence_gaps", paired_metrics.get("evidence_gaps", []))
    candidate_eval = evaluation.get("candidate_eval", paired_metrics.get("candidate_eval"))
    baseline_eval = evaluation.get("baseline_eval", paired_metrics.get("baseline_eval"))
    researchbench_metrics = evaluation.get("researchbench_metrics")

    return {
        "experiment_id": experiment.experiment_id,
        "proposal_id": experiment.proposal_id,
        "hypothesis": experiment.hypothesis,
        "falsification": experiment.falsification,
        "parameter_changes": experiment.parameter_changes,
        "base_version": experiment.base_version,
        "shadow_version": experiment.shadow_version,
        "strategy_key": experiment.strategy_key,
        "paired_samples": experiment.paired_samples,
        "sample_tier": experiment.sample_tier,
        "performance_delta": {
            "delta_hit_rate": overall.get("delta_hit_rate"),
            "delta_cumulative_return": overall.get("delta_cumulative_return"),
            "delta_max_drawdown": overall.get("delta_max_drawdown"),
        },
        "subgroup_caveats": _extract_subgroup_caveats(evaluation),
        "eval_evidence": {
            "candidate_eval": candidate_eval,
            "baseline_eval": baseline_eval,
        },
        "researchbench_vetobench": researchbench_metrics,
        "evidence_gaps": evidence_gaps,
        "mutation_performed": False,
        "outcome": evaluation.get("outcome", READY),
        "choices": ["PROMOTE", "KEEP_SHADOW", "RETIRE"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def process_experiment_report(
    report: dict[str, Any],
    experiment_id: str,
    *,
    tracker_dir: Any = None,
) -> tuple[NotificationDecision, str | None]:
    """Deterministic process-report lifecycle (P0-3 fix).

    Executes the full notification-safe sequence in order:
    1. Load experiment → save ``previous_status``
    2. Sync report → updates tracker (status, last_evaluation, hashes)
    3. Decide notification using ``should_notify()`` with ``previous_status``
    4. Return notification decision + experiment_id for caller to act on

    After the caller actually sends the notification, they MUST call
    ``record_notification_sent()`` to close the lifecycle.

    Returns:
        (NotificationDecision, experiment_id or None)
    """
    from trader.experiment_tracker import load_experiment

    # 1. Load experiment → save previous_status
    experiment = load_experiment(experiment_id, tracker_dir)
    if experiment is None:
        return NotificationDecision(
            should_send=False,
            kind="none",
            message=f"experiment not found: {experiment_id}",
        ), None

    previous_status = experiment.status

    # 2. Sync report → updates tracker
    # Lazy import: sync_experiment_report lives in scripts/ which is not
    # a proper package. We inject the path at call time, not import time.
    import sys as _sys
    from pathlib import Path as _Path
    _scripts_dir = _Path(__file__).resolve().parents[1] / "scripts"
    if str(_scripts_dir) not in _sys.path:
        _sys.path.insert(0, str(_scripts_dir))
    from sync_experiment_report import sync_report_to_tracker  # noqa: E402

    sync_result = sync_report_to_tracker(
        report, experiment_id, tracker_dir=tracker_dir
    )

    # 3. Reload updated experiment
    updated_experiment = load_experiment(experiment_id, tracker_dir)
    if updated_experiment is None:
        return NotificationDecision(
            should_send=False,
            kind="none",
            message=f"experiment disappeared after sync: {experiment_id}",
        ), None

    # 4. Get evaluation from the synced tracker
    eval_for_notif = updated_experiment.last_evaluation or {}

    # 5. Decide notification with previous_status preserved
    decision = should_notify(
        updated_experiment,
        eval_for_notif,
        tracker_dir=tracker_dir,
        previous_status=previous_status,
    )

    return decision, experiment_id


def _extract_subgroup_caveats(metrics: dict[str, Any]) -> list[str]:
    """Extract caveats from subgroup analysis."""
    caveats: list[str] = []
    for phase in ("subgroup_t24", "subgroup_t2"):
        sg = metrics.get(phase)
        if sg and isinstance(sg, dict) and sg.get("sample_count", 0) < 30:
            caveats.append(
                f"{phase}: only {sg.get('sample_count')} paired samples "
                f"(insufficient tier)"
            )
    leagues = metrics.get("subgroup_leagues", {})
    if isinstance(leagues, dict):
        for league, sg in leagues.items():
            if isinstance(sg, dict) and sg.get("sample_count", 0) < 30:
                caveats.append(
                    f"league '{league}': only {sg.get('sample_count')} "
                    f"paired samples"
                )
    return caveats


def format_notification_message(notification: dict[str, Any]) -> str:
    """Format a notification payload as a human-readable message."""
    lines = [
        f"🔔 Evolution Experiment Ready for Human Review",
        f"",
        f"Experiment: {notification['experiment_id']}",
        f"Strategy: {notification['strategy_key']}",
        f"Versions: {notification['base_version']} → {notification['shadow_version']}",
        f"",
        f"Hypothesis: {notification['hypothesis']}",
        f"Falsification: {notification['falsification']}",
        f"",
        f"Parameter changes:",
    ]
    for param, value in notification.get("parameter_changes", {}).items():
        lines.append(f"  - {param}: {value}")
    lines.extend([
        f"",
        f"Evidence:",
        f"  Paired samples: {notification['paired_samples']} ({notification['sample_tier']})",
    ])
    delta = notification.get("performance_delta", {})
    if delta.get("delta_hit_rate") is not None:
        lines.append(f"  Δ hit rate: {delta['delta_hit_rate']:+.4f}")
    if delta.get("delta_cumulative_return") is not None:
        lines.append(f"  Δ cumulative return: {delta['delta_cumulative_return']:+.4f}")
    lines.append(f"  mutation_performed: {notification['mutation_performed']}")
    if notification.get("evidence_gaps"):
        lines.append(f"  Evidence gaps: {', '.join(notification['evidence_gaps'][:5])}")
    if notification.get("subgroup_caveats"):
        lines.append(f"  Subgroup caveats:")
        for caveat in notification["subgroup_caveats"]:
            lines.append(f"    - {caveat}")
    lines.extend([
        f"",
        f"Choices: {' / '.join(notification.get('choices', []))}",
    ])
    return "\n".join(lines)
