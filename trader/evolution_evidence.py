"""Evidence collector for evolution review (issue #41).

Gathers structured evidence from multiple machine-readable sources so
OpenClaw (or any reviewer) can make informed decisions about proposed
strategy changes.

Sources collected:
- Strategy/version performance reports from the DB
- Paired evaluator outputs (#40) from data/evolution/experiments/
- Production Eval / regression candidates from data/evals/
- ResearchBench/VetoBench summaries (if present)
- Settled match review summaries / lessons from memory/
- Active experiment status from experiment tracker

This module is **read-only**: it queries, reads, and aggregates.
It performs no writes and no lifecycle mutation.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from trader.config import AppConfig, StrategyLifecycle, load_config
from trader.performance_query import SCOPE_CASH, SCOPE_PHASE, canonical_result_rows
from trader.proposal import TUNABLE_PARAMETERS

EVALS_DIR = Path("data/evals")
EXPERIMENTS_DIR = Path("data/evolution/experiments")
RECEIPTS_DIR = Path("data/evolution/receipts")
LESSONS_PATH = Path("memory/patterns/lessons-learned.md")
# Issue #183: hindsight-gap attributions (authoritative, promoted-only
# zone written by promote_hindsight_attribution; promotion is the
# fail-closed validation boundary, this collector never re-adjudicates).
HINDSIGHT_GAPS_DIR = Path("data/hindsight-gaps")
HINDSIGHT_ATTRIBUTIONS_DIRNAME = "attributions"

# Actual production machine-readable paths (P1-1 fix)
PRODUCTION_EVAL_PATH = Path("data/eval-reports/production-latest.json")
TRAJECTORY_EVAL_PATH = Path("data/eval-reports/trajectory-latest.json")
RESEARCH_BENCH_DIR = Path("data/research-bench")


def collect_evidence(
    db_path: str | Path,
    config_path: str | Path = "config.toml",
    *,
    experiments_dir: Path | None = None,
    evals_dir: Path | None = None,
    receipts_dir: Path | None = None,
    lessons_path: Path | None = None,
    hindsight_dir: Path | None = None,
    lessons_registry_dir: Path | None = None,
) -> dict[str, Any]:
    """Collect all structured evidence available for evolution review.

    Args:
        db_path: Path to the SQLite database.
        config_path: Path to the TOML config file.
        experiments_dir: Override for experiment tracker directory.
        evals_dir: Override for eval results directory.
        receipts_dir: Override for materializer receipts directory.
        lessons_path: Override for lessons-learned file (human view).
        hindsight_dir: Override for hindsight-gaps root (issue #183).
        lessons_registry_dir: Override for the lesson registry root
            (issue #215). The registry — not lessons-learned.md — is
            the machine SSOT for observational lessons; only lessons
            with ``usable_as_evolution_evidence == True`` (supported
            AND fresh AND unexpired AND validation_ref/hash present)
            are exposed as evolution evidence.

    Returns:
        Structured dictionary with all collected evidence.
    """
    config = load_config(config_path)
    exp_dir = experiments_dir or EXPERIMENTS_DIR
    eva_dir = evals_dir or EVALS_DIR
    rec_dir = receipts_dir or RECEIPTS_DIR
    les_path = lessons_path or LESSONS_PATH
    hin_dir = hindsight_dir or HINDSIGHT_GAPS_DIR

    strategy_performance = _collect_strategy_performance(db_path, config)
    paired_evaluations = _collect_paired_evaluations(exp_dir)
    # Issue #359: cross-check candidate lifecycle in the DB — an experiment
    # whose candidate definition already left shadow/paper (e.g. retired via
    # strategy-retire without tracker linkage) must not appear as active,
    # otherwise evolution review evaluates a retired candidate and crashes.
    from trader.experiment_tracker import find_stale_active_experiments

    stale, _ = find_stale_active_experiments(
        db_path, exp_dir / "tracker"
    )
    exclude_ids = {r.experiment_id for r in stale}
    active_experiments = _collect_active_experiments(exp_dir, exclude_ids)
    skipped_inactive_experiments = [
        {
            "experiment_id": r.experiment_id,
            "strategy_key": r.strategy_key,
            "candidate_version": r.shadow_version,
            "status": r.status,
            "reason": "candidate lifecycle is terminal; experiment should be closed",
        }
        for r in stale
    ]
    eval_results = _collect_eval_results(eva_dir)
    production_evals = _collect_production_evals()
    research_bench = _collect_research_bench()
    receipts = _collect_receipts(rec_dir)
    lessons = _collect_lessons(les_path)
    validated_lessons = _collect_validated_lessons(lessons_registry_dir)
    hindsight_patterns = _collect_hindsight_patterns(hin_dir)

    resolved_count = _count_resolved_samples(db_path, config)

    return {
        "strategy_performance": strategy_performance,
        "paired_evaluations": paired_evaluations,
        "active_experiments": active_experiments,
        "skipped_inactive_experiments": skipped_inactive_experiments,
        "eval_results": eval_results,
        "production_evals": production_evals,
        "research_bench": research_bench,
        "materializer_receipts": receipts,
        "lessons_learned": lessons,
        "validated_lessons": validated_lessons,
        "hindsight_patterns": hindsight_patterns,
        "resolved_sample_count": resolved_count,
        "strategy_keys": list(TUNABLE_PARAMETERS.keys()),
        "config_summary": _config_summary(config),
    }


def _config_summary(config: AppConfig) -> dict[str, Any]:
    """Summarise the config for evidence context."""
    live_defs = [
        {
            "key": d.key,
            "version": d.version,
            "lifecycle": d.lifecycle.value,
        }
        for d in config.strategies
        if d.lifecycle is StrategyLifecycle.LIVE
    ]
    shadow_defs = [
        {
            "key": d.key,
            "version": d.version,
            "lifecycle": d.lifecycle.value,
        }
        for d in config.strategies
        if d.lifecycle is StrategyLifecycle.SHADOW
    ]
    return {
        "active_strategy_key": config.trading.active_strategy_key,
        "live_definitions": live_defs,
        "shadow_definitions": shadow_defs,
    }


def _collect_strategy_performance(
    db_path: str | Path,
    config: AppConfig,
) -> list[dict[str, Any]]:
    """Collect per-strategy/version performance from the DB."""
    from .dbpaths import guard_live_db

    db = Path(db_path)
    guard_live_db(db)  # before exists() so a missing live path still fails closed
    if not db.exists():
        return []

    conn = sqlite3.connect(f"file:{db.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        conn.execute("BEGIN")
        rows = []
        for definition in config.strategies:
            perf = _query_strategy_performance(
                conn, definition.key, definition.version
            )
            if perf is not None:
                rows.append(perf)
        conn.execute("COMMIT")
        return rows
    finally:
        conn.close()


def _query_strategy_performance(
    conn: sqlite3.Connection,
    strategy_key: str,
    version: str,
) -> dict[str, Any] | None:
    """Query performance metrics for a single strategy version.

    Issue #82 P1-2: decision evidence counts canonical *phase
    observations* (per (market, phase, definition, mode, is_baseline)
    last lineage via trader.performance_query), never raw
    strategy_results rows — fingerprint siblings must not inflate the
    evidence watermark.

    Issue #82 R2: executed_samples / total_pnl / total_cost are *cash*
    evidence — they read the canonical cash projection (final decisions
    plus every strategy with a real fill or executed/fee-incomplete
    settlement) so a superseded sibling's real loss/profit is never
    erased from the evidence by phase dedup. Cash rows never feed
    ``samples`` / ``hit_rate`` / ``league_breakdown``.
    """
    try:
        def_row = conn.execute(
            """
            SELECT id, lifecycle FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (strategy_key, version),
        ).fetchone()
        if def_row is None:
            return None
        lifecycle = str(def_row["lifecycle"]) if def_row["lifecycle"] else "unknown"

        rows = canonical_result_rows(
            conn,
            scope=SCOPE_PHASE,
            strategy_key=strategy_key,
            strategy_version=version,
        )
        cash_rows = canonical_result_rows(
            conn,
            scope=SCOPE_CASH,
            strategy_key=strategy_key,
            strategy_version=version,
        )
        total = len(rows)
        if total == 0 and not cash_rows:
            return {
                "strategy_key": strategy_key,
                "version": version,
                "samples": 0,
                "hits": 0,
                "hit_rate": 0.0,
                "executed_samples": 0,
                "total_pnl": 0.0,
                "total_cost": 0.0,
            }

        hits = sum(1 for row in rows if row["decision_hit"] == 1)
        executed = sum(
            1 for row in cash_rows if row["execution_status"] == "executed"
        )
        total_pnl = sum(
            float(row["realized_pnl"] or 0) for row in cash_rows
        )
        total_cost = sum(
            float(row["executed_cost"] or 0) for row in cash_rows
        )

        return {
            "strategy_key": strategy_key,
            "version": version,
            "lifecycle": lifecycle,
            "samples": total,
            "hits": hits,
            "hit_rate": round(hits / total, 6) if total else 0.0,
            "executed_samples": executed,
            "total_pnl": round(total_pnl, 6),
            "total_cost": round(total_cost, 6),
            "league_breakdown": _league_breakdown(rows),
        }
    except sqlite3.Error:
        return None


def _league_breakdown(rows: tuple[dict[str, Any], ...]) -> dict[str, int]:
    """Per-league settled canonical sample counts.

    Returns a dict mapping league name → settled sample count.
    Used by the budget validator to enforce MIN_LEAGUE_SAMPLE_SIZE.
    """
    breakdown: dict[str, int] = {}
    for row in rows:
        league = row["league"]
        if league is None:
            continue
        breakdown[str(league)] = breakdown.get(str(league), 0) + 1
    return breakdown


def _collect_paired_evaluations(experiments_dir: Path) -> list[dict[str, Any]]:
    """Collect paired evaluation outputs from experiment directories."""
    results: list[dict[str, Any]] = []
    if not experiments_dir.exists():
        return results
    for path in sorted(experiments_dir.glob("*/paired-eval.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            results.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return results


def _collect_active_experiments(
    experiments_dir: Path,
    exclude_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Collect experiment tracker states.

    ``exclude_ids`` (issue #359) drops experiments whose candidate
    definition left shadow/paper — they are reported separately in
    ``skipped_inactive_experiments`` instead of silently vanishing.
    """
    results: list[dict[str, Any]] = []
    tracker_dir = experiments_dir / "tracker"
    if not tracker_dir.exists():
        return results
    for path in sorted(tracker_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("status") in (
                "collecting",
                "hold",
                "ready_for_human_review",
            ):
                if exclude_ids and data.get("experiment_id") in exclude_ids:
                    continue
                results.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return results


def _collect_eval_results(evals_dir: Path) -> list[dict[str, Any]]:
    """Collect Eval result summaries."""
    results: list[dict[str, Any]] = []
    if not evals_dir.exists():
        return results
    for path in sorted(evals_dir.glob("**/*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and ("passed" in data or "pass_rate" in data):
                results.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return results


def _collect_production_evals() -> dict[str, Any]:
    """Collect production Eval reports from actual machine-readable paths."""
    result: dict[str, Any] = {}

    # Production Continuous Eval
    prod = _load_json_safe(PRODUCTION_EVAL_PATH)
    if prod is not None:
        result["production_latest"] = {
            **prod,
            "_provenance": {
                "source": str(PRODUCTION_EVAL_PATH),
                "exists": True,
            },
        }

    # Production Trajectory Eval
    traj = _load_json_safe(TRAJECTORY_EVAL_PATH)
    if traj is not None:
        result["trajectory_latest"] = {
            **traj,
            "_provenance": {
                "source": str(TRAJECTORY_EVAL_PATH),
                "exists": True,
            },
        }

    return result


def _collect_research_bench() -> dict[str, Any]:
    """Collect ResearchBench/VetoBench summaries from actual paths."""
    result: dict[str, Any] = {}

    if not RESEARCH_BENCH_DIR.exists():
        return result

    # Silver cases
    silver_dir = RESEARCH_BENCH_DIR / "silver"
    if silver_dir.exists():
        silver_files = sorted(silver_dir.glob("*.json"))
        result["silver_count"] = len(silver_files)
        result["silver_provenance"] = str(silver_dir)
        # Collect item-level content signatures for RB fingerprinting
        silver_items = []
        for f in silver_files:
            try:
                content = f.read_text(encoding="utf-8")
                silver_items.append({
                    "id": f.stem,
                    "content_hash": hashlib.sha256(
                        content.encode("utf-8")
                    ).hexdigest()[:16],
                })
            except OSError:
                continue
        result["silver_items"] = silver_items

    # Review cases — R8 P0: fingerprint review item contents, not just count
    review_dir = RESEARCH_BENCH_DIR / "review"
    if review_dir.exists():
        review_files = sorted(review_dir.glob("*.json"))
        result["review_count"] = len(review_files)
        result["review_provenance"] = str(review_dir)
        review_items = []
        for f in review_files:
            try:
                content = f.read_text(encoding="utf-8")
                review_items.append({
                    "id": f.stem,
                    "content_hash": hashlib.sha256(
                        content.encode("utf-8")
                    ).hexdigest()[:16],
                })
            except OSError:
                continue
        result["review_items"] = review_items

    # Pending judge cases — R8 P0: fingerprint pending case contents, not just count
    pending_path = RESEARCH_BENCH_DIR / "pending-judge-cases.json"
    if pending_path.exists():
        pending = _load_json_safe(pending_path)
        if pending is not None:
            result["pending_judge_cases"] = len(pending) if isinstance(pending, list) else 0
            result["pending_provenance"] = str(pending_path)
            # Deterministic content hash of the entire pending payload
            try:
                pending_content = pending_path.read_text(encoding="utf-8")
                result["pending_content_hash"] = hashlib.sha256(
                    pending_content.encode("utf-8")
                ).hexdigest()[:16]
            except OSError:
                pass

    result["_provenance"] = {
        "source": str(RESEARCH_BENCH_DIR),
        "exists": True,
    }
    return result


def _load_json_safe(path: Path) -> dict[str, Any] | None:
    """Safe JSON load returning None on missing/corrupt."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _collect_receipts(receipts_dir: Path) -> list[dict[str, Any]]:
    """Collect materializer audit receipts."""
    results: list[dict[str, Any]] = []
    if not receipts_dir.exists():
        return results
    for path in sorted(receipts_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            results.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return results


def _collect_validated_lessons(
    registry_dir: Path | None,
) -> dict[str, Any]:
    """Collect usable lessons from the #215 registry (fail-closed).

    Only lessons with ``usable_as_evolution_evidence == True`` are
    exposed, each carrying its confidence metadata (effect estimate,
    CI, p/q values, posterior probability, validation ref, validation
    + holdout windows, valid_until, actionability). A missing
    registry returns a deterministic empty structure — unvalidated
    observations never silently become evolution evidence.

    追加裁定 §1/§4: exposed lessons carry ONLY "may be cited as
    proposal evidence" eligibility — they never contain live parameter
    mutations. §5: prior negative intervention outcomes are attached
    per lesson so proposal generation sees failed interventions
    without touching lesson support status.
    """
    from trader.lessons.lineage import LineageStore
    from trader.lessons.registry import LessonRegistry

    if registry_dir is None or not (
        Path(registry_dir) / "lesson-events.jsonl"
    ).exists():
        return {
            "available": False,
            "lessons": [],
            "provenance": str(registry_dir) if registry_dir else None,
        }
    registry = LessonRegistry(registry_dir)
    lineage = LineageStore(registry_dir)
    negative_by_lesson: dict[str, list[dict[str, Any]]] = {}
    for neg in lineage.negative_interventions():
        negative_by_lesson.setdefault(neg["lesson_id"], []).append(neg)
    lessons = []
    for entry in registry.usable_lessons():
        # P1-3 (final review): the exposed validation ref is the last
        # SUPPORTING validation, never a failed revalidation attempt.
        val = entry.get("last_supporting_validation") or {}
        # P1-4 (final review): the artifact is loaded through the
        # fail-closed verified reader (exists + parses + ids match +
        # recomputed hash == event hash + gate == SUPPORTED). A
        # missing/tampered artifact excludes the lesson entirely —
        # evolution evidence must never expose an unreproducible
        # validation, even with degraded confidence fields.
        artifact, _reason = registry.load_verified_validation_artifact(
            entry["lesson_id"],
            val.get("validation_id", ""),
            expected_hash=val.get("validation_hash", ""),
            expected_gate="SUPPORTED",
        )
        if artifact is None:
            continue
        stats = artifact.get("stats", {})
        lessons.append(
            {
                "lesson_id": entry["lesson_id"],
                "statement": entry["statement"],
                "lesson_type": entry["lesson_type"],
                "hypothesis_fingerprint": entry.get("hypothesis_fingerprint"),
                "role": "proposal_evidence_eligibility_only",
                "confidence": {
                    "n": stats.get("n"),
                    "effect_estimate": stats.get("effect_estimate"),
                    "min_effect": stats.get("min_effect"),
                    "ci_95": stats.get("ci_95"),
                    "p_value": stats.get("p_value"),
                    "q_value": stats.get("q_value"),
                    "posterior_probability_effect_gt_min": stats.get(
                        "posterior_probability_effect_gt_min"
                    ),
                },
                "validation_ref": {
                    "validation_id": val.get("validation_id"),
                    "validation_hash": val.get("validation_hash"),
                    "gate": val.get("gate"),
                    "completed_at": val.get("completed_at"),
                },
                "windows": {
                    "validation": stats.get("windows", {}).get("validation"),
                    "holdout": stats.get("holdout"),
                },
                "valid_until": entry.get("valid_until"),
                "actionability": entry.get("actionability"),
                "negative_interventions": negative_by_lesson.get(
                    entry["lesson_id"], []
                ),
            }
        )
    return {
        "available": True,
        "lessons": lessons,
        "provenance": str(registry_dir),
    }


def _collect_lessons(lessons_path: Path) -> dict[str, Any]:
    """Read lessons-learned summary (best-effort text extraction)."""
    if not lessons_path.exists():
        return {"available": False, "summary": ""}
    try:
        text = lessons_path.read_text(encoding="utf-8")
    except OSError:
        return {"available": False, "summary": ""}
    return {
        "available": True,
        "summary": text[:4000],
        "path": str(lessons_path),
    }


def _count_resolved_samples(
    db_path: str | Path,
    config: AppConfig,
) -> int:
    """Count total resolved samples for the active strategy key.

    Issue #82 P1-2: counts canonical phase observations (last lineage
    per (market, phase, definition, mode, is_baseline)) so fingerprint
    siblings cannot push the evidence watermark past its threshold.
    """
    from .dbpaths import guard_live_db

    db = Path(db_path)
    guard_live_db(db)  # before exists() so a missing live path still fails closed
    if not db.exists():
        return 0

    conn = sqlite3.connect(f"file:{db.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        conn.execute("BEGIN")
        active_key = config.trading.active_strategy_key
        live_def = next(
            (
                d for d in config.strategies
                if d.key == active_key
                and d.lifecycle is StrategyLifecycle.LIVE
            ),
            None,
        )
        if live_def is None:
            return 0
        def_row = conn.execute(
            """
            SELECT id FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (active_key, live_def.version),
        ).fetchone()
        if def_row is None:
            return 0
        rows = canonical_result_rows(
            conn,
            scope=SCOPE_PHASE,
            strategy_key=active_key,
            strategy_version=live_def.version,
        )
        conn.execute("COMMIT")
        return len(rows)
    except sqlite3.Error:
        return 0
    finally:
        conn.close()
# ── Issue #183: hindsight-gap attribution patterns (10th evidence source) ──


def _parse_ts_or_none(value: object):
    """Parse a timezone-aware ISO timestamp or return None."""
    if not isinstance(value, str):
        return None
    from datetime import datetime

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _empty_hindsight_patterns(hindsight_dir: Path) -> dict[str, Any]:
    """Deterministic NOOP structure (missing/empty directory)."""
    return {
        "available": False,
        "attribution_count": 0,
        "signal_category_breakdown": {},
        "provenance": str(hindsight_dir / HINDSIGHT_ATTRIBUTIONS_DIRNAME),
    }


def _collect_hindsight_patterns(hindsight_dir: Path) -> dict[str, Any]:
    """Aggregate hindsight-gap missing-signal patterns (issue #183).

    Reads only the authoritative attributions zone
    (``<hindsight_dir>/attributions/*.json``) — files land there solely
    via ``promote_hindsight_attribution``, whose deterministic
    validation is the fail-closed boundary. This collector aggregates;
    it never re-adjudicates attribution class or evidence quality.

    The one invariant re-checked defensively at aggregation time is the
    anti-leakage timestamp boundary: a ``missing_signal_candidate`` only
    counts when its ``pre_match_published_at`` and
    ``decision_cutoff_at`` are parseable timezone-aware timestamps AND
    ``published <= cutoff``. Candidates failing this are skipped
    (fail-closed), mirroring the promotion contract exactly.

    Output (deterministic, sorted keys everywhere):
    - ``signal_category_breakdown``: per evidence-diff category
      (未查/被淹没/源质量) → sample count, per-league counts, distinct
      market ids, decision_cutoff time range.
    - ``win_loss_correlation``: per category, split of the underlying
      markets by optional decision-outcome field (``decision_hit`` /
      ``outcome``) when present; ``unknown`` otherwise. Hindsight
      attributions mostly cover wrong markets, so this is descriptive,
      not causal.

    Missing directory / unreadable / malformed files → deterministic
    empty structure; never raises.
    """
    attributions_dir = hindsight_dir / HINDSIGHT_ATTRIBUTIONS_DIRNAME
    if not attributions_dir.exists():
        return _empty_hindsight_patterns(hindsight_dir)

    categories: dict[str, dict[str, Any]] = {}
    attribution_count = 0
    market_outcomes: dict[str, dict[str, str]] = {}

    for path in sorted(attributions_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeError):
            continue
        if not isinstance(payload, dict):
            continue
        attribution_count += 1

        market_id = str(payload.get("market_id") or path.stem)
        league = str(payload.get("league") or "unknown")
        # Optional decision-outcome correlation fields (defensive).
        if isinstance(payload.get("decision_hit"), bool):
            outcome = "win" if payload["decision_hit"] else "loss"
        elif payload.get("outcome") in ("win", "loss"):
            outcome = str(payload["outcome"])
        else:
            outcome = "unknown"
        market_outcomes.setdefault(market_id, {})[league] = outcome

        candidates = payload.get("missing_signal_candidates")
        if not isinstance(candidates, list):
            continue
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            category = candidate.get("evidence_diff_class")
            if not isinstance(category, str) or not category.strip():
                continue
            # Defensive whitelist mirroring promotion contract (review P2-2):
            # authoritative area cannot contain out-of-set values today.
            if category not in {"未查", "被淹没", "源质量"}:
                continue
            # Fail-closed anti-leakage boundary (same rule as promotion;
            # aggregation does not re-adjudicate, only re-enforce).
            cutoff = _parse_ts_or_none(candidate.get("decision_cutoff_at"))
            published = _parse_ts_or_none(candidate.get("pre_match_published_at"))
            if cutoff is None or published is None or published > cutoff:
                continue

            entry = categories.setdefault(
                category,
                {
                    "count": 0,
                    "leagues": {},
                    "market_ids": set(),
                    "first_decision_cutoff_at": None,
                    "last_decision_cutoff_at": None,
                },
            )
            entry["count"] += 1
            entry["leagues"][league] = entry["leagues"].get(league, 0) + 1
            entry["market_ids"].add(market_id)
            cutoff_iso = cutoff.isoformat()
            # Compare tz-aware datetimes, not ISO strings (lexicographic ISO
            # ordering breaks when offsets differ across files — review P2-1).
            if entry["first_decision_cutoff_at"] is None or cutoff < _parse_ts_or_none(entry["first_decision_cutoff_at"]):
                entry["first_decision_cutoff_at"] = cutoff_iso
            if entry["last_decision_cutoff_at"] is None or cutoff > _parse_ts_or_none(entry["last_decision_cutoff_at"]):
                entry["last_decision_cutoff_at"] = cutoff_iso

    if not categories and attribution_count == 0:
        return _empty_hindsight_patterns(hindsight_dir)

    # Serialise (sets → sorted lists; attach win/loss correlation).
    breakdown: dict[str, Any] = {}
    correlation: dict[str, Any] = {}
    for category in sorted(categories):
        entry = categories[category]
        market_ids = sorted(entry["market_ids"])
        breakdown[category] = {
            "count": entry["count"],
            "distinct_markets": len(market_ids),
            "leagues": dict(sorted(entry["leagues"].items())),
            "market_ids": market_ids,
            "first_decision_cutoff_at": entry["first_decision_cutoff_at"],
            "last_decision_cutoff_at": entry["last_decision_cutoff_at"],
        }
        # Win/loss correlation over the markets citing this category.
        wins = losses = unknown = 0
        for mid in market_ids:
            outcomes = market_outcomes.get(mid, {})
            took = "unknown"
            for value in outcomes.values():
                took = value
                break
            if took == "win":
                wins += 1
            elif took == "loss":
                losses += 1
            else:
                unknown += 1
        correlation[category] = {
            "win_markets": wins,
            "loss_markets": losses,
            "unknown_outcome_markets": unknown,
        }

    return {
        "available": True,
        "attribution_count": attribution_count,
        "signal_category_breakdown": breakdown,
        "win_loss_correlation": correlation,
        "provenance": str(attributions_dir),
    }
