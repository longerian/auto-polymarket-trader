"""Deterministic Dual-Judge delivery rendering & composition (Issue #98).

Delivery contract (#98, triage comment 5466961874, R1 review 5060065988):

- Judge subagent raw JSON is *only* input to Python validate/adjudicate.
  Every Discord delivery is composed from the **normalized
  ``DualJudgeResult``** (validated ``decisions`` + adjudicated
  ``silver``/``review`` lists) — per-judge label/confidence are joined from
  the real validated decisions by ``case_id``/``judge_id``, never
  synthesized (no min-confidence duplication, no guessing payload shapes).
- Raw judge JSON / rationale text / evidence arrays / blind packets never
  enter a delivered message. ``assert_delivery_clean`` is enforced on every
  string returned by the composer — the composer is the delivery boundary,
  the prompt only ``message send``s pre-rendered strings.
- ``#polymarket`` (1535132427918385212) carries trading/ops daily report
  only; Dual-Judge appears there as at most one aggregate status line.
- ``#evolve`` (1536535757907566652) carries human-readable results: one
  line per agreement/Silver case (no @owner), human-review notification
  (@owner) for disagreement/low-confidence/structural failure, short error
  summaries for partial/validation-error/UNJUDGEABLE. Zero processed cases
  and no pending human-review → no extra #evolve message.

No LLM calls, no I/O — pure functions over normalized payloads.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Iterable

# Channel contract anchors (kept in sync with the repo prompt and the live
# cron payload; regression-tested in tests/test_issue98_delivery_contract.py).
POLYMARKET_CHANNEL_ID = "1535132427918385212"
EVOLVE_CHANNEL_ID = "1536535757907566652"
OWNER_MENTION = "<@1124593678384631829>"

_SILVER_LINE_TEMPLATE = (
    "✅ {case_id}{match_suffix} — {judges} → agreement / Silver / human-review=no"
)
_REVIEW_LINE_TEMPLATE = (
    "🧑⚖️ {case_id}{match_suffix} — {judges} → human-review ({reason})"
)


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


def _normalize_decisions(
    decisions: Iterable[Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in decisions:
        if is_dataclass(item):
            row = asdict(item)
        elif isinstance(item, dict):
            row = dict(item)
        else:
            raise TypeError(f"unsupported decision type: {type(item)!r}")
        rows.append(
            {
                "case_id": str(row["case_id"]),
                "judge_id": str(row["judge_id"]),
                "label": str(row["label"]).upper(),
                "confidence": row["confidence"],
                "material_evidence_ids": [
                    str(x) for x in row.get("material_evidence_ids", [])
                ],
            }
        )
    return rows


def _join_judge_rows(
    case_id: str, judge_ids: list[str], decisions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Join per-judge label/confidence from real validated decisions.

    Fail-closed: every judge_id referenced by the adjudicated item must
    have a matching validated decision, otherwise ``LookupError`` — we
    never synthesize per-judge scores (no min-confidence duplication).
    """
    by_judge = {
        d["judge_id"]: d for d in decisions if d["case_id"] == case_id
    }
    rows = []
    for judge_id in sorted(judge_ids):
        if judge_id not in by_judge:
            raise LookupError(
                f"no validated decision for case {case_id} judge {judge_id}; "
                "refusing to synthesize per-judge score"
            )
        d = by_judge[judge_id]
        rows.append(
            {
                "judge_id": judge_id,
                "label": d["label"],
                "confidence": d["confidence"],
            }
        )
    return rows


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


# ---------------------------------------------------------------------------
# Raw-payload prohibition guard
# ---------------------------------------------------------------------------

_FORBIDDEN_MARKERS = (
    '"rationale"',
    "'rationale'",
    '"material_evidence_ids"',
    "'material_evidence_ids'",
    '"raw_response"',
    # #98 original-incident keys: research_items / judge_verdicts / scores
    '"research_items"',
    "'research_items'",
    '"judge_verdicts"',
    "'judge_verdicts'",
    '"scores"',
    "'scores'",
    '"blind_packet"',
    '"case_id"',
    '"confidence"',
)
_JSON_OBJECT_HINTS = ('{"', "'{")


