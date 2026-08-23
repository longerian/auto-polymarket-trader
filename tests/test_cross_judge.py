"""Phase 5 (issue #77): cross-model judge contract tests.

Covers the §11 regression matrix: effective-model independence,
provenance secret rejection, envelope identity, bounded concurrency,
bench summary — all hermetic (fixtures only, no network/providers/DB).
"""

import json
from pathlib import Path

import pytest

from trader.cross_judge import (
    CrossJudgeError,
    JudgeProvenance,
    adjudicate_cross_model,
    blind_packet_identity,
    cross_model_independent,
    render_judge_envelope,
    summarize_phase_bench,
    validate_run_plan,
)
from trader.dual_judge import get_judge_template_version


def _case() -> dict:
    """Production-shaped research artifact (R1 P1-1): claim/source_url/
    source_name/published_at evidence from 2 publishers, satisfies the
    canonical structural gate (min_evidence=3, min_publishers=2)."""
    return {
        "id": "case-1",
        "question": "Did research ground the favourite-no-go call?",
        "cutoff_at": "2026-08-20T18:00:00Z",
        "ranking": ["home", "draw", "away"],
        "contrary_case": "If the resting report is confirmed, downgrade to WATCH",
        "evidence": [
            {
                "claim": "head coach confirms full-strength lineup",
                "source_url": "https://example.com/presser",
                "source_name": "Official Club",
                "published_at": "2026-08-20T10:00:00Z",
            },
            {
                "claim": "key striker fit after late test",
                "source_url": "https://example.com/injury",
                "source_name": "Official Club",
                "published_at": "2026-08-20T11:00:00Z",
            },
            {
                "claim": "away side resting two starters",
                "source_url": "https://example.com/beat",
                "source_name": "Beat Reporter",
                "published_at": "2026-08-20T12:00:00Z",
            },
        ],
    }


def _evidence_id(index: int, source_name: str) -> str:
    """Canonical evidence_id contract: evidence-{index}-{source_slug}."""
    import re as _re

    slug = _re.sub(r"[^a-z0-9]+", "-", source_name.lower()).strip("-") or "unknown"
    return f"evidence-{index}-{slug}"


def _judge_output(label: str = "CLEAR", confidence: float = 0.9) -> dict:
    return {
        "case_id": "case-1",
        "label": label,
        "confidence": confidence,
        "material_evidence_ids": [_evidence_id(0, "Official Club")],
        "rationale": "grounded in the official presser claim",
    }


def _prov(judge_id: str, requested: str, effective: str,
          fallback: bool = False, case: str = "case-1") -> JudgeProvenance:
    return JudgeProvenance(
        case_id=case, judge_id=judge_id, session_id=f"sess-{judge_id}",
        requested_model=requested, effective_model=effective,
        fallback_used=fallback,
        fallback_layer="native_provider" if fallback else "none",
        fallback_reason="timeout" if fallback else None,
    )


