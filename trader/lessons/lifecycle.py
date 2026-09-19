"""Lesson lifecycle sidecar for the daily evolution run (P1-A,
convergence review). Deterministic, fail-soft, read-only over
historical data — the ONLY writer is the append-only lesson registry
(``lesson_marked_stale`` / validation events).

Order (per review recommendation)::

    load_or_bootstrap
      → scan_staleness / season-boundary queue   (who is due?)
      → validate due                             (with retry/backoff)
      → scan_drift

Every step is individually fail-soft: a broken step is reported as a
warning payload and NEVER breaks the main evidence-collection
workflow that follows.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.lessons.datasources import load_league_matches
from trader.lessons.registry import LessonRegistry
from trader.lessons.service import (
    load_or_bootstrap,
    now_utc,
    scan_drift,
    scan_staleness,
    validate_all,
)
from trader.lessons.validators import ValidationContext

_MAX_TS = "9999-01-01T00:00:00+00:00"

#: Lesson types whose reference population lives in the football
#: warehouse and is therefore subject to season boundaries (#215 §6
#: T3: 赛季边界强制复验).
_SEASONAL_LESSON_TYPES = frozenset({"rate_comparison", "conditional_rate"})


def _parse_ts(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def season_boundary_due(
    registry: LessonRegistry,
    ctx: ValidationContext,
    *,
    now: str | None = None,
) -> list[dict[str, Any]]:
    """T3 deterministic due rule: a supported+fresh warehouse lesson
    is DUE for revalidation when its league has accumulated matches
    from a NEWER season than the season containing the end of the
    lesson's last supporting validation window.

    New season ⇒ the conditioning structure (team composition,
    prior-season rates) changed ⇒ the frozen hypothesis must be
    re-validated on data the validation never saw.
    """
    now = now or now_utc()
    due: list[dict[str, Any]] = []
    for entry in registry.lesson_entries(now=now):
        lesson_type = entry.get("lesson_type")
        if lesson_type not in _SEASONAL_LESSON_TYPES:
            continue
        if (
            entry["support_status"] != "supported"
            or entry["freshness_status"] != "fresh"
        ):
            continue
        val = entry.get("last_supporting_validation")
        if val is None:
            continue
        artifact, reason = registry.load_verified_validation_artifact(
            entry["lesson_id"],
            val["validation_id"],
            expected_hash=val["validation_hash"],
            expected_gate="SUPPORTED",
        )
        if artifact is None:
            due.append(
                {
                    "lesson_id": entry["lesson_id"],
                    "reason": f"artifact_unavailable:{reason}",
                }
            )
            continue
        windows = artifact.get("stats", {}).get("windows", {})
        validation_end = (windows.get("validation") or [None, None])[1]
        league = (entry.get("hypothesis", {}).get("population") or {}).get(
            "league"
        )
        if not validation_end or not league or ctx.football_db is None:
            continue
        matches = load_league_matches(
            ctx.football_db, league, kickoff_before=_MAX_TS
        )
        if not matches:
            continue
        latest_season = max(m.season for m in matches)
        seen_seasons = [
            m.season for m in matches if m.kickoff_at <= validation_end
        ]
        if not seen_seasons:
            continue
        season_at_validation = max(seen_seasons)
        if latest_season > season_at_validation:
            due.append(
                {
                    "lesson_id": entry["lesson_id"],
                    "reason": "season_boundary_crossed",
                    "season_at_validation": season_at_validation,
                    "latest_season": latest_season,
                }
            )
    return due


def due_lesson_ids(
    registry: LessonRegistry,
    ctx: ValidationContext,
    *,
    season_queue: list[dict[str, Any]] | None = None,
    now: str | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Deterministic due queue for one lifecycle run.

    - raw lessons (retry/backoff honored via ``validate_all``'s
      default due mode: ``next_retry_at`` gates re-attempts);
    - inconclusive lessons (P1-1, convergence review 5190285322):
      ordinary INCONCLUSIVE outcomes (insufficient sample, …)
      re-enter the queue, gated by ``next_retry_at``, so lessons
      never fall out of automatic retry once data accumulates;
    - supported lessons that went stale/expired;
    - supported+fresh seasonal lessons queued by the T3 season
      boundary rule (these bypass the INCONCLUSIVE backoff — a season
      boundary is new information, not an automatic retry).
    """
    now = now or now_utc()
    now_dt = _parse_ts(now)
    queued_seasonal = {
        q["lesson_id"] for q in (season_queue or [])
    }
    due_ids: list[str] = []
    skipped_backoff: list[dict[str, Any]] = []
    for entry in registry.lesson_entries(now=now):
        lid = entry["lesson_id"]
        support = entry["support_status"]
        if entry.get("superseded_by"):
            # #269: a superseded lesson is audit trail; its evidence
            # moved into the successor — never spend validation
            # budget on a dead generation.
            continue
        if lid in queued_seasonal:
            due_ids.append(lid)
            continue
        if support == "raw" or support == "inconclusive" or (
            support == "supported"
            and (
                entry["freshness_status"] != "fresh" or entry.get("expired")
            )
        ):
            next_retry_at = entry.get("next_retry_at")
            if next_retry_at is not None and now_dt < _parse_ts(next_retry_at):
                skipped_backoff.append(
                    {
                        "lesson_id": lid,
                        "next_retry_at": next_retry_at,
                        "streak": entry.get("inconclusive_attempt_streak"),
                    }
                )
                continue
            due_ids.append(lid)
    info = {"due": due_ids, "backoff_deferred": skipped_backoff}
    return due_ids, info


