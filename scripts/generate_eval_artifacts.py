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

    python scripts/generate_eval_artifacts.py \\
        --db data/trader.db \\
        --config config.toml \\
        --strategy-key football_1x2_bounded_loss \\
        --baseline-version 1.1.1 \\
        --candidate-version 1.2.0 \\
        --candidate-eval data/eval-reports/candidate-1.2.0.json \\
        --output-dir data/eval-reports/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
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


def _load_strategy_definition(
    db_path: Path, strategy_key: str, version: str
) -> dict[str, Any] | None:
    """Load a strategy definition from the DB for lineage verification."""
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, strategy_key, version, lifecycle,
                   payload_schema_version, parameters_json, code_revision, created_at
            FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (strategy_key, version),
        ).fetchone()
        conn.close()
        if row is None:
            return None
        return dict(row)
    except (sqlite3.Error, OSError):
        return None


# Required lineage fields — ALL must be present and match DB
REQUIRED_LINEAGE_FIELDS = (
    "strategy_key",
    "version",
    "strategy_definition_id",
    "code_revision",
    "parameters_hash",
    "suite_hash",
    "eval_run_id",       # proves an Eval suite actually ran (producer-emitted)
    "case_set_hash",     # binds the artifact to a specific case set
)


def verify_eval_lineage(
    eval_artifact: dict[str, Any],
    strategy_definition: dict[str, Any],
) -> bool:
    """Verify that an Eval artifact's lineage matches a DB strategy definition.

    ALL lineage fields are mandatory — missing fields cause failure (not
    optional skip). This prevents forging provenance by omitting fields.

    Required fields that must be present AND match the DB row:
    - strategy_key
    - version
    - strategy_definition_id
    - code_revision
    - parameters_hash (SHA-256[:16] of parameters_json from DB)
    - suite_hash (SHA-256[:16] of parameters_json + code_revision + "paired_eval_v1")

    Required fields that must be present and non-empty (cannot be recomputed
    from the DB — their presence proves the artifact came from the producer):
    - eval_run_id (proves an Eval suite actually ran)
    - case_set_hash (binds the artifact to a specific case set)

    Args:
        eval_artifact: The Eval JSON to verify.
        strategy_definition: The DB row (dict) for the strategy definition.

    Returns:
        True if ALL lineage fields match, False otherwise.
    """
    # All mandatory: strategy_key and version must match
    if eval_artifact.get("strategy_key") != strategy_definition.get("strategy_key"):
        return False
    if eval_artifact.get("version") != strategy_definition.get("version"):
        return False

    # strategy_definition_id: mandatory, must match
    artifact_def_id = eval_artifact.get("strategy_definition_id")
    db_def_id = strategy_definition.get("id")
    if artifact_def_id is None or db_def_id is None:
        return False
    if int(artifact_def_id) != int(db_def_id):
        return False

    # code_revision: mandatory, must match
    artifact_rev = eval_artifact.get("code_revision")
    db_rev = strategy_definition.get("code_revision")
    if artifact_rev is None or db_rev is None:
        return False
    if artifact_rev != db_rev:
        return False

    # parameters_hash: mandatory, must match
    artifact_params_hash = eval_artifact.get("parameters_hash")
    if artifact_params_hash is None:
        return False
    db_params = strategy_definition.get("parameters_json", "{}")
    db_params_hash = hashlib.sha256(db_params.encode("utf-8")).hexdigest()[:16]
    if artifact_params_hash != db_params_hash:
        return False

    # suite_hash: mandatory, must match deterministic computation
    artifact_suite_hash = eval_artifact.get("suite_hash")
    if artifact_suite_hash is None:
        return False
    db_rev = strategy_definition.get("code_revision", "")
    expected_suite = db_params + db_rev + "paired_eval_v1"
    expected_suite_hash = hashlib.sha256(expected_suite.encode("utf-8")).hexdigest()[:16]
    if artifact_suite_hash != expected_suite_hash:
        return False

    # eval_run_id: mandatory, must be non-empty (proves an Eval suite ran
    # and the artifact came from the producer, not hand-written). We cannot
    # recompute it from the DB alone since it depends on the actual run, so
    # presence + non-emptiness is the check.
    if not eval_artifact.get("eval_run_id"):
        return False
    # case_set_hash: mandatory, must be non-empty (binds artifact to a
    # specific case set the producer graded).
    if not eval_artifact.get("case_set_hash"):
        return False
    # output_hash: mandatory, must be non-empty (binds artifact to actual
    # generated candidate outputs, not just case IDs).
    if not eval_artifact.get("output_hash"):
        return False
    # artifact_hash: mandatory, must be non-empty (top-level integrity hash).
    if not eval_artifact.get("artifact_hash"):
        return False

    return True


def verify_eval_provenance(
    eval_artifact: dict[str, Any],
    db_path: Path,
    strategy_key: str,
    version: str,
) -> bool:
    """Verify an Eval artifact's provenance against the DB.

    This is the top-level provenance verifier that #40's promotion gate
    or submit_proposal can call. It loads the strategy definition from
    DB and delegates to verify_eval_lineage().

    Returns False if DB is missing, definition not found, or lineage mismatch.
    """
    strategy_def = _load_strategy_definition(db_path, strategy_key, version)
    if strategy_def is None:
        return False
    return verify_eval_lineage(eval_artifact, strategy_def)


