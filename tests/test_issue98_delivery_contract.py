"""Issue #98 — Dual-Judge delivery contract regressions.

Covers the triage acceptance list (comment 5466961874):

1. agreement fixture → one-line #evolve Silver summary, no raw dump, no @owner
2. disagreement fixture → #evolve human-review + review_reason/scores/evidence-id
   summary, no raw JSON
3. low-confidence / structural failure → human-review routing
4. zero-case fixture → no extra #evolve noise; #polymarket keeps aggregate line
5. routing contract test on the repo prompt (channel IDs, agreement vs
   human-review behavior, raw-payload prohibition)
6. manifest contract test (daily-review still announces to #polymarket;
   schedule/timeout/sessionTarget untouched; #evolve is side-channel only)
7. existing dual-judge validation/adjudication semantics untouched
   (spot-check thresholds/labels via research_bench)
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trader.dual_judge_delivery import (
    EVOLVE_CHANNEL_ID,
    POLYMARKET_CHANNEL_ID,
    assert_delivery_clean,
    render_polymarket_aggregate,
    render_review_line,
    render_silver_line,
    should_send_evolve_notification,
)
from trader.research_bench import LABELS, adjudicate_silver, parse_judges

REPO_ROOT = Path(__file__).resolve().parents[1]
PROMPT = REPO_ROOT / "openclaw" / "prompts" / "daily-review.md"
MANIFEST = REPO_ROOT / "openclaw" / "cron" / "cron-manifest.yaml"


def _judge(case_id, judge_id, label, confidence, ev=("e1",)):
    return {
        "case_id": case_id,
        "judge_id": judge_id,
        "label": label,
        "confidence": confidence,
        "material_evidence_ids": list(ev),
        "rationale": "SECRET rationale text that must never leak",
    }


# ---------------------------------------------------------------------------
# Fixtures 1-4: rendering behavior
# ---------------------------------------------------------------------------


def test_agreement_fixture_renders_single_silver_line_without_raw_dump():
    decisions = parse_judges(
        [
            _judge("m002", "judge-a", "CLEAR", 0.88),
            _judge("m002", "judge-b", "CLEAR", 0.91),
        ]
    )
    silver, review = adjudicate_silver(decisions)
    assert len(silver) == 1 and review == []
    line = render_silver_line(
        silver[0],
        {"match": "Team A vs Team B", "date": "2026-08-30"},
        judges=[
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.88},
            {"judge_id": "judge-b", "label": "CLEAR", "confidence": 0.91},
        ],
    )
    assert line.startswith("✅ m002 / Team A vs Team B (2026-08-30)")
    assert "judge-a:CLEAR 0.88" in line and "judge-b:CLEAR 0.91" in line
    assert "agreement / Silver / human-review=no" in line
    assert "@owner" not in line and "<@" not in line
    assert "SECRET rationale" not in line
    assert "material_evidence_ids" not in line
    assert_delivery_clean(line)


def test_disagreement_fixture_renders_human_review_line_with_reason():
    decisions = parse_judges(
        [
            _judge("m005", "judge-a", "CLEAR", 0.9),
            _judge("m005", "judge-b", "VETO", 0.8),
        ]
    )
    silver, review = adjudicate_silver(decisions)
    assert silver == [] and len(review) == 1
    line = render_review_line(
        review[0], {"match": "Team C vs Team D", "date": "2026-08-30"}
    )
    assert "m005" in line and "human-review" in line
    assert "judge-a:CLEAR 0.90" in line and "judge-b:VETO 0.80" in line
    assert "evidence:" in line  # evidence-id summary present (ids only)
    assert "SECRET rationale" not in line
    assert_delivery_clean(line)


def test_low_confidence_routes_to_human_review():
    decisions = parse_judges(
        [
            _judge("m006", "judge-a", "CLEAR", 0.5),
            _judge("m006", "judge-b", "CLEAR", 0.6),
        ]
    )
    silver, review = adjudicate_silver(decisions)
    assert silver == [] and len(review) == 1
    assert "confidence" in review[0]["reason"]


def test_structural_failure_cases_are_human_review_not_silver():
    # Structural gate lives in dual_judge.run_dual_judge_offline; verify the
    # delivery side renders any review-shaped item (structural_check_failed
    # uses the same review payload shape).
    item = {
        "case_id": "m007",
        "judges": [_judge("m007", "judge-a", "CLEAR", 0.9), _judge("m007", "judge-b", "CLEAR", 0.9)],
        "reason": "structural_check_failed",
    }
    line = render_review_line(item)
    assert "structural_check_failed" in line
    assert_delivery_clean(line)


def test_zero_case_fixture_is_silent_for_evolve():
    assert should_send_evolve_notification(0, pending_review=0) is False
    # aggregate line still allowed for #polymarket
    line = render_polymarket_aggregate(0, 0, 0, 0)
    assert "processed=0" in line and "#evolve" in line
    assert_delivery_clean(line)


def test_aggregate_line_shape_for_polymarket():
    line = render_polymarket_aggregate(4, 3, 1, 0)
    assert line == (
        "Dual-Judge：processed=4 / Silver=3 / human-review=1 / errors=0；"
        "详情已路由 #evolve"
    )
    assert_delivery_clean(line)


def test_raw_payload_guard_rejects_raw_json_and_rationale():
    with pytest.raises(ValueError):
        assert_delivery_clean('{"rationale": "..."}')
    with pytest.raises(ValueError):
        assert_delivery_clean("```json\n{}\n```")
    with pytest.raises(ValueError):
        assert_delivery_clean("{'material_evidence_ids': []}")


# ---------------------------------------------------------------------------
# Fixture 5: routing contract test on the repo prompt
# ---------------------------------------------------------------------------


def test_repo_prompt_contains_dual_channel_routing_contract():
    text = PROMPT.read_text(encoding="utf-8")
    assert POLYMARKET_CHANNEL_ID in text
    assert EVOLVE_CHANNEL_ID in text
    # raw-payload prohibition (delivery only from normalized fields)
    assert "任何 Discord delivery 都只能基于 validation/adjudication 后的 normalized fields 重新渲染" in text
    assert "不 @owner" in text
    # human-review keeps @owner via step 5c
    assert "<@1124593678384631829>" in text
    # zero-noise rule
    assert "零噪音规则" in text and "不向 #evolve 发送任何额外消息" in text


# ---------------------------------------------------------------------------
# Fixture 6: manifest contract test
# ---------------------------------------------------------------------------


def test_manifest_keeps_daily_review_contract_unchanged_but_documented():
    text = MANIFEST.read_text(encoding="utf-8")
    # announce target stays #polymarket
    assert POLYMARKET_CHANNEL_ID in text
    # evolve documented as explicit side-channel only
    assert EVOLVE_CHANNEL_ID in text
    assert "Channel contract（Issue #98）" in text
    # schedule / timeout / sessionTarget untouched
    assert '"0 21 * * *"' in text
    assert "timeoutSeconds: 1200" in text
    assert "sessionTarget: isolated" in text


# ---------------------------------------------------------------------------
# Fixture 7: dual-judge semantics untouched
# ---------------------------------------------------------------------------


def test_dual_judge_thresholds_and_labels_unchanged():
    # Silver min confidence stays 0.75; labels stay CLEAR/WATCH/VETO.
    assert LABELS == {"CLEAR", "WATCH", "VETO"}
    decisions = parse_judges(
        [
            _judge("m100", "judge-a", "CLEAR", 0.75),
            _judge("m100", "judge-b", "CLEAR", 0.75),
        ]
    )
    silver, review = adjudicate_silver(decisions)
    assert len(silver) == 1 and review == []
    decisions = parse_judges(
        [
            _judge("m101", "judge-a", "CLEAR", 0.74),
            _judge("m101", "judge-b", "CLEAR", 0.9),
        ]
    )
    silver, review = adjudicate_silver(decisions)
    assert silver == [] and len(review) == 1


def test_renderer_ignores_rationale_even_if_present_in_input():
    silver_like = {
        "case_id": "m009",
        "tier": "silver",
        "label": "CLEAR",
        "confidence": 0.8,
        "judge_ids": ["judge-a", "judge-b"],
        "rationale": "SHOULD NOT RENDER",
    }
    line = render_silver_line(silver_like)
    assert "SHOULD NOT RENDER" not in line
    assert_delivery_clean(line)
