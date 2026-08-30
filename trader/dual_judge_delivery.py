"""Deterministic Dual-Judge delivery rendering (Issue #98).

Delivery contract (#98, triage comment 5466961874):

- Judge subagent raw JSON is *only* input to Python validate/adjudicate.
  Any Discord delivery must be re-rendered from the validated/adjudicated
  normalized fields (case_id, labels, confidences, adjudication tier,
  review_reason, material evidence IDs). Rationale text, raw JSON and
  full evidence arrays never enter a delivered message.
- ``#polymarket`` (1535132427918385212) carries trading/ops daily report
  only; Dual-Judge appears there as at most one aggregate status line.
- ``#evolve`` (1536535757907566652) carries human-readable Dual-Judge
  results: one line per agreement/Silver case (no @owner), full existing
  step-5c notification for human-review cases (@owner). Zero processed
  cases and no pending human-review → no extra #evolve message.

This module deliberately contains no LLM calls and no I/O — pure
functions over normalized adjudication payloads so rendering is
deterministic and testable.
"""

from __future__ import annotations

from typing import Any

# Channel contract anchors (must stay in sync with the repo prompt and
# the live cron payload; regression-tested in tests/test_issue98_delivery_contract.py).
POLYMARKET_CHANNEL_ID = "1535132427918385212"
EVOLVE_CHANNEL_ID = "1536535757907566652"

_SILVER_LINE_TEMPLATE = (
    "✅ {case_id}{match_suffix} — {judges} → agreement / Silver / human-review=no"
)
_REVIEW_LINE_TEMPLATE = (
    "🧑⚖️ {case_id}{match_suffix} — {judges} → human-review ({reason})"
)


def _fmt_judges(judges: list[dict[str, Any]]) -> str:
    parts = []
    for judge in judges:
        label = str(judge.get("label", "?")).upper()
        confidence = judge.get("confidence")
        judge_id = judge.get("judge_id") or judge.get("judge", "?")
        try:
            conf_txt = f"{float(confidence):.2f}"
        except (TypeError, ValueError):
            conf_txt = "?"
        parts.append(f"{judge_id}:{label} {conf_txt}")
    return " | ".join(parts)


def _match_suffix(case_meta: dict[str, Any] | None) -> str:
    if not case_meta:
        return ""
    match = case_meta.get("match") or ""
    date = case_meta.get("date") or ""
    if match and date:
        return f" / {match} ({date})"
    if match:
        return f" / {match}"
    return f" ({date})" if date else ""


def _evidence_id_summary(entry: dict[str, Any], limit: int = 6) -> str:
    ids: list[str] = []
    if entry.get("material_evidence_ids"):
        ids = [str(x) for x in entry["material_evidence_ids"]]
    else:
        for judge in entry.get("judges", []):
            ids.extend(str(x) for x in judge.get("material_evidence_ids", []))
        ids = sorted(set(ids))
    if not ids:
        return "无"
    shown = ", ".join(ids[:limit])
    extra = f" (+{len(ids) - limit})" if len(ids) > limit else ""
    return f"{shown}{extra}"


def render_silver_line(
    silver: dict[str, Any],
    case_meta: dict[str, Any] | None = None,
    judges: list[dict[str, Any]] | None = None,
) -> str:
    """One-line human-readable summary for an agreement/Silver case.

    ``silver`` is a normalized adjudication item from
    ``research_bench.adjudicate_silver``. ``judges`` (optional) is the list of
    validated per-judge outputs (judge_id/label/confidence) — post-validation
    normalized fields, not raw model responses — so each judge keeps its own
    confidence; without it both judges render with the silver-min confidence.
    Never includes rationale or raw judge JSON.
    """
    if judges:
        judge_rows = judges
    else:
        judge_rows = [
            {
                "judge_id": judge_id,
                "label": silver.get("label", "?"),
                "confidence": silver.get("confidence"),
            }
            for judge_id in sorted(str(j) for j in silver.get("judge_ids", []))
        ]
    return _SILVER_LINE_TEMPLATE.format(
        case_id=silver.get("case_id", "?"),
        match_suffix=_match_suffix(case_meta),
        judges=_fmt_judges(judge_rows),
    )


def render_review_line(
    review: dict[str, Any], case_meta: dict[str, Any] | None = None
) -> str:
    """Human-review summary line for a disagreement/low-confidence case.

    ``review`` is a normalized adjudication item with ``judges`` (label +
    confidence per judge) and ``reason``. Includes review_reason and an
    evidence-ID summary but never rationale text or raw JSON.
    """
    reason = review.get("reason") or review.get("review_reason") or "待裁决"
    base = _REVIEW_LINE_TEMPLATE.format(
        case_id=review.get("case_id", "?"),
        match_suffix=_match_suffix(case_meta),
        judges=_fmt_judges(review.get("judges", [])),
        reason=reason,
    )
    return f"{base} | evidence: {_evidence_id_summary(review)}"


def render_polymarket_aggregate(
    processed: int, silver: int, review: int, errors: int = 0
) -> str:
    """Single aggregate status line allowed in the #polymarket daily report."""
    return (
        f"Dual-Judge：processed={processed} / Silver={silver} / "
        f"human-review={review} / errors={errors}；详情已路由 #evolve"
    )


def should_send_evolve_notification(
    processed: int, *, pending_review: int = 0
) -> bool:
    """Zero-noise rule: no #evolve message when nothing to report.

    Sends when at least one case was processed (agreement or review) or
    there is a pending human-review backlog; otherwise silent.
    """
    return processed > 0 or pending_review > 0


# Raw-payload prohibition guard -------------------------------------------------

_FORBIDDEN_MARKERS = (
    '"rationale"',
    "'rationale'",
    '"material_evidence_ids"',
    "'material_evidence_ids'",
    '"raw_response"',
)


def assert_delivery_clean(text: str) -> None:
    """Fail-closed check that a rendered delivery line carries no raw payload.

    Raises ``ValueError`` if the text contains JSON field markers of raw
    judge output (rationale / material_evidence_ids arrays / raw_response)
    or a JSON code block.
    """
    lowered = text.lower()
    if "```json" in lowered:
        raise ValueError("delivery text contains a JSON code block")
    for marker in _FORBIDDEN_MARKERS:
        if marker in text:
            raise ValueError(f"delivery text contains raw payload marker: {marker}")
