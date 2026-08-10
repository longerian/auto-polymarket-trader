"""Tests for dual-judge API execution path.

Covers: API config loading, fail-closed behavior, API call mocking,
result persistence, and auto-detection mode.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from trader.dual_judge import (
    APIJudgeConfig,
    DualJudgeResult,
    JudgeOutput,
    JudgeValidationError,
    _judge_models_configured,
    persist_judge_results,
    run_dual_judge_auto,
    run_dual_judge_via_api,
    validate_judge_output,
)


def _case():
    return {
        "id": "match-api-1",
        "cutoff_at": "2026-08-10T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has key injuries.",
        "evidence": [
            {
                "claim": "Home team in form",
                "source_url": "https://example.com/a",
                "source_name": "Sports Daily",
                "published_at": "2026-08-10T08:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": [],
    }


def _mock_openai_response(label="CLEAR", confidence=0.85):
    """Create a mock OpenAI response object."""
    mock_resp = MagicMock()
    mock_resp.id = "chatcmpl-test-123"
    mock_resp.choices = [MagicMock()]
    mock_resp.choices[0].message.content = json.dumps({
        "case_id": "match-api-1",
        "judge_id": "test",
        "label": label,
        "confidence": confidence,
        "material_evidence_ids": ["evidence-1"],
        "rationale": "Test rationale",
    })
    return mock_resp


# === Config detection ===


def test_judge_models_not_configured_when_no_env(monkeypatch):
    """_judge_models_configured returns False when no API keys in env."""
    monkeypatch.delenv("JUDGE_MODEL_A_API_KEY", raising=False)
    monkeypatch.delenv("JUDGE_MODEL_B_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert not _judge_models_configured()


def test_judge_models_configured_with_openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert _judge_models_configured()


def test_judge_models_configured_with_judge_a_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("JUDGE_MODEL_A_API_KEY", "sk-judge-a")
    assert _judge_models_configured()


# === Auto-detect fail-closed ===


def test_run_dual_judge_auto_fails_closed_without_config(monkeypatch):
    """When no API keys configured, auto mode fails closed — no placeholder."""
    monkeypatch.delenv("JUDGE_MODEL_A_API_KEY", raising=False)
    monkeypatch.delenv("JUDGE_MODEL_B_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    result = run_dual_judge_auto(_case(), "2026-08-10T12:00:00Z")
    assert len(result.decisions) == 0
    assert len(result.silver) == 0
    assert "JUDGE_MODELS_NOT_CONFIGURED" in result.errors


# === API config loading ===


def test_load_api_judge_config_requires_model(monkeypatch):
    monkeypatch.delenv("JUDGE_MODEL_X", raising=False)
    monkeypatch.setenv("JUDGE_MODEL_X_API_KEY", "sk-test")
    from trader.dual_judge import _load_api_judge_config
    with pytest.raises(JudgeValidationError, match="not configured"):
        _load_api_judge_config("X")


def test_load_api_judge_config_requires_api_key(monkeypatch):
    monkeypatch.setenv("JUDGE_MODEL_X", "gpt-4o")
    monkeypatch.delenv("JUDGE_MODEL_X_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from trader.dual_judge import _load_api_judge_config
    with pytest.raises(JudgeValidationError, match="No API key"):
        _load_api_judge_config("X")


def test_load_api_judge_config_success(monkeypatch):
    monkeypatch.setenv("JUDGE_MODEL_X", "gpt-4o")
    monkeypatch.setenv("JUDGE_MODEL_X_API_KEY", "sk-test")
    monkeypatch.setenv("JUDGE_MODEL_X_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("JUDGE_MODEL_X_TEMPERATURE", "0.3")
    from trader.dual_judge import _load_api_judge_config
    config = _load_api_judge_config("X")
    assert config.model == "gpt-4o"
    assert config.api_key == "sk-test"
    assert config.base_url == "https://api.example.com/v1"
    assert config.temperature == 0.3
    assert config.judge_id == "judge-x"


# === API execution with mocked OpenAI ===


def test_run_dual_judge_via_api_success(monkeypatch):
    """Two judges agree via mocked API calls → Silver."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    call_count = [0]

    def mock_create(**kwargs):
        call_count[0] += 1
        resp = MagicMock()
        resp.id = f"chatcmpl-test-{call_count[0]}"
        resp.choices = [MagicMock()]
        resp.choices[0].message.content = json.dumps({
            "case_id": "match-api-1",
            "judge_id": f"judge-{ 'a' if call_count[0] == 1 else 'b' }",
            "label": "CLEAR",
            "confidence": 0.88,
            "material_evidence_ids": ["evidence-1"],
            "rationale": f"Judge {call_count[0]} rationale",
        })
        return resp

    config_a = APIJudgeConfig(
        judge_id="judge-a",
        model="gpt-4o",
        api_key="sk-test",
        base_url="",
        system_prompt="Test",
        user_template="Case ID: {case_id}\nCutoff: {cutoff_at}\n\n{blind_artifact_json}\n\n{evidence_items}\n\nJudge: {judge_id}",
        temperature=0.2,
    )
    config_b = APIJudgeConfig(
        judge_id="judge-b",
        model="claude-3.5-sonnet",
        api_key="sk-test",
        base_url="",
        system_prompt="Test",
        user_template="Case ID: {case_id}\nCutoff: {cutoff_at}\n\n{blind_artifact_json}\n\n{evidence_items}\n\nJudge: {judge_id}",
        temperature=0.2,
    )

    with patch("openai.OpenAI") as mock_openai_class:
        mock_client = MagicMock()
        mock_client.chat.completions.create = mock_create
        mock_openai_class.return_value = mock_client

        result = run_dual_judge_via_api(
            _case(),
            "2026-08-10T12:00:00Z",
            config_a=config_a,
            config_b=config_b,
        )

    assert result.all_succeeded
    assert len(result.decisions) == 2
    assert len(result.silver) == 1
    assert result.silver[0]["label"] == "CLEAR"
    assert call_count[0] == 2  # two independent calls

    # Check provider metadata in raw_response
    for decision in result.decisions:
        raw = json.loads(decision.raw_response)
        assert "_provider" in raw
        assert "_api_response_id" in raw
        assert "_session_id" in raw


