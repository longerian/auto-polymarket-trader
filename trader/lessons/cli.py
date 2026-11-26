"""CLI surface for lesson confidence validation (#215).

``python trader.py lessons validate --all``
``python trader.py lessons status``
``python trader.py lessons render``
``python trader.py lessons slice-analyze [--audit]``  # #551 PR-1
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from trader.lessons.candidates import register_candidate
from trader.lessons.datasources import default_football_db, default_ledgers_db
from trader.lessons.domain_distiller import (
    default_attributions_dir,
    emit_v2_domain_insight_lessons,
)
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
    audit: bool = False,
    attributions_dir: str | None = None,
    trader_db: str | None = None,
    slice_config: dict[str, Any] | None = None,
    reports_dir: str | None = None,
    run_id: str | None = None,
    sig_dir: str | None = None,
    league: str | None = None,
    scene: str | None = None,
) -> dict[str, Any]:
    ctx = ValidationContext(
        football_db=Path(football_db) if football_db else default_football_db(),
        ledgers_db=Path(ledgers_db) if ledgers_db else default_ledgers_db(),
        now=now or now_utc(),
    )
    if action == "slice-analyze":
        # #551 PR-1: deterministic multi-dimensional slice analysis
        # engine (L1 decomposition + L2 bias tests + L3 changepoint/
        # SPC/freeze). Read-only on all inputs; ``--audit`` mirrors
        # the full analysis with ZERO report writes.
        # P1-2 (review): ``now``/as_of is the ANALYSIS time (report
        # timestamp / freeze-window anchor); the Elo/xG PIT cutoff
        # is per-market min(kickoff, decision_ts) inside the engine
        # and independent of this timestamp.
        from trader.lessons.domain_distiller import default_trader_db
        from trader.lessons.slice_analyzer import (
            DEFAULT_SLICE_REPORTS_DIR,
            SliceAnalyzerConfig,
            TraderDbReadError,
            run_slice_analyzer,
        )

        cfg = (
            SliceAnalyzerConfig()
            if not (slice_config or {}).get("overrides")
            else SliceAnalyzerConfig(**(slice_config or {})["overrides"])
        )
        try:
            return run_slice_analyzer(
                trader_db=Path(
                    trader_db or default_trader_db()
                ),
                football_db=(
                    Path(football_db) if football_db else None
                ),
                as_of=now or now_utc(),
                config=cfg,
                reports_dir=(
                    Path(reports_dir)
                    if reports_dir
                    else DEFAULT_SLICE_REPORTS_DIR
                ),
                run_id=run_id,
                audit=audit,
            )
        except TraderDbReadError as exc:
            # fail-closed on transient sqlite errors: the analysis is
            # absent, NOT empty — surface a retryable rejection.
            raise ValueError(
                f"slice-analyze transient trader.db read failure: {exc}"
            ) from exc
    if action == "slice-distill":
        # #551 PR-2: 显著性筛选 + LLM 假设生成 + cohort 接线。
        # 消费 slice_analysis/1 指标（现场重算或既有报告）→ BH/
        # L4 筛选 → 有界 LLM → domain registry。``--audit`` 零
        # 写入（registry / sig 报告落盘全跳过）。
        from trader.lessons.domain_distiller import default_trader_db
        from trader.lessons.slice_significance import (
            DEFAULT_SLICE_SIG_DIR,
            run_slice_distill,
            slice_sig_config_from_overrides,
        )

        # P3-④（R1）：未知覆盖键 → ValueError 友好报错（含合法键
        # 清单），不再让 dataclass TypeError 原样穿透。
        cfg = slice_sig_config_from_overrides(
            (slice_config or {}).get("overrides")
        )
        return run_slice_distill(
            trader_db=Path(trader_db or default_trader_db()),
            registry_root=Path(registry_root),
            attributions_dir=(
                Path(attributions_dir)
                if attributions_dir
                else default_attributions_dir()
            ),
            as_of=now,
            config=cfg,
            audit=audit,
            sig_dir=(
                Path(sig_dir) if sig_dir else DEFAULT_SLICE_SIG_DIR
            ),
        )
    if action == "emit-domain-insight":
        # #302 PR-D2: bounded distill entry point for the (future,
        # user-adjudicated) 21:40 cron. ``--audit`` mirrors the full
        # pipeline with ZERO REGISTRY WRITES; drops still journal to
        # logs/operation-failures.log (P3-2, review — observability
        # contract, not a fully read-only dry run).
        from trader.lessons.domain_distiller import default_trader_db

        return emit_v2_domain_insight_lessons(
            registry_root,
            (Path(ledgers_db) if ledgers_db else default_ledgers_db()),
            attributions_dir=attributions_dir or default_attributions_dir(),
            # P2-1 (review): default the trader db through the #119
            # resolver instead of silently dropping every case on a
            # missing flag; an absent default fails explicitly with
            # the ``trader_db_unavailable`` drop reason.
            trader_db=trader_db or default_trader_db(),
            football_db=football_db,
            as_of=now,
            audit=audit,
            # #457: default the V1S supplementary feed to the
            # canonical runs/ root (path-adjacent to ledgers).
            # Explicit None when absent — the feed degrades to zero
            # cases, the attribution stream is untouched.
            v1s_runs_dir=(
                (
                    Path(ledgers_db)
                    if ledgers_db
                    else default_ledgers_db()
                ).parent.parent
                / "runs"
            ),
        )
    if action == "injection-audit":
        # #551 PR-3 R1-P2-2: operator entry point for the dry-run
        # injection audit — the shadow-observation mode (#551 §5:
        # ON 前提 = shadow 观察一轮 prompt 组装与 PIT 校验通过).
        # ZERO LLM calls, ZERO registry writes, ZERO file writes —
        # read-only over the registry (fail-open: a missing/empty
        # registry degrades to status=unavailable, never an error).
        # The ``--audit`` flag is accepted for symmetry with the
        # other lessons actions but is a no-op here (dry-run IS the
        # only mode).
        from trader.lessons.injection import dry_run_injection_audit

        return dry_run_injection_audit(
            registry_root,
            league=league,
            scene=scene,
            now=now,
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


__all__ = [
    "run_lessons_command",
    "DEFAULT_REGISTRY_ROOT",
]

