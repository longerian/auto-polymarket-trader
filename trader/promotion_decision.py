"""Human promotion decision record (issue #42).

Defines an append-only, immutable dataclass that captures the full context
of a human-in-the-loop promotion decision.  These records are written to
``data/evolution/audit/`` and never modified or deleted.

The record is the authoritative artifact of what a human approved — not
chat prose, not a verbal acknowledgement.  It binds a specific evidence
hash, gate outcome, parameters hash, and strategy identity at decision time.

Crash-recovery journal protocol (P0-1):

    Before any mutation, a ``prepared`` journal entry is written to the
    audit directory.  After all mutations (config + DB + tracker) complete
    successfully, the ``prepared`` journal is replaced by the final audit
    decision record.  On startup, ``recover_pending_promotions()`` checks
    for leftover ``prepared`` journals and reconciles them.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

# ── Audit storage ────────────────────────────────────────────────────────

AUDIT_DIR = Path("data/evolution/audit")

# ── Journal constants ───────────────────────────────────────────────────

JOURNAL_PREPARED = "prepared"


# ── Human actions ────────────────────────────────────────────────────────


class HumanAction(StrEnum):
    PROMOTE = "promote"
    KEEP_SHADOW = "keep_shadow"
    RETIRE = "retire"


# ── Decision record ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class PromotionDecisionRecord:
    """Immutable, append-only record of a human promotion decision.

    Attributes:
        decision_id: Deterministic hash binding identity + evidence + actor.
        strategy_key: Strategy key (e.g. ``football_1x2_bounded_loss``).
        baseline_version: Live baseline version at decision time.
        candidate_version: Shadow/paper candidate version.
        experiment_id: Experiment tracker ID.
        proposal_id: Original proposal ID.
        promotion_evidence_bundle_hash: Hash of the evidence the human reviewed.
        gate_outcome: Promotion gate outcome (must be READY_FOR_HUMAN_REVIEW).
        human_action: PROMOTE | KEEP_SHADOW | RETIRE.
        actor: Identity of the decision-maker.
        timestamp: UTC ISO-8601 timestamp.
        rationale: Optional free-text rationale.
        before_after_lifecycle_snapshot: Dict with before/after lifecycle states.
        resulting_config_hash: Hash of config after action (or unchanged if no mutation).
        code_revision: Git/code revision at execution time.
    """

    decision_id: str
    strategy_key: str
    baseline_version: str
    candidate_version: str
    experiment_id: str
    proposal_id: str
    promotion_evidence_bundle_hash: str
    gate_outcome: str
    human_action: HumanAction
    actor: str
    timestamp: str
    rationale: str | None = None
    before_after_lifecycle_snapshot: dict[str, Any] = field(default_factory=dict)
    resulting_config_hash: str | None = None
    code_revision: str | None = None
    parameters_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PromotionDecisionRecord:
        # Coerce human_action back to enum
        raw_action = data.get("human_action")
        if isinstance(raw_action, str):
            data = {**data, "human_action": HumanAction(raw_action)}
        return cls(**{
            k: v for k, v in data.items()
            if k in cls.__dataclass_fields__  # type: ignore[attr-defined]
        })


# ── ID derivation ────────────────────────────────────────────────────────


def compute_decision_id(
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
    experiment_id: str,
    promotion_evidence_bundle_hash: str,
    human_action: HumanAction,
    actor: str,
    *,
    parameters_hash: str | None = None,
) -> str:
    """Compute a deterministic decision ID.

    Binds strategy identity, evidence state, parameters hash, action, and
    actor so that any material change produces a different ID.
    """
    canonical = json.dumps(
        {
            "strategy_key": strategy_key,
            "baseline_version": baseline_version,
            "candidate_version": candidate_version,
            "experiment_id": experiment_id,
            "evidence_hash": promotion_evidence_bundle_hash,
            "parameters_hash": parameters_hash,
            "action": human_action.value,
            "actor": actor,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return "pdr-" + digest[:24]


# ── Persistence ──────────────────────────────────────────────────────────


def _audit_path(decision_id: str, audit_dir: Path | None = None) -> Path:
    base = audit_dir or AUDIT_DIR
    return base / f"{decision_id}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Atomic write via temp file + rename (same pattern as experiment_tracker)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def save_decision_record(
    record: PromotionDecisionRecord,
    audit_dir: Path | None = None,
) -> Path:
    """Persist a decision record to the audit directory.

    Fails if a record with the same decision_id already exists (append-only).
    """
    path = _audit_path(record.decision_id, audit_dir)
    if path.exists():
        raise FileExistsError(
            f"audit record already exists: {path} — records are append-only"
        )
    _atomic_write_json(path, record.to_dict())
    return path


def load_decision_record(
    decision_id: str,
    audit_dir: Path | None = None,
) -> PromotionDecisionRecord | None:
    """Load a decision record by ID."""
    path = _audit_path(decision_id, audit_dir)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return PromotionDecisionRecord.from_dict(data)
    except (json.JSONDecodeError, OSError, TypeError, ValueError):
        return None


def list_decision_records(
    audit_dir: Path | None = None,
    *,
    strategy_key: str | None = None,
    experiment_id: str | None = None,
) -> list[PromotionDecisionRecord]:
    """List audit records, optionally filtered."""
    base = audit_dir or AUDIT_DIR
    if not base.exists():
        return []
    records: list[PromotionDecisionRecord] = []
    for path in sorted(base.glob("pdr-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            record = PromotionDecisionRecord.from_dict(data)
            if strategy_key is not None and record.strategy_key != strategy_key:
                continue
            if experiment_id is not None and record.experiment_id != experiment_id:
                continue
            records.append(record)
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            continue
    return records


def compute_parameters_hash(
    strategy_key: str,
    version: str,
    parameters: dict[str, str],
    *,
    implementation_generation: str | None = None,
    code_revision: str | None = None,
) -> str:
    """Compute a stable hash binding a strategy version's full identity.

    This is recorded in the decision audit trail so that the exact candidate
    definition reviewed at promotion time is reproducible.

    Binds strategy_key, version, resolved parameters, implementation
    generation, and code revision so that same-version code changes are
    detected.
    """
    canonical = json.dumps(
        {
            "strategy_key": strategy_key,
            "version": version,
            "parameters": parameters,
            "implementation_generation": implementation_generation,
            "code_revision": code_revision,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def now_iso() -> str:
    """Current UTC timestamp in ISO-8601."""
    return datetime.now(timezone.utc).isoformat()


# ── Journal (crash-recovery) helpers ────────────────────────────────────


def _journal_filename(decision_id: str) -> str:
    """Return the journal filename for a decision_id."""
    return f"{decision_id}.{JOURNAL_PREPARED}.json"


def write_prepared_journal(
    decision_id: str,
    data: dict[str, Any],
    audit_dir: Path | None = None,
) -> Path:
    """Write a ``prepared`` journal entry before any mutation.

    This is the crash-recovery sentinel: if the process dies after
    config/DB mutation but before the final audit record is written,
    this journal entry allows deterministic reconciliation on restart.
    """
    base = audit_dir or AUDIT_DIR
    base.mkdir(parents=True, exist_ok=True)
    path = base / _journal_filename(decision_id)
    payload = {
        **data,
        "journal_status": JOURNAL_PREPARED,
        "decision_id": decision_id,
    }
    _atomic_write_json(path, payload)
    return path


def remove_prepared_journal(
    decision_id: str,
    audit_dir: Path | None = None,
) -> None:
    """Remove a ``prepared`` journal after successful finalization."""
    base = audit_dir or AUDIT_DIR
    path = base / _journal_filename(decision_id)
    path.unlink(missing_ok=True)


def find_prepared_journals(
    audit_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return all ``prepared`` journal entries in the audit directory."""
    base = audit_dir or AUDIT_DIR
    if not base.exists():
        return []
    results: list[dict[str, Any]] = []
    for path in sorted(base.glob(f"*.{JOURNAL_PREPARED}.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            results.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return results
