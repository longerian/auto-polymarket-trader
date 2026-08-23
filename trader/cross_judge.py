"""Phase 5 (issue #77): Cross-model Judge / Optimization — identity layer.

This module does NOT replace ``trader.dual_judge``'s deterministic
authority (blind packet, validation, adjudication, Silver/human review).
It adds exactly what Phase 5 requires:

- judge execution provenance (requested vs effective model, fallback
  observability) with secret rejection;
- **effective-model** cross-model independence: two judges only count
  as cross-model evidence when their EFFECTIVE models differ (a
  requested-K3 judge that native-fell-back to GLM is a GLM judge);
- judge spawn envelopes binding the same blind-packet identity/content
  hash for both judges of a case;
- bounded-concurrency config (explicit, deterministic, never
  model-decided);
- non-authoritative phase bench summary for Optimization (evidence
  only — never mutates routing/config).

Judge is an eval/quality layer. It never enters trading authority.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trader.dual_judge import (
    DualJudgeResult,
    JudgeOutput,
    adjudicate,
    get_judge_template_version,
    prepare_blind_packet,
    validate_judge_output,
)

#: Effective-model identity rule (Phase 5 §4): the K3 specialist profile
#: is kimi/k3 primary with zai/glm-5.2 native fallback. Never use legacy
#: strings like "k3-256k".
K3_REQUESTED_MODEL = "kimi/k3"
GLM_EFFECTIVE_MODEL = "zai/glm-5.2"

_SECRET_PATTERN = re.compile(r"(api[_-]?key|secret|token|password|auth)", re.I)
_SECRET_VALUE_PATTERN = re.compile(r"(sk-[A-Za-z0-9]{8,}|Bearer\s+\S+)")


class CrossJudgeError(ValueError):
    """Deterministic failure of cross-model judge identity/provenance."""


# ---------------------------------------------------------------------------
# Provenance (§5) — external model identity binding, secret-free
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class JudgeProvenance:
    """One judge execution's non-sensitive metadata (Phase 5 §5).

    Model identity is bound EXTERNALLY by the orchestrator (requested
    + effective + fallback fields); the model's self-reported identity
    has no authority.
    """

    case_id: str
    judge_id: str
    session_id: str
    requested_model: str
    effective_model: str
    fallback_used: bool = False
    fallback_layer: str = "none"
    fallback_reason: str | None = None
    template_version: str = field(
        default_factory=get_judge_template_version
    )
    validation_result: str = "valid"
    label: str | None = None
    confidence: float | None = None
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_seconds: float | None = None

    def __post_init__(self) -> None:
        for name, value in self.__dict__.items():
            if isinstance(value, str) and (
                _SECRET_PATTERN.search(name) or _SECRET_VALUE_PATTERN.search(value)
            ):
                raise CrossJudgeError(
                    f"provenance field {name!r} contains secret-like content "
                    "(rejected, fail closed)"
                )

    @property
    def model_bucket(self) -> str:
        """Effective-model bucket for metrics: requested-K3-fell-back-to-
        GLM counts as GLM, never pollutes K3 quality metrics."""
        return self.effective_model


# ---------------------------------------------------------------------------
# Effective-model cross-model independence (§4)
# ---------------------------------------------------------------------------

def cross_model_independent(
    provenance_a: JudgeProvenance, provenance_b: JudgeProvenance
) -> bool:
    """Contract: independence is judged by EFFECTIVE models, not
    requested models (Phase 5 §4)."""
    return provenance_a.effective_model != provenance_b.effective_model


@dataclass(frozen=True)
class CrossJudgeOutcome:
    """Adjudication result with cross-model independence enforced."""

    case_id: str
    silver: list[dict[str, Any]]
    review: list[dict[str, Any]]
    errors: tuple[str, ...]
    cross_model_independent: bool
    effective_models: tuple[str, str]

    @property
    def all_succeeded(self) -> bool:
        return (
            len(self.errors) == 0
            and len(self.silver) > 0
            and self.cross_model_independent
        )


def adjudicate_cross_model(
    case: dict[str, Any],
    judge_a_output: dict[str, Any],
    judge_b_output: dict[str, Any],
    provenance_a: JudgeProvenance,
    provenance_b: JudgeProvenance,
    *,
    min_confidence: float = 0.75,
    cutoff_at: str | None = None,
    valid_evidence_ids: frozenset[str] | None = None,
) -> CrossJudgeOutcome:
    """Validate + cross-model-check + adjudicate two judge outputs.

    Flow (deterministic, reuses dual_judge authority):
    1. external identity: judge ids differ; provenance case binding;
    2. validate both outputs via existing ``validate_judge_output``
       (label/confidence/evidence grounding/hindsight-key checks);
    3. effective-model independence: same effective models → the pair is
       NOT cross-model evidence → NO SILVER, review with
       ``insufficient-independent-judges`` (requested-K3-fell-back is a
       GLM judge and cannot masquerade as K3);
    4. independent pair → existing ``adjudicate()`` Silver/review policy
       (agreement + confidence >= 0.75); disagreements/low-confidence
       stay in human review.
    """
    if provenance_a.judge_id == provenance_b.judge_id:
        raise CrossJudgeError("judges must have distinct external IDs")
    case_id = case.get("id") or case.get("case_id", "unknown")
    for provenance in (provenance_a, provenance_b):
        if provenance.case_id != case_id:
            raise CrossJudgeError(
                f"provenance case binding broken for {provenance.judge_id}"
            )

    effective_cutoff = cutoff_at or case.get("cutoff_at") or case.get("researched_at")
    blind = prepare_blind_packet(case, cutoff_at=effective_cutoff) if effective_cutoff else case
    packet_evidence_ids = frozenset(
        evidence.get("id")
        for evidence in blind.get("evidence", [])
        if isinstance(evidence, dict) and evidence.get("id")
    )
    if valid_evidence_ids is not None:
        packet_evidence_ids = valid_evidence_ids

    errors: list[str] = []
    outputs: list[JudgeOutput] = []
    for provenance, raw in (
        (provenance_a, judge_a_output),
        (provenance_b, judge_b_output),
    ):
        try:
            outputs.append(
                validate_judge_output(
                    raw, case_id, provenance.judge_id,
                    valid_evidence_ids=packet_evidence_ids or None,
                )
            )
        except Exception as exc:
            errors.append(f"judge {provenance.judge_id}: {exc}")

    independent = cross_model_independent(provenance_a, provenance_b)
    effective_models = (
        provenance_a.effective_model,
        provenance_b.effective_model,
    )

    if errors:
        return CrossJudgeOutcome(
            case_id=case_id, silver=[], review=[{
                "case_id": case_id,
                "reason": "invalid_judge_output",
                "errors": list(errors),
            }],
            errors=tuple(errors),
            cross_model_independent=independent,
            effective_models=effective_models,
        )

    if not independent:
        return CrossJudgeOutcome(
            case_id=case_id, silver=[], review=[{
                "case_id": case_id,
                "reason": "insufficient-independent-judges",
                "effective_models": list(effective_models),
                "note": (
                    "requested K3 but effective GLM fallback does not count "
                    "as cross-model evidence (Phase 5 §4)"
                ),
            }],
            errors=(),
            cross_model_independent=False,
            effective_models=effective_models,
        )

    silver, review = adjudicate(
        outputs[0], outputs[1], min_confidence=min_confidence
    )
    return CrossJudgeOutcome(
        case_id=case_id, silver=silver, review=review, errors=(),
        cross_model_independent=True, effective_models=effective_models,
    )


# ---------------------------------------------------------------------------
# Judge envelopes (§3): same blind-packet identity for both judges
# ---------------------------------------------------------------------------

def blind_packet_identity(case: dict[str, Any], cutoff_at: str | None = None) -> tuple[dict[str, Any], str]:
    """Canonical blind packet + its content hash (shared by both judges)."""
    effective_cutoff = cutoff_at or case.get("cutoff_at") or case.get("researched_at")
    packet = prepare_blind_packet(case, cutoff_at=effective_cutoff)
    canonical = json.dumps(packet, sort_keys=True, ensure_ascii=False, default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return packet, f"bp-{digest[:16]}"


def render_judge_envelope(
    case: dict[str, Any],
    *,
    judge_id: str,
    requested_model: str,
    cutoff_at: str | None = None,
) -> dict[str, Any]:
    """Spawn envelope for one isolated judge (Phase 5 §3).

    Both judges of the same case receive the SAME packet content hash —
    the orchestrator must bind outputs against this identity. The
    envelope never contains the parent transcript, final score, realized
    PnL, closing prices, post-cutoff evidence, or the other judge's
    output.
    """
    packet, packet_hash = blind_packet_identity(case, cutoff_at=cutoff_at)
    return {
        "judge_id": judge_id,
        "requested_model": requested_model,
        "packet_hash": packet_hash,
        "packet": packet,
        "output_contract": {
            "case_id": packet.get("case_id") or case.get("id") or case.get("case_id"),
            "label": "CLEAR|WATCH|VETO",
            "confidence": "float in [0,1]",
            "material_evidence_ids": "subset of packet evidence ids",
            "rationale": "string",
        },
        "forbidden": [
            "final_score/realized_pnl/closing_price/post-cutoff fields",
            "the other judge's output",
            "self-assigned judge_id (bound externally)",
            "any api key or secret",
        ],
    }


# ---------------------------------------------------------------------------
# Bounded concurrency (§8): explicit deterministic config only
# ---------------------------------------------------------------------------

def validate_run_plan(
    *, enabled: bool, case_count: int,
    max_concurrent_cases: int, judge_timeout_seconds: int,
    overall_run_budget_seconds: int,
) -> tuple[bool, str]:
    """Deterministic pre-run plan check (no dynamic optimizer, §8).

    Worst-case wall time = ceil(cases / concurrency) * judge timeout
    (judges of one case may run in parallel). Failing the budget means
    the run does not start at all.
    """
    if not enabled:
        return False, "cross_model_judge disabled (default-off)"
    if max_concurrent_cases < 1 or judge_timeout_seconds < 1:
        raise CrossJudgeError("concurrency/timeout must be positive")
    if case_count < 1:
        return False, "no cases to judge"
    waves = math.ceil(case_count / max_concurrent_cases)
    worst_case = waves * judge_timeout_seconds
    if worst_case > overall_run_budget_seconds:
        return (
            False,
            f"run plan exceeds budget: worst-case {worst_case}s > "
            f"{overall_run_budget_seconds}s — reduce cases/concurrency or "
            "raise budget",
        )
    return True, f"plan ok (worst-case {worst_case}s)"


# ---------------------------------------------------------------------------
# Phase bench summary (§9): evidence only, never authoritative
# ---------------------------------------------------------------------------

def summarize_phase_bench(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Non-authoritative phase/model bench summary (Phase 5 §9).

    ``results`` items carry provenance + outcome fields (case_id,
    effective_model, fallback_used, valid (bool), label, confidence,
    elapsed_seconds, outcome). Produces evidence for KEEP_K3 /
    GLM_SUFFICIENT / NEED_MORE_DATA recommendations — never mutates
    routing or config.
    """
    total = len(results)
    if total == 0:
        return {"sample_count": 0, "recommendation": "NEED_MORE_DATA"}

    valid = [r for r in results if r.get("valid")]
    fallback = [r for r in results if r.get("fallback_used")]
    k3_effective = [r for r in valid if str(r.get("effective_model", "")).startswith("kimi/")]

    # agreement: both judges same label (pair fields label_a/label_b)
    pairs = [r for r in valid if r.get("label_a") and r.get("label_b")]
    agreements = [r for r in pairs if r["label_a"] == r["label_b"]]

    labels: dict[str, int] = {}
    for r in valid:
        for key in ("label_a", "label_b"):
            label = r.get(key)
            if label:
                labels[label] = labels.get(label, 0) + 1

    latencies = sorted(
        r["elapsed_seconds"] for r in valid
        if isinstance(r.get("elapsed_seconds"), (int, float))
    )

    def pct(p: float) -> float | None:
        if not latencies:
            return None
        idx = min(len(latencies) - 1, max(0, int(round(p * (len(latencies) - 1)))))
        return latencies[idx]

    k3_valid_rate = (len(k3_effective) / total) if total else 0.0
    if k3_valid_rate >= 0.8 and len(k3_effective) >= 10:
        recommendation = "KEEP_K3"
    elif k3_valid_rate <= 0.2 and len(fallback) >= 10:
        recommendation = "GLM_SUFFICIENT"
    else:
        recommendation = "NEED_MORE_DATA"

    return {
        "sample_count": total,
        "valid_artifact_rate": round(len(valid) / total, 4),
        "judge_agreement_rate": (
            round(len(agreements) / len(pairs), 4) if pairs else None
        ),
        "label_distribution": labels,
        "fallback_rate": round(len(fallback) / total, 4),
        "latency_p50_seconds": pct(0.50),
        "latency_p95_seconds": pct(0.95),
        "effective_model_usage": {
            model: sum(
                1 for r in valid if r.get("effective_model") == model
            )
            for model in sorted({str(r.get("effective_model")) for r in valid})
        },
        "recommendation": recommendation,
        "authoritative": False,
    }
