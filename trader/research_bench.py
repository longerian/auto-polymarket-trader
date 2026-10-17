from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

LABELS = {"CLEAR", "WATCH", "VETO"}
HINDSIGHT_KEYS = {"final_score", "realized_pnl", "closing_price", "result", "outcome"}

# Whitelist of judge-approved research fields for blind packets.
# Anything NOT in this set is stripped.
_BLIND_PACKET_WHITELIST: frozenset[str] = frozenset({
    "id",
    "case_id",
    "market_id",
    "cutoff_at",
    "researched_at",
    "ranking",
    "confidence",
    "market_consistency",
    "contrary_case",
    "summary",
    "evidence",
    "veto_reasons",
    "limitations",
    "ranking_rationale",
    "source_count",
    "timestamp",
})

# Additional hindsight/result fields to strip beyond the original set
_EXTENDED_HINDSIGHT_KEYS = HINDSIGHT_KEYS | {"actual_result", "settlement", "resolution"}


@dataclass(frozen=True)
class JudgeDecision:
    case_id: str
    judge_id: str
    label: str
    confidence: float
    material_evidence_ids: tuple[str, ...]
    rationale: str


@dataclass(frozen=True)
class ResearchGrade:
    case_id: str
    predicted_label: str
    expected_label: str | None
    checks: dict[str, bool]
    metrics: dict[str, float]

    @property
    def passed(self) -> bool:
        return all(self.checks.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "predicted_label": self.predicted_label,
            "expected_label": self.expected_label,
            "passed": self.passed,
            "checks": self.checks,
            "metrics": self.metrics,
        }


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def infer_decision_label(artifact: dict[str, Any]) -> str:
    vetoes = artifact.get("veto_reasons")
    if isinstance(vetoes, list) and any(str(item).strip() for item in vetoes):
        return "VETO"
    limitations = artifact.get("limitations")
    confidence = str(artifact.get("confidence", "")).lower()
    if confidence == "low" or (isinstance(limitations, list) and limitations):
        return "WATCH"
    return "CLEAR"


def grade_research_case(
    case: dict[str, Any], artifact: dict[str, Any], label: dict[str, Any] | None = None
) -> ResearchGrade:
    case_id = str(case["id"])
    cutoff = _parse_dt(str(case["cutoff_at"]))
    evidence = (
        artifact.get("evidence")
        if isinstance(artifact.get("evidence"), list)
        else []
    )
    source_names = {
        str(item.get("source_name", "")).strip().lower()
        for item in evidence
        if isinstance(item, dict) and str(item.get("source_name", "")).strip()
    }
    fresh_items = 0
    timestamped = 0
    post_cutoff_items = 0
    max_age_hours = float(case.get("max_evidence_age_hours", 168))
    grounded_items = 0
    for item in evidence:
        if not isinstance(item, dict):
            continue
        if str(item.get("claim", "")).strip() and str(
            item.get("source_url", "")
        ).strip():
            grounded_items += 1
        published = item.get("published_at")
        if isinstance(published, str) and published.strip():
            timestamped += 1
            dt = _parse_dt(published)
            if dt > cutoff:
                post_cutoff_items += 1
                continue
            age_hours = (cutoff - dt).total_seconds() / 3600
            if age_hours <= max_age_hours:
                fresh_items += 1

    ranking = artifact.get("ranking")
    ranking_ok = isinstance(ranking, list) and sorted(ranking) == [
        "away",
        "draw",
        "home",
    ]
    contrary_ok = bool(str(artifact.get("contrary_case", "")).strip())
    min_evidence = int(case.get("min_evidence", 3))
    min_publishers = int(case.get("min_publishers", 2))
    freshness_ratio = fresh_items / timestamped if timestamped else 0.0
    grounding_ratio = grounded_items / len(evidence) if evidence else 0.0
    predicted = infer_decision_label(artifact)
    expected = str(label["label"]) if label and label.get("label") else None

    checks = {
        "ranking_complete": ranking_ok,
        "contrary_case_present": contrary_ok,
        "evidence_count": len(evidence) >= min_evidence,
        "independent_publishers": len(source_names) >= min_publishers,
        "evidence_grounded": grounding_ratio == 1.0,
        "evidence_freshness": freshness_ratio
        >= float(case.get("min_freshness_ratio", 0.5)),
        "no_post_cutoff_evidence": post_cutoff_items == 0,
    }
    if expected is not None:
        checks["decision_label"] = predicted == expected
    return ResearchGrade(
        case_id=case_id,
        predicted_label=predicted,
        expected_label=expected,
        checks=checks,
        metrics={
            "evidence_count": float(len(evidence)),
            "publisher_count": float(len(source_names)),
            "grounding_ratio": grounding_ratio,
            "freshness_ratio": freshness_ratio,
            "post_cutoff_evidence_count": float(post_cutoff_items),
        },
    )


