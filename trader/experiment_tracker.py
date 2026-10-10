"""Experiment state tracking (issue #41).

Tracks the lifecycle of shadow experiments from creation through
evaluation to resolution. This is **reporting state only** — it is
not a second source of truth for strategy definitions. The canonical
strategy state lives in config.toml and the DB.

Persistence: data/evolution/experiments/tracker/<experiment_id>.json

States:
    collecting            — shadow just created, gathering paired samples
    hold                  — promotion gate says HOLD (not enough evidence yet)
    rejected              — promotion gate says REJECT (hard regression)
    ready_for_human_review — promotion gate says READY
    retired               — experiment ended without promotion
    promoted              — shadow was promoted to live (manual action)
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trader.proposal import StrategyProposal, proposal_fingerprint

TRACKER_DIR = Path("data/evolution/experiments/tracker")


# ── Experiment statuses ─────────────────────────────────────────────────


# We use string constants for experiment status
COLLECTING = "collecting"
HOLD = "hold"
REJECTED = "rejected"
READY_FOR_HUMAN_REVIEW = "ready_for_human_review"
RETIRED = "retired"
PROMOTED = "promoted"

ACTIVE_STATUSES = frozenset({COLLECTING, HOLD, READY_FOR_HUMAN_REVIEW})

# Lifecycles under which a strategy definition may still be evaluated as a
# paired-experiment candidate (mirrors paired_evaluator's contract).
CANDIDATE_ACTIVE_LIFECYCLES = frozenset({"shadow", "paper"})

# ── Sample confidence tiers ─────────────────────────────────────────────


def sample_tier(n: int) -> str:
    """Classify paired sample count into a confidence tier."""
    if n < 30:
        return "insufficient"
    if n < 100:
        return "low_confidence"
    return "stronger_evidence"


# ── Data structures ─────────────────────────────────────────────────────


@dataclass
class ExperimentRecord:
    """Lifecycle record for a single shadow experiment."""

    experiment_id: str
    proposal_id: str
    proposal_fingerprint: str
    strategy_key: str
    base_version: str
    shadow_version: str
    hypothesis: str
    falsification: str
    parameter_changes: dict[str, str]
    created_at: str
    status: str = COLLECTING
    paired_samples: int = 0
    sample_tier: str = "insufficient"
    last_evaluation: dict[str, Any] | None = None
    last_notification: str | None = None  # ISO timestamp of last READY notification
    last_evaluation_hash: str | None = None  # Hash of last evaluation evidence (updated every sync)
    last_notified_hash: str | None = None  # Hash of evidence at last notification (updated only after notification)
    updated_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExperimentRecord:
        return cls(**{
            k: v for k, v in data.items()
            if k in cls.__dataclass_fields__  # type: ignore[attr-defined]
        })


# ── Persistence ─────────────────────────────────────────────────────────


def _tracker_path(experiment_id: str, tracker_dir: Path | None = None) -> Path:
    base = tracker_dir or TRACKER_DIR
    return base / f"{experiment_id}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def save_experiment(
    record: ExperimentRecord,
    tracker_dir: Path | None = None,
) -> Path:
    """Persist an experiment record to disk."""
    record.updated_at = datetime.now(timezone.utc).isoformat()
    path = _tracker_path(record.experiment_id, tracker_dir)
    _atomic_write_json(path, record.to_dict())
    return path


def load_experiment(
    experiment_id: str,
    tracker_dir: Path | None = None,
) -> ExperimentRecord | None:
    """Load an experiment record by ID."""
    path = _tracker_path(experiment_id, tracker_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ExperimentRecord.from_dict(data)
    except (json.JSONDecodeError, OSError, TypeError):
        return None


def list_experiments(
    tracker_dir: Path | None = None,
    *,
    status: str | None = None,
) -> list[ExperimentRecord]:
    """List all experiment records, optionally filtered by status."""
    base = tracker_dir or TRACKER_DIR
    if not base.exists():
        return []
    records: list[ExperimentRecord] = []
    for path in sorted(base.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            record = ExperimentRecord.from_dict(data)
            if status is None or record.status == status:
                records.append(record)
        except (json.JSONDecodeError, OSError, TypeError):
            continue
    return records


def find_by_fingerprint(
    fingerprint: str,
    tracker_dir: Path | None = None,
) -> ExperimentRecord | None:
    """Find an experiment by its proposal fingerprint."""
    records = list_experiments(tracker_dir)
    for record in records:
        if record.proposal_fingerprint == fingerprint:
            return record
    return None


def find_by_strategy_key(
    strategy_key: str,
    tracker_dir: Path | None = None,
) -> list[ExperimentRecord]:
    """Find all experiments for a given strategy key."""
    return [
        r for r in list_experiments(tracker_dir)
        if r.strategy_key == strategy_key
    ]


def find_active_by_strategy_key(
    strategy_key: str,
    tracker_dir: Path | None = None,
) -> ExperimentRecord | None:
    """Find the active (non-terminal) experiment for a strategy key."""
    for record in list_experiments(tracker_dir):
        if (
            record.strategy_key == strategy_key
            and record.status in ACTIVE_STATUSES
        ):
            return record
    return None


# ── Retired-candidate reconciliation (issue #359) ───────────────────────


def candidate_lifecycle(
    db_path: str | Path,
    strategy_key: str,
    version: str,
) -> str | None:
    """Look up a strategy definition's lifecycle in the DB (None if absent).

    #377: absent includes the schema-level case — a DB (typically a
    tmp/fixture database) without the ``strategy_definitions`` table
    simply has no definitions, so fail-open to None instead of raising
    ``OperationalError``. Callers treat None as "no candidate".
    """
    conn = sqlite3.connect(db_path)
    try:
        try:
            row = conn.execute(
                "SELECT lifecycle FROM strategy_definitions"
                " WHERE strategy_key = ? AND version = ?",
                (strategy_key, version),
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table: strategy_definitions" not in str(exc):
                raise
            return None
        return str(row[0]) if row is not None else None
    finally:
        conn.close()


def find_stale_active_experiments(
    db_path: str | Path,
    tracker_dir: Path | None = None,
) -> tuple[list[ExperimentRecord], list[ExperimentRecord]]:
    """Split active experiments into (stale, unverifiable).

    Issue #359: a candidate retired directly via ``strategy-retire`` (or any
    lifecycle path that bypasses ``apply_promotion.py``) leaves its tracker
    experiment in an active status. This helper cross-checks every active
    experiment's candidate definition (``strategy_key``/``shadow_version``)
    against the DB:

    - ``stale``: candidate lifecycle confirmed outside
      ``CANDIDATE_ACTIVE_LIFECYCLES`` (e.g. ``retired``) — safe to close.
    - ``unverifiable``: candidate definition missing from the DB — we cannot
      judge, so we never auto-close (fail-closed: no silent swallowing).
    """
    stale: list[ExperimentRecord] = []
    unverifiable: list[ExperimentRecord] = []
    for record in list_experiments(tracker_dir):
        if record.status not in ACTIVE_STATUSES:
            continue
        lifecycle = candidate_lifecycle(
            db_path, record.strategy_key, record.shadow_version
        )
        if lifecycle is None:
            unverifiable.append(record)
        elif lifecycle not in CANDIDATE_ACTIVE_LIFECYCLES:
            stale.append(record)
    return stale, unverifiable


def close_stale_active_experiments(
    db_path: str | Path,
    tracker_dir: Path | None = None,
) -> dict[str, list[str]]:
    """Close (retire) tracker experiments whose candidate left shadow/paper.

    Idempotent: already-terminal experiments are skipped by definition
    (only ``ACTIVE_STATUSES`` are considered). Returns a report mapping
    ``closed`` / ``unverifiable`` experiment IDs for explicit logging.
    """
    stale, unverifiable = find_stale_active_experiments(db_path, tracker_dir)
    closed: list[str] = []
    promoted: list[str] = []
    for record in stale:
        # Distinguish terminal semantics (review P2-1): a candidate that
        # left shadow/paper by becoming ``live`` was promoted, not retired.
        lifecycle = candidate_lifecycle(
            db_path, record.strategy_key, record.shadow_version
        )
        if lifecycle == "live":
            promote_experiment(record.experiment_id, tracker_dir=tracker_dir)
            promoted.append(record.experiment_id)
        else:
            retire_experiment(record.experiment_id, tracker_dir=tracker_dir)
            closed.append(record.experiment_id)
    return {
        "closed": closed,
        "promoted": promoted,
        "unverifiable": [r.experiment_id for r in unverifiable],
    }


# ── Lifecycle operations ────────────────────────────────────────────────


def register_experiment(
    proposal: StrategyProposal,
    shadow_version: str,
    *,
    tracker_dir: Path | None = None,
) -> ExperimentRecord:
    """Register a new experiment when a shadow is created.

    Raises:
        ValueError: If an experiment with the same fingerprint already exists.
    """
    fingerprint = proposal_fingerprint(proposal)
    existing = find_by_fingerprint(fingerprint, tracker_dir)
    if existing is not None:
        raise ValueError(
            f"experiment with fingerprint {fingerprint[:16]}… already exists "
            f"(id={existing.experiment_id})"
        )

    experiment_id = f"exp-{fingerprint[:16]}"
    now = datetime.now(timezone.utc).isoformat()

    record = ExperimentRecord(
        experiment_id=experiment_id,
        proposal_id=proposal.proposal_id,
        proposal_fingerprint=fingerprint,
        strategy_key=proposal.strategy_key,
        base_version=proposal.base_version,
        shadow_version=shadow_version,
        hypothesis=proposal.hypothesis,
        falsification=proposal.falsification,
        parameter_changes=dict(proposal.changes),
        created_at=now,
    )
    save_experiment(record, tracker_dir)
    return record


# Fields that are machine-derived (from #40 report sync) and must NOT
# be settable via manual CLI update.
_MACHINE_DERIVED_FIELDS = frozenset({
    "paired_samples",
    "last_evaluation_hash",
    "last_notified_hash",
    "last_evaluation",
})

# Gate-derived statuses that can only be set by the sync adapter.
_GATE_STATUSES = frozenset({HOLD, REJECTED, READY_FOR_HUMAN_REVIEW})


def update_experiment_status(
    experiment_id: str,
    *,
    paired_samples: int | None = None,
    last_evaluation: dict[str, Any] | None = None,
    status: str | None = None,
    last_notification: str | None = None,
    last_evaluation_hash: str | None = None,
    last_notified_hash: str | None = None,
    tracker_dir: Path | None = None,
    _machine_derived: bool = False,
) -> ExperimentRecord | None:
    """Update an experiment record with fresh evaluation data.

    Machine-derived fields (paired_samples, last_evaluation_hash,
    last_notified_hash, last_evaluation) are only writable when called
    from the sync adapter (``_machine_derived=True``).

    Gate-derived statuses (hold, rejected, ready_for_human_review) are
    only settable via sync. The CLI can only set collecting/retired.
    """
    record = load_experiment(experiment_id, tracker_dir)
    if record is None:
        return None

    # Guard machine-derived fields from non-sync callers
    if not _machine_derived:
        if paired_samples is not None:
            raise ValueError(
                "paired_samples is machine-derived: use sync_experiment_report"
            )
        if last_evaluation_hash is not None:
            raise ValueError(
                "last_evaluation_hash is machine-derived: use sync_experiment_report"
            )
        if last_notified_hash is not None:
            raise ValueError(
                "last_notified_hash is machine-derived: use record_notification_sent"
            )
        if last_evaluation is not None:
            raise ValueError(
                "last_evaluation is machine-derived: use sync_experiment_report"
            )
        # Gate statuses can only be set via sync
        if status is not None and status in _GATE_STATUSES:
            raise ValueError(
                f"status '{status}' is gate-derived: use sync_experiment_report"
            )

    if paired_samples is not None:
        record.paired_samples = paired_samples
        record.sample_tier = sample_tier(paired_samples)

    if last_evaluation is not None:
        record.last_evaluation = last_evaluation

    if status is not None:
        record.status = status

    if last_notification is not None:
        record.last_notification = last_notification

    if last_evaluation_hash is not None:
        record.last_evaluation_hash = last_evaluation_hash

    if last_notified_hash is not None:
        record.last_notified_hash = last_notified_hash

    save_experiment(record, tracker_dir)
    return record


def retire_experiment(
    experiment_id: str,
    tracker_dir: Path | None = None,
) -> ExperimentRecord | None:
    """Mark an experiment as retired (ended without promotion)."""
    return update_experiment_status(
        experiment_id,
        status=RETIRED,
        tracker_dir=tracker_dir,
    )


def promote_experiment(
    experiment_id: str,
    tracker_dir: Path | None = None,
) -> ExperimentRecord | None:
    """Mark an experiment as promoted (shadow was manually promoted)."""
    return update_experiment_status(
        experiment_id,
        status=PROMOTED,
        tracker_dir=tracker_dir,
    )


# ── Spam control ────────────────────────────────────────────────────────


def check_ready_notification_spam(
    experiment_id: str,
    evidence_hash: str,
    tracker_dir: Path | None = None,
) -> bool:
    """Check if a READY notification would be spam.

    Returns True if the notification should be suppressed (same evidence
    hash as the last notification).

    Uses ``last_notified_hash`` (only updated after a notification is sent)
    rather than ``last_evaluation_hash`` (updated every sync) to avoid
    the bug where a sync overwrites the hash before notification runs.
    """
    record = load_experiment(experiment_id, tracker_dir)
    if record is None:
        return False

    # If no previous notification, not spam
    if record.last_notification is None:
        return False

    # If evidence hasn't changed since last notification, it's spam
    notified_hash = record.last_notified_hash
    if notified_hash is not None and notified_hash == evidence_hash:
        return True

    return False


def compute_evidence_hash(evaluation: dict[str, Any]) -> str:
    """Compute a stable hash over the material evidence fields of an evaluation.

    Includes fields that should trigger a new notification when changed:
    - pair_count, confidence_tier, outcome, checks
    - overall metrics (delta_hit_rate, delta_cumulative_return, delta_max_drawdown)
    - evidence_gaps (as sorted tuple of strings, not just count)
    - baseline_eval metrics (passed, pass_rate, veto_precision, veto_recall)
    - candidate_eval metrics (passed, pass_rate, veto_precision, veto_recall)
    - researchbench status (silver_count, review_count, pending_judge_cases)

    This ensures material metric/Eval/RB/gap changes trigger re-notification.
    """
    import hashlib

    overall = evaluation.get("overall", {})
    evidence_gaps = evaluation.get("evidence_gaps", [])
    # Hash evidence_gaps as sorted tuple of strings (not just count)
    if isinstance(evidence_gaps, list):
        gaps_hashable = tuple(sorted(str(g) for g in evidence_gaps))
    else:
        gaps_hashable = ()

    # Extract material Eval metrics
    baseline_eval = evaluation.get("baseline_eval") or {}
    candidate_eval = evaluation.get("candidate_eval") or {}

    # Extract ResearchBench metrics
    rb = evaluation.get("researchbench_metrics") or {}

    material_fields = {
        "pair_count": evaluation.get("pair_count"),
        "confidence_tier": evaluation.get("confidence_tier"),
        "outcome": evaluation.get("outcome"),
        "checks": evaluation.get("checks"),
        "delta_hit_rate": overall.get("delta_hit_rate") if isinstance(overall, dict) else None,
        "delta_cumulative_return": overall.get("delta_cumulative_return") if isinstance(overall, dict) else None,
        "delta_max_drawdown": overall.get("delta_max_drawdown") if isinstance(overall, dict) else None,
        "evidence_gaps": gaps_hashable,
        "baseline_eval_passed": baseline_eval.get("passed") if isinstance(baseline_eval, dict) else None,
        "baseline_eval_pass_rate": baseline_eval.get("pass_rate") if isinstance(baseline_eval, dict) else None,
        "candidate_eval_passed": candidate_eval.get("passed") if isinstance(candidate_eval, dict) else None,
        "candidate_eval_pass_rate": candidate_eval.get("pass_rate") if isinstance(candidate_eval, dict) else None,
        "researchbench_silver": rb.get("silver_count") if isinstance(rb, dict) else None,
        "researchbench_review": rb.get("review_count") if isinstance(rb, dict) else None,
    }
    canonical = json.dumps(material_fields, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
