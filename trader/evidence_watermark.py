"""Proposal evidence watermark and anti-spam guard (issue #41 review fix).

Persists observational fingerprints and evidence watermarks so that
``run_evolution_review.py`` can determine whether ≥30 **new** resolved
observations have accumulated since the last similar proposal — not
just whether the cumulative total ≥30.

Persistence: ``data/evolution/evidence-watermark.json``
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_WATERMARK_PATH = Path("data/evolution/evidence-watermark.json")

# Trigger thresholds
MIN_NEW_RESOLVED_SAMPLES = 30  # New since last proposal for same pattern


@dataclass
class ProposalRecord:
    """A past proposal record in the watermark file."""

    proposal_id: str
    fingerprint: str
    strategy_key: str
    hypothesis_hash: str
    resolved_sample_count_at_proposal: int
    timestamp: str  # ISO


@dataclass
class EvidenceWatermark:
    """Persistent watermark tracking evidence seen per strategy/pattern."""

    last_proposals: dict[str, ProposalRecord] = field(default_factory=dict)
    """Keyed by ``strategy_key`` — most recent proposal for that key."""

    last_total_resolved: dict[str, int] = field(default_factory=dict)
    """Keyed by ``strategy_key`` — total resolved count when last proposal was made."""

    seen_artifacts: dict[str, str] = field(default_factory=dict)
    """Keyed by ``"{artifact_type}:{fingerprint_hash}"`` → ISO timestamp first seen.

    Ensures the same eval failure / repeating pattern / production eval artifact
    cannot re-trigger proposals every day or after restart.
    """

    def to_dict(self) -> dict[str, Any]:
        return {
            "last_proposals": {
                k: asdict(v) for k, v in self.last_proposals.items()
            },
            "last_total_resolved": dict(self.last_total_resolved),
            "seen_artifacts": dict(self.seen_artifacts),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceWatermark:
        proposals = {}
        for k, v in data.get("last_proposals", {}).items():
            proposals[k] = ProposalRecord(**v)
        return cls(
            last_proposals=proposals,
            last_total_resolved=dict(data.get("last_total_resolved", {})),
            seen_artifacts=dict(data.get("seen_artifacts", {})),
        )


def _load_watermark(path: Path | None = None) -> EvidenceWatermark:
    """Load watermark from disk (returns empty if missing/corrupt)."""
    p = path or DEFAULT_WATERMARK_PATH
    if not p.exists():
        return EvidenceWatermark()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return EvidenceWatermark.from_dict(data)
    except (json.JSONDecodeError, OSError, TypeError):
        return EvidenceWatermark()


def _save_watermark(wm: EvidenceWatermark, path: Path | None = None) -> None:
    """Persist watermark to disk atomically."""
    p = path or DEFAULT_WATERMARK_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(wm.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp.replace(p)


def hypothesis_hash(hypothesis: str) -> str:
    """Compute a stable hash for a proposal hypothesis (pattern fingerprint)."""
    # Normalise: lowercase, strip, collapse whitespace
    normalised = " ".join(hypothesis.lower().split())
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def artifact_fingerprint(artifact_type: str, content: Any) -> str:
    """Compute a stable fingerprint for an evidence artifact.

    Args:
        artifact_type: e.g. "eval_failure", "repeating_pattern", "production_eval".
        content: The artifact content (dict, string, etc.) to fingerprint.

    Returns:
        SHA-256 hex digest that uniquely identifies this artifact.
    """
    canonical = json.dumps(
        {"type": artifact_type, "content": content},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_artifact_watermark(
    artifact_type: str,
    fingerprint_hash: str,
    *,
    path: Path | None = None,
) -> bool:
    """Check if an artifact has already been seen/triggered.

    Returns True if the artifact is **new** (not seen before),
    False if it has already triggered a proposal (spam).
    """
    wm = _load_watermark(path)
    key = f"{artifact_type}:{fingerprint_hash}"
    return key not in wm.seen_artifacts


def record_artifact_seen(
    artifact_type: str,
    fingerprint_hash: str,
    *,
    path: Path | None = None,
) -> None:
    """Record that an artifact has been seen/triggered.

    Persists the artifact fingerprint so the same evidence cannot
    re-trigger proposals after restart or next day.
    """
    wm = _load_watermark(path)
    key = f"{artifact_type}:{fingerprint_hash}"
    wm.seen_artifacts[key] = datetime.now(timezone.utc).isoformat()
    _save_watermark(wm, path)


def check_new_evidence_trigger(
    strategy_key: str,
    current_resolved_count: int,
    *,
    hypothesis: str = "",
    path: Path | None = None,
) -> dict[str, Any]:
    """Check whether enough new evidence has accumulated for a proposal.

    Returns a dict with:
        trigger: True if a proposal is warranted
        reason: explanation string
        new_samples: count of new resolved samples since last proposal
        last_proposal_timestamp: ISO or None
    """
    wm = _load_watermark(path)

    # Check for active shadow for this strategy — if there's a recent proposal
    # with the same pattern, we need new evidence
    last = wm.last_proposals.get(strategy_key)
    last_total = wm.last_total_resolved.get(strategy_key, 0)

    if last is None:
        # Never proposed before — check cumulative threshold
        return {
            "trigger": current_resolved_count >= MIN_NEW_RESOLVED_SAMPLES,
            "reason": (
                f"no previous proposal for {strategy_key}; "
                f"cumulative {current_resolved_count} >= {MIN_NEW_RESOLVED_SAMPLES}"
                if current_resolved_count >= MIN_NEW_RESOLVED_SAMPLES
                else f"insufficient cumulative evidence: {current_resolved_count} < {MIN_NEW_RESOLVED_SAMPLES}"
            ),
            "new_samples": current_resolved_count,
            "last_proposal_timestamp": None,
        }

    # Same pattern hash? If different hypothesis, it's a new pattern → allow
    if hypothesis:
        h_hash = hypothesis_hash(hypothesis)
        if h_hash != last.hypothesis_hash:
            return {
                "trigger": current_resolved_count >= MIN_NEW_RESOLVED_SAMPLES,
                "reason": (
                    f"new pattern detected (different hypothesis hash); "
                    f"cumulative {current_resolved_count}"
                ),
                "new_samples": current_resolved_count,
                "last_proposal_timestamp": last.timestamp,
            }

    # Same pattern — compute new evidence since last proposal
    new_samples = current_resolved_count - last_total
    trigger = new_samples >= MIN_NEW_RESOLVED_SAMPLES

    return {
        "trigger": trigger,
        "reason": (
            f"{new_samples} new resolved samples since last similar proposal "
            f"(need ≥{MIN_NEW_RESOLVED_SAMPLES})"
            if trigger
            else f"only {new_samples} new resolved samples since last proposal "
            f"(need ≥{MIN_NEW_RESOLVED_SAMPLES})",
        ),
        "new_samples": new_samples,
        "last_proposal_timestamp": last.timestamp,
    }


def record_proposal(
    strategy_key: str,
    *,
    proposal_id: str,
    fingerprint: str,
    hypothesis: str,
    resolved_sample_count: int,
    path: Path | None = None,
) -> None:
    """Record that a proposal was submitted, updating the watermark."""
    wm = _load_watermark(path)
    now = datetime.now(timezone.utc).isoformat()

    record = ProposalRecord(
        proposal_id=proposal_id,
        fingerprint=fingerprint,
        strategy_key=strategy_key,
        hypothesis_hash=hypothesis_hash(hypothesis),
        resolved_sample_count_at_proposal=resolved_sample_count,
        timestamp=now,
    )
    wm.last_proposals[strategy_key] = record
    wm.last_total_resolved[strategy_key] = resolved_sample_count
    _save_watermark(wm, path)
