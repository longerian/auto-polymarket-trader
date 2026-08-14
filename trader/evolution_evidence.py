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
from trader.proposal import TUNABLE_PARAMETERS

EVALS_DIR = Path("data/evals")
EXPERIMENTS_DIR = Path("data/evolution/experiments")
RECEIPTS_DIR = Path("data/evolution/receipts")
LESSONS_PATH = Path("memory/patterns/lessons-learned.md")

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
) -> dict[str, Any]:
    """Collect all structured evidence available for evolution review.

    Args:
        db_path: Path to the SQLite database.
        config_path: Path to the TOML config file.
        experiments_dir: Override for experiment tracker directory.
        evals_dir: Override for eval results directory.
        receipts_dir: Override for materializer receipts directory.
        lessons_path: Override for lessons-learned file.

    Returns:
        Structured dictionary with all collected evidence.
    """
    config = load_config(config_path)
    exp_dir = experiments_dir or EXPERIMENTS_DIR
    eva_dir = evals_dir or EVALS_DIR
    rec_dir = receipts_dir or RECEIPTS_DIR
    les_path = lessons_path or LESSONS_PATH

    strategy_performance = _collect_strategy_performance(db_path, config)
    paired_evaluations = _collect_paired_evaluations(exp_dir)
    active_experiments = _collect_active_experiments(exp_dir)
    eval_results = _collect_eval_results(eva_dir)
    production_evals = _collect_production_evals()
    research_bench = _collect_research_bench()
    receipts = _collect_receipts(rec_dir)
    lessons = _collect_lessons(les_path)

    resolved_count = _count_resolved_samples(db_path, config)

    return {
        "strategy_performance": strategy_performance,
        "paired_evaluations": paired_evaluations,
        "active_experiments": active_experiments,
        "eval_results": eval_results,
        "production_evals": production_evals,
        "research_bench": research_bench,
        "materializer_receipts": receipts,
        "lessons_learned": lessons,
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
    db = Path(db_path)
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
    """Query performance metrics for a single strategy version."""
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
        def_id = int(def_row["id"])
        lifecycle = str(def_row["lifecycle"]) if def_row["lifecycle"] else "unknown"

        result = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN sr.decision_hit = 1 THEN 1 ELSE 0 END) AS hits,
                SUM(CASE WHEN sr.execution_status = 'executed' THEN 1 ELSE 0 END) AS executed,
                SUM(CASE WHEN sr.realized_pnl IS NOT NULL THEN sr.realized_pnl ELSE 0 END) AS total_pnl,
                SUM(CASE WHEN sr.executed_cost IS NOT NULL THEN sr.executed_cost ELSE 0 END) AS total_cost
            FROM strategies s
            JOIN strategy_results sr ON sr.strategy_id = s.id
            WHERE s.strategy_definition_id = ?
              AND s.decision_phase IS NOT NULL
            """,
            (def_id,),
        ).fetchone()
        if result is None or result["total"] == 0:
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

        total = int(result["total"])
        hits = int(result["hits"] or 0)
        executed = int(result["executed"] or 0)
        total_pnl = float(result["total_pnl"] or 0)
        total_cost = float(result["total_cost"] or 0)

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
            "league_breakdown": _query_league_breakdown(conn, def_id),
        }
    except sqlite3.Error:
        return None


def _query_league_breakdown(
    conn: sqlite3.Connection,
    strategy_definition_id: int,
) -> dict[str, int]:
    """Query per-league settled sample counts for a strategy definition.

    Returns a dict mapping league name → settled sample count.
    Used by the budget validator to enforce MIN_LEAGUE_SAMPLE_SIZE.
    """
    try:
        rows = conn.execute(
            """
            SELECT m.league AS league, COUNT(*) AS cnt
            FROM strategies s
            JOIN strategy_results sr ON sr.strategy_id = s.id
            JOIN markets m ON m.market_id = s.market_id
            JOIN market_resolutions mr ON mr.market_id = s.market_id
            WHERE s.strategy_definition_id = ?
              AND s.decision_phase IS NOT NULL
            GROUP BY m.league
            """,
            (strategy_definition_id,),
        ).fetchall()
        return {row["league"]: int(row["cnt"]) for row in rows}
    except sqlite3.Error:
        return {}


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


def _collect_active_experiments(experiments_dir: Path) -> list[dict[str, Any]]:
    """Collect experiment tracker states."""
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
    """Count total resolved samples for the active strategy key."""
    db = Path(db_path)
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
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM strategies s
            JOIN strategy_results sr ON sr.strategy_id = s.id
            JOIN market_resolutions mr ON mr.market_id = s.market_id
            WHERE s.strategy_definition_id = ?
              AND s.decision_phase IS NOT NULL
            """,
            (int(def_row["id"]),),
        ).fetchone()
        conn.execute("COMMIT")
        return int(row["cnt"]) if row else 0
    except sqlite3.Error:
        return 0
    finally:
        conn.close()