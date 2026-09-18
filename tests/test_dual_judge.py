"""Tests for dual-judge deterministic helpers.

Covers: blind packet preparation, judge output validation, no-hindsight
constraints, independence enforcement, offline adjudication, persistence.

Model execution is NOT tested here — OpenClaw owns sub-agent orchestration.
Python provides deterministic validation and adjudication only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.dual_judge import (
    DualJudgeResult,
    JudgeOutput,
    JudgeValidationError,
    adjudicate,
    format_blind_packet_for_prompt,
    load_judge_template,
    persist_adjudication,
    persist_judge_results,
    prepare_blind_packet,
    run_dual_judge_offline,
    validate_blind_packet_md,
    validate_judge_output,
)


def _case():
    return {
        "id": "match-1-t2",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": [
            {
                "claim": "Home starter available",
                "source_url": "https://club.example/a",
                "source_name": "Club",
                "published_at": "2026-08-09T08:00:00Z",
            },
            {
                "claim": "Away suspension confirmed",
                "source_url": "https://league.example/b",
                "source_name": "League",
                "published_at": "2026-08-08T12:00:00Z",
            },
            {
                "claim": "Home team in good form",
                "source_url": "https://stats.example/form",
                "source_name": "Stats",
                "published_at": "2026-08-08T18:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": [],
        "final_score": "2-1",  # hindsight - must be stripped
    }


def _judge_output(
    case_id="match-1-t2",
    judge_id="judge-a",
    label="CLEAR",
    confidence=0.85,
    evidence_ids=None,
    rationale="Solid evidence",
):
    return {
        "case_id": case_id,
        "judge_id": judge_id,
        "label": label,
        "confidence": confidence,
        # Use evidence IDs that match the deterministic format
        # evidence-{index}-{source_name_slug}
        "material_evidence_ids": evidence_ids or ["evidence-0-club"],
        "rationale": rationale,
    }


# === Blind packet preparation ===


def test_prepare_blind_packet_strips_hindsight():
    """Blind packet must not contain hindsight fields."""
    case = _case()
    assert "final_score" in case
    blind = prepare_blind_packet(case)
    assert "final_score" not in blind
    assert blind["ranking"] == case["ranking"]  # non-hindsight preserved


# === Validation tests ===


def test_validate_valid_judge_output():
    output = validate_judge_output(_judge_output(), "match-1-t2", "judge-a")
    assert output.label == "CLEAR"
    assert output.confidence == 0.85
    assert output.judge_id == "judge-a"


def test_validate_rejects_invalid_label():
    raw = _judge_output(label="MAYBE")
    with pytest.raises(JudgeValidationError, match="invalid label"):
        validate_judge_output(raw, "match-1-t2", "judge-a")


def test_validate_rejects_out_of_range_confidence():
    raw = _judge_output(confidence=1.5)
    with pytest.raises(JudgeValidationError, match="confidence"):
        validate_judge_output(raw, "match-1-t2", "judge-a")


def test_validate_rejects_case_id_mismatch():
    raw = _judge_output(case_id="wrong-case")
    with pytest.raises(JudgeValidationError, match="case_id mismatch"):
        validate_judge_output(raw, "match-1-t2", "judge-a")


def test_validate_rejects_non_list_evidence_ids():
    raw = _judge_output()
    raw["material_evidence_ids"] = "not-a-list"
    with pytest.raises(JudgeValidationError, match="material_evidence_ids"):
        validate_judge_output(raw, "match-1-t2", "judge-a")


def test_validate_rejects_non_dict():
    with pytest.raises(JudgeValidationError, match="must be a JSON object"):
        validate_judge_output("not-a-dict", "match-1-t2", "judge-a")  # type: ignore


def test_validate_rejects_hindsight_leak():
    """Judge output must not contain hindsight fields."""
    raw = _judge_output()
    raw["final_score"] = "3-0"  # hindsight leak
    with pytest.raises(JudgeValidationError, match="hindsight"):
        validate_judge_output(raw, "match-1-t2", "judge-a")


# === Adjudication tests via offline mode ===


def test_dual_judge_agreement_becomes_silver():
    case = _case()
    result = run_dual_judge_offline(
        case,
        _judge_output(judge_id="judge-a", label="CLEAR", confidence=0.85),
        _judge_output(judge_id="judge-b", label="CLEAR", confidence=0.80),
    )
    assert result.all_succeeded
    assert len(result.silver) == 1
    assert result.silver[0]["label"] == "CLEAR"
    assert len(result.review) == 0


def test_dual_judge_disagreement_goes_to_review():
    case = _case()
    result = run_dual_judge_offline(
        case,
        _judge_output(judge_id="judge-a", label="VETO", confidence=0.9),
        _judge_output(judge_id="judge-b", label="CLEAR", confidence=0.9),
    )
    assert result.all_succeeded
    assert len(result.silver) == 0
    assert len(result.review) == 1
    assert result.review[0]["reason"] == "judge_disagreement"


def test_dual_judge_low_confidence_goes_to_review():
    case = _case()
    result = run_dual_judge_offline(
        case,
        _judge_output(judge_id="judge-a", label="WATCH", confidence=0.6),
        _judge_output(judge_id="judge-b", label="WATCH", confidence=0.6),
    )
    assert len(result.silver) == 0
    assert len(result.review) == 1
    assert "low_confidence" in result.review[0]["reason"]


def test_dual_judge_malformed_output_records_error():
    case = _case()
    bad_output = {"case_id": "match-1-t2", "judge_id": "judge-a"}  # missing fields
    result = run_dual_judge_offline(
        case,
        bad_output,
        _judge_output(judge_id="judge-b"),
    )
    assert not result.all_succeeded
    assert len(result.errors) == 1
    assert "judge-a" in result.errors[0]


def test_dual_judge_both_malformed_all_errors():
    case = _case()
    result = run_dual_judge_offline(
        case,
        {"invalid": True},
        {"also_invalid": True},
    )
    assert not result.all_succeeded
    assert len(result.errors) == 2
    assert len(result.decisions) == 0


def test_dual_judge_external_id_binding_overrides_model():
    """External judge_id parameters override model-returned judge_id.
    The model cannot self-assign a judge_id."""
    case = _case()
    # Both outputs claim judge_id="same-id" in their JSON
    result = run_dual_judge_offline(
        case,
        _judge_output(judge_id="same-id", label="CLEAR", confidence=0.9),
        _judge_output(judge_id="same-id", label="CLEAR", confidence=0.9),
    )
    # External binding (judge-a, judge-b) overrides model output
    assert result.all_succeeded
    actual_ids = {d.judge_id for d in result.decisions}
    assert actual_ids == {"judge-a", "judge-b"}


def test_dual_judge_same_external_id_fails():
    """Two outputs with the same external judge_id must fail independence."""
    case = _case()
    result = run_dual_judge_offline(
        case,
        _judge_output(label="CLEAR", confidence=0.9),
        _judge_output(label="CLEAR", confidence=0.9),
        judge_a_id="same-external",
        judge_b_id="same-external",
    )
    assert not result.all_succeeded
    assert any("distinct IDs" in e or "independence" in e for e in result.errors)


# === No-hindsight constraint ===


def test_judge_output_with_ungrounded_evidence_id_rejected():
    """Judge output referencing unknown evidence IDs must be rejected."""
    case = _case()
    bad_output = _judge_output(evidence_ids=["nonexistent-evidence-id"])
    result = run_dual_judge_offline(case, bad_output, _judge_output(judge_id="judge-b"))
    assert not result.all_succeeded
    assert any("unknown IDs" in e for e in result.errors)


def test_judge_output_does_not_contain_hindsight_fields():
    case = _case()
    result = run_dual_judge_offline(
        case,
        _judge_output(judge_id="judge-a"),
        _judge_output(judge_id="judge-b"),
    )
    for decision in result.decisions:
        raw = decision.raw_response
        assert "final_score" not in raw
        assert "realized_pnl" not in raw
        assert "closing_price" not in raw


# === Persistence ===


def test_persist_judge_results(tmp_path: Path):
    decisions = (
        JudgeOutput(
            case_id="case-persist-1",
            judge_id="judge-a",
            label="CLEAR",
            confidence=0.9,
            material_evidence_ids=("ev-1",),
            rationale="Good",
            raw_response='{"case_id":"case-persist-1"}',
        ),
        JudgeOutput(
            case_id="case-persist-1",
            judge_id="judge-b",
            label="CLEAR",
            confidence=0.85,
            material_evidence_ids=("ev-1",),
            rationale="Good",
            raw_response='{"case_id":"case-persist-1"}',
        ),
    )
    result = DualJudgeResult(
        case_id="case-persist-1",
        decisions=decisions,
        silver=[{"case_id": "case-persist-1", "label": "CLEAR"}],
        review=[],
        errors=(),
    )
    out_dir = tmp_path / "judges"
    provenance = {
        "judge-a": {"session_key": "s-a", "run_id": "r-a", "model": "m-a"},
        "judge-b": {"session_key": "s-b", "run_id": "r-b", "model": "m-b"},
    }
    paths = persist_judge_results("case-persist-1", result, out_dir, provenance=provenance)
    assert len(paths) == 2
    for path in paths:
        assert path.exists()


def test_persist_adjudication(tmp_path: Path):
    decisions = (
        JudgeOutput(
            case_id="case-adj-1",
            judge_id="judge-a",
            label="CLEAR",
            confidence=0.9,
            material_evidence_ids=(),
            rationale="OK",
            raw_response='{"case_id":"case-adj-1"}',
        ),
        JudgeOutput(
            case_id="case-adj-1",
            judge_id="judge-b",
            label="CLEAR",
            confidence=0.85,
            material_evidence_ids=(),
            rationale="OK",
            raw_response='{"case_id":"case-adj-1"}',
        ),
    )
    result = DualJudgeResult(
        case_id="case-adj-1",
        decisions=decisions,
        silver=[{"case_id": "case-adj-1", "label": "CLEAR"}],
        review=[{"case_id": "case-adj-1", "reason": "disagreement"}],
        errors=(),
    )
    silver_path, review_path = persist_adjudication(
        "case-adj-1", result, tmp_path
    )
    assert silver_path is not None and silver_path.exists()
    assert review_path is not None and review_path.exists()
    silver_data = json.loads(silver_path.read_text())
    assert silver_data[0]["label"] == "CLEAR"


def test_persist_adjudication_empty_lists(tmp_path: Path):
    result = DualJudgeResult(
        case_id="case-empty",
        decisions=(),
        silver=[],
        review=[],
        errors=("NO_DATA",),
    )
    silver_path, review_path = persist_adjudication(
        "case-empty", result, tmp_path
    )
    assert silver_path is None
    assert review_path is None


# === Template / prompt formatting ===


def test_load_judge_template():
    template = load_judge_template()
    assert "System Prompt" in template or "CLEAR" in template


def test_format_blind_packet_for_prompt_strips_hindsight():
    case = _case()
    formatted = format_blind_packet_for_prompt(
        case, "2026-08-09T12:00:00Z", "judge-a"
    )
    assert "final_score" not in formatted
    assert "2-1" not in formatted
    assert "match-1-t2" in formatted
    assert "judge-a" in formatted


def test_format_blind_packet_for_prompt_includes_evidence():
    case = _case()
    formatted = format_blind_packet_for_prompt(
        case, "2026-08-09T12:00:00Z", "judge-a"
    )
    assert "Home starter available" in formatted
    assert "Club" in formatted


# === Production artifact end-to-end ===


def test_production_research_artifact_dual_judge():
    """End-to-end offline adjudication on a production-shaped artifact.

    Uses canonical ResearchBench structural thresholds (3 evidence,
    2 publishers, 0.5 freshness).  The test artifact has 3 evidence
    items from 2 distinct publishers.
    """
    production_artifact = {
        "id": "daily-20260810T005207Z-m007-t24",
        "cutoff_at": "2026-08-10T08:34:00Z",
        "market_id": "3226771",
        "researched_at": "2026-08-10T08:34:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "Red Star home advantage",
                "source_url": "https://sportsmole.example/preview",
                "source_name": "Sports Mole",
                "published_at": "2026-08-10T00:00:00Z",
            },
            {
                "claim": "Beer Sheva away struggles",
                "source_url": "https://uefa.example/preview",
                "source_name": "UEFA",
                "published_at": "2026-08-09T20:00:00Z",
            },
            {
                "claim": "Red Star unbeaten at home",
                "source_url": "https://fotmob.example/stats",
                "source_name": "Fotmob",
                "published_at": "2026-08-09T18:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": ["First leg 0-1 behind"],
        "contrary_case": "Beer Sheva can defend counter-attack",
        "summary": "Red Star strong at home.",
    }

    result = run_dual_judge_offline(
        production_artifact,
        _judge_output(
            case_id="daily-20260810T005207Z-m007-t24",
            judge_id="judge-a",
            label="CLEAR",
            confidence=0.85,
            evidence_ids=["evidence-0-sports-mole"],
        ),
        _judge_output(
            case_id="daily-20260810T005207Z-m007-t24",
            judge_id="judge-b",
            label="CLEAR",
            confidence=0.80,
            evidence_ids=["evidence-0-sports-mole"],
        ),
    )
    assert result.all_succeeded
    assert len(result.silver) == 1
    assert result.silver[0]["label"] == "CLEAR"


# ---------------------------------------------------------------------------
# Blind packet structural integrity gate (2026-09-12 #evolve spam incident)
# ---------------------------------------------------------------------------

class TestValidateBlindPacketMd:
    def _valid_packet(self):
        return format_blind_packet_for_prompt(_case(), "2026-09-01T00:00:00Z", "judge-a")

    def test_valid_packet_passes(self):
        md = self._valid_packet()
        # resolve the case id the packet actually carries
        from trader.dual_judge import prepare_blind_packet
        case_id = prepare_blind_packet(_case(), cutoff_at="2026-09-01T00:00:00Z")["id"]
        validate_blind_packet_md(
            md, case_id=case_id, judge_id="judge-a", cutoff_at="2026-09-01T00:00:00Z"
        )

    def test_multi_document_concatenation_rejected(self):
        md = self._valid_packet()
        from trader.dual_judge import prepare_blind_packet
        case_id = prepare_blind_packet(_case(), cutoff_at="2026-09-01T00:00:00Z")["id"]
        corrupted = md + "\n" + md  # two versions spliced (43.0 vs 50.0 family)
        with pytest.raises(ValueError, match="MULTI_OR_MISSING_PACKET_HEADER"):
            validate_blind_packet_md(
                corrupted, case_id=case_id, judge_id="judge-a",
                cutoff_at="2026-09-01T00:00:00Z",
            )

    def test_unbalanced_fences_rejected(self):
        md = self._valid_packet()
        from trader.dual_judge import prepare_blind_packet
        case_id = prepare_blind_packet(_case(), cutoff_at="2026-09-01T00:00:00Z")["id"]
        truncated = md[: md.rfind("```")]  # cut inside the JSON block
        with pytest.raises(ValueError, match="UNBALANCED_CODE_FENCES"):
            validate_blind_packet_md(
                truncated, case_id=case_id, judge_id="judge-a",
                cutoff_at="2026-09-01T00:00:00Z",
            )

    def test_cutoff_value_mismatch_rejected(self):
        md = self._valid_packet()
        from trader.dual_judge import prepare_blind_packet
        case_id = prepare_blind_packet(_case(), cutoff_at="2026-09-01T00:00:00Z")["id"]
        with pytest.raises(ValueError, match="FIELD_VALUE_MISMATCH"):
            validate_blind_packet_md(
                md, case_id=case_id, judge_id="judge-a",
                cutoff_at="2026-09-08T16:30:00Z",
            )


def test_prepare_packet_integrity_failure_excludes_case_from_ready(monkeypatch):
    """2026-09-12 #evolve incident regression (review P0+P2): a case whose
    judge-b packet fails integrity validation must land in unjudgeable ONLY
    — never in ready_cases, never with a half-populated spawn list."""
    import scripts.prepare_dual_judge as prep_mod
    from scripts.prepare_dual_judge import build_judge_task_plan
    from trader.dual_judge import validate_blind_packet_md as real_validate

    cutoff = "2026-08-09T12:00:00Z"
    entry = dict(_case())
    entry.update({
        "status": "PENDING",
        "case_id": "match-1-t2",
        "cutoff_at": cutoff,
        "template_version": "1",
        "case_hash": "sha256:deadbeef",
    })

    def fake_discover(*args, **kwargs):
        return [entry]

    def flaky_validate(blind_md, *, case_id, judge_id, cutoff_at):
        if judge_id == "judge-b":
            raise ValueError(
                "UNJUDGEABLE_PACKET_INTEGRITY: MULTI_OR_MISSING_PACKET_HEADER"
            )
        return real_validate(
            blind_md, case_id=case_id, judge_id=judge_id, cutoff_at=cutoff_at
        )

    monkeypatch.setattr(prep_mod, "discover_pending_judge_cases", fake_discover)
    monkeypatch.setattr(prep_mod, "validate_blind_packet_md", flaky_validate)

    plan, _private = build_judge_task_plan(
        None,
        Path("/nonexistent-bench"),
        completion_state_path=Path("/nonexistent-state.json"),
    )

    # Mutual exclusivity: unjudgeable ONLY.
    assert plan["counts"]["ready"] == 0
    assert plan["counts"]["unjudgeable"] == 1
    ready_ids = [c["case_id"] for c in plan["cases"]]
    assert "match-1-t2" not in ready_ids
    unj = plan["unjudgeable"][0]
    assert unj["case_id"] == "match-1-t2"
    assert unj["reason"].startswith("UNJUDGEABLE_PACKET_INTEGRITY")
    # No half-spawn leak: every ready case must carry the COMPLETE judge
    # pair (a half-populated spawn list must never survive to the plan).
    for c in plan["cases"]:
        assert sorted(sp["judge_id"] for sp in c["spawn"]) == ["judge-a", "judge-b"]
    assert plan["counts"]["ready"] + plan["counts"]["unjudgeable"] == 1
    # Determinism guard: reason embeds the specific structural cause.
    assert "MULTI_OR_MISSING_PACKET_HEADER" in unj["reason"]


def test_prepare_cli_stdout_summary_contract(monkeypatch, tmp_path, capsys):
    """Review P3 pin (PR #257 / #255): the prepare CLI's stdout must contain
    a ``SUMMARY: ready=<N> unjudgeable=<N>`` line — the LLM orchestrator's
    spawn-count self-check parses this exact format to derive the expected
    number of judge sessions. If this contract ever changes, this test goes
    red so the self-check prompt is updated in lockstep."""
    import scripts.prepare_dual_judge as prep_mod

    cutoff = "2026-08-09T12:00:00Z"
    entry = dict(_case())
    entry.update({
        "status": "PENDING",
        "case_id": "match-1-t2",
        "cutoff_at": cutoff,
        "template_version": "1",
        "case_hash": "sha256:deadbeef",
    })

    def fake_discover(*args, **kwargs):
        return [entry]

    monkeypatch.setattr(prep_mod, "discover_pending_judge_cases", fake_discover)

    db = tmp_path / "trader.db"
    db.write_text("")
    import trader.dbpaths as dbpaths_mod
    monkeypatch.setattr(dbpaths_mod, "resolve_db_path", lambda p=None: db)

    bench = tmp_path / "bench"
    plan_path = tmp_path / "plan.json"

    import sys
    monkeypatch.setattr(
        sys, "argv",
        [
            "prepare_dual_judge.py",
            "--db", str(db),
            "--bench-root", str(bench),
            "--plan", str(plan_path),
            "--bootstrap-state",
        ],
    )
    rc = prep_mod.main()

    assert rc == 0, "CLI must succeed on a valid READY case"
    out = capsys.readouterr().out
    # Contract pin: exact machine-parseable summary line the orchestrator
    # self-check depends on (see orchestrator prompt / SPAWN-COUNT-MISMATCH).
    import re
    m = re.search(r"^SUMMARY: ready=(\d+) unjudgeable=(\d+)$", out, re.MULTILINE)
    assert m is not None, f"stdout missing 'SUMMARY: ready=' contract line: {out!r}"
    assert m.group(1) == "1", f"expected ready=1 for one valid case, got {m.group(1)}"
    assert m.group(2) == "0"
    assert plan_path.exists()
