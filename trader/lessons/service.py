"""Lesson validation orchestration (#215): batch validate + BH-FDR +
staleness scan + human-view rendering.

Fail-closed discipline: this service only READS historical data
(football warehouse, strategy ledgers) and WRITES the lesson
registry. It never touches research decisions or production strategy
parameters. A ``supported`` lesson is only eligible to become
proposal EVIDENCE — it never enters production directly.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.lessons.drift import (
    detect_continuous_drift,
    detect_rate_drift,
    detect_relative_rate_drift,
)
from trader.lessons.gate import evaluate_gate
from trader.lessons.registry import (
    DEFAULT_REGISTRY_ROOT,
    VIEW_FILE,
    LessonRegistry,
)
from trader.lessons.seed import seed_lessons
from trader.lessons.spec import Lesson, SupportStatus, hypothesis_fingerprint
from trader.lessons.stats import bh_adjust
from trader.lessons.validators import ValidationContext, run_validator


def now_utc() -> str:
    return datetime.now(UTC).isoformat()


def load_or_bootstrap(
    root: str | Path = DEFAULT_REGISTRY_ROOT,
    *,
    seeds: list[Lesson] | None = None,
) -> LessonRegistry:
    """Open the registry, bootstrapping seed lessons on first run."""
    registry = LessonRegistry(root)
    if not registry.events_path.exists():
        # P2-3 (PR-D2 review): bootstrap under the cross-process
        # writer lock — two concurrent bootstraps must not interleave
        # seed creates.
        with registry.writer_lock():
            if not registry.events_path.exists():
                for lesson in seeds if seeds is not None else seed_lessons():
                    registry.create_lesson(lesson)
                registry.rebuild_projection()
    return registry


def _entry_statement(entry: dict[str, Any]) -> str:
    """Top-level statement, with #302 domain_insight fallback.

    Domain lessons carry the statement INSIDE the frozen hypothesis
    (``hypothesis.judgement.statement``) — their projection entries
    have no top-level ``statement`` key (review P1-2: the old
    ``entry["statement"]`` reads crashed ``render_view`` / daily
    ``validate_all`` the moment the first domain lesson landed).
    """
    statement = entry.get("statement")
    if statement:
        return str(statement)
    hypothesis = entry.get("hypothesis") or {}
    judgement = hypothesis.get("judgement") or {}
    return str(judgement.get("statement") or "")


def _lesson_from_entry(entry: dict[str, Any]) -> Lesson:
    payload = {
        k: entry[k]
        for k in ("lesson_id", "statement", "lesson_type", "hypothesis",
                  "discovery", "origin", "created_at")
    }
    return Lesson.model_validate(payload)


def validate_all(
    registry: LessonRegistry,
    ctx: ValidationContext,
    *,
    lesson_ids: list[str] | None = None,
    batch_id: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Validate due lessons as one BH-FDR-controlled batch (#215 §4).

    Due = raw lessons, INCONCLUSIVE lessons past their retry
    backoff, or supported lessons that went stale/expired
    (revalidation). Each validation emits registry events + an
    immutable artifact, then the projection is rebuilt.
    """
    now = now or now_utc()
    now_dt = datetime.fromisoformat(now.replace("Z", "+00:00"))
    batch_id = batch_id or f"batch-{uuid.uuid4().hex[:12]}"
    entries = registry.lesson_entries(now=now)
    # P1-2 (convergence review): the validation run horizon — all
    # validators consume eligible evidence up to THIS time (not the
    # frozen discovery cutoff); the discovery observation window
    # remains excluded inside each validator.
    run_ctx = ValidationContext(
        football_db=ctx.football_db, ledgers_db=ctx.ledgers_db, now=now
    )
    due: list[dict[str, Any]] = []
    for entry in entries:
        if lesson_ids is not None and entry["lesson_id"] not in lesson_ids:
            continue
        if lesson_ids is not None:
            due.append(entry)
            continue
        # P1-A.4 (convergence review): default "due only" mode honors
        # the retry/backoff schedule — a lesson whose last attempt was
        # INCONCLUSIVE is not retried until next_retry_at, preventing
        # daily automated runs from spamming attempt events. Explicit
        # lesson_ids (manual --all / forced revalidation) bypass it.
        next_retry_at = entry.get("next_retry_at")
        if next_retry_at is not None:
            retry_dt = datetime.fromisoformat(
                next_retry_at.replace("Z", "+00:00")
            )
            if now_dt < retry_dt:
                continue
        support = entry["support_status"]
        if support == SupportStatus.RAW.value:
            due.append(entry)
        elif support == SupportStatus.INCONCLUSIVE.value:
            # P1-1 (convergence review 5190285322): ordinary
            # INCONCLUSIVE lessons re-enter the queue (gated by
            # next_retry_at above) so accumulating data eventually
            # flips them, instead of falling out forever.
            due.append(entry)
        elif support == SupportStatus.SUPPORTED.value and (
            entry["freshness_status"] != "fresh" or entry.get("expired")
        ):
            due.append(entry)

    outcomes: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for entry in due:
        # #302: domain_insight lessons validate through their own
        # scenario_cohort lifecycle (PR-D1 gate + PR-D2 distiller),
        # never the statistical Lesson validators — their hypothesis
        # is a DomainInsightHypothesis, which run_validator is
        # fail-closed against by design. Zero behavior change for
        # the five statistical lesson types.
        if entry.get("lesson_type") == "domain_insight":
            continue
        lesson = _lesson_from_entry(entry)
        outcome = run_validator(lesson, run_ctx)
        outcomes.append((entry, outcome))

    # BH-FDR across the batch's statistical hypotheses (#215 §4)
    p_indexed: list[tuple[int, float]] = [
        (i, o["p_value"])
        for i, (_, o) in enumerate(outcomes)
        if o.get("ok") and o.get("p_value") is not None
        and o["validator"] != "process_invariant"
    ]
    q_values = dict.fromkeys((i for i, _ in p_indexed), None)
    if p_indexed:
        q_list = bh_adjust([p for _, p in p_indexed])
        q_values.update({i: q for (i, _), q in zip(p_indexed, q_list)})

    results: list[dict[str, Any]] = []
    for i, (entry, outcome) in enumerate(outcomes):
        q_value = q_values.get(i)
        if outcome.get("ok") and outcome.get("p_value") is not None:
            outcome["q_value"] = q_value
        gate, reasons = evaluate_gate(
            outcome,
            n_min=entry["hypothesis"]["n_min"],
            q_value=q_value if q_value is not None else (
                outcome.get("q_value")
            ),
        )
        lesson = _lesson_from_entry(entry)
        artifact = {
            "validation_id": registry.next_validation_id(entry["lesson_id"]),
            "lesson_id": entry["lesson_id"],
            "lesson_type": entry["lesson_type"],
            "hypothesis_fingerprint": hypothesis_fingerprint(lesson),
            "statement": _entry_statement(entry),
            "computed_at": now,
            "batch_id": batch_id,
            "gate": gate,
            "gate_reasons": reasons,
            "stats": outcome,
        }
        registry.record_validation(artifact)
        results.append(
            {
                "lesson_id": entry["lesson_id"],
                "validation_id": artifact["validation_id"],
                "gate": gate,
                "reasons": reasons,
                "n": outcome["n"],
                "effect_estimate": outcome["effect_estimate"],
                "p_value": outcome.get("p_value"),
                "q_value": q_value,
            }
        )
    registry.rebuild_projection(now=now)
    render_view(registry, now=now)
    return {
        "batch_id": batch_id,
        "validated": len(results),
        "results": results,
        "projection": {
            e["lesson_id"]: {
                "support_status": e["support_status"],
                "freshness_status": e["freshness_status"],
                "usable_as_evolution_evidence": e[
                    "usable_as_evolution_evidence"
                ],
            }
            for e in registry.lesson_entries(now=now)
        },
    }