def assert_delivery_clean(text: str) -> None:
    """Delivery-boundary check: raw judge/JSON payloads never pass.

    Raises ``ValueError`` on:
    - JSON code blocks
    - serialized raw-payload field markers (rationale / evidence arrays /
      raw_response / research_items / judge_verdicts / scores / blind_packet /
      case_id / confidence JSON keys)
    - JSON-object-looking prefixes (a raw single-line judge JSON such as
      ``{"case_id":"m002","label":"CLEAR","confidence":0.91}``)
    """
    lowered = text.lower()
    if "```json" in lowered:
        raise ValueError("delivery text contains a JSON code block")
    for marker in _FORBIDDEN_MARKERS:
        if marker in text:
            raise ValueError(f"delivery text contains raw payload marker: {marker}")
    for hint in _JSON_OBJECT_HINTS:
        if hint in text:
            raise ValueError(
                "delivery text contains a raw JSON object payload"
            )


# ---------------------------------------------------------------------------
# Renderers (consume normalized DualJudgeResult shape)
# ---------------------------------------------------------------------------


def render_silver_line(
    silver: dict[str, Any],
    decisions: Iterable[Any],
    case_meta: dict[str, Any] | None = None,
) -> str:
    """One-line summary for an agreement/Silver case.

    ``silver`` is a normalized adjudication item; ``decisions`` are the
    validated per-judge outputs (``JudgeOutput`` dataclasses or dicts) —
    each judge renders with its **own** real confidence. Missing
    decisions fail closed (``LookupError``).
    """
    rows = _normalize_decisions(decisions)
    judge_ids = [str(j) for j in silver.get("judge_ids", [])]
    if not judge_ids:
        # Structural-gate variants may carry judges inline; support that
        # too, but still verify each judge_id has a validated decision.
        judge_ids = sorted(
            str(j.get("judge_id"))
            for j in silver.get("judges", [])
        )
    line = _SILVER_LINE_TEMPLATE.format(
        case_id=silver.get("case_id", "?"),
        match_suffix=_match_suffix(case_meta),
        judges=_fmt_judges(
            _join_judge_rows(str(silver.get("case_id", "")), judge_ids, rows)
        ),
    )
    assert_delivery_clean(line)
    return line


def render_review_line(
    review: dict[str, Any],
    decisions: Iterable[Any],
    case_meta: dict[str, Any] | None = None,
) -> str:
    """Human-review summary for disagreement/low-confidence/structural-fail.

    Handles **both** production review shapes:
    - adjudication disagreement payload (``judges`` list with label/confidence)
    - structural-gate divert (Silver item moved to review; has ``judge_ids``
      + min-confidence but **no** ``judges`` field) — per-judge scores are
      joined from validated ``decisions``, never synthesized.
    """
    rows = _normalize_decisions(decisions)
    case_id = str(review.get("case_id", ""))
    inline = review.get("judges")
    if inline:
        judge_ids = [str(j.get("judge_id")) for j in inline]
        judge_rows = _join_judge_rows(case_id, judge_ids, rows)
    else:
        judge_ids = [str(j) for j in review.get("judge_ids", [])]
        judge_rows = _join_judge_rows(case_id, judge_ids, rows)
    reason = (
        review.get("review_reason")
        or review.get("reason")
        or "待裁决"
    )
    line = _REVIEW_LINE_TEMPLATE.format(
        case_id=case_id,
        match_suffix=_match_suffix(case_meta),
        judges=_fmt_judges(judge_rows),
        reason=reason,
    )
    line = f"{line} | evidence: {_evidence_id_summary(review)}"
    assert_delivery_clean(line)
    return line


def render_polymarket_aggregate(
    processed: int, silver: int, review: int, errors: int = 0
) -> str:
    """Single aggregate status line allowed in the #polymarket daily report."""
    line = (
        f"Dual-Judge：processed={processed} / Silver={silver} / "
        f"human-review={review} / errors={errors}；详情已路由 #evolve"
    )
    assert_delivery_clean(line)
    return line