def mark_season_boundary_stale(
    registry: LessonRegistry,
    season_queue: list[dict[str, Any]],
    *,
    now: str,
) -> list[str]:
    """P1-2/T3 (convergence review 5190285322): a queued season
    boundary marks the lesson stale BEFORE the forced revalidation.
    A successful V002 then emits ``lesson_revalidated`` and clears
    staleness; INCONCLUSIVE / source-not-available leaves the lesson
    stale — fail-closed, so an old-season validation can never stay
    usable when the mandatory new-season check cannot run."""
    marked: list[str] = []
    for q in season_queue:
        lid = q["lesson_id"]
        if lid in marked:
            continue
        registry.mark_stale(
            lid,
            reason="season_boundary_crossed",
            evidence=q,
            at=now,
        )
        marked.append(lid)
    if marked:
        registry.rebuild_projection(now=now)
    return marked


def run_lesson_lifecycle(
    registry_root: str | Path,
    ctx: ValidationContext,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """Fail-soft lesson lifecycle sidecar (P1-A). Each step reports
    individually; a failure never breaks the following steps or the
    caller's main workflow."""
    report: dict[str, Any] = {"available": True, "steps": {}}

    def _step(name: str) -> dict[str, Any]:
        return report["steps"].setdefault(name, {})

    registry: LessonRegistry | None = None
    try:
        registry = load_or_bootstrap(registry_root)
        _step("load_or_bootstrap")["ok"] = True
    except Exception as exc:  # noqa: BLE001 - fail-soft sidecar
        report["available"] = False
        _step("load_or_bootstrap")[
            "error"
        ] = f"{type(exc).__name__}: {exc}"
        return report

    if not registry.events_path.exists():
        report["available"] = False
        _step("load_or_bootstrap")["reason"] = "registry_missing"
        return report

    try:
        marked = scan_staleness(registry, now=now)
        _step("scan_staleness").update({"ok": True, "marked_stale": marked})
    except Exception as exc:  # noqa: BLE001
        _step("scan_staleness")["error"] = f"{type(exc).__name__}: {exc}"

    season_queue: list[dict[str, Any]] = []
    try:
        season_queue = season_boundary_due(registry, ctx, now=now)
        _step("season_boundary_queue").update(
            {"ok": True, "queued": season_queue}
        )
    except Exception as exc:  # noqa: BLE001
        _step("season_boundary_queue")[
            "error"
        ] = f"{type(exc).__name__}: {exc}"

    try:
        season_marked = mark_season_boundary_stale(
            registry, season_queue, now=now
        )
        _step("season_boundary_queue")["marked_stale"] = season_marked
    except Exception as exc:  # noqa: BLE001
        _step("season_boundary_queue")[
            "mark_stale_error"
        ] = f"{type(exc).__name__}: {exc}"

    try:
        due_ids, info = due_lesson_ids(
            registry, ctx, season_queue=season_queue, now=now
        )
        _step("validate_due").update(
            {
                "ok": True,
                "due": info["due"],
                "backoff_deferred": info["backoff_deferred"],
            }
        )
        if due_ids:
            validation = validate_all(
                registry, ctx, lesson_ids=due_ids, now=now
            )
            _step("validate_due")["results"] = validation["results"]
            _step("validate_due")["validated"] = validation["validated"]
        else:
            _step("validate_due")["validated"] = 0
            _step("validate_due")["results"] = []
    except Exception as exc:  # noqa: BLE001
        _step("validate_due")["error"] = f"{type(exc).__name__}: {exc}"

    try:
        drift = scan_drift(registry, ctx, now=now)
        _step("scan_drift").update(
            {
                "ok": True,
                "scanned": drift.get("scanned"),
                "marked_stale": drift.get("marked_stale"),
                "results": drift.get("results"),
            }
        )
    except Exception as exc:  # noqa: BLE001
        _step("scan_drift")["error"] = f"{type(exc).__name__}: {exc}"

    return report


__all__ = [
    "due_lesson_ids",
    "mark_season_boundary_stale",
    "run_lesson_lifecycle",
    "season_boundary_due",
]