def test_run_dual_judge_via_api_disagreement(monkeypatch):
    """Judges disagree → human review."""
    call_count = [0]

    def mock_create(**kwargs):
        call_count[0] += 1
        label = "CLEAR" if call_count[0] == 1 else "VETO"
        resp = MagicMock()
        resp.id = f"chatcmpl-disagree-{call_count[0]}"
        resp.choices = [MagicMock()]
        resp.choices[0].message.content = json.dumps({
            "case_id": "match-api-1",
            "judge_id": f"judge-{ 'a' if call_count[0] == 1 else 'b' }",
            "label": label,
            "confidence": 0.9,
            "material_evidence_ids": [],
            "rationale": f"Judge {call_count[0]} says {label}",
        })
        return resp

    config_a = APIJudgeConfig(
        judge_id="judge-a", model="m1", api_key="sk", base_url="",
        system_prompt="", user_template="{case_id}{cutoff_at}{blind_artifact_json}{evidence_items}{judge_id}",
        temperature=0.2,
    )
    config_b = APIJudgeConfig(
        judge_id="judge-b", model="m2", api_key="sk", base_url="",
        system_prompt="", user_template="{case_id}{cutoff_at}{blind_artifact_json}{evidence_items}{judge_id}",
        temperature=0.2,
    )

    with patch("openai.OpenAI") as mock_openai_class:
        mock_client = MagicMock()
        mock_client.chat.completions.create = mock_create
        mock_openai_class.return_value = mock_client

        result = run_dual_judge_via_api(
            _case(), "2026-08-10T12:00:00Z", config_a=config_a, config_b=config_b
        )

    assert result.all_succeeded
    assert len(result.silver) == 0
    assert len(result.review) == 1
    assert result.review[0]["reason"] == "judge_disagreement"