def scan_staleness(
    registry: LessonRegistry, *, now: str | None = None
) -> list[str]:
    """T1 passive decay: expire overdue validated lessons (#215 §6)."""
    now = now or now_utc()
    marked: list[str] = []
    for entry in registry.lesson_entries(now=now):
        if (
            entry["support_status"] == SupportStatus.SUPPORTED.value
            and entry["freshness_status"] == "fresh"
            and entry.get("expired")
        ):
            registry.mark_stale(
                entry["lesson_id"],
                reason="validation_expired",
                evidence={"valid_until": entry["valid_until"]},
                at=now,
            )
            marked.append(entry["lesson_id"])
    if marked:
        registry.rebuild_projection(now=now)
        render_view(registry, now=now)
    return marked


def scan_drift(
    registry: LessonRegistry,
    ctx: Any,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """P2-1 (review): wire the two-window drift detectors (#215 §8)
    into the runtime. Read-only over historical data + append-only
    ``lesson_marked_stale`` events when drift is confirmed — this
    never touches research decisions or production parameters.

    The reference rate/n come from the lesson's own immutable
    validation artifact (point estimate + n at validation time);
    ``recent_after`` is the validation completion timestamp, so only
    genuinely post-validation observations enter the drift windows.
    """
    now = now or now_utc()
    results: list[dict[str, Any]] = []
    marked: list[str] = []
    for entry in registry.lesson_entries(now=now):
        if (
            entry["support_status"] != SupportStatus.SUPPORTED.value
            or entry["freshness_status"] != "fresh"
        ):
            continue
        # P1-3 (final review): anchor on the last SUPPORTING validation
        # (never a failed revalidation attempt).
        val = entry.get("last_supporting_validation") or entry.get(
            "last_validation"
        )
        if val is None:
            continue
        # P1-4 (final review): the artifact is loaded through the
        # fail-closed verified reader (existence + hash + gate).
        artifact, artifact_reason = registry.load_verified_validation_artifact(
            entry["lesson_id"],
            val["validation_id"],
            expected_hash=val["validation_hash"],
            expected_gate="SUPPORTED",
        )
        if artifact is None:
            results.append(
                {
                    "lesson_id": entry["lesson_id"],
                    "lesson_type": entry["lesson_type"],
                    "drift": False,
                    "reason": f"artifact_unavailable:{artifact_reason}",
                }
            )
            continue
        stats = artifact.get("stats", {})
        recent_after = val["completed_at"]
        lesson_type = entry["lesson_type"]
        # P1-2 (PR-D2 review): domain_insight lessons have no
        # statistical drift detectors (and no top-level ``statement``
        # for ``_lesson_from_entry``) — their drift signal is the
        # cohort revalidation hook in the distiller, skip here
        # instead of crashing the whole scan on the first SUPPORTED
        # domain lesson.
        if lesson_type == "domain_insight":
            continue
        lesson = _lesson_from_entry(entry)
        if lesson_type in ("rate_comparison", "conditional_rate"):
            # P1-3 (convergence review 5190285322): non-constant
            # comparators monitor the frozen RELATIVE effect
            # (target − comparator), recomputed per window with
            # same-window comparator data; constant comparators keep
            # the target-rate drift test.
            comp_type = lesson.hypothesis.comparator.type
            drift_ref = stats.get("drift_reference") or {}
            if (
                comp_type in ("peer_leagues", "same_league_complement")
                and drift_ref.get("metric") == "relative_rate_effect"
                and drift_ref.get("raw_estimate") is not None
                and drift_ref.get("raw_se")
            ):
                drift = detect_relative_rate_drift(
                    lesson,
                    ctx,
                    reference_effect=float(drift_ref["raw_estimate"]),
                    reference_se=float(drift_ref["raw_se"]),
                    reference_baseline=stats.get("baseline"),
                    recent_after=recent_after,
                )
            else:
                reference_rate = stats.get("point_estimate")
                reference_n = stats.get("n")
                if reference_rate is None or not reference_n:
                    continue
                drift = detect_rate_drift(
                    lesson,
                    ctx,
                    reference_rate=reference_rate,
                    reference_n=reference_n,
                    recent_after=recent_after,
                )
        elif lesson_type in ("model_calibration", "trading_edge"):
            # P1-B (convergence review): drift consumes the RAW-unit
            # reference recorded in the validation artifact
            # (drift_reference.raw_estimate / raw_se — original
            # residual / ROI units), never the direction-aligned
            # effect_estimate, whose sign flips for direction="less"
            # lessons and would mis-anchor the reference band.
            drift_ref = stats.get("drift_reference") or {}
            reference_effect = drift_ref.get("raw_estimate")
            reference_se = drift_ref.get("raw_se")
            if reference_effect is None or not reference_se:
                results.append(
                    {
                        "lesson_id": entry["lesson_id"],
                        "lesson_type": lesson_type,
                        "drift": False,
                        "reason": "no_raw_drift_reference",
                    }
                )
                continue
            drift = detect_continuous_drift(
                lesson,
                ctx,
                reference_effect=float(reference_effect),
                reference_se=float(reference_se),
                recent_after=recent_after,
            )
        else:
            continue
        results.append(
            {
                "lesson_id": entry["lesson_id"],
                "lesson_type": lesson_type,
                "drift": drift.get("drift", False),
                "reason": drift.get("reason"),
                "metric": drift.get("metric"),
            }
        )
        if drift.get("drift"):
            registry.mark_stale(
                entry["lesson_id"],
                reason="drift_detected",
                evidence=drift,
                at=now,
            )
            marked.append(entry["lesson_id"])
    if marked:
        registry.rebuild_projection(now=now)
        render_view(registry, now=now)
    return {"scanned": len(results), "results": results, "marked_stale": marked}


_BADGE = {
    "supported": "✅ SUPPORTED",
    "refuted": "❌ REFUTED",
    "inconclusive": "❓ INCONCLUSIVE",
    "raw": "📝 RAW",
}


def render_view(registry: LessonRegistry, *, now: str | None = None) -> Path:
    """Render the human-readable view (#215 §7: registry is the SSOT,
    lessons-learned markdown is only a projection)."""
    entries = registry.lesson_entries(now=now)
    lines = [
        "# Lessons Learned — auto-rendered view (issue #215)",
        "",
        "> SSOT: data/lesson-registry/lesson-events.jsonl + validations/.",
        "> This file is a projection; never hand-edit as evidence.",
        "",
    ]
    for entry in entries:
        val = entry.get("last_validation")
        badge = _BADGE.get(entry["support_status"], entry["support_status"])
        if entry["support_status"] == "supported":
            if entry["freshness_status"] == "stale":
                badge = "⏳ STALE (待复验)"
            elif entry.get("expired"):
                badge = "⏳ STALE (待复验)"
        stats = ""
        if val:
            stats = (
                f" ({val['completed_at'][:10]}, gate={val['gate']}, "
                f"validation={val['validation_id']})"
            )
        # P1-2 (PR-D2 review): domain_insight entries have no
        # top-level ``statement`` — render the frozen hypothesis
        # judgement.statement instead of crashing (KeyError) on the
        # first domain lesson in the registry.
        statement = _entry_statement(entry)
        lines.append(f"### {entry['lesson_id']} {statement}")
        if entry.get("lesson_type") == "domain_insight":
            hypothesis = entry.get("hypothesis") or {}
            scenario = hypothesis.get("scenario") or {}
            judgement = hypothesis.get("judgement") or {}
            lines.append(
                f"- 域内经验: {scenario.get('scene')} / "
                f"{judgement.get('direction')} @ {scenario.get('league')} "
                f"(scenario_cohort)"
            )
        lines.append(f"- 验证: {badge}{stats}")
        lines.append(
            f"- usable_as_evolution_evidence: "
            f"{entry['usable_as_evolution_evidence']}"
        )
        if entry.get("stale_reason"):
            lines.append(f"- stale 原因: {entry['stale_reason']}")
        lines.append("")
    view = registry.root / VIEW_FILE
    view.parent.mkdir(parents=True, exist_ok=True)
    view.write_text("\n".join(lines), encoding="utf-8")
    return view
