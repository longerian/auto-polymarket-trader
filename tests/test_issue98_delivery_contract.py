"""Issue #98 — Dual-Judge delivery contract regressions.

Covers the triage acceptance list (comment 5466961874) plus R1 review
5060065988 fixes:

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
R1-P0: production-path structural failure carries both real judge scores;
renderer joins real validated decisions; never synthesizes min-confidence
R1-P1: composer is the delivery boundary (clean assertion on all outputs);
guard rejects raw single-line judge JSON and #98 original-incident keys
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trader.dual_judge import run_dual_judge_offline
from trader.dual_judge_delivery import (
    EVOLVE_CHANNEL_ID,
    OWNER_MENTION,
    POLYMARKET_CHANNEL_ID,
    assert_delivery_clean,
    compose_delivery,
    render_polymarket_aggregate,
    render_review_line,
    render_silver_line,
    should_send_evolve_notification,
)
from trader.research_bench import LABELS, adjudicate_silver, parse_judges

REPO_ROOT = Path(__file__).resolve().parents[1]
PROMPT = REPO_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"  # issue #142 P0-A: dual-judge delivery contract lives in the sidecar prompt (Run 1)
RUN2_PROMPT = REPO_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"  # issue #226 方案 B（#240）：投递契约主体迁移到 Run 2
MANIFEST = REPO_ROOT / "openclaw" / "cron" / "cron-manifest.yaml"

SECRET = "SECRET rationale text that must never leak"


def _judge(case_id, judge_id, label, confidence, ev=("e1",)):
    return {
        "case_id": case_id,
        "judge_id": judge_id,
        "label": label,
        "confidence": confidence,
        "material_evidence_ids": list(ev),
        "rationale": SECRET,
    }


def _prod_case(evidence_count: int = 1, publishers: int = 1):
    """Real production-shaped case for run_dual_judge_offline.

    ``evidence_count``/``publishers`` below ResearchBench thresholds
    (3/2) → structural check fails; enough to pass (3 items, 2 publishers)
    → structural pass.
    """
    sources = ["Club", "League", "Stats"]
    evidence = [
        {
            "claim": f"claim {i}",
            "source_url": f"https://src.example/{i}",
            "source_name": sources[i % publishers],
            "published_at": "2026-08-09T08:00:00Z",
        }
        for i in range(evidence_count)
    ]
    return {
        "id": "m002",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": evidence,
        "veto_reasons": [],
        "limitations": [],
        "final_score": "2-1",  # hindsight — must be stripped
    }


def _judge_output(label="CLEAR", confidence=0.9):
    # Validated against blind packet evidence IDs — need real evidence IDs,
    # so build via run path below instead. Here only for label/conf template.
    return {"label": label, "confidence": confidence}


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
        decisions,
        {"match": "Team A vs Team B", "date": "2026-08-30"},
    )
    assert line.startswith("✅ m002 / Team A vs Team B (2026-08-30)")
    assert "judge-a:CLEAR 0.88" in line and "judge-b:CLEAR 0.91" in line
    assert "agreement / Silver / human-review=no" in line
    assert "@owner" not in line and "<@" not in line
    assert SECRET not in line
    assert_delivery_clean(line)


def test_silver_renderer_outputs_each_judges_real_confidence():
    # R1-P0: distinct confidences must render distinctly — never the
    # silver min duplicated onto both judges.
    decisions = parse_judges(
        [
            _judge("m009", "judge-a", "CLEAR", 0.88),
            _judge("m009", "judge-b", "CLEAR", 0.91),
        ]
    )
    silver, _ = adjudicate_silver(decisions)
    line = render_silver_line(silver[0], decisions)
    assert "0.88" in line and "0.91" in line
    assert line.count("0.88") == 1 and line.count("0.91") == 1


def test_silver_renderer_fails_closed_without_decisions():
    decisions = parse_judges(
        [
            _judge("m010", "judge-a", "CLEAR", 0.9),
            _judge("m010", "judge-b", "CLEAR", 0.8),
        ]
    )
    silver, _ = adjudicate_silver(decisions)
    with pytest.raises(LookupError):
        render_silver_line(silver[0], decisions=[decisions[0]])  # judge-b missing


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
        review[0],
        decisions,
        {"match": "Team C vs Team D", "date": "2026-08-30"},
    )
    assert "m005" in line and "human-review" in line
    assert "judge-a:CLEAR 0.90" in line and "judge-b:VETO 0.80" in line
    assert "evidence:" in line
    assert SECRET not in line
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


def test_zero_case_fixture_is_silent_for_evolve():
    assert should_send_evolve_notification(0, pending_review=0) is False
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


# ---------------------------------------------------------------------------
# R1-P0: production-path structural failure regression
# ---------------------------------------------------------------------------


def _run_offline(case, judge_specs):
    outputs = []
    for label, confidence in judge_specs:
        outputs.append({"label": label, "confidence": confidence})
    # evidence ids unknown until blind packet — use run_dual_judge_offline
    # with empty material ids (validated against valid ids by grounding)
    return None


def test_production_structural_failure_carries_real_judge_scores():
    # Real run_dual_judge_offline: both judges agree CLEAR high-confidence
    # but the case fails structural checks (1 evidence / 1 publisher) →
    # Silver diverted to review without a `judges` field.
    case = _prod_case(evidence_count=1, publishers=1)
    # derive valid evidence ids via prepare_blind_packet
    from trader.dual_judge import prepare_blind_packet

    blind = prepare_blind_packet(case)
    ev_ids = [e["evidence_id"] for e in blind["evidence"]]
    out_a = {
        "case_id": "m002",
        "label": "CLEAR",
        "confidence": 0.88,
        "material_evidence_ids": ev_ids,
        "rationale": SECRET,
    }
    out_b = {
        "case_id": "m002",
        "label": "CLEAR",
        "confidence": 0.91,
        "material_evidence_ids": ev_ids,
        "rationale": SECRET,
    }
    result = run_dual_judge_offline(case, out_a, out_b)
    assert result.errors == ()
    assert result.silver == []
    assert len(result.review) == 1
    item = result.review[0]
    # production structural-gate shape: judge_ids, NO judges field
    assert "judges" not in item
    assert item["review_reason"] == "structural_check_failed"

    # Render via the production delivery composer
    bundle = compose_delivery(
        [result], case_meta={"m002": {"match": "Team E vs Team F", "date": "2026-08-30"}}
    )
    review_lines = bundle["evolve_review_lines"]
    assert review_lines, "structural failure must notify #evolve"
    header, line = review_lines[0], review_lines[1]
    assert OWNER_MENTION in header and "待人工裁决" in header
    assert "structural_check_failed" in line
    assert "m002" in line and "Team E vs Team F" in line
    # both real judge scores present (NOT synthesized min confidence)
    assert "judge-a:CLEAR 0.88" in line
    assert "judge-b:CLEAR 0.91" in line
    assert not line.count("0.88") > 1 or "0.91" in line
    assert "evidence:" in line
    assert SECRET not in line
    for ln in review_lines:
        assert_delivery_clean(ln)
    assert bundle["polymarket_aggregate"] == (
        "Dual-Judge：processed=1 / Silver=0 / human-review=1 / errors=0；详情已路由 #evolve"
    )


def test_production_agreement_silver_via_composer():
    case = _prod_case(evidence_count=3, publishers=2)
    from trader.dual_judge import prepare_blind_packet

    blind = prepare_blind_packet(case)
    ev_ids = [e["evidence_id"] for e in blind["evidence"]]
    out_a = {
        "case_id": "m002",
        "label": "CLEAR",
        "confidence": 0.88,
        "material_evidence_ids": ev_ids,
        "rationale": SECRET,
    }
    out_b = {
        "case_id": "m002",
        "label": "CLEAR",
        "confidence": 0.91,
        "material_evidence_ids": ev_ids,
        "rationale": SECRET,
    }
    result = run_dual_judge_offline(case, out_a, out_b)
    assert len(result.silver) == 1 and result.review == []
    bundle = compose_delivery([result])
    assert bundle["evolve_silver_lines"] == [
        "✅ m002 — judge-a:CLEAR 0.88 | judge-b:CLEAR 0.91 → agreement / Silver / human-review=no"
    ]
    assert OWNER_MENTION not in "".join(bundle["evolve_silver_lines"])
    assert bundle["evolve_review_lines"] == []
    assert bundle["send_evolve"] is True
    assert bundle["polymarket_aggregate"].startswith("Dual-Judge：processed=1 / Silver=1")


def test_composer_zero_noise_and_aggregate_still_available():
    bundle = compose_delivery([], pending_review=0)
    # truly nothing to report (0 case + 0 error + no pending review) stays silent
    assert bundle["send_evolve"] is False
    bundle_pending = compose_delivery([], pending_review=1)
    assert bundle_pending["send_evolve"] is True
    assert bundle["evolve_silver_lines"] == []
    assert bundle["evolve_review_lines"] == []
    assert "processed=0" in bundle["polymarket_aggregate"]


def test_composer_error_lines_are_short_pipeline_status():
    case = _prod_case(evidence_count=1, publishers=1)
    from trader.dual_judge import run_dual_judge_offline as run

    # UNJUDGEABLE path: zero retained evidence after cutoff filtering
    empty_case = dict(case)
    empty_case["evidence"] = [
        {"claim": "x", "source_url": "u", "source_name": "S",
         "published_at": "2026-08-09T11:59:59Z"}
    ]
    empty_case["cutoff_at"] = "2026-08-01T00:00:00Z"  # everything post-cutoff
    result = run(empty_case, {"label": "CLEAR", "confidence": 0.9}, {})
    assert result.errors
    bundle = compose_delivery([result])
    assert bundle["evolve_error_lines"] == [
        "⚠️ m002：eval pipeline error（保留 retry）"
    ]
    assert SECRET not in "".join(bundle["evolve_error_lines"])
    # R2-P0: error-only occurrence must still deliver its #evolve summary —
    # the zero-noise gate must not swallow partial/validation/UNJUDGEABLE.
    assert bundle["send_evolve"] is True
    # aggregate counts the attempted case in `processed`
    assert bundle["polymarket_aggregate"] == (
        "Dual-Judge：processed=1 / Silver=0 / human-review=0 / errors=1；详情已路由 #evolve"
    )
    # error lines carry no raw model response (short pipeline status only)
    for line in bundle["evolve_error_lines"]:
        assert_delivery_clean(line)
    assert "UNJUDGEABLE" not in "".join(bundle["evolve_error_lines"])


# ---------------------------------------------------------------------------
# R1-P1: guard rejects raw JSON payloads
# ---------------------------------------------------------------------------


def test_raw_payload_guard_rejects_raw_judge_json_and_incident_keys():
    with pytest.raises(ValueError):
        assert_delivery_clean('{"rationale": "..."}')
    with pytest.raises(ValueError):
        assert_delivery_clean("```json\n{}\n```")
    # raw single-line judge JSON (#98 original incident shape)
    with pytest.raises(ValueError):
        assert_delivery_clean('{"case_id":"m002","label":"CLEAR","confidence":0.91}')
    # original-incident keys
    for raw in ('"research_items"', '"judge_verdicts"', '"scores"'):
        with pytest.raises(ValueError):
            assert_delivery_clean(f"prefix {raw} suffix")
    with pytest.raises(ValueError):
        assert_delivery_clean("{'material_evidence_ids': []}")


def test_guard_allows_normal_rendered_lines():
    assert_delivery_clean("✅ m002 / A vs B (2026-08-30) — judge-a:CLEAR 0.88 | judge-b:CLEAR 0.91 → agreement / Silver / human-review=no")
    assert_delivery_clean("Dual-Judge：processed=4 / Silver=3 / human-review=1 / errors=0；详情已路由 #evolve")


def test_renderer_never_includes_rationale_even_if_in_input():
    decisions = parse_judges(
        [
            _judge("m011", "judge-a", "CLEAR", 0.9),
            _judge("m011", "judge-b", "CLEAR", 0.9),
        ]
    )
    silver, _ = adjudicate_silver(decisions)
    line = render_silver_line(silver[0], decisions)
    assert SECRET not in line
    assert_delivery_clean(line)


# ---------------------------------------------------------------------------
# Fixture 5: routing contract test on the repo prompt
# ---------------------------------------------------------------------------


def test_repo_prompt_contains_dual_channel_routing_contract():
    """Issue #226 方案 B（#240 双 cron 拆分）后的双通道路由契约：
    - judge/silver/review/error 等内容投递 → 只发 #evolve，且只能基于
      validation/adjudication 后的 normalized fields（Run 2 prompt）
    - #polymarket（1535132427918385212）不再是 judge 内容投递目标，
      只作为 ops 告警路由存在于 cron manifest
    - 投递边界 = finalize bundle（composer 渲染）+ gate_delivery.py 代码级闸门
    """
    run1 = "".join(PROMPT.read_text(encoding="utf-8").split())
    run2 = "".join(RUN2_PROMPT.read_text(encoding="utf-8").split())

    # 双通道：内容投递只进 #evolve（两个 run 都只认 evolve）
    assert EVOLVE_CHANNEL_ID in run1
    assert EVOLVE_CHANNEL_ID in run2
    assert POLYMARKET_CHANNEL_ID not in run1  # judge 内容绝不投 #polymarket
    assert POLYMARKET_CHANNEL_ID not in run2

    # Delivery contract（Run 2 承接）：只基于 normalized fields 重渲染
    assert "任何Discorddelivery都只能基于validation/adjudication后的normalizedfields" in run2
    assert "不@owner" in run2
    assert "<@1124593678384631829>" in run2
    assert "零噪音规则" in run2

    # 代码级投递边界：finalize bundle + gate 闸门取代直接 compose 调用
    assert "finalize_dual_judge.py" in run2
    assert "gate_delivery.py" in run2
    assert "delivery-manifest.json" in run2

    # #polymarket 通道仍存在，但只承担 ops 告警路由（manifest 侧）
    manifest = "".join(MANIFEST.read_text(encoding="utf-8").split())
    assert POLYMARKET_CHANNEL_ID in manifest
    assert EVOLVE_CHANNEL_ID in manifest


# ---------------------------------------------------------------------------
# Fixture 6: manifest contract test
# ---------------------------------------------------------------------------


def test_manifest_keeps_daily_review_contract_unchanged_but_documented():
    text = MANIFEST.read_text(encoding="utf-8")
    assert POLYMARKET_CHANNEL_ID in text
    assert EVOLVE_CHANNEL_ID in text
    assert "Channel contract（Issue #98）" in text
    assert '"0 21 * * *"' in text
    assert "timeoutSeconds: 1200" in text
    assert "sessionTarget: isolated" in text


# ---------------------------------------------------------------------------
# Fixture 7: dual-judge semantics untouched
# ---------------------------------------------------------------------------


def test_dual_judge_thresholds_and_labels_unchanged():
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