def produce_candidate_eval(
    db_path: Path,
    strategy_key: str,
    candidate_version: str,
    *,
    candidate_eval_path: Path | None = None,
) -> dict[str, Any] | None:
    """Verify and return a candidate-specific Eval artifact.

    The candidate eval must come from an actual eval suite run against the
    candidate definition. This function does NOT enrich or auto-fill lineage
    fields — ALL lineage fields must be present in the candidate eval file
    and must match the DB strategy definition exactly.

    If no candidate eval file exists, or any lineage field is missing or
    mismatched → return None → HOLD (fail-closed).

    This prevents upgrading an arbitrary external metrics JSON into
    trusted evidence via DB enrichment.
    """
    strategy_def = _load_strategy_definition(db_path, strategy_key, candidate_version)
    if strategy_def is None:
        return None

    # A real candidate eval file MUST exist
    if candidate_eval_path is None or not candidate_eval_path.exists():
        return None  # No candidate run → HOLD

    candidate_raw = _try_load_eval(candidate_eval_path)
    if candidate_raw is None:
        return None

    # Verify key/version consistency
    candidate_eval = load_eval_evidence(candidate_eval_path)
    if (
        candidate_eval.strategy_key != strategy_key
        or candidate_eval.version != candidate_version
    ):
        return None

    # ALL lineage fields must be present in the candidate eval file itself.
    # We do NOT enrich from DB — the eval suite that produced this file is
    # responsible for embedding lineage at generation time.
    # verify_eval_lineage checks: strategy_key, version, strategy_definition_id,
    # code_revision, parameters_hash, suite_hash — ALL must match DB.
    if not verify_eval_lineage(candidate_raw, strategy_def):
        return None

    return candidate_raw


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
    the baseline version, with lineage verification against the DB.
    The candidate artifact is only written if ``produce_candidate_eval()``
    succeeds (real candidate-specific Eval with verified lineage).
    If lineage can't be verified, returns ``CANDIDATE_UNAVAILABLE`` and
    the promotion gate will HOLD (fail-closed).
    """
    prod_eval = _try_load_eval(PRODUCTION_EVAL_PATH)
    traj_eval = _try_load_eval(TRAJECTORY_EVAL_PATH)

    # ── Baseline: verify lineage against DB live definition ──────────
    baseline_artifact = generate_eval_artifact(
        strategy_key,
        baseline_version,
        production_eval=prod_eval,
        trajectory_eval=traj_eval,
    )

    # Verify baseline lineage against DB if DB exists
    baseline_def = _load_strategy_definition(db_path, strategy_key, baseline_version)
    if baseline_def is not None:
        # Verify the production Eval's lineage matches the live definition.
        # If production Eval has lineage fields, they must match.
        # If it doesn't have lineage fields, enrich with DB lineage metadata.
        if prod_eval is not None and verify_eval_lineage(prod_eval, baseline_def):
            # Full lineage verified — copy lineage fields from prod eval
            baseline_artifact.setdefault(
                "strategy_definition_id", baseline_def["id"])
            baseline_artifact.setdefault(
                "code_revision", baseline_def["code_revision"])
            db_params = baseline_def.get("parameters_json", "{}")
            baseline_artifact.setdefault(
                "parameters_hash",
                hashlib.sha256(db_params.encode("utf-8")).hexdigest()[:16],
            )
            db_rev = baseline_def.get("code_revision", "")
            suite_input = db_params + db_rev + "paired_eval_v1"
            baseline_artifact.setdefault(
                "suite_hash",
                hashlib.sha256(suite_input.encode("utf-8")).hexdigest()[:16],
            )
        elif prod_eval is not None:
            # Production Eval doesn't have matching lineage — enrich from DB
            baseline_artifact["strategy_definition_id"] = baseline_def["id"]
            baseline_artifact["code_revision"] = baseline_def["code_revision"]
            db_params = baseline_def.get("parameters_json", "{}")
            baseline_artifact[
                "parameters_hash"
            ] = hashlib.sha256(db_params.encode("utf-8")).hexdigest()[:16]
            db_rev = baseline_def.get("code_revision", "")
            suite_input = db_params + db_rev + "paired_eval_v1"
            baseline_artifact[
                "suite_hash"
            ] = hashlib.sha256(suite_input.encode("utf-8")).hexdigest()[:16]
            baseline_artifact["lineage_warning"] = (
                "production_eval lacked lineage fields; "
                "enriched from DB definition"
            )
        else:
            # No production eval at all — mark with DB lineage but warn
            baseline_artifact["strategy_definition_id"] = baseline_def["id"]
            baseline_artifact["code_revision"] = baseline_def["code_revision"]
            db_params = baseline_def.get("parameters_json", "{}")
            baseline_artifact[
                "parameters_hash"
            ] = hashlib.sha256(db_params.encode("utf-8")).hexdigest()[:16]
            db_rev = baseline_def.get("code_revision", "")
            suite_input = db_params + db_rev + "paired_eval_v1"
            baseline_artifact[
                "suite_hash"
            ] = hashlib.sha256(suite_input.encode("utf-8")).hexdigest()[:16]
            baseline_artifact["lineage_warning"] = (
                "no production eval found; baseline artifact "
                "contains DB lineage only"
            )

    baseline_path = output_dir / f"baseline-v{baseline_version}.json"
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_path.write_text(
        json.dumps(baseline_artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # ── Candidate: use produce_candidate_eval for real lineage ───────
    candidate_eval = produce_candidate_eval(
        db_path,
        strategy_key,
        candidate_version,
        candidate_eval_path=candidate_eval_path,
    )

    if candidate_eval is not None:
        candidate_path = output_dir / f"candidate-v{candidate_version}.json"
        candidate_path.write_text(
            json.dumps(candidate_eval, indent=2, sort_keys=True) + "\n",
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
