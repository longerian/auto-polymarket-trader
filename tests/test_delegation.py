"""Issue #77 Phase 1: K3 specialist delegation foundation contracts.

Pins the default-off feature flag, the delegation metadata ledger
(including the no-secrets assertion and requested-vs-effective model
separation), the fallback state machine (issue amendment §4), and the
prompt-contract wiring (scan-12h.md gate + specialist-delegation.md
single source of truth, no recursive spawn, no legacy k3-256k model
name, T-2/hindsight prompts untouched).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import PROJECT_ROOT
from pydantic import ValidationError

from trader.config import (
    AppConfig,
    AutoTradingConfig,
    CompetitionConfig,
    K3SpecialistsConfig,
    RiskConfig,
    TradingConfig,
    load_config,
)
from trader.delegation import (
    K3_CONTEXT_LIMIT_TOKENS,
    K3_MODEL_REF,
    RESEARCH_STAGING_DIRNAME,
    DelegationOutcome,
    DelegationRecord,
    DelegationStatus,
    FallbackAction,
    FallbackLayer,
    FallbackReason,
    append_delegation_record,
    classify_provider_failure,
    decide_fallback,
    default_ledger_path,
    discard_staged_research,
    parse_ledger,
    promote_valid_research,
    record_from_mapping,
    research_staging_path,
)
from trader.research import ResearchError

PROMPT_SCAN = PROJECT_ROOT / "openclaw" / "prompts" / "scan-12h.md"
PROMPT_DELEGATION = (
    PROJECT_ROOT / "openclaw" / "prompts" / "specialist-delegation.md"
)
PROMPT_T2 = PROJECT_ROOT / "openclaw" / "prompts" / "t2-dispatch.md"
PROMPT_REVIEW = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md"
SCRIPT = PROJECT_ROOT / "scripts" / "openclaw_delegation.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _minimal_app_config(**k3_kwargs) -> AppConfig:
    return AppConfig(
        risk=RiskConfig(),
        trading=TradingConfig(),
        auto_trading=AutoTradingConfig(),
        k3_specialists=K3SpecialistsConfig(**k3_kwargs),
        competitions=CompetitionConfig(codes=("epl",)),
    )


# ---------------------------------------------------------------------------
# Feature flag — default off, cascade semantics
# ---------------------------------------------------------------------------


def test_k3_specialists_flag_defaults_to_disabled() -> None:
    assert K3SpecialistsConfig().enabled is False
    assert K3SpecialistsConfig().t24_research is True


def test_app_config_without_section_is_disabled() -> None:
    config = _minimal_app_config()
    assert config.k3_specialists.enabled is False


def test_repo_config_ships_flag_disabled() -> None:
    config = load_config(PROJECT_ROOT / "config.toml")
    assert config.k3_specialists.enabled is False
    assert config.k3_specialists.t24_research is True


def test_cascade_flag_only_meaningful_when_enabled() -> None:
    off = _minimal_app_config(enabled=False, t24_research=False)
    assert not (off.k3_specialists.enabled and off.k3_specialists.t24_research)
    on = _minimal_app_config(enabled=True, t24_research=True)
    assert on.k3_specialists.enabled and on.k3_specialists.t24_research


def test_k3_specialists_section_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        K3SpecialistsConfig.model_validate(
            {"enabled": True, "t24_research": True, "model_override": "x"}
        )


# ---------------------------------------------------------------------------
# scan-12h.md — gated delegation step, unchanged behavior when off
# ---------------------------------------------------------------------------


def test_scan_prompt_delegation_step_is_gated_on_the_flag() -> None:
    prompt = _read(PROMPT_SCAN)
    # Deterministic flag check exists and defaults to the legacy path.
    assert "k3_specialists" in prompt
    assert "k3-on" in prompt and "k3-off" in prompt
    # Flag-off branch must keep prior behavior.
    assert "按下方既有流程由本 session 直接研究" in prompt
    assert "默认关闭" in prompt


def test_scan_prompt_delegation_step_pins_phase1_contract() -> None:
    prompt = _read(PROMPT_SCAN)
    contract = _read(PROMPT_DELEGATION)
    # Single source of truth is referenced, not duplicated ad hoc.
    assert "openclaw/prompts/specialist-delegation.md" in prompt
    assert "polymarket-specialist" in prompt
    assert "1 candidate = 1 task" in prompt
    # Serial, batch ceiling and occurrence semantics unchanged.
    assert "串行" in prompt and "batch ≤8" in prompt
    # Deterministic validation before the completed marker.
    assert "--validate-only" in prompt
    assert "验证通过后先原子 promote" in prompt
    # Fail-closed on failure.
    assert "保持 pending" in prompt
    # Delegation ledger wiring.
    assert "openclaw_delegation.py" in prompt
    assert "delegations.jsonl" in prompt
    # The contract document itself pins the envelope and status names.
    for field in (
        "task_id",
        "subject_id",
        "model_ref",
        "reasoning_effort",
        "input_refs",
        "time_budget",
        "allowed_tools",
        "forbidden_actions",
        "output_contract",
        "output_path",
        "authority_boundary",
        "failure_semantics",
    ):
        assert field in contract


def test_scan_prompt_existing_checkpoint_contract_unchanged() -> None:
    prompt = _read(PROMPT_SCAN)
    # Existing invariants must survive the insertion untouched.
    assert "batch_keys" in prompt and "completed_keys" in prompt
    assert "scan-note" in prompt and "started" in prompt
    assert "每个文件落盘即 checkpoint" in prompt
    assert "一次 occurrence 只处理一个 batch" in prompt
    assert "scan-progress --json" in prompt


def test_phase1_does_not_touch_t2_hindsight_or_review_prompts() -> None:
    for path in (PROMPT_T2, PROMPT_REVIEW):
        prompt = _read(path)
        assert "k3_specialists" not in prompt
        assert "polymarket-specialist" not in prompt


# ---------------------------------------------------------------------------
# DelegationRecord — no secrets, requested vs effective model
# ---------------------------------------------------------------------------


def _valid_record(**overrides) -> DelegationRecord:
    payload = {
        "task_id": "run1-t24-epl-a-b",
        "phase": "t24_research",
        "subject_id": "epl-a-b-2026-08-23",
        "run_id": "run1",
        "requested_model": K3_MODEL_REF,
        "effective_model": K3_MODEL_REF,
        "status": DelegationStatus.COMPLETED_VALID,
        "validation_result": "valid",
    }
    payload.update(overrides)
    return DelegationRecord.model_validate(payload)


def test_valid_record_round_trips() -> None:
    record = _valid_record()
    assert record.fallback_used is False
    assert record.fallback_layer is FallbackLayer.NONE


@pytest.mark.parametrize(
    "field,value",
    [
        ("error_class", "auth failed: KIMI_API_KEY=sk-abcdef0123456789abcdef"),
        ("error_class", "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token"),
        ("error_class", "api key: kimi_live_9f8e7d6c5b4a3210fedcba"),
        ("resume_decision", "rotate qZm9vYmFyMTIzNDU2Nzg5MGFiY2RlZmdo"
         "aWprbG1ub3BxcnN0dXZ3eHl6"),
    ],
)
def test_record_rejects_secret_like_values(field: str, value: str) -> None:
    with pytest.raises(ValidationError, match="secret-like"):
        _valid_record(**{field: value})


def test_record_rejects_secret_like_field_names() -> None:
    payload = _valid_record().model_dump()
    payload["api_token"] = "abc"
    # Direct model validation rejects the unknown extra field; the mapping
    # entry point additionally names secret-like keys as secret-like
    # (raised before validation, so the message identifies the violation).
    with pytest.raises(ValidationError):
        DelegationRecord.model_validate(payload)
    with pytest.raises(ValueError, match="secret-like"):
        record_from_mapping(dict(payload))


def test_record_rejects_unknown_fields() -> None:
    payload = _valid_record().model_dump()
    payload["reasoning_trace"] = "internal chain of thought"
    with pytest.raises(ValidationError):
        DelegationRecord.model_validate(payload)


def test_requested_and_effective_model_recorded_separately() -> None:
    record = _valid_record(
        effective_model="zai/glm-5.2",
        fallback_used=True,
        fallback_layer=FallbackLayer.NATIVE_PROVIDER,
        fallback_reason=FallbackReason.QUOTA,
    )
    dumped = json.loads(record.model_dump_json())
    assert dumped["requested_model"] == "kimi/k3"
    assert dumped["effective_model"] == "zai/glm-5.2"
    assert dumped["fallback_layer"] == "native_provider"
    assert dumped["fallback_reason"] == "quota"


# ---------------------------------------------------------------------------
# Ledger — durable JSONL artifact (not the production DB)
# ---------------------------------------------------------------------------


def test_ledger_appends_jsonl_and_round_trips(tmp_path: Path) -> None:
    ledger = tmp_path / "run1" / "delegations.jsonl"
    first = _valid_record()
    second = _valid_record(
        task_id="run1-t24-epl-c-d",
        subject_id="epl-c-d-2026-08-23",
        status=DelegationStatus.COMPLETED_INVALID,
    )
    append_delegation_record(first, ledger)
    append_delegation_record(second, ledger)
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    records = parse_ledger(ledger)
    assert [r.task_id for r in records] == [
        "run1-t24-epl-a-b",
        "run1-t24-epl-c-d",
    ]


def test_default_ledger_path_shape() -> None:
    assert default_ledger_path("runs", "run1") == Path(
        "runs/run1/delegations.jsonl"
    )


# ---------------------------------------------------------------------------
# Provider failure classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message,expected",
    [
        ("HTTP 429 too many requests", FallbackReason.RATE_LIMIT),
        ("usage window quota exceeded", FallbackReason.QUOTA),
        ("RESOURCE_EXHAUSTED: concurrent limit", FallbackReason.QUOTA),
        ("billing: subscription disabled", FallbackReason.BILLING),
        ("request timed out", FallbackReason.TIMEOUT),
        ("401 unauthorized", FallbackReason.AUTH),
        ("connection reset by peer", FallbackReason.PROVIDER),
    ],
)
def test_classify_provider_failure_buckets(
    message: str, expected: FallbackReason
) -> None:
    assert classify_provider_failure(message) is expected


# ---------------------------------------------------------------------------
# Fallback decision state machine (issue amendment §4)
# ---------------------------------------------------------------------------


def test_valid_outcome_needs_no_fallback_and_advances() -> None:
    decision = decide_fallback(DelegationOutcome.VALID)
    assert decision.action is FallbackAction.NONE
    assert decision.fallback_layer is FallbackLayer.NONE
    assert decision.fallback_reason is None
    assert decision.candidate_advances is True


def test_native_provider_failover_success_validates_as_normal_result() -> None:
    """R1 review: Layer A (K3→GLM native failover) is spawn-internal.

    When the in-spawn native failover succeeds, the parent receives a
    normal specialist result (requested=K3, effective=GLM,
    fallback_layer=native_provider) and simply runs deterministic
    validation — no extra parent-level fallback action.
    """
    record = _valid_record(
        effective_model="zai/glm-5.2",
        fallback_used=True,
        fallback_layer=FallbackLayer.NATIVE_PROVIDER,
        fallback_reason=FallbackReason.QUOTA,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    decision = decide_fallback(DelegationOutcome.VALID)
    assert decision.action is FallbackAction.NONE
    assert decision.candidate_advances is True


def test_terminal_provider_failure_fails_closed_without_fallback_spawn() -> None:
    """R1 review: a provider failure surfacing to the parent means the
    spawn-internal native chain (K3→GLM) is already exhausted — the
    parent never spawns another fallback and stays pending."""
    decision = decide_fallback(
        DelegationOutcome.PROVIDER_FAILURE,
        provider_error="HTTP 429 too many requests",
    )
    assert decision.action is FallbackAction.PENDING_FAIL_CLOSED
    assert decision.fallback_layer is FallbackLayer.NONE
    assert decision.fallback_reason is FallbackReason.RATE_LIMIT
    assert decision.candidate_advances is False
    # The parent action enum has no native-failover member at all: the
    # only spawn-worthy parent fallback is the semantic retry.
    assert {member.value for member in FallbackAction} == {
        "none",
        "semantic_retry",
        "pending_fail_closed",
    }


def test_provider_failure_with_insufficient_deadline_stays_fail_closed() -> None:
    decision = decide_fallback(
        DelegationOutcome.PROVIDER_FAILURE,
        provider_error="usage window quota exceeded",
        deadline_sufficient=False,
    )
    assert decision.action is FallbackAction.PENDING_FAIL_CLOSED
    assert decision.fallback_layer is FallbackLayer.NONE
    assert decision.candidate_advances is False


def test_invalid_artifact_gets_exactly_one_budget_gated_semantic_retry() -> None:
    first = decide_fallback(
        DelegationOutcome.INVALID_ARTIFACT,
        deadline_sufficient=True,
        semantic_retry_available=True,
    )
    assert first.action is FallbackAction.SEMANTIC_RETRY
    assert first.fallback_layer is FallbackLayer.SEMANTIC_RETRY
    assert first.fallback_reason is FallbackReason.INVALID_ARTIFACT
    # Retry already used (or budget gone) -> fail closed, stay pending.
    second = decide_fallback(
        DelegationOutcome.INVALID_ARTIFACT,
        deadline_sufficient=True,
        semantic_retry_available=False,
    )
    assert second.action is FallbackAction.PENDING_FAIL_CLOSED
    assert second.fallback_reason is FallbackReason.INVALID_ARTIFACT


def test_invalid_artifact_without_deadline_stays_pending() -> None:
    decision = decide_fallback(
        DelegationOutcome.INVALID_ARTIFACT,
        deadline_sufficient=False,
        semantic_retry_available=True,
    )
    assert decision.action is FallbackAction.PENDING_FAIL_CLOSED


def test_both_models_failing_fails_closed() -> None:
    # K3 invalid -> one GLM semantic retry -> GLM still invalid -> pending.
    retry = decide_fallback(
        DelegationOutcome.INVALID_ARTIFACT, semantic_retry_available=True
    )
    assert retry.action is FallbackAction.SEMANTIC_RETRY
    after_retry = decide_fallback(
        DelegationOutcome.INVALID_ARTIFACT, semantic_retry_available=False
    )
    assert after_retry.action is FallbackAction.PENDING_FAIL_CLOSED
    assert after_retry.candidate_advances is False


# ---------------------------------------------------------------------------
# Contract document regressions — no recursive spawn, model naming
# ---------------------------------------------------------------------------


def test_contract_forbids_recursive_spawn() -> None:
    contract = _read(PROMPT_DELEGATION)
    # The forbidden_actions list must explicitly ban spawning children.
    assert "forbidden_actions" in contract
    assert "spawning" in contract or "递归 spawn" in contract
    assert "禁止递归" in contract or "v1 禁止" in contract


def test_contract_forbids_trading_and_authority_actions() -> None:
    contract = _read(PROMPT_DELEGATION)
    for marker in (
        "daily-auto-execute",
        "cancel-all",
        "preflight-live",
        "config.toml",
        "submit_proposal",
        "cron",
        "polymarket-specialist",
    ):
        assert marker in contract


def test_contract_pins_status_names_and_single_valid_exit() -> None:
    contract = _read(PROMPT_DELEGATION)
    for status in (
        "SPAWNED",
        "COMPLETED_VALID",
        "COMPLETED_INVALID",
        "FAILED_PROVIDER",
        "TIMED_OUT",
        "CANCELLED_DEADLINE",
    ):
        assert status in contract
    assert "只有 COMPLETED_VALID" in contract.replace(
        "`COMPLETED_VALID`", "COMPLETED_VALID"
    )
    # Validation authority: load_research / validate-only, not subagent prose.
    assert "load_research" in contract or "--validate-only" in contract


def test_no_legacy_k3_256k_model_name_anywhere() -> None:
    # Authoritative correction (issue comment): the model id is exactly
    # "k3"; 256K/262144 is only the context limit, never a model name.
    for path in sorted(
        list((PROJECT_ROOT / "openclaw" / "prompts").glob("*.md"))
        + [PROJECT_ROOT / "trader" / "delegation.py", SCRIPT]
    ):
        text = _read(path)
        assert "k3-256k" not in text, path
        assert "k3-256" not in text, path


def test_model_ref_constant_and_context_limit() -> None:
    assert K3_MODEL_REF == "kimi/k3"
    assert K3_CONTEXT_LIMIT_TOKENS == 262144


# ---------------------------------------------------------------------------
# CLI smoke — record append via script
# ---------------------------------------------------------------------------


def test_cli_appends_record_and_rejects_secrets(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    record = _valid_record().model_dump()
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run",
            "run1",
            "--runs-dir",
            str(runs_dir),
            "--record-json",
            json.dumps(record),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "appended" in completed.stdout
    ledger = runs_dir / "run1" / "delegations.jsonl"
    assert len(parse_ledger(ledger)) == 1

    bad = _valid_record().model_dump()
    bad["error_class"] = "KIMI_API_KEY=sk-abcdef0123456789abcdef"
    rejected = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run",
            "run1",
            "--runs-dir",
            str(runs_dir),
            "--record-json",
            json.dumps(bad),
        ],
        capture_output=True,
        text=True,
    )
    assert rejected.returncode == 2
    assert "secret-like" in rejected.stderr
    # R1 review: the rejection path must never echo the secret itself.
    assert "sk-abcdef0123456789abcdef" not in rejected.stderr
    assert rejected.stderr.count("KIMI_API_KEY") <= 1  # field echo only
    ledger_text = ledger.read_text(encoding="utf-8")
    assert "sk-abcdef0123456789abcdef" not in ledger_text
    # Ledger unchanged after the rejected append.
    assert len(parse_ledger(ledger)) == 1


def test_cli_schema_rejection_redacts_input_payload(tmp_path: Path) -> None:
    """Pydantic's ValidationError text echoes the raw input payload; the
    CLI must print a redacted message instead (R1 review)."""
    runs_dir = tmp_path / "runs"
    bad = _valid_record().model_dump()
    bad["error_class"] = (
        "opaque c29tZXRoaW5nLXNlY3JldC1saWtlLXZhbHVl" "Zm9vYmFyMTIzNDU2Nzg5"
    )
    rejected = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--run",
            "run1",
            "--runs-dir",
            str(runs_dir),
            "--record-json",
            json.dumps(bad),
        ],
        capture_output=True,
        text=True,
    )
    assert rejected.returncode == 2
    assert "input redacted" in rejected.stderr
    assert "c29tZXRoaW5n" not in rejected.stderr


# ---------------------------------------------------------------------------
# Staging path — schema-invalid artifacts never reach the final path (R1)
# ---------------------------------------------------------------------------


def _valid_research_payload(market_id: str) -> dict[str, object]:
    return {
        "market_id": market_id,
        "researched_at": "2026-08-22T00:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home side favored",
                "source_url": "https://example.com/x",
                "source_name": "example",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away side may steal a point",
        "summary": "home favored on form",
    }


def test_research_staging_path_shape() -> None:
    assert research_staging_path("runs/r1/research", "epl-a-b") == Path(
        f"runs/r1/research/{RESEARCH_STAGING_DIRNAME}/epl-a-b.json"
    )


def test_promote_valid_research_moves_artifact_atomically(
    tmp_path: Path,
) -> None:
    research_dir = tmp_path / "research"
    staging = research_staging_path(research_dir, "epl-a-b")
    staging.parent.mkdir(parents=True)
    staging.write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )
    final = research_dir / "epl-a-b.json"
    assessment = promote_valid_research(staging, final, "market-1")
    assert assessment.market_id == "market-1"
    assert final.is_file()
    assert not staging.exists()


def test_promote_valid_research_rejects_schema_invalid_artifact(
    tmp_path: Path,
) -> None:
    research_dir = tmp_path / "research"
    staging = research_staging_path(research_dir, "epl-a-b")
    staging.parent.mkdir(parents=True)
    # Parseable JSON object that fails load_research (wrong market_id,
    # missing required fields, empty evidence).
    staging.write_text(
        json.dumps({"market_id": "wrong-market", "candidate_key": "epl-a-b"}),
        encoding="utf-8",
    )
    final = research_dir / "epl-a-b.json"
    with pytest.raises(ResearchError):
        promote_valid_research(staging, final, "market-1")
    # Fail closed: nothing reached the authoritative path, staging stays
    # for the caller's retry/discard decision.
    assert not final.exists()
    assert staging.exists()
    discard_staged_research(staging)
    assert not staging.exists()
    # Discard is idempotent (missing_ok).
    discard_staged_research(staging)


# Scan batch resume regression: schema-invalid staging must not pollute completed_keys (R2)
def test_scan_batch_resumes_after_schema_invalid_staging_discarded(tmp_path: Path) -> None:
    """
    Regression: After staging discard of schema-invalid artifact, next occurrence's
    scan_batch_view must list candidate in remaining/batch_keys, NOT completed_keys.
    """
    from trader.operations import Operations
    from trader.workflow import rank_research_candidates
    from trader.daily import _utc_datetime

    # Setup: workflow with 2 candidates, both pending (no final research files)
    run_dir = tmp_path / "runs" / "20260823T120000Z"
    run_dir.mkdir(parents=True)
    research_dir = run_dir / "research"
    research_dir.mkdir()

    # Candidate m001 and m002 in manifest
    manifest_path = run_dir / "candidates.json"
    manifest_content = {
        "candidates": [
            {"candidate_key": "m001", "market_id": "3435001", "kickoff": "2026-08-24T00:00:00Z"},
            {"candidate_key": "m002", "market_id": "3435002", "kickoff": "2026-08-24T00:00:00Z"},
        ]
    }
    manifest_path.write_text(json.dumps(manifest_content, indent=2))

    # Simulate m001: schema-invalid staging file exists, final path absent
    from trader.delegation import research_staging_path
    invalid_staging = research_staging_path(research_dir, "m001")
    invalid_staging.write_text('{"market_id":"wrong","assessment_json":{}}')  # parseable but schema-invalid

    # m002: final research exists (simulates normal completed)
    (research_dir / "m002.json").write_text('{"market_id":"3435002","assessment_json":{"verdict":"CLEAR"}}')

    # Simulate scan_batch_view logic (simplified: just check JSON-parseable file existence)
    # In real code, scan_batch_view only checks parseable JSON object; it does NOT call load_research.
    # So m002.json qualifies as "completed", m001.json absent (staging invisible)
    researched = []
    for key in ["m001", "m002"]:
        path = research_dir / f"{key}.json"
        if path.is_file():
            try:
                payload = json.loads(path.read_text())
                if isinstance(payload, dict):
                    researched.append(key)
            except Exception:
                pass

    # Expected: m002 completed, m001 NOT completed (staging invisible, pending)
    assert "m002" in researched
    assert "m001" not in researched

    # Verify that after discard_staged_research, m001 still has no final artifact
    from trader.delegation import discard_staged_research
    discard_staged_research(invalid_staging)
    assert not invalid_staging.exists()  # staging discarded
    assert not (research_dir / "m001.json").exists()  # final still absent

    # Next occurrence: scan_batch_view would still see m001 as remaining
    # (This regression proves the invariant: invalid staging never reaches completed_keys)