def test_run_dual_judge_via_api_one_fails(monkeypatch):
    """If one judge API call fails, fail-closed (no Silver)."""

    def mock_create(**kwargs):
        resp = MagicMock()
        resp.id = "ok-1"
        resp.choices = [MagicMock()]
        resp.choices[0].message.content = json.dumps({
            "case_id": "match-api-1",
            "judge_id": "judge-a",
            "label": "CLEAR",
            "confidence": 0.9,
            "material_evidence_ids": [],
            "rationale": "OK",
        })
        return resp

    config_a = APIJudgeConfig(
        judge_id="judge-a", model="m1", api_key="sk", base_url="",
        system_prompt="", user_template="{case_id}{cutoff_at}{blind_artifact_json}{evidence_items}{judge_id}",
        temperature=0.2,
    )
    # Second judge uses a bad base_url to trigger failure
    config_b = APIJudgeConfig(
        judge_id="judge-b", model="m2", api_key="sk-bad",
        base_url="http://nonexistent.invalid",
        system_prompt="", user_template="{case_id}{cutoff_at}{blind_artifact_json}{evidence_items}{judge_id}",
        temperature=0.2,
    )

    call_idx = [0]
    original_create = mock_create

    def selective_create(**kwargs):
        call_idx[0] += 1
        if call_idx[0] == 2:
            raise ConnectionError("API unreachable")
        return original_create(**kwargs)

    with patch("openai.OpenAI") as mock_openai_class:
        mock_client = MagicMock()
        mock_client.chat.completions.create = selective_create
        mock_openai_class.return_value = mock_client

        result = run_dual_judge_via_api(
            _case(), "2026-08-10T12:00:00Z", config_a=config_a, config_b=config_b
        )

    # Fail-closed: one succeeded but no Silver produced
    assert not result.all_succeeded
    assert len(result.silver) == 0
    assert len(result.errors) == 1
    assert "judge-b" in result.errors[0]


# === Persistence ===


def test_persist_judge_results(tmp_path: Path):
    """Judge results are persisted to disk."""
    decisions = (
        JudgeOutput(
            case_id="case-persist-1",
            judge_id="judge-a",
            label="CLEAR",
            confidence=0.9,
            material_evidence_ids=("ev-1",),
            rationale="Good",
            raw_response='{"case_id":"case-persist-1","_provider":"gpt-4o"}',
        ),
        JudgeOutput(
            case_id="case-persist-1",
            judge_id="judge-b",
            label="CLEAR",
            confidence=0.85,
            material_evidence_ids=("ev-1",),
            rationale="Good",
            raw_response='{"case_id":"case-persist-1","_provider":"claude-3.5"}',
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
    paths = persist_judge_results("case-persist-1", result, out_dir)
    assert len(paths) == 2
    for path in paths:
        assert path.exists()
        data = json.loads(path.read_text())
        assert "case_id" in data


# === No-hindsight in API path ===


def test_api_judge_blind_packet_strips_hindsight(monkeypatch):
    """The case has final_score — the API judge must not receive it."""
    case = _case()
    case["final_score"] = "3-0"  # hindsight
    case["realized_pnl"] = 150.0  # hindsight

    captured_prompt = []

    def mock_create(**kwargs):
        messages = kwargs.get("messages", [])
        for msg in messages:
            captured_prompt.append(msg.get("content", ""))
        resp = MagicMock()
        resp.id = "hindsight-test"
        resp.choices = [MagicMock()]
        resp.choices[0].message.content = json.dumps({
            "case_id": "match-api-1",
            "judge_id": "judge-a",
            "label": "CLEAR",
            "confidence": 0.85,
            "material_evidence_ids": [],
            "rationale": "Test",
        })
        return resp

    config_a = APIJudgeConfig(
        judge_id="judge-a", model="gpt-4o", api_key="sk", base_url="",
        system_prompt="Test",
        user_template="Case ID: {case_id}\nCutoff: {cutoff_at}\n\n{blind_artifact_json}\n\n{evidence_items}\n\nJudge: {judge_id}",
        temperature=0.2,
    )
    config_b = APIJudgeConfig(
        judge_id="judge-b", model="gpt-4o", api_key="sk", base_url="",
        system_prompt="Test",
        user_template="Case ID: {case_id}\nCutoff: {cutoff_at}\n\n{blind_artifact_json}\n\n{evidence_items}\n\nJudge: {judge_id}",
        temperature=0.2,
    )

    with patch("openai.OpenAI") as mock_class:
        mock_client = MagicMock()
        mock_client.chat.completions.create = mock_create
        mock_class.return_value = mock_client

        run_dual_judge_via_api(
            case, "2026-08-10T12:00:00Z",
            config_a=config_a, config_b=config_b,
        )

    # Check that hindsight fields were stripped from the prompt
    full_prompt = "\n".join(captured_prompt)
    assert "final_score" not in full_prompt
    assert "realized_pnl" not in full_prompt
    assert "3-0" not in full_prompt
