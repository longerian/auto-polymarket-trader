"""CLI surface for lesson confidence validation (#215).

``python trader.py lessons validate --all``
``python trader.py lessons status``
``python trader.py lessons render``
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from trader.lessons.candidates import register_candidate
from trader.lessons.datasources import default_football_db, default_ledgers_db
from trader.lessons.funnel import funnel_report
from trader.lessons.lineage import LineageStore
from trader.lessons.registry import DEFAULT_REGISTRY_ROOT, LessonRegistry
from trader.lessons.service import (
    load_or_bootstrap,
    now_utc,
    render_view,
    scan_drift,
    scan_staleness,
    validate_all,
)
from trader.lessons.validators import ValidationContext


def run_lessons_command(
    *,
    action: str,
    registry_root: str,
    football_db: str | None,
    ledgers_db: str | None,
    all_lessons: bool,
    now: str | None,
    file: str | None = None,
) -> dict[str, Any]:
    ctx = ValidationContext(
        football_db=Path(football_db) if football_db else default_football_db(),
        ledgers_db=Path(ledgers_db) if ledgers_db else default_ledgers_db(),
        now=now or now_utc(),
    )
    if action == "register":
        # P1-A (convergence review): the ONLY machine registration
        # path — a deterministic, Pydantic-validated, dedup-checked
        # RAW candidate ingest. The AI generates the candidate
        # payload only; it can never write the event log directly.
        if not file:
            raise ValueError("register requires --file <candidate.json>")
        return register_candidate(registry_root, Path(file), now=now or now_utc())
    if action == "validate":
        registry = load_or_bootstrap(registry_root)
        stale = scan_staleness(registry, now=now or now_utc())
        # P2-5 (final review): --all is genuinely implemented — it
        # forces validation of EVERY registered lesson (including
        # fresh supported ones); the default remains "due only"
        # (raw / stale / expired).
        lesson_ids = None
        if all_lessons:
            lesson_ids = [
                e["lesson_id"] for e in registry.lesson_entries(now=now)
            ]
        report = validate_all(
            registry, ctx, lesson_ids=lesson_ids, now=now or now_utc()
        )
        report["marked_stale"] = stale
        return report
    if action == "status":
        registry = LessonRegistry(registry_root)
        if not registry.events_path.exists():
            return {"available": False, "registry_root": registry_root}
        entries = registry.lesson_entries(now=now)
        return {
            "available": True,
            "registry_root": registry_root,
            "lessons": [
                {
                    "lesson_id": e["lesson_id"],
                    "support_status": e["support_status"],
                    "freshness_status": e["freshness_status"],
                    "usable_as_evolution_evidence": e[
                        "usable_as_evolution_evidence"
                    ],
                    "valid_until": e.get("valid_until"),
                }
                for e in entries
            ],
        }
    if action == "render":
        registry = LessonRegistry(registry_root)
        if not registry.events_path.exists():
            return {"available": False, "registry_root": registry_root}
        path = render_view(registry, now=now)
        return {"available": True, "view": str(path)}
    if action == "scan-drift":
        registry = LessonRegistry(registry_root)
        if not registry.events_path.exists():
            return {"available": False, "registry_root": registry_root}
        report = scan_drift(registry, ctx, now=now or now_utc())
        return {"available": True, "registry_root": registry_root, **report}
    if action == "funnel":
        registry = LessonRegistry(registry_root)
        if not registry.events_path.exists():
            return {"available": False, "registry_root": registry_root}
        return {
            "available": True,
            "registry_root": registry_root,
            "funnel": funnel_report(
                registry, LineageStore(registry_root), now=now
            ),
        }
    raise ValueError(f"unknown lessons action {action!r}")


__all__ = ["run_lessons_command", "DEFAULT_REGISTRY_ROOT"]
