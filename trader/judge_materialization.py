"""Deterministic judge-case materialization & eligibility classification.

Issue #100: ``research_runs`` rows are NOT equivalent to judge-ready cases.
This module is the single deterministic boundary that classifies each
discovery entry BEFORE it enters the judge queue:

- ``READY``                             → eligible for dual-judge (only these
                                          may appear in pending-judge-cases.json)
- ``COMPLETED``                         → suppressed by matching completion state
- ``UNJUDGEABLE_MISSING_CUTOFF``        → no cutoff_at/researched_at in assessment
- ``UNJUDGEABLE_INVALID_CUTOFF``        → cutoff present but unparseable
- ``UNJUDGEABLE_NO_EVIDENCE``           → raw evidence list empty
- ``UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE``→ raw evidence non-empty but zero
                                          survives blind/cutoff filtering

Classification is evaluated AFTER blind/cutoff filtering: raw evidence may be
non-empty yet become empty because every item is post-cutoff or has a
missing/invalid ``published_at`` (fail-closed filter in
``research_bench.make_blind_packet``).

Materialization fix (#100 root cause for daily-20260821T000241Z-m024):
discovery entries nest the assessment under a ``research`` key.  Callers that
passed the whole entry to ``make_blind_packet`` saw ``evidence: []`` because
the packet builder reads evidence at the top level.  ``materialize_case()``
flattens the entry into the packet shape deterministically before filtering.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from trader.research_bench import make_blind_packet

# Stable reason codes (persisted in the unjudgeable report)
REASON_MISSING_CUTOFF = "UNJUDGEABLE_MISSING_CUTOFF"
REASON_INVALID_CUTOFF = "UNJUDGEABLE_INVALID_CUTOFF"
REASON_NO_EVIDENCE = "UNJUDGEABLE_NO_EVIDENCE"
REASON_NO_PRE_CUTOFF_EVIDENCE = "UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE"

STATUS_READY = "READY"
STATUS_COMPLETED = "COMPLETED"
STATUS_UNJUDGEABLE = "UNJUDGEABLE"

UNJUDGEABLE_REASONS = frozenset(
    {
        REASON_MISSING_CUTOFF,
        REASON_INVALID_CUTOFF,
        REASON_NO_EVIDENCE,
        REASON_NO_PRE_CUTOFF_EVIDENCE,
    }
)


def parse_cutoff(assessment: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract+validate the cutoff from an assessment dict.

    Returns ``(cutoff_iso, None)`` on success, ``(None, reason)`` when the
    case is unjudgeable due to a missing or invalid cutoff.
    """
    raw = assessment.get("cutoff_at") or assessment.get("researched_at")
    if not raw:
        return None, REASON_MISSING_CUTOFF
    raw = str(raw).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None, REASON_INVALID_CUTOFF
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(), None


def materialize_case(entry: dict[str, Any]) -> dict[str, Any]:
    """Flatten a discovery entry into the blind-packet case shape.

    Discovery entries carry the assessment under ``research``; the packet
    builder reads top-level keys.  This deterministic flatten fixes the #100
    materialization bug where valid evidence was lost between the DB row and
    the blind packet.
    """
    research = entry.get("research")
    if isinstance(research, dict):
        case: dict[str, Any] = dict(research)
    else:
        case = dict(entry)
    case.setdefault("id", entry.get("case_id", "unknown"))
    case.setdefault("case_id", entry.get("case_id", "unknown"))
    if entry.get("market_id") is not None:
        case.setdefault("market_id", entry["market_id"])
    if entry.get("cutoff_at") is not None:
        case.setdefault("cutoff_at", entry["cutoff_at"])
    return case


def classify_case(
    entry: dict[str, Any],
) -> dict[str, Any]:
    """Classify one discovery entry.

    Returns a dict with ``status`` plus either the materialized judge-ready
    case (``case`` key, for READY) or a stable ``reason`` code (for
    UNJUDGEABLE).  Eligibility is evaluated AFTER blind/cutoff filtering.
    """
    research = entry.get("research") if isinstance(entry.get("research"), dict) else entry
    cutoff_iso, reason = parse_cutoff(research)
    if reason is not None:
        return {
            "case_id": entry.get("case_id"),
            "status": STATUS_UNJUDGEABLE,
            "reason": reason,
        }

    raw_evidence = research.get("evidence")
    if not isinstance(raw_evidence, list) or not raw_evidence:
        return {
            "case_id": entry.get("case_id"),
            "status": STATUS_UNJUDGEABLE,
            "reason": REASON_NO_EVIDENCE,
        }

    case = materialize_case(entry)
    try:
        blind = make_blind_packet(case, cutoff_at=cutoff_iso)
    except ValueError:
        # Defensive: parse_cutoff already validated the cutoff; a ValueError
        # here would indicate an invalid cutoff form after flattening.
        return {
            "case_id": entry.get("case_id"),
            "status": STATUS_UNJUDGEABLE,
            "reason": REASON_INVALID_CUTOFF,
        }
    retained = blind.get("evidence") or []
    if not retained:
        return {
            "case_id": entry.get("case_id"),
            "status": STATUS_UNJUDGEABLE,
            "reason": REASON_NO_PRE_CUTOFF_EVIDENCE,
        }
    return {
        "case_id": entry.get("case_id"),
        "status": STATUS_READY,
        "case": case,
        "cutoff_at": cutoff_iso,
    }
