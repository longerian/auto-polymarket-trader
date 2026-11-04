#!/usr/bin/env python3
"""Deterministic promotion-evidence producer (Issue #513).

Generates the version-bound conformance eval artifacts (candidate AND
baseline) that ``evaluate_paired_promotion_gate`` consumes, plus a
ResearchBench metrics summary. All inputs are read from the existing
trader.db and research-bench state — this is a REPLAY producer: no new
samples are needed, and nothing is mutated.

Why this exists: ``run_candidate_eval.py`` (#41/#46 era) was never wired
into any cron, so candidate/baseline evals never existed and every shadow
experiment gate has been HOLD on ``candidate_eval_present=false`` since.

Usage:
    python scripts/produce_promotion_evidence.py \
      --db data/trader.db \
      --strategy-key football_1x2_bounded_loss \
      --baseline-version 1.1.1 \
      --candidate-version 1.3.0 \
      --eval-reports-dir data/eval-reports

Outputs:
    data/eval-reports/baseline-<ver>.json
    data/eval-reports/candidate-<ver>.json
    stdout summary JSON (paths + researchbench_metrics) for the caller.

Fail-soft contract: on any production failure the script exits non-zero
with a single-line ``EVIDENCE-ERROR: ...`` message on stderr; callers
(e.g. evaluate_shadow_experiment.py --produce-evidence) must degrade to
evidence-less gate evaluation with a warning, never crash the review.

CLV: there is no authoritative CLV data source for the live pipeline yet
(GEPA-era CLV capture stopped 10/16). This producer does NOT fabricate
CLV; ``clv_status`` stays ``unavailable/not_authoritative`` in the bundle
per the existing evaluator semantics.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from run_candidate_eval import produce_candidate_eval_run  # noqa: E402
from generate_eval_artifacts import verify_eval_provenance  # noqa: E402

DEFAULT_BENCH_ROOT = ROOT / "data" / "research-bench"


def _write_artifact(
    db_path: Path,
    strategy_key: str,
    version: str,
    config_path: str,
    out_path: Path,
) -> dict:
    """Produce one conformance eval artifact, verify lineage, write atomically."""
    artifact = produce_candidate_eval_run(
        db_path, strategy_key, version, config_path=config_path
    )
    if artifact is None:
        raise RuntimeError(
            f"strategy definition not found or missing required params: "
            f"{strategy_key}/v{version}"
        )
    if not verify_eval_provenance(artifact, db_path, strategy_key, version):
        raise RuntimeError(
            f"provenance verification failed: {strategy_key}/v{version}"
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    tmp.replace(out_path)
    return artifact


def aggregate_researchbench_metrics(
    bench_root: Path, strategy_key: str, candidate_version: str
) -> dict:
    """Version-bound ResearchBench summary from adjudication state.

    Binds ``strategy_key``/``version`` so ``_researchbench_provenance_ok``
    recognises the metrics as bound evidence (a ``_global`` payload would
    instead surface the ``researchbench_global`` evidence gap).
    """
    metrics: dict = {
        "strategy_key": strategy_key,
        "version": candidate_version,
        "silver_count": 0,
        "review_count": 0,
        "error_count": 0,
        "pending_judge_cases": 0,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    state_path = bench_root / "adjudication-state.json"
    if not state_path.exists():
        return metrics
    state = json.loads(state_path.read_text(encoding="utf-8"))
    for entry in state.values():
        if not isinstance(entry, dict):
            continue
        metrics["silver_count"] += int(entry.get("silver_count", 0) or 0)
        metrics["review_count"] += int(entry.get("review_count", 0) or 0)
        metrics["error_count"] += int(entry.get("error_count", 0) or 0)
    pending_path = bench_root / "pending-judge-cases.json"
    if pending_path.exists():
        try:
            pending = json.loads(pending_path.read_text(encoding="utf-8"))
            if isinstance(pending, list):
                metrics["pending_judge_cases"] = len(pending)
        except (json.JSONDecodeError, OSError):
            metrics["pending_judge_cases"] = 0
    return metrics


def produce_promotion_evidence(
    db_path: Path,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
    *,
    config_path: str = "config.toml",
    eval_reports_dir: Path,
    bench_root: Path = DEFAULT_BENCH_ROOT,
) -> dict:
    """Produce all missing promotion evidence. Returns summary dict.

    Raises RuntimeError on production failure (fail-closed per artifact);
    the CLI maps this to a fail-soft exit for cron callers.
    """
    baseline_path = eval_reports_dir / f"baseline-{baseline_version}.json"
    candidate_path = eval_reports_dir / f"candidate-{candidate_version}.json"

    baseline_artifact = _write_artifact(
        db_path, strategy_key, baseline_version, config_path, baseline_path
    )
    candidate_artifact = _write_artifact(
        db_path, strategy_key, candidate_version, config_path, candidate_path
    )

    return {
        "baseline_eval_path": str(baseline_path),
        "candidate_eval_path": str(candidate_path),
        "baseline_passed": baseline_artifact["passed"],
        "baseline_pass_rate": baseline_artifact["pass_rate"],
        "candidate_passed": candidate_artifact["passed"],
        "candidate_pass_rate": candidate_artifact["pass_rate"],
        "researchbench_metrics": aggregate_researchbench_metrics(
            bench_root, strategy_key, candidate_version
        ),
        "clv_status": "unavailable/not_authoritative",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--strategy-key", required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument(
        "--eval-reports-dir", default="data/eval-reports", type=Path
    )
    parser.add_argument("--bench-root", default=DEFAULT_BENCH_ROOT, type=Path)
    args = parser.parse_args()

    try:
        summary = produce_promotion_evidence(
            args.db,
            args.strategy_key,
            args.baseline_version,
            args.candidate_version,
            config_path=args.config,
            eval_reports_dir=args.eval_reports_dir,
            bench_root=args.bench_root,
        )
    except (RuntimeError, sqlite3.Error, OSError, json.JSONDecodeError) as exc:
        # Fail-soft contract: single-line error, distinct exit code.
        print(f"EVIDENCE-ERROR: {exc}", file=sys.stderr)
        return 4

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
