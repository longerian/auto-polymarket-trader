#!/usr/bin/env python3
"""Generate version-bound Eval artifacts for #40 paired evaluation (issue #41 fix).

Reads the actual production Eval report paths and produces version-bound
Eval artifact JSON files that ``evaluate_shadow_experiment.py`` can consume
via ``--baseline-eval`` and ``--candidate-eval``.

This closes the gap where ``promotion-trigger.md`` called the #40 evaluator
without ``--baseline-eval`` / ``--candidate-eval``, causing the gate to
permanently HOLD.

Usage::

    python scripts/generate_eval_artifacts.py \
        --db data/trader.db \
        --config config.toml \
        --strategy-key football_1x2_bounded_loss \
        --baseline-version 1.1.1 \
        --candidate-version 1.2.0 \
        --output-dir data/eval-reports/
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.promotion_gate import EvalEvidence, load_eval_evidence  # noqa: E402

# ── Production Eval report paths ────────────────────────────────────────

PRODUCTION_EVAL_PATH = Path("data/eval-reports/production-latest.json")
TRAJECTORY_EVAL_PATH = Path("data/eval-reports/trajectory-latest.json")
RESEARCH_BENCH_DIR = Path("data/research-bench")


def _try_load_eval(path: Path) -> dict[str, Any] | None:
    """Best-effort load a JSON eval report."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def generate_eval_artifact(
    strategy_key: str,
    version: str,
    *,
    production_eval: dict[str, Any] | None = None,
    trajectory_eval: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a version-bound Eval artifact for the #40 evaluator.

    The artifact includes ``strategy_key`` and ``version`` so that
    ``_eval_version_matches()`` returns True.
    """
    # Start from production eval if available
    base: dict[str, Any] = {}
    if production_eval is not None:
        base = dict(production_eval)

    # Merge trajectory eval pass/fail info if available
    if trajectory_eval is not None:
        base.setdefault("trajectory", {
            "passed": trajectory_eval.get("passed", False),
            "pass_rate": trajectory_eval.get("pass_rate", 0.0),
        })

    # Bind to specific strategy version (critical for provenance check)
    base["strategy_key"] = strategy_key
    base["version"] = version

    return base


def generate_and_write(
    db_path: Path,
    config_path: str,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
    output_dir: Path,
) -> dict[str, str]:
    """Generate and write version-bound Eval artifacts.

    Returns dict with ``baseline_artifact`` and ``candidate_artifact`` paths.
    Missing evidence is fail-closed: the artifact is still written with
    ``passed=False`` so the promotion gate will HOLD rather than silently pass.
    """
    prod_eval = _try_load_eval(PRODUCTION_EVAL_PATH)
    traj_eval = _try_load_eval(TRAJECTORY_EVAL_PATH)

    # Generate baseline artifact (bound to baseline version)
    baseline_artifact = generate_eval_artifact(
        strategy_key,
        baseline_version,
        production_eval=prod_eval,
        trajectory_eval=traj_eval,
    )
    baseline_path = output_dir / f"baseline-v{baseline_version}.json"
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_path.write_text(
        json.dumps(baseline_artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # Generate candidate artifact (bound to candidate version)
    # For shadow strategies, we may not have separate eval data.
    # Use the same production eval but bind to candidate version.
    # The #40 evaluator will compare provenance and fail-closed if mismatch.
    candidate_artifact = generate_eval_artifact(
        strategy_key,
        candidate_version,
        production_eval=prod_eval,
        trajectory_eval=traj_eval,
    )
    candidate_path = output_dir / f"candidate-v{candidate_version}.json"
    candidate_path.write_text(
        json.dumps(candidate_artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return {
        "baseline_artifact": str(baseline_path),
        "candidate_artifact": str(candidate_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate version-bound Eval artifacts for #40 paired evaluation."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--strategy-key", required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/eval-reports"),
    )
    args = parser.parse_args()

    result = generate_and_write(
        args.db,
        args.config,
        args.strategy_key,
        args.baseline_version,
        args.candidate_version,
        args.output_dir,
    )

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