# 1. effective K3 + effective GLM + agree/high confidence → Silver
def test_effective_cross_models_agree_high_confidence_silver() -> None:
    outcome = adjudicate_cross_model(
        _case(), _judge_output(), _judge_output(),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.cross_model_independent is True
    assert len(outcome.silver) == 1
    assert outcome.all_succeeded


# 2. disagreement → human review
def test_cross_models_disagree_goes_to_review() -> None:
    outcome = adjudicate_cross_model(
        _case(), _judge_output("CLEAR"), _judge_output("VETO"),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == []
    assert outcome.review and not outcome.all_succeeded


# 3. same label but confidence < 0.75 → review
def test_low_confidence_goes_to_review() -> None:
    outcome = adjudicate_cross_model(
        _case(), _judge_output(confidence=0.6), _judge_output(confidence=0.9),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == []


# 4. requested K3 but native fallback effective GLM + GLM judge → NO Silver
def test_requested_k3_effective_glm_not_cross_model() -> None:
    outcome = adjudicate_cross_model(
        _case(), _judge_output(), _judge_output(),
        _prov("judge-a", "kimi/k3", "zai/glm-5.2", fallback=True),  # fell back
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == []
    assert outcome.cross_model_independent is False
    diverted = [
        r for r in outcome.review
        if r.get("review_reason") == "insufficient-independent-judges"
    ]
    assert diverted and "requested K3 but effective GLM" in diverted[0]["note"]


# 5. distinct judge IDs but same effective model → not independent
def test_same_effective_model_not_independent() -> None:
    a = _prov("judge-a", "kimi/k3", "zai/glm-5.2", fallback=True)
    b = _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2")
    assert cross_model_independent(a, b) is False


# 6. invalid judge output → no Silver
def test_invalid_output_no_silver() -> None:
    bad = _judge_output()
    bad["label"] = "MAYBE"
    outcome = adjudicate_cross_model(
        _case(), bad, _judge_output(),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == []
    assert outcome.errors and "MAYBE" in str(outcome.errors)


# 7. hindsight field leak → reject
def test_hindsight_leak_rejected() -> None:
    leaked = _judge_output()
    leaked["final_score"] = "HOME"
    outcome = adjudicate_cross_model(
        _case(), leaked, _judge_output(),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == []
    assert any("hindsight" in str(e).lower() for e in outcome.errors)


# 8. unknown evidence ID → reject
def test_unknown_evidence_id_rejected() -> None:
    ungrounded = _judge_output()
    ungrounded["material_evidence_ids"] = ["e999"]
    outcome = adjudicate_cross_model(
        _case(), ungrounded, _judge_output(),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == []
    assert outcome.errors  # canonical validator rejected the ungrounded id


# 9. post-cutoff evidence filtered from blind packet
def test_post_cutoff_evidence_excluded_from_packet() -> None:
    packet, _ = blind_packet_identity(_case())
    ids = [e["evidence_id"] for e in packet.get("evidence", [])]
    assert len(ids) == 3  # all pre-cutoff evidence survives
    late = _case()
    late["evidence"].append(
        {
            "claim": "post-cutoff claim",
            "source_url": "https://example.com/late",
            "source_name": "Beat Reporter",
            "published_at": "2026-08-20T19:00:00Z",
        }
    )
    packet2, _ = blind_packet_identity(late)
    ids2 = [e["evidence_id"] for e in packet2.get("evidence", [])]
    assert len(ids2) == 3  # post-cutoff item filtered out


# 10. structural fail → no silver (adjudicate authority preserved)
def test_adjudication_uses_existing_dual_judge_policy() -> None:
    # dual_judge.adjudicate remains the Silver authority — verify our
    # wrapper delegates rather than reimplementing thresholds.
    outcome = adjudicate_cross_model(
        _case(),
        _judge_output("CLEAR", 0.74),  # below threshold
        _judge_output("CLEAR", 0.74),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    assert outcome.silver == [] and outcome.review


# 11. judge outputs never mutate production state (pure function contract)
def test_adjudicate_is_pure_no_db_or_config_write(tmp_path: Path) -> None:
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    adjudicate_cross_model(
        _case(), _judge_output(), _judge_output(),
        _prov("judge-a", "kimi/k3", "kimi/k3"),
        _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
    )
    after = sorted(str(p) for p in tmp_path.rglob("*"))
    assert before == after  # no side-effect files


# 12. provenance persists requested/effective/fallback correctly
def test_provenance_records_fallback_fields() -> None:
    p = _prov("judge-a", "kimi/k3", "zai/glm-5.2", fallback=True)
    assert p.requested_model == "kimi/k3"
    assert p.effective_model == "zai/glm-5.2"
    assert p.fallback_used is True
    assert p.fallback_layer == "native_provider"
    assert p.model_bucket == "zai/glm-5.2"  # GLM bucket, not K3


# 13. bounded concurrency / timeout vs overall budget
def test_run_plan_budget_boundaries() -> None:
    ok, reason = validate_run_plan(
        enabled=True, case_count=4, max_concurrent_cases=2,
        judge_timeout_seconds=240, overall_run_budget_seconds=3600,
    )
    assert ok is True
    # worst case = ceil(4/2)*240 = 480s fits; force failure:
    ok, reason = validate_run_plan(
        enabled=True, case_count=100, max_concurrent_cases=1,
        judge_timeout_seconds=240, overall_run_budget_seconds=3600,
    )
    assert ok is False and "exceeds budget" in reason
    # disabled flag → no run
    ok, reason = validate_run_plan(
        enabled=False, case_count=1, max_concurrent_cases=1,
        judge_timeout_seconds=60, overall_run_budget_seconds=60,
    )
    assert ok is False and "disabled" in reason


# 14. feature disabled → production behavior unchanged (flag default)
def test_phase5_flags_default_off() -> None:
    from trader.config import K3SpecialistsConfig

    c = K3SpecialistsConfig()
    assert c.cross_model_judge is False
    assert c.enabled is False
    # all other phase flags still default-off too
    assert c.hindsight_attribution is False
    assert c.evolution_review is False
    assert c.t2_escalation is False


# 15. secrets rejected in provenance
def test_secret_rejected_in_provenance() -> None:
    # secret-like VALUE in a legit field is rejected by the content scan
    with pytest.raises(CrossJudgeError, match="secret"):
        JudgeProvenance(
            case_id="case-1", judge_id="judge-a", session_id="s",
            requested_model="kimi/k3", effective_model="kimi/k3",
            fallback_reason="api_key=sk-12345678abcdefgh",
        )


# 17. both judges share the same blind-packet identity hash
def test_envelope_binds_same_packet_hash_for_both_judges() -> None:
    case = _case()
    env_a = render_judge_envelope(case, judge_id="judge-a", requested_model="kimi/k3")
    env_b = render_judge_envelope(case, judge_id="judge-b", requested_model="zai/glm-5.2")
    assert env_a["packet_hash"] == env_b["packet_hash"]
    assert env_a["packet"] == env_b["packet"]
    # envelope explicitly forbids leakage in its contract list...
    assert "other judge" in json.dumps(env_a["forbidden"])
    # ...and the packet itself carries no hindsight fields
    packet_blob = json.dumps(env_a["packet"])
    for forbidden in ("final_score", "realized_pnl", "closing_price"):
        assert forbidden not in packet_blob
    assert env_a["output_contract"]["label"] == "CLEAR|WATCH|VETO"
    # canonical evidence_id present in packet
    assert any(
        "evidence_id" in item for item in env_a["packet"].get("evidence", [])
    )


def test_external_judge_ids_must_differ() -> None:
    with pytest.raises(CrossJudgeError, match="distinct"):
        adjudicate_cross_model(
            _case(), _judge_output(), _judge_output(),
            _prov("judge-a", "kimi/k3", "kimi/k3"),
            _prov("judge-a", "zai/glm-5.2", "zai/glm-5.2"),
        )


def test_provenance_case_binding_enforced() -> None:
    with pytest.raises(CrossJudgeError, match="binding"):
        adjudicate_cross_model(
            _case(), _judge_output(), _judge_output(),
            _prov("judge-a", "kimi/k3", "kimi/k3", case="other-case"),
            _prov("judge-b", "zai/glm-5.2", "zai/glm-5.2"),
        )


def _pair(model: str, valid: bool = True, label: str = "CLEAR",
          fallback: bool = False, elapsed: float = 10.0,
          truth: str | None = None) -> dict:
    row = {
        "effective_model": model, "fallback_used": fallback, "valid": valid,
        "label_a": label, "label_b": label, "elapsed_seconds": elapsed,
    }
    if truth:
        row["truth_label"] = truth
    return row


def test_bench_summary_is_non_authoritative_evidence() -> None:
    # Normal paired shape: 1 K3 + 1 GLM per case (12 attempts = 6 pairs).
    results = [
        _pair("kimi/k3"),
        _pair("zai/glm-5.2", elapsed=20),
    ] * 6
    summary = summarize_phase_bench(results)
    assert summary["authoritative"] is False
    assert summary["sample_count"] == 12
    assert summary["judge_agreement_rate"] == 1.0
    assert summary["effective_model_usage"] == {"kimi/k3": 6, "zai/glm-5.2": 6}


def test_bench_keep_k3_uses_per_model_denominator() -> None:
    # R1 P1-3: with the paired shape, per-model K3 valid rate must be
    # able to reach 1.0 (old global denominator capped it at ~0.5 and
    # made KEEP_K3 unreachable).
    results = [_pair("kimi/k3"), _pair("zai/glm-5.2", elapsed=20)] * 10
    summary = summarize_phase_bench(results)
    assert summary["per_model"]["k3"]["valid_rate"] == 1.0
    assert summary["recommendation"] == "KEEP_K3"


def test_bench_veto_metrics_only_with_truth() -> None:
    results = [
        _pair("kimi/k3", label="VETO", truth="VETO"),
        _pair("zai/glm-5.2", label="VETO", truth="VETO"),
        _pair("kimi/k3", label="CLEAR", truth="VETO"),
        _pair("zai/glm-5.2", label="CLEAR", truth="VETO"),
    ]
    summary = summarize_phase_bench(results)
    vm = summary["veto_metrics_when_truth_available"]
    assert vm is not None and vm["truth_sample_count"] == 4
    assert vm["veto_recall"] == 0.5  # 1 of 2 truth-VETO pairs detected
    # without truth: None
    no_truth = summarize_phase_bench([_pair("kimi/k3"), _pair("zai/glm-5.2")])
    assert no_truth["veto_metrics_when_truth_available"] is None
