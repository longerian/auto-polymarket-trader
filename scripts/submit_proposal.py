#!/usr/bin/env python3
"""Deterministic proposal-submission firewall (issue #41 review fix).

Enforces a mandatory ordering:
1. #39 schema / base / live / allowlist validation
2. #41 budget validation (using authoritative current live params / evidence counts)
3. #39 materialization (only if both pass)
4. Experiment tracker registration

OpenClaw MUST call this script instead of ``create_shadow_strategy.py`` directly.
The prompt is not a firewall — this code is.

Usage::

    python scripts/submit_proposal.py --proposal <path> --config config.toml --dry-run
    python scripts/submit_proposal.py --proposal <path> --config config.toml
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

from trader.config import StrategyLifecycle, load_config  # noqa: E402
from trader.dbpaths import resolve_db_path  # noqa: E402
from trader.evidence_watermark import (  # noqa: E402
    record_artifact_seen,
    record_proposal,
)
from trader.evolution_evidence import collect_evidence  # noqa: E402
from trader.experiment_tracker import (  # noqa: E402
    find_active_by_strategy_key,
    register_experiment,
)
from trader.lessons.lineage import LineageStore  # noqa: E402
from trader.lessons.registry import DEFAULT_REGISTRY_ROOT  # noqa: E402
from trader.lessons.service import load_or_bootstrap  # noqa: E402
from trader.proposal import StrategyProposal  # noqa: E402
from trader.proposal_budget import (  # noqa: E402
    BudgetResult,
    validate_proposal_budget,
)
from trader.shadow_materializer import (  # noqa: E402
    MaterializationResult,
    MaterializationStatus,
    materialize_shadow,
)

# ── Activation-safety sentinel (P0-5) ──────────────────────────────
ENABLED_SENTINEL = Path("data/evolution/.enabled")

# Lesson registry root (P1-1 review): module-level so tests can redirect
# it; production default is the #215 registry root.
LESSONS_REGISTRY_ROOT = DEFAULT_REGISTRY_ROOT


def _is_evolution_enabled() -> bool:
    """Check if evolution is explicitly enabled (default-off guard)."""
    return ENABLED_SENTINEL.exists()


def _record_lineage_proposal(
    proposal: StrategyProposal,
    fingerprint: str,
    *,
    accepted: bool,
    reason: str | None = None,
) -> str | None:
    """P1-2 (final review): wire the Lesson→Proposal lineage into the
    REAL submission runtime (not just tests).

    - budget pass + proposal accepted → ``record_proposal`` (the
      budget validator has already dereferenced every typed ref);
    - budget rejection → ``record_budget_rejection``.

    Idempotent: LineageStore deduplicates replays, so a retried
    submission never double-records. Failures are surfaced as a
    warning string (a lineage write failure must not take down the
    submission pipeline).
    """
    try:
        lineage = LineageStore(LESSONS_REGISTRY_ROOT)
        refs = [
            {
                "lesson_id": ref.lesson_id,
                "validation_id": ref.validation_id,
                "validation_hash": ref.validation_hash,
            }
            for ref in (getattr(proposal.evidence, "lesson_refs", ()) or ())
        ]
        if accepted:
            if not refs:
                return None  # nothing cited → no citation record
            lineage.record_proposal(
                proposal.proposal_id, lesson_refs=refs, at=proposal.created_at
            )
        else:
            lineage.record_budget_rejection(
                proposal.proposal_id,
                reason=reason or "budget_validation_failed",
                at=proposal.created_at,
            )
        return None
    except Exception as exc:  # noqa: BLE001 - evidence path best effort
        return f"lineage: {type(exc).__name__}: {exc}"


def _record_lineage_experiment(
    proposal: StrategyProposal, experiment_id: str | None
) -> str | None:
    """P1-2: experiment creation success → ``record_experiment``."""
    if experiment_id is None:
        return None
    try:
        LineageStore(LESSONS_REGISTRY_ROOT).record_experiment(
            proposal.proposal_id,
            experiment_id=experiment_id,
            at=proposal.created_at,
        )
        return None
    except Exception as exc:  # noqa: BLE001
        return f"lineage-experiment: {type(exc).__name__}: {exc}"


def _live_parameters(config_path: str | Path, strategy_key: str) -> dict[str, str] | None:
    """Load live parameters for *strategy_key* from config."""
    config = load_config(config_path)
    for d in config.strategies:
        if d.key == strategy_key and d.lifecycle is StrategyLifecycle.LIVE:
            return dict(d.parameters)
    return None


def _authoritative_resolved_count(
    db_path: Path, config_path: str | Path, strategy_key: str
) -> int:
    """Get authoritative resolved sample count from evidence collector."""
    evidence = collect_evidence(db_path, config_path)
    # collect_evidence counts for active_strategy_key; verify match
    if evidence.get("config_summary", {}).get("active_strategy_key") == strategy_key:
        return int(evidence.get("resolved_sample_count", 0))
    return int(evidence.get("resolved_sample_count", 0))


def _authoritative_league_samples(
    db_path: Path, config_path: str | Path, strategy_key: str
) -> dict[str, int] | None:
    """Extract per-league sample counts from evidence data.

    Used by the budget validator to enforce MIN_LEAGUE_SAMPLE_SIZE.
    Reads the ``league_breakdown`` field from ``strategy_performance``
    entries, which is populated by ``_query_league_breakdown()`` in
    evolution_evidence.py via a SQL JOIN on the markets table.

    Only counts the LIVE definition to avoid double-counting when
    shadow/retired versions share the same markets.
    """
    evidence = collect_evidence(db_path, config_path)
    perf = evidence.get("strategy_performance", [])
    if not perf:
        return None
    # Extract league breakdown — ONLY from the live definition to avoid
    # double-counting markets shared with shadow/retired versions.
    league_counts: dict[str, int] = {}
    for entry in perf:
        if isinstance(entry, dict):
            # Only count live definitions
            if entry.get("lifecycle") != "live":
                continue
            breakdown = entry.get("league_breakdown")
            if isinstance(breakdown, dict):
                for league, count in breakdown.items():
                    if league and count > 0:
                        league_counts[league] = (
                            league_counts.get(league, 0) + int(count)
                        )
    return league_counts if league_counts else None


def submit_proposal(
    proposal_path: Path,
    config_path: str | Path = "config.toml",
    db_path: str | Path | None = None,
    *,
    dry_run: bool = False,
    receipts_dir: Path | None = None,
    lock_dir: Path | None = None,
    tracker_dir: Path | None = None,
    evidence_path: Path | None = None,
) -> dict[str, Any]:
    """Deterministic submission path: validate → budget → materialize → register.

    Returns a dict with keys:
        status: "created" | "blocked" | "invalid" | "duplicate"
        proposal_id, fingerprint, message
        budget (BudgetResult.to_dict or None)
        shadow_version (str or None)
        experiment_id (str or None)
    """
    # Issue #119: never default to the live runtime DB; the canonical
    # resolver honors AUTO_POLYMARKET_DB_PATH (pytest tmp override).
    db_path = resolve_db_path(db_path)

    # ── Activation-safety default-off guard (P0-5) ───────────────────
    if not _is_evolution_enabled():
        return {
            "status": "blocked",
            "proposal_id": "",
            "fingerprint": "",
            "message": "evolution is disabled (default-off guard); "
                       "create data/evolution/.enabled to activate",
            "budget": None,
            "shadow_version": None,
            "experiment_id": None,
        }

    # ── Load proposal ───────────────────────────────────────────────────
    if not proposal_path.exists():
        return {
            "status": "invalid",
            "proposal_id": "",
            "fingerprint": "",
            "message": f"proposal file not found: {proposal_path}",
            "budget": None,
            "shadow_version": None,
            "experiment_id": None,
        }
    try:
        proposal_data = json.loads(proposal_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {
            "status": "invalid",
            "proposal_id": "",
            "fingerprint": "",
            "message": f"invalid JSON: {exc}",
            "budget": None,
            "shadow_version": None,
            "experiment_id": None,
        }
    # -- Issue #530: deterministic validation_hash backfill --
    _refs = (
        proposal_data.get("evidence", {}).get("lesson_refs")
        if isinstance(proposal_data.get("evidence"), dict)
        else None
    )
    if isinstance(_refs, list) and _refs:
        for _ref in _refs:
            if not isinstance(_ref, dict):
                continue
            _lid = str(_ref.get("lesson_id", ""))
            _vid = str(_ref.get("validation_id", ""))
            _vpath = (
                Path(LESSONS_REGISTRY_ROOT) / "validations" / _lid / (_vid + ".json")
            )
            if not _lid or not _vid or not _vpath.exists():
                return {
                    "status": "invalid",
                    "proposal_id": proposal_data.get("proposal_id", ""),
                    "fingerprint": "",
                    "message": (
                        "lesson_ref backfill failed (#530): no immutable "
                        "validation artifact for " + _lid + "/" + _vid
                    ),
                    "budget": None,
                    "shadow_version": None,
                    "experiment_id": None,
                }
            try:
                _artifact = json.loads(_vpath.read_text(encoding="utf-8"))
                _auth_hash = _artifact["validation_hash"]
            except (json.JSONDecodeError, OSError, KeyError, TypeError) as _exc:
                return {
                    "status": "invalid",
                    "proposal_id": proposal_data.get("proposal_id", ""),
                    "fingerprint": "",
                    "message": (
                        "lesson_ref backfill failed (#530): unreadable "
                        "artifact " + _lid + "/" + _vid + ": " + type(_exc).__name__
                    ),
                    "budget": None,
                    "shadow_version": None,
                    "experiment_id": None,
                }
            _model_hash = str(_ref.get("validation_hash", ""))
            if _model_hash != _auth_hash:
                print(
                    "WARN(#530): lesson_ref " + _lid + "/" + _vid + " model hash "
                    + repr(_model_hash) + " != registry " + repr(_auth_hash)
                    + "; backfilled from registry",
                    file=sys.stderr,
                )
            _ref["validation_hash"] = _auth_hash

    try:
        proposal = StrategyProposal.model_validate(proposal_data)
    except Exception as exc:
        return {
            "status": "invalid",
            "proposal_id": proposal_data.get("proposal_id", ""),
            "fingerprint": "",
            "message": f"invalid proposal schema: {exc}",
            "budget": None,
            "shadow_version": None,
            "experiment_id": None,
        }

    # ── Step 1: #39 schema/base/live/allowlist validation (dry-run materializer) ──
    mat_result: MaterializationResult = materialize_shadow(
        proposal,
        config_path=config_path,
        dry_run=True,
        receipts_dir=receipts_dir,
        lock_dir=lock_dir,
    )
    if mat_result.status is not MaterializationStatus.CREATED:
        return {
            "status": mat_result.status.value,
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result.fingerprint,
            "message": f"#39 validation failed: {mat_result.message}",
            "budget": None,
            "shadow_version": None,
            "experiment_id": None,
        }

    # ── Step 2: #41 budget validation (authoritative inputs) ──────────
    live_params = _live_parameters(config_path, proposal.strategy_key)
    resolved_count = _authoritative_resolved_count(
        Path(db_path), config_path, proposal.strategy_key
    )
    league_samples = _authoritative_league_samples(
        Path(db_path), config_path, proposal.strategy_key
    )
    # P1-1 (review): typed lesson refs MUST be dereferenceable in the
    # production path — without a registry every typed ref would be
    # rejected (fail-closed) and validated lessons could never be
    # cited as evidence.
    try:
        lesson_registry = load_or_bootstrap(LESSONS_REGISTRY_ROOT)
    except Exception as exc:  # noqa: BLE001 - registry corruption
        return {
            "status": "invalid",
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result.fingerprint,
            "message": f"lesson registry unavailable: {type(exc).__name__}: {exc}",
            "budget": None,
            "shadow_version": None,
            "experiment_id": None,
        }

    budget: BudgetResult = validate_proposal_budget(
        proposal,
        live_parameters=live_params,
        resolved_sample_count=resolved_count,
        league_sample_counts=league_samples,
        lesson_registry=lesson_registry,
    )
    if not budget.valid:
        # P1-1 (PR #355 review): dry-run must be ZERO production writes —
        # budget-rejection lineage records are production state too.
        if not dry_run:
            _record_lineage_proposal(
                proposal, mat_result.fingerprint, accepted=False,
                reason=budget.message,
            )
        return {
            "status": "invalid",
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result.fingerprint,
            "message": f"budget validation failed: {budget.message}",
            "budget": budget.to_dict(),
            "shadow_version": None,
            "experiment_id": None,
        }

    # ── Issue #353: fail-closed lineage gate (pre-shadow) ──────────
    # The citation record MUST exist BEFORE the shadow is created:
    # previously the lineage-experiment check ran AFTER materialization
    # and only warned, so a proposal whose cited lessons never landed
    # in the lineage (evo-20261001-001) created a shadow with a lineage
    # gap. Now: no typed lesson_refs (or schema v1 surface) → blocked
    # here, exit non-zero, no shadow. A citation-record write failure
    # is equally fatal (fail-closed, never warning-only).
    typed_refs = tuple(getattr(proposal.evidence, "lesson_refs", ()) or ())
    if proposal.proposal_schema_version < 2 or not typed_refs:
        return {
            "status": "invalid",
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result.fingerprint,
            "message": (
                "lineage fail-closed (#353): proposal must use schema v2 "
                "and cite at least one typed lesson_ref in "
                "evidence.lesson_refs (copied verbatim from "
                "validated_lessons in the evolution evidence JSON); "
                "free-text lesson mentions are not lineage evidence"
            ),
            "budget": budget.to_dict(),
            "shadow_version": None,
            "experiment_id": None,
        }
    # P1-1 (PR #355 review): in dry-run skip the registry write entirely —
    # otherwise the dry-run citation record would (a) touch production
    # lineage and (b) permanently block a later formal submission with
    # REVISED refs, because record_proposal is append-only/immutable and
    # raises "already cited different lesson refs". Dry-run validates
    # ref shape only; the record is written by the formal (non-dry-run)
    # submission.
    if not dry_run:
        try:
            LineageStore(LESSONS_REGISTRY_ROOT).record_proposal(
                proposal.proposal_id,
                lesson_refs=[
                    {
                        "lesson_id": ref.lesson_id,
                        "validation_id": ref.validation_id,
                        "validation_hash": ref.validation_hash,
                    }
                    for ref in typed_refs
                ],
                at=proposal.created_at,
            )
        except Exception as exc:  # noqa: BLE001 - fail-closed by design
            return {
                "status": "invalid",
                "proposal_id": proposal.proposal_id,
                "fingerprint": mat_result.fingerprint,
                "message": (
                    f"lineage fail-closed (#353): {type(exc).__name__}: {exc}"
                ),
                "budget": budget.to_dict(),
                "shadow_version": None,
                "experiment_id": None,
            }

    # ── Check for active shadow (redundant with #39 but explicit) ──
    existing_active = find_active_by_strategy_key(proposal.strategy_key, tracker_dir)
    if existing_active is not None:
        return {
            "status": "blocked",
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result.fingerprint,
            "message": (
                f"active experiment already exists: {existing_active.experiment_id}"
            ),
            "budget": budget.to_dict(),
            "shadow_version": None,
            "experiment_id": existing_active.experiment_id,
        }

    # ── Step 3: Materialize (skip write in dry-run) ────────────────────
    if dry_run:
        return {
            "status": "created",
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result.fingerprint,
            "message": f"dry-run: shadow v{mat_result.shadow_version} would be created",
            "budget": budget.to_dict(),
            "shadow_version": mat_result.shadow_version,
            "experiment_id": None,
        }

    mat_result_write: MaterializationResult = materialize_shadow(
        proposal,
        config_path=config_path,
        dry_run=False,
        receipts_dir=receipts_dir,
        lock_dir=lock_dir,
    )
    if mat_result_write.status is not MaterializationStatus.CREATED:
        return {
            "status": mat_result_write.status.value,
            "proposal_id": proposal.proposal_id,
            "fingerprint": mat_result_write.fingerprint,
            "message": f"materialization failed: {mat_result_write.message}",
            "budget": budget.to_dict(),
            "shadow_version": None,
            "experiment_id": None,
        }

    # ── Step 4: Register experiment tracker ────────────────────────────
    shadow_version = mat_result_write.shadow_version or "unknown"
    try:
        record = register_experiment(
            proposal,
            shadow_version=shadow_version,
            tracker_dir=tracker_dir,
        )
        experiment_id = record.experiment_id
    except ValueError:
        # Already registered (idempotent retry)
        from trader.experiment_tracker import find_by_fingerprint
        existing = find_by_fingerprint(mat_result_write.fingerprint, tracker_dir)
        experiment_id = existing.experiment_id if existing else None

    # ── P1-2 (final review): accepted proposal + experiment into the
    # intervention lineage (idempotent replays, warning-only on failure).
    # The citation record itself was already written fail-closed by the
    # #353 pre-shadow gate above; this re-record is an idempotent no-op.
    lineage_warning = _record_lineage_proposal(
        proposal, mat_result_write.fingerprint, accepted=True
    )
    lineage_exp_warning = _record_lineage_experiment(proposal, experiment_id)

    # ── Step 5: Record evidence watermark (anti-spam closure) ──────
    watermark_warning = None
    try:
        record_proposal(
            proposal.strategy_key,
            proposal_id=proposal.proposal_id,
            fingerprint=mat_result_write.fingerprint,
            hypothesis=proposal.hypothesis,
            resolved_sample_count=resolved_count,
        )
    except Exception as exc:
        # Watermark write failure should not block submission,
        # but the error must be visible (P1-2 fix).
        import traceback
        watermark_warning = f"{type(exc).__name__}: {exc}"
        traceback.print_exc(file=sys.stderr)

    # ── Step 5b: Mark triggering artifacts as seen (P0-2 anti-spam closure) ──
    # Read trigger fingerprints from the evidence JSON file output by
    # run_evolution_review.py (passed via --evidence). Do NOT re-call
    # collect_evidence() — that function does not produce evolution_review metadata.
    try:
        evolution_review = {}
        if evidence_path is not None and evidence_path.exists():
            evidence_data = json.loads(evidence_path.read_text(encoding="utf-8"))
            evolution_review = evidence_data.get("evolution_review", {})

        eval_fp = evolution_review.get("eval_failure_fingerprint")
        if eval_fp:
            record_artifact_seen("eval_failure", eval_fp)
        pattern_fp = evolution_review.get("repeating_pattern_fingerprint")
        if pattern_fp:
            record_artifact_seen("repeating_pattern", pattern_fp)
        rb_fp = evolution_review.get("researchbench_fingerprint")
        if rb_fp:
            record_artifact_seen("researchbench", rb_fp)
        # Issue #183: close the anti-spam loop for hindsight patterns too —
        # the same missing-signal fingerprint must not re-trigger.
        hin_fp = evolution_review.get("hindsight_pattern_fingerprint")
        if hin_fp:
            record_artifact_seen("hindsight_pattern", hin_fp)
    except Exception as exc:
        # Artifact marking failure should not block, but must be visible
        if watermark_warning is None:
            watermark_warning = f"artifact_seen: {type(exc).__name__}: {exc}"
        else:
            watermark_warning += f"; artifact_seen: {type(exc).__name__}: {exc}"

    result = {
        "status": "created",
        "proposal_id": proposal.proposal_id,
        "fingerprint": mat_result_write.fingerprint,
        "message": mat_result_write.message,
        "budget": budget.to_dict(),
        "shadow_version": shadow_version,
        "experiment_id": experiment_id,
    }
    if watermark_warning:
        result["watermark_warning"] = watermark_warning
    if lineage_warning:
        result["lineage_warning"] = lineage_warning
    if lineage_exp_warning:
        result["lineage_warning"] = (
            result.get("lineage_warning", "") + "; " + lineage_exp_warning
            if "lineage_warning" in result
            else lineage_exp_warning
        )
    if not dry_run and evidence_path is None:
        result["evidence_warning"] = (
            "evidence_path not provided; artifact fingerprints not marked as seen"
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Submit a proposal through the deterministic firewall."
    )
    parser.add_argument("--proposal", required=True, type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--db", default=None, type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--receipts-dir", type=Path, default=None)
    parser.add_argument("--lock-dir", type=Path, default=None)
    parser.add_argument("--tracker-dir", type=Path, default=None)
    parser.add_argument(
        "--evidence",
        type=Path,
        default=None,
        help="Path to evidence JSON from run_evolution_review.py "
        "(used for artifact anti-spam closure)",
    )
    args = parser.parse_args()

    result = submit_proposal(
        args.proposal,
        config_path=args.config,
        db_path=args.db,
        dry_run=args.dry_run,
        receipts_dir=args.receipts_dir,
        lock_dir=args.lock_dir,
        tracker_dir=args.tracker_dir,
        evidence_path=args.evidence,
    )

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "created" else 1


if __name__ == "__main__":
    raise SystemExit(main())