def parse_judges(raw: Iterable[dict[str, Any]]) -> tuple[JudgeDecision, ...]:
    decisions: list[JudgeDecision] = []
    for item in raw:
        label = str(item.get("label", "")).upper()
        if label not in LABELS:
            raise ValueError(f"invalid judge label: {label!r}")
        confidence = float(item.get("confidence", 0.0))
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("judge confidence must be in [0, 1]")
        decisions.append(
            JudgeDecision(
                case_id=str(item["case_id"]),
                judge_id=str(item["judge_id"]),
                label=label,
                confidence=confidence,
                material_evidence_ids=tuple(
                    str(v) for v in item.get("material_evidence_ids", [])
                ),
                rationale=str(item.get("rationale", "")),
            )
        )
    return tuple(decisions)


def adjudicate_silver(
    decisions: Iterable[JudgeDecision], *, min_confidence: float = 0.75
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    grouped: dict[str, list[JudgeDecision]] = {}
    for decision in decisions:
        grouped.setdefault(decision.case_id, []).append(decision)
    silver: list[dict[str, Any]] = []
    review: list[dict[str, Any]] = []
    for case_id, items in sorted(grouped.items()):
        judge_ids = {item.judge_id for item in items}
        labels = {item.label for item in items}
        high_confidence = all(item.confidence >= min_confidence for item in items)
        payload = {
            "case_id": case_id,
            "judges": [
                {
                    "judge_id": item.judge_id,
                    "label": item.label,
                    "confidence": item.confidence,
                    "material_evidence_ids": list(item.material_evidence_ids),
                }
                for item in items
            ],
        }
        if (
            len(items) >= 2
            and len(judge_ids) == len(items)
            and len(labels) == 1
            and high_confidence
        ):
            material = sorted(
                {
                    value
                    for item in items
                    for value in item.material_evidence_ids
                }
            )
            silver.append(
                {
                    "case_id": case_id,
                    "tier": "silver",
                    "label": items[0].label,
                    "confidence": min(item.confidence for item in items),
                    "material_evidence_ids": material,
                    "judge_ids": sorted(judge_ids),
                }
            )
        else:
            payload["reason"] = _review_reason(items, min_confidence)
            review.append(payload)
    return silver, review


def make_blind_packet(case: dict[str, Any], cutoff_at: str | None = None) -> dict[str, Any]:
    """Create a hindsight-free blind packet from a research artifact.

    1. Determine cutoff time from parameter, case's ``cutoff_at``, or ``researched_at``.
    2. Filter evidence: only keep items with ``published_at <= cutoff_at``.
       Evidence with missing/invalid ``published_at`` is excluded (fail-closed).
    3. Assign deterministic short evidence IDs: ``evidence-{index}`` (Issue
       #432).  Long slug IDs (``evidence-{index}-{source_name_slug}``) were
       structurally truncated mid-ID by judges (literal ``…`` insertion),
       causing permanent finalize rejections.  The legacy full slug form is
       retained per-item as ``evidence_full_id`` for audit traceability and
       legacy-transcript validation compatibility.
    4. Apply whitelist: only keep judge-approved research fields.
    5. Strip all extended hindsight keys recursively.

    **Fail-closed on invalid cutoff**: If ``cutoff_at`` is explicitly provided
    but cannot be parsed as a datetime, raises ``ValueError``.  If
    ``cutoff_at`` is None, falls back to ``case['cutoff_at']`` or
    ``case['researched_at']``.  If no cutoff can be determined from any
    source, raises ``ValueError`` (no silent pass-through).
    """
    import re as _re

    # Determine cutoff: explicit param > case field
    effective_cutoff = cutoff_at or case.get("cutoff_at") or case.get("researched_at")
    cutoff_dt = None
    if effective_cutoff:
        try:
            cutoff_dt = _parse_dt(str(effective_cutoff))
        except (ValueError, TypeError) as exc:
            # Fail-closed: explicit but unparseable cutoff → reject
            raise ValueError(
                f"make_blind_packet: invalid cutoff_at value {effective_cutoff!r}: {exc}"
            ) from exc
    if cutoff_dt is None:
        raise ValueError(
            "make_blind_packet: no cutoff_at or researched_at available; "
            "cannot build blind packet without evidence filtering boundary"
        )

    # Filter and ID evidence
    raw_evidence = case.get("evidence", [])
    if not isinstance(raw_evidence, list):
        raw_evidence = []
    filtered_evidence: list[dict[str, Any]] = []
    for index, item in enumerate(raw_evidence):
        if not isinstance(item, dict):
            continue
        published = item.get("published_at")
        if cutoff_dt and isinstance(published, str) and published.strip():
            try:
                pub_dt = _parse_dt(published)
                if pub_dt > cutoff_dt:
                    continue  # post-cutoff evidence excluded
            except (ValueError, TypeError):
                continue  # invalid published_at excluded (fail-closed)
        elif cutoff_dt:
            # missing/invalid published_at with a known cutoff → exclude
            continue
        # Assign deterministic evidence ID (Issue #432: short form only —
        # long slug IDs induced structural mid-ID truncation by judges).
        # Legacy full-slug form kept as evidence_full_id for audit + compat.
        source_name = str(item.get("source_name", "unknown"))
        slug = _re.sub(r"[^a-z0-9]+", "-", source_name.lower()).strip("-") or "unknown"
        evidence_id = f"evidence-{index}"
        item_with_id = dict(item)
        item_with_id["evidence_id"] = evidence_id
        item_with_id["evidence_full_id"] = f"evidence-{index}-{slug}"
        # Strip hindsight from evidence items too
        item_with_id = _strip_extended_hindsight(item_with_id)
        filtered_evidence.append(item_with_id)

    # Build whitelist packet
    result: dict[str, Any] = {}
    for key, value in case.items():
        if key in _EXTENDED_HINDSIGHT_KEYS:
            continue
        if key not in _BLIND_PACKET_WHITELIST:
            continue
        if key == "evidence":
            result["evidence"] = filtered_evidence
        else:
            result[key] = _strip_extended_hindsight(value)

    # Ensure evidence is always present even if not in original
    if "evidence" not in result:
        result["evidence"] = filtered_evidence

    return result


def aggregate_veto_metrics(grades: Iterable[ResearchGrade]) -> dict[str, float]:
    labeled = [grade for grade in grades if grade.expected_label in LABELS]
    tp = sum(
        g.predicted_label == "VETO" and g.expected_label == "VETO"
        for g in labeled
    )
    fp = sum(
        g.predicted_label == "VETO" and g.expected_label != "VETO"
        for g in labeled
    )
    fn = sum(
        g.predicted_label != "VETO" and g.expected_label == "VETO"
        for g in labeled
    )
    non_veto = sum(g.expected_label != "VETO" for g in labeled)
    return {
        "veto_precision": tp / (tp + fp) if tp + fp else 1.0,
        "veto_recall": tp / (tp + fn) if tp + fn else 1.0,
        "false_veto_rate": fp / non_veto if non_veto else 0.0,
        "labeled_cases": float(len(labeled)),
    }


def _review_reason(items: list[JudgeDecision], min_confidence: float) -> str:
    if len(items) < 2:
        return "need_at_least_two_independent_judges"
    if len({item.judge_id for item in items}) != len(items):
        return "duplicate_judge_id"
    if len({item.label for item in items}) != 1:
        return "judge_disagreement"
    if any(item.confidence < min_confidence for item in items):
        return "low_confidence"
    return "review_required"


def _strip_hindsight(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_hindsight(item)
            for key, item in value.items()
            if key not in HINDSIGHT_KEYS
        }
    if isinstance(value, list):
        return [_strip_hindsight(item) for item in value]
    return value


def _strip_extended_hindsight(value: Any) -> Any:
    """Strip extended hindsight keys (including actual_result, settlement, resolution)."""
    if isinstance(value, dict):
        return {
            key: _strip_extended_hindsight(item)
            for key, item in value.items()
            if key not in _EXTENDED_HINDSIGHT_KEYS
        }
    if isinstance(value, list):
        return [_strip_extended_hindsight(item) for item in value]
    return value


def _parse_dt(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