def should_send_evolve_notification(
    processed: int, *, pending_review: int = 0
) -> bool:
    """Zero-noise rule: no #evolve message when nothing to report."""
    return processed > 0 or pending_review > 0


# ---------------------------------------------------------------------------
# Delivery bundle composer (the actual delivery boundary)
# ---------------------------------------------------------------------------


def compose_delivery(
    results: list[Any],
    case_meta: dict[str, dict[str, Any]] | None = None,
    pending_review: int = 0,
) -> dict[str, Any]:
    """Compose the full Dual-Judge delivery bundle from ``DualJudgeResult``.

    Inputs are normalized ``DualJudgeResult`` objects (or dicts with the
    same shape: ``case_id`` / ``decisions`` / ``silver`` / ``review`` /
    ``errors``). Every output string passes ``assert_delivery_clean``
    before being returned — this composer is the delivery boundary; the
    prompt only ``message send``s these pre-rendered strings.

    Returns a bundle with:
    - ``polymarket_aggregate``: one line for the #polymarket daily report
    - ``evolve_silver_lines``: per-case Silver one-liners (#evolve, no @owner)
    - ``evolve_review_lines``: human-review notifications (@owner) —
      includes the owner mention header line as produced by step 5c
    - ``evolve_error_lines``: short error summaries (#evolve)
    - ``send_evolve``: zero-noise gate decision
    """
    meta = case_meta or {}
    silver_lines: list[str] = []
    review_lines: list[str] = []
    error_lines: list[str] = []
    total_silver = 0
    total_review = 0
    # ``processed`` counts every case this run actually attempted
    # (silver + review + error-only occurrences) — an error-only case is
    # still processed, so aggregate reflects e.g. processed=1 / errors=1.
    processed = 0
    error_count = 0

    for result in results:
        if is_dataclass(result):
            r = asdict(result)
        else:
            r = dict(result)
        decisions = _normalize_decisions(r.get("decisions", []))
        case_id = str(r.get("case_id", "?"))
        case_attempted = bool(
            r.get("silver") or r.get("review") or r.get("errors")
        )
        if case_attempted:
            processed += 1
        for silver_item in r.get("silver", []):
            total_silver += 1
            silver_lines.append(
                render_silver_line(silver_item, decisions, meta.get(case_id))
            )
        for review_item in r.get("review", []):
            total_review += 1
            review_lines.append(
                render_review_line(review_item, decisions, meta.get(case_id))
            )
        for _err in r.get("errors", []):
            error_count += 1
            # short pipeline status only — never forward raw model responses
            error_lines.append(f"⚠️ {case_id}：eval pipeline error（保留 retry）")

    if review_lines:
        review_lines = [f"🧑⚖️ 待人工裁决 {OWNER_MENTION}"] + review_lines

    # send_evolve is based on any actual evolve delivery obligation —
    # error-only occurrences (partial / validation error / UNJUDGEABLE)
    # must still deliver their short summaries, not be swallowed by the
    # zero-noise gate (R2 review 5060076832 P0).
    send_evolve = bool(silver_lines or review_lines or error_lines or pending_review)

    aggregate = render_polymarket_aggregate(
        processed=processed,
        silver=total_silver,
        review=total_review,
        errors=error_count,
    )

    bundle = {
        "polymarket_aggregate": aggregate,
        "evolve_silver_lines": silver_lines,
        "evolve_review_lines": review_lines,
        "evolve_error_lines": error_lines,
        "send_evolve": send_evolve,
    }
    # Delivery-boundary contract: every string in the bundle passes the
    # clean assertion before the bundle is returned — enforced here, not
    # just documented.
    for line in (
        [bundle["polymarket_aggregate"]]
        + bundle["evolve_silver_lines"]
        + bundle["evolve_review_lines"]
        + bundle["evolve_error_lines"]
    ):
        assert_delivery_clean(line)
    return bundle
