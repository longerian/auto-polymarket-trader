#!/usr/bin/env python3
"""Generate version-bound Eval artifacts for #40 paired evaluation (issue #41 fix).

Reads the actual production Eval report paths and produces version-bound
Eval artifact JSON files that ``evaluate_shadow_experiment.py`` can consume
via ``--baseline-eval`` and ``--candidate-eval``.

Baseline artifacts are generated from the production Eval bound to the
baseline version. Candidate-specific artifacts must come from a real
candidate/version-specific producer — they are never copied+relabeled
from the production Eval (that would forge provenance, reintroducing
the escape hatch removed in #40).

If no real candidate Eval is available, the candidate artifact is marked
unavailable and the promotion gate will HOLD (fail-closed).

Usage::

    python scripts/generate_eval_artifacts.py \
        --db data/trader.db \
        --config config.toml \
        --strategy-key football_1x2_bounded_loss \
        --baseline-version 1.1.1 \
        --candidate-version 1.2.0 \
        --candidate-eval data/eval-reports/candidate-1.2.0.json \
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

from trader.promotion_gate import load_eval_evidence  # noqa: E402

# ── Constants ───────────────────────────────────────────────────────────

PRODUCTION_EVAL_PATH = Path("data/eval-reports/production-latest.json")
TRAJECTORY_EVAL_PATH = Path("data/eval-reports/trajectory-latest.json")
RESEARCH_BENCH_DIR = Path("data/research-bench")

CANDIDATE_UNAVAILABLE = "CANDIDATE_UNAVAILABLE"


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
    """Build a version-bound Eval artifact from a real production Eval report.

    The artifact includes ``strategy_key`` and ``version`` so that
    ``_eval_version_matches()`` returns True. Only baseline artifacts
    should be generated this way — candidate-specific artifacts must
    come from a real candidate/version-specific producer.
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
    *,
    candidate_eval_path: Path | None = None,
) -> dict[str, str]:
    """Generate and write version-bound Eval artifacts.

    Returns dict with ``baseline_artifact`` and ``candidate_artifact`` paths.

    The baseline artifact is generated from the production Eval bound to
    the baseline version. The candidate artifact is only written if a real
    candidate-specific Eval file exists (``candidate_eval_path``). If no
    real candidate Eval is available, returns ``CANDIDATE_UNAVAILABLE`` and
    the promotion gate will HOLD (fail-closed).
    """
    prod_eval = _try_load_eval(PRODUCTION_EVAL_PATH)
    traj_eval = _try_load_eval(TRAJECTORY_EVAL_PATH)

    # Generate baseline artifact (from production Eval, bound to baseline version)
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

    # Candidate artifact: only from a real candidate-specific Eval file.
    # Do NOT copy+relabel the production Eval — that would forge provenance.
    if candidate_eval_path is not None and candidate_eval_path.exists():
        candidate_raw = _try_load_eval(candidate_eval_path)
        if candidate_raw is None:
            return {
                "baseline_artifact": str(baseline_path),
                "candidate_artifact": CANDIDATE_UNAVAILABLE,
            }
        # Verify the candidate Eval is bound to the correct version
        candidate_eval = load_eval_evidence(candidate_eval_path)
        if (
            candidate_eval.strategy_key != strategy_key
            or candidate_eval.version != candidate_version
        ):
            return {
                "baseline_artifact": str(baseline_path),
                "candidate_artifact": CANDIDATE_UNAVAILABLE,
            }
        candidate_path = output_dir / f"candidate-v{candidate_version}.json"
        candidate_path.write_text(
            json.dumps(candidate_raw, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return {
            "baseline_artifact": str(baseline_path),
            "candidate_artifact": str(candidate_path),
        }

    # No real candidate Eval available → fail-closed
    return {
        "baseline_artifact": str(baseline_path),
        "candidate_artifact": CANDIDATE_UNAVAILABLE,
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
    parser.add_argument(
        "--candidate-eval",
        type=Path,
        default=None,
        help="Path to a real candidate-specific Eval file. If absent, candidate artifact is marked unavailable.",
    )
    args = parser.parse_args()

    result = generate_and_write(
        args.db,
        args.config,
        args.strategy_key,
        args.baseline_version,
        args.candidate_version,
        args.output_dir,
        candidate_eval_path=args.candidate_eval,
    )

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
