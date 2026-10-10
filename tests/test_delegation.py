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


def test_repo_config_matches_i90_step4_t2_escalation_rollout() -> None:
    """Regression guard for Issue #90 Step 4 rollout (supersedes the Step 3
    guard test, following the PR #91 activation-contract precedent).
    Repo config.toml now has enabled=true + evolution_review=true
    (Step 3 activated 2026-09-20, commit 517ccd5) and t2_escalation=true
    (Step 4 activated 2026-10-06: GLM default + ambiguous-case escalation
    to K3 + deadline gate; tracked via #90 review cadence);
    the remaining phase flag (cross_model_judge) stays OFF.
    Schema default (K3SpecialistsConfig()) and missing-section config still
    default to OFF via separate tests (test_k3_specialists_flag_defaults_to_disabled,
    test_app_config_without_section_is_disabled).
    """
    config = load_config(PROJECT_ROOT / "config.toml")
    # Steps 1-4: T-24 + Hindsight Attribution + Evolution Review + T2 escalation
    assert config.k3_specialists.enabled is True
    assert config.k3_specialists.t24_research is True
    assert config.k3_specialists.hindsight_attribution is True
    assert config.k3_specialists.evolution_review is True
    assert config.k3_specialists.t2_escalation is True
    # Remaining rollout flags OFF (guarded by Issue #90)
    assert config.k3_specialists.cross_model_judge is False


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
    # Issue #96: k3-on delegation is dispatched by the deterministic
    # k3-dispatch command, not prompt-instructed manual orchestration.
    assert "k3-dispatch" in prompt
    # Durable ledger intent before dispatch (SPAWNED row) is wired in
    # code; the prompt still pins the ledger artifact.
    assert "delegations.jsonl" in prompt
    # Routing invariant: no receipt => no completed marker (parent
    # direct research is not a success path).
    assert "COMPLETED_VALID" in prompt
    assert "直接研究不是合法" in prompt
    # Fail-closed on failure.
    assert "保持 pending" in prompt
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


def test_phase1_does_not_touch_t2_prompt_and_review_gates_phase2(tmp_path=None) -> None:
    # T-2 prompt stays GLM-default; the Phase 4 escalation reference must
    # be a clearly gated conditional block on the default-off switch.
    prompt = _read(PROMPT_T2)
    if "polymarket-specialist" in prompt:
        assert "t2-k3-on" in prompt
        assert "t2-k3-off" in prompt
        assert "fail-closed" in prompt
    # Phase 2: the review prompt may reference delegation, but ONLY as a
    # clearly gated conditional block on the default-off master switch.
    review = _read(PROMPT_REVIEW)
    if "polymarket-specialist" in review:
        assert "hindsight-k3-on" in review
        assert "hindsight-k3-off" in review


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
        validation_result="invalid",  # cross-field consistency (R2)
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
"published_at": "2026-08-25T00:00:00Z",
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



# R3: ledger validator contract regressions (production refs, terminal failure,
# opaque-token exemptions)
def test_semantic_retry_accepts_production_glm_ref() -> None:
    record = _valid_record(
        effective_model="zai/glm-5.2",
        fallback_used=True,
        fallback_layer=FallbackLayer.SEMANTIC_RETRY,
        fallback_reason=FallbackReason.INVALID_ARTIFACT,
    )
    assert record.effective_model == "zai/glm-5.2"


def test_semantic_retry_rejects_display_label_glm() -> None:
    payload = _valid_record(
        effective_model="zai/glm-5.2",
        fallback_used=True,
        fallback_layer=FallbackLayer.SEMANTIC_RETRY,
        fallback_reason=FallbackReason.INVALID_ARTIFACT,
    ).model_dump()
    payload["effective_model"] = "GLM"
    with pytest.raises(ValidationError, match="semantic_retry"):
        DelegationRecord.model_validate(payload)


def test_native_provider_requires_distinct_production_ref() -> None:
    payload = _valid_record(
        effective_model="zai/glm-5.2",
        fallback_used=True,
        fallback_layer=FallbackLayer.NATIVE_PROVIDER,
        fallback_reason=FallbackReason.QUOTA,
    ).model_dump()
    payload["effective_model"] = payload["requested_model"]
    with pytest.raises(ValidationError, match="native_provider"):
        DelegationRecord.model_validate(payload)


def test_terminal_provider_failure_carries_reason_without_fallback() -> None:
    record = _valid_record(
        status=DelegationStatus.FAILED_PROVIDER,
        validation_result=None,
        error_class="provider_failure",
        fallback_used=False,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.QUOTA,
    )
    assert record.fallback_used is False
    assert record.fallback_reason == FallbackReason.QUOTA


def test_clean_success_rejects_stray_fallback_reason() -> None:
    payload = _valid_record().model_dump()
    payload["fallback_reason"] = FallbackReason.QUOTA.value
    with pytest.raises(ValidationError, match="fallback_reason"):
        DelegationRecord.model_validate(payload)


def test_valid_validation_result_requires_completed_valid_status() -> None:
    payload = _valid_record(
        status=DelegationStatus.FAILED_PROVIDER,
        validation_result=None,
        error_class="provider_failure",
        fallback_used=False,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.QUOTA,
    ).model_dump()
    payload["validation_result"] = "valid"
    with pytest.raises(ValidationError, match="COMPLETED_VALID"):
        DelegationRecord.model_validate(payload)


def test_long_opaque_ids_in_exempt_fields_are_accepted() -> None:
    long_id = "a" * 48
    record = _valid_record(
        task_id=long_id,
        subject_id=f"epl-{long_id}",
        workflow_id=f"wf-{long_id}",
        output_artifact=f"/home/user/Documents/auto-polymarket-trader/runs/{long_id}/research/m001.json",
    )
    assert record.task_id == long_id


def test_long_opaque_token_in_non_exempt_field_still_rejected() -> None:
    payload = _valid_record().model_dump()
    payload["error_class"] = "a" * 48
    with pytest.raises(ValidationError, match="opaque_credential"):
        DelegationRecord.model_validate(payload)


# R4: invalid_artifact + no-retry-budget ledger contract + CLI exemption wiring
def test_completed_invalid_with_invalid_artifact_reason_no_retry_validates() -> None:
    record = _valid_record(
        status=DelegationStatus.COMPLETED_INVALID,
        validation_result="invalid",
        fallback_used=False,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.INVALID_ARTIFACT,
        resume_decision="pending",
    )
    assert record.resume_decision == "pending"


def test_completed_invalid_with_provider_reason_still_rejected() -> None:
    payload = _valid_record(
        status=DelegationStatus.COMPLETED_INVALID,
        validation_result="invalid",
        fallback_used=False,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.INVALID_ARTIFACT,
        resume_decision="pending",
    ).model_dump()
    payload["fallback_reason"] = FallbackReason.QUOTA.value
    with pytest.raises(ValidationError, match="fallback_reason"):
        DelegationRecord.model_validate(payload)


def test_decide_fallback_invalid_artifact_no_retry_maps_to_valid_record() -> None:
    decision = decide_fallback(
        DelegationOutcome.INVALID_ARTIFACT, semantic_retry_available=False
    )
    assert decision.action is FallbackAction.PENDING_FAIL_CLOSED
    assert decision.fallback_layer is FallbackLayer.NONE
    assert decision.fallback_reason is FallbackReason.INVALID_ARTIFACT
    # The ledger row for this deterministic decision must validate (R4 P1).
    record = _valid_record(
        status=DelegationStatus.COMPLETED_INVALID,
        validation_result="invalid",
        fallback_used=decision.fallback_used if hasattr(decision, "fallback_used") else False,
        fallback_layer=decision.fallback_layer,
        fallback_reason=decision.fallback_reason,
        resume_decision="pending",
    )
    assert record.fallback_reason is FallbackReason.INVALID_ARTIFACT


def test_record_from_mapping_accepts_long_opaque_ids() -> None:
    from trader.delegation import record_from_mapping

    payload = _valid_record(
        task_id="a" * 48,
        subject_id=f"epl-{'b' * 44}",
        workflow_id=f"wf-{'c' * 44}",
    ).model_dump()
    record = record_from_mapping(payload)
    assert record.task_id == "a" * 48


def test_record_from_mapping_rejects_opaque_token_in_non_exempt_field() -> None:
    from trader.delegation import record_from_mapping

    payload = _valid_record().model_dump()
    payload["error_class"] = "d" * 48
    with pytest.raises(ValueError, match="opaque_credential"):
        record_from_mapping(payload)


# ── Phase 2 (issue #77): hindsight attribution delegation ──────────────

def _valid_hindsight_payload(market_id: str = "3435015") -> dict:
    return {
        "market_id": market_id,
        "attribution_class": "research_gap",
        "post_match_evidence": [
            {
                "post_match_claim": "首回合大比分领先，本场主动轮换并控节奏",
                "post_match_source_url": "https://example.com/official",
                "post_match_source_name": "Club Official",
                "post_match_source_type": "coach_presser",
                "post_match_published_at": "2026-08-22T20:00:00Z",
                "reliability_note": "一手来源",
                "observed_match_fact": "xG 0.4 vs 1.8",
            }
        ],
        "missing_signal_candidates": [
            {
                "post_match_claim": "首回合大比分领先，本场主动轮换并控节奏",
                "pre_match_source_url": "https://example.com/pre",
                "pre_match_published_at": "2026-08-20T10:00:00Z",
                "decision_cutoff_at": "2026-08-21T18:00:00Z",
                "evidence_diff_class": "未查",
                "original_evidence_ref": "absent",
            }
        ],
    }


def test_hindsight_staging_is_invisible_to_state_checkpoint(tmp_path: Path) -> None:
    from trader.delegation import hindsight_staging_path

    staging = hindsight_staging_path(tmp_path, "m001")
    assert HINDSIGHT_STAGING_DIRNAME_PART in str(staging)


HINDSIGHT_STAGING_DIRNAME_PART = ".staging"


def test_valid_hindsight_attribution_validates_and_promotes(tmp_path: Path) -> None:
    from trader.delegation import (
        hindsight_authoritative_path,
        hindsight_staging_path,
        promote_hindsight_attribution,
    )

    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(_valid_hindsight_payload()), encoding="utf-8")

    final = promote_hindsight_attribution(staging, tmp_path, "3435015")
    assert final == hindsight_authoritative_path(tmp_path, "3435015")
    assert final.is_file()
    assert not staging.exists()


def test_hindsight_market_id_mismatch_fails_closed(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(_valid_hindsight_payload("999")), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="market_id"):
        validate_hindsight_attribution(staging, "3435015")
    assert staging.exists()  # not promoted, left for discard decision


def test_hindsight_bad_attribution_class_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["attribution_class"] = "bad_luck"
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="taxonomy"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_evidence_missing_required_field_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    del payload["post_match_evidence"][0]["reliability_note"]
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="reliability_note"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_leakage_fails_closed(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    # pre-match signal published AFTER the decision cutoff = leakage.
    payload["missing_signal_candidates"][0]["pre_match_published_at"] = (
        "2026-08-21T19:00:00Z"
    )
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="leakage"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_match_variance_without_register_items_validates(tmp_path: Path) -> None:
    from trader.delegation import (
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["attribution_class"] = "match_variance"
    payload["missing_signal_candidates"] = []
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    result = validate_hindsight_attribution(staging, "3435015")
    assert result["attribution_class"] == "match_variance"


def test_hindsight_config_flag_defaults_off_for_phased_rollout() -> None:
    from trader.config import K3SpecialistsConfig

    cfg = K3SpecialistsConfig()
    assert cfg.enabled is False
    assert cfg.t24_research is True
    # R1 P1-1: hindsight defaults OFF so T24 and Hindsight rollouts are
    # independently controllable once the master switch turns on.
    assert cfg.hindsight_attribution is False


def test_gate_semantics_t24_on_hindsight_off_routes_legacy() -> None:
    from trader.config import K3SpecialistsConfig

    cfg = K3SpecialistsConfig(enabled=True, t24_research=True)
    assert cfg.hindsight_attribution is False  # legacy GLM attribution


# R1 (5001723492) regressions
def test_hindsight_non_research_gap_with_candidates_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    for cls in (
        "match_variance",
        "execution_of_known_risk",
        "post_decision_information",
    ):
        payload = _valid_hindsight_payload()
        payload["attribution_class"] = cls
        payload["market_id"] = f"3435015-{cls}"
        staging = hindsight_staging_path(tmp_path, f"3435015-{cls}")
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(
            HindsightValidationError, match="only allowed for research_gap"
        ):
            validate_hindsight_attribution(staging, f"3435015-{cls}")


def test_hindsight_research_gap_without_candidates_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["missing_signal_candidates"] = []
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="at least one"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_candidate_claim_not_in_evidence_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["missing_signal_candidates"][0]["post_match_claim"] = "unlinked claim"
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="chain broken"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_naive_timestamp_rejected_fail_closed(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["missing_signal_candidates"][0]["pre_match_published_at"] = (
        "2026-08-20T10:00:00"  # naive, no timezone
    )
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="timezone-aware"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_candidate_missing_original_evidence_ref_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    del payload["missing_signal_candidates"][0]["original_evidence_ref"]
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="original_evidence_ref"):
        validate_hindsight_attribution(staging, "3435015")


# Issue #316: LLM field-name drift (linked_post_match_claim) regressions
def test_hindsight_candidate_missing_post_match_claim_rejected(
    tmp_path: Path,
) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    del payload["missing_signal_candidates"][0]["post_match_claim"]
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(
        HindsightValidationError, match="missing 'post_match_claim'"
    ):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_candidate_legacy_linked_name_validates(tmp_path: Path) -> None:
    from trader.delegation import (
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    candidate = payload["missing_signal_candidates"][0]
    candidate["linked_post_match_claim"] = candidate["post_match_claim"]
    del candidate["post_match_claim"]
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    staging.write_text(raw, encoding="utf-8")
    result = validate_hindsight_attribution(staging, "3435015")
    assert result["attribution_class"] == "research_gap"
    # read-only: the staging file itself is never rewritten by the validator
    assert staging.read_text(encoding="utf-8") == raw


def test_hindsight_candidate_both_claim_names_missing_rejected(
    tmp_path: Path,
) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    candidate = payload["missing_signal_candidates"][0]
    del candidate["post_match_claim"]
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False)
    staging.write_text(raw, encoding="utf-8")
    with pytest.raises(
        HindsightValidationError, match="missing 'post_match_claim'"
    ):
        validate_hindsight_attribution(staging, "3435015")
    assert staging.read_text(encoding="utf-8") == raw  # fail leaves file intact


def test_hindsight_validator_never_mutates_staging_bytes(tmp_path: Path) -> None:
    from trader.delegation import (
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    raw = json.dumps(payload, ensure_ascii=False)
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(raw, encoding="utf-8")
    validate_hindsight_attribution(staging, "3435015")
    assert staging.read_text(encoding="utf-8") == raw


def test_daily_review_pins_missing_signal_candidates_field_schema() -> None:
    """Issue #316 hermetic guard: the §3a prompt field-name block must
    stay a subset of (here: exactly) ``_HINDSIGHT_BACKSEARCH_FIELDS``
    so the LLM producer contract cannot drift from the validator."""
    import re

    from trader.delegation import _HINDSIGHT_BACKSEARCH_FIELDS

    review = Path(
        __file__).resolve().parents[1] / "openclaw" / "prompts" / "daily-review.md"
    text = review.read_text(encoding="utf-8")
    marker = "missing_signal_candidates 逐字段 schema"
    block_start = text.index(marker)
    fenced = re.findall(r"```\n(.*?)\n?```", text[block_start:], re.DOTALL)
    assert fenced, "§3a must pin the field schema in a fenced block"
    pinned = {
        line.strip() for line in fenced[0].splitlines() if line.strip()
    }
    assert pinned == set(_HINDSIGHT_BACKSEARCH_FIELDS)
    # The forbidden-variant clause must name the drifted alias explicitly.
    assert "linked_post_match_claim" in text[block_start:]


def test_daily_review_prompt_pins_deterministic_hindsight_gate() -> None:
    review = Path(
        __file__).resolve().parents[1] / "openclaw" / "prompts" / "daily-review.md"
    text = review.read_text(encoding="utf-8")
    # R1 P1-2: deterministic machine gate (same pattern as scan-12h).
    assert "hindsight-k3-on" in text and "hindsight-k3-off" in text
    assert "load_config" in text and "hindsight_attribution" in text
    # R1 P2: stable ledger identity/path.
    assert "delegations-<YYYY-MM-DD>.jsonl" in text
    assert "data/hindsight-gaps" in text


def test_specialist_contract_uses_canonical_post_match_field_names() -> None:
    contract = Path(
        __file__
    ).resolve().parents[1] / "openclaw" / "prompts" / "specialist-delegation.md"
    text = contract.read_text(encoding="utf-8")
    # R1 P1-3: contract must not use prefix-less shorthand.
    phase2 = text.split("## 7.")[1]
    assert "post_match_source_url" in phase2
    assert "post_match_published_at" in phase2
    assert "post_match_source_type" in phase2


# R2 (5001743137) regressions
def test_hindsight_research_gap_with_only_observation_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["missing_signal_candidates"][0]["evidence_diff_class"] = "观察"
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="观察"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_post_match_published_at_must_be_tz_aware(tmp_path: Path) -> None:
    from trader.delegation import (
        HindsightValidationError,
        hindsight_staging_path,
        validate_hindsight_attribution,
    )

    payload = _valid_hindsight_payload()
    payload["post_match_evidence"][0]["post_match_published_at"] = "not-a-date"
    staging = hindsight_staging_path(tmp_path, "3435015")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(HindsightValidationError, match="post_match_published_at"):
        validate_hindsight_attribution(staging, "3435015")


def test_hindsight_ledger_path_is_deterministic_and_validated(tmp_path: Path) -> None:
    from trader.delegation import hindsight_ledger_path

    assert hindsight_ledger_path(tmp_path, "2026-08-23") == (
        tmp_path / "hindsight-gaps" / "delegations-2026-08-23.jsonl"
    )
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        hindsight_ledger_path(tmp_path, "2026/08/23")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        hindsight_ledger_path(tmp_path, "not-a-date")


def test_cli_hindsight_mode_writes_validated_row(tmp_path: Path) -> None:
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    data_dir = tmp_path / "data"
    record = _valid_record(
        task_id="2026-08-23-hindsight-3435015-a1",
        phase="hindsight_attribution",
        subject_id="3435015",
    ).model_dump()
    proc = subprocess.run(
        [
            _sys.executable,
            str(repo_root / "scripts" / "openclaw_delegation.py"),
            "--hindsight-date",
            "2026-08-23",
            "--data-dir",
            str(data_dir),
            "--record-json",
            json.dumps(record),
        ],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )
    assert proc.returncode == 0, proc.stderr
    ledger = data_dir / "hindsight-gaps" / "delegations-2026-08-23.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert "2026-08-23-hindsight-3435015-a1" in lines[0]


def test_cli_hindsight_mode_rejects_secret_row_no_leak_no_file(tmp_path: Path) -> None:
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    data_dir = tmp_path / "data"
    record = _valid_record(
        task_id="2026-08-23-hindsight-3435015-a1",
        phase="hindsight_attribution",
        subject_id="3435015",
    ).model_dump()
    record["error_class"] = "sk-abcdefghijklmnop1234"
    proc = subprocess.run(
        [
            _sys.executable,
            str(repo_root / "scripts" / "openclaw_delegation.py"),
            "--hindsight-date",
            "2026-08-23",
            "--data-dir",
            str(data_dir),
            "--record-json",
            json.dumps(record),
        ],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )
    assert proc.returncode == 2
    assert "sk-abcdefghijklmnop1234" not in proc.stderr
    ledger = data_dir / "hindsight-gaps" / "delegations-2026-08-23.jsonl"
    assert not ledger.exists()


def test_cli_hindsight_mode_rejects_bad_date(tmp_path: Path) -> None:
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    record = _valid_record(
        task_id="x-hindsight-m", phase="hindsight_attribution"
    ).model_dump()
    proc = subprocess.run(
        [
            _sys.executable,
            str(repo_root / "scripts" / "openclaw_delegation.py"),
            "--hindsight-date",
            "not-a-date",
            "--data-dir",
            str(tmp_path / "data"),
            "--record-json",
            json.dumps(record),
        ],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )
    assert proc.returncode == 2
    assert "YYYY-MM-DD" in proc.stderr


def test_daily_review_pins_exclusive_cognition_and_consume_before_analyzed() -> None:
    review = Path(
        __file__).resolve().parents[1] / "openclaw" / "prompts" / "daily-review.md"
    text = review.read_text(encoding="utf-8")
    # R2 P1-1: K3-on is an exclusive path (main GLM must not redo cognition).
    assert "互斥" in text and "不重复执行" in text
    # consume-before-analyzed ordering is pinned.
    assert "consume-before-analyzed" in text
    assert "promote 成功 ≠ 完成" in text
    # deterministic ledger writer command (no hand-written JSONL).
    assert "--hindsight-date" in text
    assert "不得手写 JSONL 绕过" in text
    # append-only attempt semantics, not idempotent.
    assert "不是幂等追加" in text or "append-only" in text


# R3 (5001794520) regressions
def _run_hindsight_cli(tmp_path: Path, record: dict, date: str = "2026-08-23") -> int:
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [
            _sys.executable,
            str(repo_root / "scripts" / "openclaw_delegation.py"),
            "--hindsight-date",
            date,
            "--data-dir",
            str(tmp_path / "data"),
            "--record-json",
            json.dumps(record),
        ],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )
    return proc.returncode


def test_cli_hindsight_mode_rejects_wrong_phase(tmp_path: Path) -> None:
    record = _valid_record(
        task_id="2026-08-23-hindsight-3435015-a1",
        phase="t24_research",
        subject_id="3435015",
    ).model_dump()
    assert _run_hindsight_cli(tmp_path, record) == 2


def test_cli_hindsight_mode_rejects_task_date_mismatch(tmp_path: Path) -> None:
    record = _valid_record(
        task_id="2026-08-22-hindsight-3435015-a1",
        phase="hindsight_attribution",
        subject_id="3435015",
    ).model_dump()
    assert _run_hindsight_cli(tmp_path, record) == 2


def test_cli_hindsight_mode_rejects_subject_mismatch(tmp_path: Path) -> None:
    record = _valid_record(
        task_id="2026-08-23-hindsight-3435015-a1",
        phase="hindsight_attribution",
        subject_id="9999999",
    ).model_dump()
    assert _run_hindsight_cli(tmp_path, record) == 2


def test_cli_hindsight_retry_attempts_are_distinguishable(tmp_path: Path) -> None:
    for attempt in (1, 2):
        record = _valid_record(
            task_id=f"2026-08-23-hindsight-3435015-a{attempt}",
            phase="hindsight_attribution",
            subject_id="3435015",
        ).model_dump()
        assert _run_hindsight_cli(tmp_path, record) == 0
    ledger = (
        tmp_path / "data" / "hindsight-gaps" / "delegations-2026-08-23.jsonl"
    )
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    task_ids = {json.loads(line)["task_id"] for line in lines}
    assert task_ids == {
        "2026-08-23-hindsight-3435015-a1",
        "2026-08-23-hindsight-3435015-a2",
    }


# Phase 3 (issue #77): evolution review delegation tests
def _make_snapshot(data_dir: Path, marker: str) -> str:
    """Create a REAL producer-minted immutable evidence snapshot.

    Returns the true content-hash snapshot id (R2 P1: ids are minted,
    never invented). `marker` makes each snapshot's content unique.
    """
    from trader.delegation import evolution_snapshot_path

    rendered = json.dumps(
        {"evolution_review": {"marker": marker}},
        indent=2, sort_keys=True, default=str,
    ) + "\n"
    snap_id = _mint_snapshot_id_from_rendered(rendered)
    snap = evolution_snapshot_path(data_dir, snap_id)
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text(rendered, encoding="utf-8")
    return snap_id


def _mint_snapshot_id_from_rendered(rendered: str) -> str:
    from trader.delegation import evolution_snapshot_identity

    return evolution_snapshot_identity(rendered)


def _valid_evolution_envelope(snapshot_id: str) -> dict:
    return {
        "snapshot_id": snapshot_id,
        "synthesis": {
            "persistent_patterns": [
                {"description": "近 4 周大热门翻车集中在证据不足场景"}
            ],
            "known_confounders": ["样本集中于英超"],
            "expected_effect": "命中率 +3~5 个百分点",
        },
        "proposal": {
            "proposal_schema_version": 1,
            "proposal_id": "evo-20260823-001",
            "strategy_key": "football_1x2_bounded_loss",
            "base_version": "1.1.1",
            "hypothesis": "大热门场次证据阈值不足时过度自信；提升最低概率门槛可改善",
            "falsification": "30 场后命中率不改善或恶化",
            "changes": {"minimum_top_probability": "0.42"},
            "evidence": {
                "resolved_sample_count": 56,
                "references": [
                    f"data/evolution/snapshots/{snapshot_id}.json"
                ],
            },
            "created_at": "2026-08-23T15:00:00Z",
            "source": "k3-evolution-specialist",
        },
    }


def _write_staged_evolution(tmp_path: Path, payload: dict, snapshot_id: str) -> Path:
    from trader.delegation import evolution_staging_path

    payload["snapshot_id"] = snapshot_id
    staging = evolution_staging_path(tmp_path, snapshot_id)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    return staging


def test_evolution_staging_is_not_authoritative(tmp_path: Path) -> None:
    from trader.delegation import (
        evolution_authoritative_path,
        evolution_staging_path,
    )

    staging = evolution_staging_path(tmp_path, "evo-0123456789abcdef")
    authoritative = evolution_authoritative_path(tmp_path, "evo-0123456789abcdef")
    assert staging != authoritative
    assert ".staging" in str(staging)
    assert "k3-proposals" in str(authoritative)


def test_evolution_valid_envelope_promotes_canonical_proposal(tmp_path: Path) -> None:
    from trader.delegation import (
        evolution_authoritative_path,
        promote_evolution_proposal,
    )
    from trader.proposal import StrategyProposal

    snap = _make_snapshot(tmp_path, "A")
    staging = _write_staged_evolution(
        tmp_path, _valid_evolution_envelope(snap), snap
    )
    destination = promote_evolution_proposal(
        staging, tmp_path, expected_snapshot_id=snap
    )
    assert destination == evolution_authoritative_path(tmp_path, snap)
    # R1 P1-1 integration: promoted file must be accepted by the REAL
    # canonical StrategyProposal model (what submit_proposal.py consumes).
    promoted = StrategyProposal.model_validate(
        json.loads(destination.read_text(encoding="utf-8"))
    )
    assert promoted.source == "k3-evolution-specialist"
    assert not staging.exists()


def test_evolution_snapshot_mismatch_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        EvolutionProposalValidationError,
        promote_evolution_proposal,
    )

    snap_a = _make_snapshot(tmp_path, "A")
    snap_b = _make_snapshot(tmp_path, "B")
    staging = _write_staged_evolution(
        tmp_path, _valid_evolution_envelope(snap_b), snap_b
    )
    with pytest.raises(
        EvolutionProposalValidationError, match="snapshot_id"
    ):
        promote_evolution_proposal(
            staging, tmp_path, expected_snapshot_id=snap_a
        )
    assert staging.exists()


def test_evolution_non_hex_snapshot_id_rejected_even_if_file_exists(
    tmp_path: Path,
) -> None:
    # R2 P1: arbitrary (non-hex) ids are rejected by pattern before any
    # file-existence check, even when a same-named file exists.
    from trader.delegation import (
        EvolutionProposalValidationError,
        evolution_snapshot_path,
        validate_evolution_proposal,
    )

    bogus = "evo-invented0000000"
    snap = evolution_snapshot_path(tmp_path, bogus)
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text("{}", encoding="utf-8")
    staging = _write_staged_evolution(
        tmp_path, _valid_evolution_envelope(bogus), bogus
    )
    with pytest.raises(EvolutionProposalValidationError, match=r"evo-\[0-9a-f\]"):
        validate_evolution_proposal(
            staging, expected_snapshot_id=bogus, data_dir=tmp_path
        )


def test_evolution_snapshot_content_hash_mismatch_rejected(tmp_path: Path) -> None:
    # R2 P1: a same-named snapshot file whose content does not re-derive
    # the id fails closed (content-hash authority, not name authority).
    from trader.delegation import (
        EvolutionProposalValidationError,
        evolution_snapshot_path,
        validate_evolution_proposal,
    )

    snap_id = _mint_snapshot_id_from_rendered(
        json.dumps({"legit": True}, indent=2, sort_keys=True) + "\n"
    )
    snap = evolution_snapshot_path(tmp_path, snap_id)
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text("tampered content", encoding="utf-8")  # wrong content
    staging = _write_staged_evolution(
        tmp_path, _valid_evolution_envelope(snap_id), snap_id
    )
    with pytest.raises(
        EvolutionProposalValidationError, match="content-hash mismatch"
    ):
        validate_evolution_proposal(
            staging, expected_snapshot_id=snap_id, data_dir=tmp_path
        )


def test_evolution_proposal_without_snapshot_reference_rejected(
    tmp_path: Path,
) -> None:
    # R2 P1: the submittable proposal must reference the authoritative
    # snapshot path in evidence.references.
    from trader.delegation import (
        EvolutionProposalValidationError,
        validate_evolution_proposal,
    )

    snap = _make_snapshot(tmp_path, "A")
    envelope = _valid_evolution_envelope(snap)
    envelope["proposal"]["evidence"]["references"] = ["unrelated/path.json"]
    staging = _write_staged_evolution(tmp_path, envelope, snap)
    with pytest.raises(
        EvolutionProposalValidationError, match="references must include"
    ):
        validate_evolution_proposal(
            staging, expected_snapshot_id=snap, data_dir=tmp_path
        )


def test_evolution_invented_snapshot_id_rejected(tmp_path: Path) -> None:
    # No backing snapshot at all → fail closed.
    from trader.delegation import (
        EvolutionProposalValidationError,
        validate_evolution_proposal,
    )

    staging = _write_staged_evolution(
        tmp_path, _valid_evolution_envelope("evo-0123456789abcdef"),
        "evo-0123456789abcdef",
    )
    with pytest.raises(EvolutionProposalValidationError, match="does not exist"):
        validate_evolution_proposal(
            staging, expected_snapshot_id="evo-0123456789abcdef",
            data_dir=tmp_path,
        )


def test_evolution_extra_top_level_fields_rejected_by_canonical_schema(
    tmp_path: Path,
) -> None:
    from trader.delegation import (
        EvolutionProposalValidationError,
        validate_evolution_proposal,
    )

    snap = _make_snapshot(tmp_path, "A")
    envelope = _valid_evolution_envelope(snap)
    envelope["proposal"]["persistent_patterns"] = [{"description": "x"}]
    staging = _write_staged_evolution(tmp_path, envelope, snap)
    with pytest.raises(
        EvolutionProposalValidationError, match="canonical StrategyProposal"
    ):
        validate_evolution_proposal(
            staging, expected_snapshot_id=snap, data_dir=tmp_path
        )


def test_evolution_forbidden_envelope_keys_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        EvolutionProposalValidationError,
        validate_evolution_proposal,
    )

    snap = _make_snapshot(tmp_path, "A")
    for key in ("auto_promote", "promote", "skip_validation"):
        envelope = _valid_evolution_envelope(snap)
        envelope[key] = True
        staging = _write_staged_evolution(tmp_path, envelope, snap)
        with pytest.raises(
            EvolutionProposalValidationError, match="forbidden"
        ):
            validate_evolution_proposal(
                staging, expected_snapshot_id=snap, data_dir=tmp_path
            )


def test_evolution_wrong_source_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        EvolutionProposalValidationError,
        validate_evolution_proposal,
    )

    snap = _make_snapshot(tmp_path, "A")
    envelope = _valid_evolution_envelope(snap)
    envelope["proposal"]["source"] = "openclaw-evolution-review"
    staging = _write_staged_evolution(tmp_path, envelope, snap)
    with pytest.raises(EvolutionProposalValidationError, match="source"):
        validate_evolution_proposal(
            staging, expected_snapshot_id=snap, data_dir=tmp_path
        )


def test_evolution_missing_synthesis_fields_rejected(tmp_path: Path) -> None:
    from trader.delegation import (
        EvolutionProposalValidationError,
        validate_evolution_proposal,
    )

    snap = _make_snapshot(tmp_path, "A")
    for field in ("persistent_patterns", "known_confounders", "expected_effect"):
        envelope = _valid_evolution_envelope(snap)
        del envelope["synthesis"][field]
        staging = _write_staged_evolution(tmp_path, envelope, snap)
        with pytest.raises(
            EvolutionProposalValidationError, match="synthesis"
        ):
            validate_evolution_proposal(
                staging, expected_snapshot_id=snap, data_dir=tmp_path
            )


def test_evolution_config_flag_defaults_off(tmp_path: Path) -> None:
    from trader.config import K3SpecialistsConfig

    cfg = K3SpecialistsConfig()
    assert cfg.evolution_review is False
    cfg_on = K3SpecialistsConfig(enabled=True, t24_research=True)
    assert cfg_on.evolution_review is False  # legacy GLM evolution path


# R1/R2 (5001882628 / 5001995875): hermetic snapshot identity regressions
def test_snapshot_persistence_is_content_addressed_and_immutable(
    tmp_path: Path,
) -> None:
    # Hermetic producer-equivalent test: the shared helper mints ids as
    # pure content hashes; identical content is idempotent, tampered
    # content fails loudly, latest overwrite never touches snapshots/.
    from trader.delegation import (
        evolution_snapshot_identity,
        persist_evolution_snapshot,
    )

    rendered = json.dumps(
        {"evolution_review": {"x": 1}}, indent=2, sort_keys=True, default=str
    ) + "\n"
    sid_a, path_a = persist_evolution_snapshot(rendered, tmp_path)
    # idempotent re-persist with identical content
    sid_b, path_b = persist_evolution_snapshot(rendered, tmp_path)
    assert sid_a == sid_b and path_a == path_b
    assert sid_a == evolution_snapshot_identity(rendered)
    assert sid_a.startswith("evo-") and len(sid_a) == len("evo-") + 16

    # different content → different id, second immutable snapshot kept
    rendered2 = json.dumps(
        {"evolution_review": {"x": 2}}, indent=2, sort_keys=True, default=str
    ) + "\n"
    sid_c, path_c = persist_evolution_snapshot(rendered2, tmp_path)
    assert sid_c != sid_a
    assert path_a.is_file() and path_c.is_file()

    # tampered existing snapshot → collision fails loudly, no rewrite
    path_c.write_text("tampered", encoding="utf-8")
    with pytest.raises(RuntimeError, match="collision"):
        persist_evolution_snapshot(rendered2, tmp_path)

    # latest pointer overwrite does not affect the immutable snapshot
    (tmp_path / "evidence-latest.json").write_text(rendered2, encoding="utf-8")
    assert path_a.read_text(encoding="utf-8") == rendered


# R1 (5001882628) P2: evolution ledger identity regressions
def _make_evolution_record(snapshot_id: str, attempt: int = 1) -> dict:
    return _valid_record(
        task_id=f"{snapshot_id}-a{attempt}",
        phase="evolution_review",
        subject_id=snapshot_id,
    ).model_dump()


def _run_evolution_cli(tmp_path: Path, record: dict, snapshot_id: str) -> int:
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [
            _sys.executable,
            str(repo_root / "scripts" / "openclaw_delegation.py"),
            "--evolution-snapshot", snapshot_id,
            "--data-dir", str(tmp_path / "data"),
            "--record-json", json.dumps(record),
        ],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )
    return proc.returncode


def test_cli_evolution_mode_writes_validated_row(tmp_path: Path) -> None:
    snap = _make_snapshot(tmp_path / "data", "L1")
    assert _run_evolution_cli(tmp_path, _make_evolution_record(snap), snap) == 0
    ledger = tmp_path / "data" / "evolution" / "delegations.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert f"{snap}-a1" in lines[0]


def test_cli_evolution_mode_rejects_wrong_phase(tmp_path: Path) -> None:
    snap = _make_snapshot(tmp_path / "data", "L2")
    record = _make_evolution_record(snap)
    record["phase"] = "t24_research"
    assert _run_evolution_cli(tmp_path, record, snap) == 2


def test_cli_evolution_mode_rejects_invented_snapshot(tmp_path: Path) -> None:
    assert _run_evolution_cli(
        tmp_path, _make_evolution_record("evo-invented0000000"),
        "evo-invented0000000",
    ) == 2


def test_cli_evolution_mode_rejects_task_mismatch(tmp_path: Path) -> None:
    snap = _make_snapshot(tmp_path / "data", "L3")
    other = _make_snapshot(tmp_path / "data", "L4")
    record = _make_evolution_record(other)
    assert _run_evolution_cli(tmp_path, record, snap) == 2


def test_cli_evolution_retry_attempts_distinguishable(tmp_path: Path) -> None:
    snap = _make_snapshot(tmp_path / "data", "L5")
    for attempt in (1, 2):
        assert _run_evolution_cli(
            tmp_path, _make_evolution_record(snap, attempt), snap
        ) == 0
    ledger = tmp_path / "data" / "evolution" / "delegations.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert {json.loads(line)["task_id"] for line in lines} == {
        f"{snap}-a1", f"{snap}-a2",
    }


def test_proposal_generation_prompt_uses_canonical_firewall() -> None:
    prompt = (
        Path(__file__).resolve().parents[1]
        / "openclaw" / "prompts" / "proposal-generation.md"
    )
    text = prompt.read_text(encoding="utf-8")
    # R1 P2 drift fix: canonical submit firewall, no create_shadow bypass
    assert "submit_proposal.py" in text
    assert "create_shadow_strategy.py --proposal" not in text.replace(
        "禁止**直接调用 create_shadow_strategy.py 绕过", ""
    )
    assert "k3-evolution-specialist" in text


# R3 (5002017854): prompt must pin the mandatory snapshot reference
def test_prompts_pin_mandatory_snapshot_reference_in_proposal() -> None:
    contract = (
        Path(__file__).resolve().parents[1]
        / "openclaw" / "prompts" / "specialist-delegation.md"
    )
    review = (
        Path(__file__).resolve().parents[1]
        / "openclaw" / "prompts" / "evolution-review.md"
    )
    c = contract.read_text(encoding="utf-8")
    r = review.read_text(encoding="utf-8")
    # exact repo-relative snapshot path requirement in both prompts
    assert "data/evolution/snapshots/<snapshot_id>.json" in c
    assert c.count("proposal.evidence.references") >= 1
    assert "data/evolution/snapshots/<snapshot_id>.json" in r
    # wording reflects content-hash binding, not mere existence
    assert "content-hash" in c


def test_validator_enforces_reference_matching_prompt_contract(
    tmp_path: Path,
) -> None:
    # Cross-check: the exact path pinned in the prompt is the same one
    # the validator derives (prompt↔validator contract lock).
    from trader.delegation import validate_evolution_proposal

    snap = _make_snapshot(tmp_path, "P1")
    envelope = _valid_evolution_envelope(snap)
    expected_ref = f"data/evolution/snapshots/{snap}.json"
    assert expected_ref in envelope["proposal"]["evidence"]["references"]
    envelope["proposal"]["evidence"]["references"] = [expected_ref]
    staging = _write_staged_evolution(tmp_path, envelope, snap)
    result = validate_evolution_proposal(
        staging, expected_snapshot_id=snap, data_dir=tmp_path
    )
    assert list(result["proposal"].evidence.references) == [expected_ref]


# Phase 4 (issue #77 §7.2): T-2 selective K3 escalation tests
from datetime import datetime, timedelta, timezone as _tz

_T2_NOW = datetime(2026, 8, 23, 18, 0, tzinfo=_tz.utc)
_T2_KICKOFF = datetime(2026, 8, 23, 19, 0, tzinfo=_tz.utc)  # cutoff 18:59
_T2_QUESTION = "主力门将是否首发？"


def _ambiguity_id(market_id: str = "3435015",
                  cls: str = "lineup_ambiguity",
                  question: str = _T2_QUESTION) -> str:
    from trader.delegation import t2_ambiguity_id

    return t2_ambiguity_id(market_id, cls, question)


def _valid_t2_resolution(market_id: str = "3435015",
                         cls: str = "lineup_ambiguity",
                         question: str = _T2_QUESTION) -> dict:
    return {
        "market_id": market_id,
        "ambiguity_id": _ambiguity_id(market_id, cls, question),
        "ambiguity_class": cls,
        "resolved": True,
        "resolution": {
            "summary": "官方发布会确认主力门将首发，无轮换",
            "sources": [
                {
                    "url": "https://example.com/presser",
                    "published_at": "2026-08-23T15:00:00Z",
                    "note": "official club presser",
                }
            ],
        },
    }


def _write_staged_t2(tmp_path: Path, payload: dict) -> Path:
    from trader.delegation import t2_staging_path

    staging = t2_staging_path(
        tmp_path, payload["market_id"], payload["ambiguity_id"]
    )
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    return staging


def _validate(tmp_path: Path, payload: dict, *, cls: str = "lineup_ambiguity",
              question: str = _T2_QUESTION, market: str = "3435015"):
    from trader.delegation import validate_t2_resolution

    staging = _write_staged_t2(tmp_path, payload)
    return validate_t2_resolution(
        staging,
        expected_market_id=market,
        expected_ambiguity_id=_ambiguity_id(market, cls, question),
        expected_ambiguity_class=cls,
        expected_question=question,
        kickoff=_T2_KICKOFF,
    ), staging


def test_t2_gate_disabled_by_default() -> None:
    from trader.delegation import t2_escalation_gate

    allowed, reason, _ = t2_escalation_gate(
        enabled=True, t2_escalation=False,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=800,
    )
    assert allowed is False and "disabled" in reason


def test_t2_gate_uses_canonical_cutoff_from_kickoff() -> None:
    # remaining = kickoff-60s - now = 3540s at 18:00 for 19:00 kickoff
    from trader.delegation import t2_escalation_gate

    allowed, reason, budget = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=800,
    )
    assert allowed is True
    assert budget > 0


def test_t2_gate_requires_tick_budget_no_none_fail_open() -> None:
    # R2 P1-2: None tick budget must fail closed, never skip the check
    from trader.delegation import t2_escalation_gate

    allowed, reason, _ = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=None,
    )
    assert allowed is False and "required" in reason


def test_t2_gate_blocks_when_window_insufficient() -> None:
    from trader.delegation import t2_escalation_gate

    # now 18:55, kickoff 19:00 -> remaining 240s < 900s
    late = datetime(2026, 8, 23, 18, 55, tzinfo=_tz.utc)
    allowed, reason, _ = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=late,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=800,
    )
    assert allowed is False and "DO NOT SPAWN" in reason


def test_t2_gate_blocks_when_tick_budget_insufficient() -> None:
    from trader.delegation import t2_escalation_gate

    # exact boundary: budget == specialist (no reserve) must BLOCK
    allowed, reason, _ = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=300,  # == specialist 300
        specialist_time_budget_seconds=300,
        post_return_reserve_seconds=120,
    )
    assert allowed is False and "tick budget" in reason
    # exact boundary pass: budget == specialist + reserve
    allowed, reason, budget = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=420,  # == 300 + 120
        specialist_time_budget_seconds=300,
        post_return_reserve_seconds=120,
    )
    assert allowed is True
    # bounded by tick remaining minus reserve
    assert budget <= 300


def test_t2_gate_budget_bounded_by_cutoff() -> None:
    from trader.delegation import t2_escalation_gate

    _, _, budget = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
        minimum_window_seconds=900,
        tick_budget_remaining_seconds=800,
        specialist_time_budget_seconds=300,
    )
    assert 0 < budget <= 300


def test_t2_consume_gate_rejects_post_cutoff() -> None:
    from trader.delegation import t2_consume_gate

    late = datetime(2026, 8, 23, 19, 30, tzinfo=_tz.utc)
    ok, reason = t2_consume_gate(kickoff=_T2_KICKOFF, now=late)
    assert ok is False and "post-cutoff" in reason


def test_t2_config_flags_default_off_positive_window() -> None:
    from trader.config import K3SpecialistsConfig

    cfg = K3SpecialistsConfig()
    assert cfg.t2_escalation is False
    assert cfg.t2_k3_minimum_window_seconds == 900
    cfg_on = K3SpecialistsConfig(enabled=True, t24_research=True)
    assert cfg_on.t2_escalation is False  # legacy GLM T-2 path
    with pytest.raises(Exception):
        K3SpecialistsConfig(t2_k3_minimum_window_seconds=0)
    with pytest.raises(Exception):
        K3SpecialistsConfig(t2_k3_minimum_window_seconds=-1)


def test_t2_ambiguity_id_same_class_different_questions() -> None:
    # R1 P1-2: same class, different concrete questions -> different ids
    a = _ambiguity_id(question="主力门将是否首发？")
    b = _ambiguity_id(question="中锋是否轮换？")
    assert a != b and a.startswith("amb-") and len(a) == len("amb-") + 16


def test_t2_ambiguity_id_stable_across_whitespace_case() -> None:
    a = _ambiguity_id(question="门将 是否 首发？")
    b = _ambiguity_id(question="门将 是否 首发？  ")
    assert a == b


def test_t2_resolution_paths_keyed_by_ambiguity(tmp_path: Path) -> None:
    from trader.delegation import t2_resolution_path, t2_staging_path

    a = _ambiguity_id(question="门将是否首发？")
    b = _ambiguity_id(question="中锋是否轮换？")
    pa = t2_resolution_path(tmp_path, "3435015", a)
    pb = t2_resolution_path(tmp_path, "3435015", b)
    assert pa != pb and str(pa).endswith(f"3435015/{a}.json")
    assert t2_staging_path(tmp_path, "3435015", a) != t2_staging_path(
        tmp_path, "3435015", b
    )


def test_t2_valid_resolution_promotes(tmp_path: Path) -> None:
    from trader.delegation import promote_t2_resolution, t2_resolution_path

    payload = _valid_t2_resolution()
    staging = _write_staged_t2(tmp_path, payload)
    dest = promote_t2_resolution(
        staging, tmp_path,
        expected_market_id="3435015",
        expected_ambiguity_id=payload["ambiguity_id"],
        expected_ambiguity_class="lineup_ambiguity",
        expected_question=_T2_QUESTION,
        kickoff=_T2_KICKOFF, now=_T2_NOW,
    )
    assert dest == t2_resolution_path(tmp_path, "3435015", payload["ambiguity_id"])
    assert dest.exists() and not staging.exists()


def test_t2_promote_rejects_post_cutoff(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError, promote_t2_resolution

    payload = _valid_t2_resolution()
    staging = _write_staged_t2(tmp_path, payload)
    late = datetime(2026, 8, 23, 19, 30, tzinfo=_tz.utc)
    with pytest.raises(T2EscalationError, match="post-cutoff"):
        promote_t2_resolution(
            staging, tmp_path,
            expected_market_id="3435015",
            expected_ambiguity_id=payload["ambiguity_id"],
            expected_ambiguity_class="lineup_ambiguity",
            expected_question=_T2_QUESTION,
            kickoff=_T2_KICKOFF, now=late,
        )


def test_t2_same_class_scope_widening_rejected(tmp_path: Path) -> None:
    # R1 P1-2: K3 answers a different question under the same class —
    # ambiguity_id in the artifact no longer matches the expected id.
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution(question="中锋是否轮换？")
    with pytest.raises(T2EscalationError, match="ambiguity_id"):
        _validate(tmp_path, payload)


def test_t2_market_mismatch_rejected(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution(market_id="9999999")
    with pytest.raises(T2EscalationError, match="market_id"):
        _validate(tmp_path, payload, market="3435015")


def test_t2_unknown_ambiguity_class_rejected(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError

    with pytest.raises(T2EscalationError, match="taxonomy"):
        _validate(tmp_path, _valid_t2_resolution(), cls="generic_doubt",
                  question="whatever")


def test_t2_real_decision_keys_rejected_by_strict_schema(tmp_path: Path) -> None:
    # R2 P1-3: canonical T-2 decision field names must fail closed via
    # the strict allowlist (extra=forbid), nested or top-level.
    from trader.delegation import T2EscalationError

    for nested in (
        {"approve_trade": True},
        {"no_trade": False},
        {"veto_reasons": ["x"]},
        {"recommendation": "BET HOME"},
    ):
        payload = _valid_t2_resolution()
        payload["resolution"].update(nested)
        with pytest.raises(T2EscalationError, match="allowlist schema"):
            _validate(tmp_path, payload)
    payload = _valid_t2_resolution()
    payload["approve_trade"] = True
    with pytest.raises(T2EscalationError, match="allowlist schema"):
        _validate(tmp_path, payload)


def test_t2_nested_decision_fields_rejected(tmp_path: Path) -> None:
    # R1 P1-3: recursive firewall — nested decision keys must fail closed
    from trader.delegation import T2EscalationError

    for nested in (
        {"confidence": 0.99},
        {"veto": True},
        {"ranking": ["HOME", "DRAW", "AWAY"]},
        {"sources": [{"url": "https://x", "published_at": "2026-08-23T15:00:00Z",
                      "decision": "bet HOME"}]},
    ):
        payload = _valid_t2_resolution()
        payload["resolution"].update(nested)
        with pytest.raises(T2EscalationError, match="allowlist schema|decision-authority"):
            _validate(tmp_path, payload)


def test_t2_top_level_decision_fields_rejected(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError

    for key in ("ranking", "veto", "confidence", "order"):
        payload = _valid_t2_resolution()
        payload[key] = "override"
        with pytest.raises(T2EscalationError, match="allowlist schema|decision-authority"):
            _validate(tmp_path, payload)


def test_t2_resolved_without_summary_rejected(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution()
    payload["resolution"]["summary"] = "  "
    with pytest.raises(T2EscalationError, match="summary"):
        _validate(tmp_path, payload)


def test_t2_resolved_without_sources_rejected(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution()
    payload["resolution"]["sources"] = []
    with pytest.raises(T2EscalationError, match="allowlist schema|at least one source"):
        _validate(tmp_path, payload)


def test_t2_post_cutoff_source_timestamp_rejected(tmp_path: Path) -> None:
    # R1 P1-1: source published after canonical cutoff must be rejected
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution()
    payload["resolution"]["sources"][0]["published_at"] = "2026-08-23T18:59:30Z"
    with pytest.raises(T2EscalationError, match="post-cutoff"):
        _validate(tmp_path, payload)


def test_t2_naive_source_timestamp_rejected(tmp_path: Path) -> None:
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution()
    payload["resolution"]["sources"][0]["published_at"] = "2026-08-23T15:00:00"
    with pytest.raises(T2EscalationError, match="timezone-aware"):
        _validate(tmp_path, payload)


def test_t2_unresolved_resolution_valid(tmp_path: Path) -> None:
    # resolved=False is legitimate: ambiguity stays open, main flow
    # makes the existing fail-closed/no-trade decision.
    payload = _valid_t2_resolution()
    payload["resolved"] = False
    payload.pop("resolution")
    result, _ = _validate(tmp_path, payload)
    assert result["resolved"] is False


def _run_t2_cli(tmp_path: Path, record: dict, ambiguity_id: str,
                market: str, workflow: str = "wf-test-1") -> int:
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    args = [
        _sys.executable,
        str(repo_root / "scripts" / "openclaw_delegation.py"),
        "--t2-escalation",
        "--t2-market", market,
        "--t2-ambiguity-id", ambiguity_id,
        "--data-dir", str(tmp_path / "data"),
        "--record-json", json.dumps(record),
    ]
    if workflow is not None:
        args += ["--t2-workflow", workflow]
    proc = subprocess.run(args, capture_output=True, text=True, cwd=str(repo_root))
    return proc.returncode


def _t2_record(ambiguity_id: str, market: str, attempt: int = 1,
               workflow: str | None = "wf-test-1") -> dict:
    return _valid_record(
        task_id=f"{ambiguity_id}-a{attempt}",
        phase="t2_escalation",
        subject_id=market,
        workflow_id=workflow,
    ).model_dump()


def test_cli_t2_mode_writes_validated_row(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    assert _run_t2_cli(tmp_path, _t2_record(amb, "3435015"), amb, "3435015") == 0
    ledger = tmp_path / "data" / "t2-escalations" / "delegations.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and f"{amb}-a1" in lines[0]


def test_cli_t2_mode_rejects_wrong_phase(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    record = _t2_record(amb, "3435015")
    record["phase"] = "t24_research"
    assert _run_t2_cli(tmp_path, record, amb, "3435015") == 2


def test_cli_t2_mode_rejects_wrong_market(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    assert _run_t2_cli(tmp_path, _t2_record(amb, "9999999"), amb, "3435015") == 2


def test_cli_t2_mode_rejects_wrong_ambiguity(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    other = _ambiguity_id(question="中锋是否轮换？")
    assert _run_t2_cli(tmp_path, _t2_record(other, "3435015"), amb, "3435015") == 2


def test_cli_t2_retry_attempts_distinguishable(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    for attempt in (1, 2):
        record = _t2_record(amb, "3435015", attempt)
        assert _run_t2_cli(tmp_path, record, amb, "3435015") == 0
    ledger = tmp_path / "data" / "t2-escalations" / "delegations.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert {json.loads(line)["task_id"] for line in lines} == {
        f"{amb}-a1", f"{amb}-a2",
    }


def test_cli_t2_mode_rejects_missing_workflow_binding(tmp_path: Path) -> None:
    # R2 P1-4: no workflow_id in the record (and/or --t2-workflow) → refusal
    amb = _ambiguity_id()
    record = _t2_record(amb, "3435015", workflow=None)
    assert _run_t2_cli(tmp_path, record, amb, "3435015") == 2


def test_cli_t2_mode_rejects_wrong_workflow(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    record = _t2_record(amb, "3435015", workflow="wf-other")
    assert _run_t2_cli(tmp_path, record, amb, "3435015") == 2


def test_cli_t2_mode_accepts_correct_workflow(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    assert _run_t2_cli(
        tmp_path, _t2_record(amb, "3435015"), amb, "3435015",
        workflow="wf-test-1",
    ) == 0


def test_prompts_pin_ambiguity_keyed_staging_path() -> None:
    # R2 P1-1: both prompts must match t2_staging_path() shape
    from trader.delegation import t2_staging_path

    expected = "data/t2-escalations/.staging/<market_id>/<ambiguity_id>.json"
    for name in ("t2-dispatch.md", "specialist-delegation.md"):
        prompt = (
            Path(__file__).resolve().parents[1]
            / "openclaw" / "prompts" / name
        ).read_text(encoding="utf-8")
        assert ".staging/<market_id>/<ambiguity_id>.json" in prompt.replace(
            "data/t2-escalations/", ""
        ) or expected in prompt, name
    # sanity: implementation actually uses that shape
    assert "<market_id>" not in str(
        t2_staging_path("data", "m1", "amb-0123456789abcdef")
    ) and "m1/amb-0123456789abcdef.json" in str(
        t2_staging_path("data", "m1", "amb-0123456789abcdef")
    )


def test_cli_t2_mode_requires_market_and_ambiguity(tmp_path: Path) -> None:
    amb = _ambiguity_id()
    import subprocess
    import sys as _sys

    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [
            _sys.executable,
            str(repo_root / "scripts" / "openclaw_delegation.py"),
            "--t2-escalation",
            "--record-json", json.dumps(_t2_record(amb, "3435015")),
        ],
        capture_output=True, text=True, cwd=str(repo_root),
    )
    assert proc.returncode == 2


# R3 (5002144950) regressions
def test_t2_resolved_false_with_resolution_rejected(tmp_path: Path) -> None:
    # R3 P1-1: unresolved artifact must not carry partial evidence
    from trader.delegation import T2EscalationError

    payload = _valid_t2_resolution()
    payload["resolved"] = False
    # keep the resolution body attached — must fail closed
    with pytest.raises(T2EscalationError, match="allowlist schema"):
        _validate(tmp_path, payload)


def test_t2_trading_cutoff_boundary_low_minimum_window() -> None:
    # R3 P1-2: with a legal low minimum window, the trading cutoff must
    # still reserve the post-return reserve for both gate and budget.
    from trader.delegation import t2_escalation_gate

    # kickoff 19:00 → cutoff 18:59; now 18:53:10 → remaining 350s
    now = datetime(2026, 8, 23, 18, 53, 10, tzinfo=_tz.utc)
    # specialist 300 + reserve 120 = 420 > 350 → must BLOCK
    allowed, reason, _ = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=now,
        minimum_window_seconds=300,
        tick_budget_remaining_seconds=800,
        specialist_time_budget_seconds=300,
        post_return_reserve_seconds=120,
    )
    assert allowed is False and "deadline gate" in reason

    # now 18:51 → remaining 480s >= 420 → pass; budget <= remaining-120=360
    now2 = datetime(2026, 8, 23, 18, 51, tzinfo=_tz.utc)
    allowed, reason, budget = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=now2,
        minimum_window_seconds=300,
        tick_budget_remaining_seconds=800,
        specialist_time_budget_seconds=300,
        post_return_reserve_seconds=120,
    )
    assert allowed is True
    assert budget <= 300
    # exact boundary: remaining == specialist+reserve (420s) → pass
    now3 = datetime(2026, 8, 23, 18, 52, 0, tzinfo=_tz.utc)  # remaining 420
    allowed, _, budget3 = t2_escalation_gate(
        enabled=True, t2_escalation=True,
        kickoff=_T2_KICKOFF, now=now3,
        minimum_window_seconds=300,
        tick_budget_remaining_seconds=800,
        specialist_time_budget_seconds=300,
        post_return_reserve_seconds=120,
    )
    assert allowed is True and budget3 <= 300


# ---------------------------------------------------------------------------
# Issue #238 — spawn must not pass an explicit model parameter
# ---------------------------------------------------------------------------


def test_prompts_forbid_explicit_model_in_specialist_spawn() -> None:
    """Regression guard for Issue #238.

    An explicit ``model=kimi/k3`` spawn parameter bypasses the agent
    profile's K3->GLM native fallback chain (Layer A); when K3 quota is
    exhausted the gateway resolves ``next=none`` and surfaces the error
    with no fallback (verified by A/B experiment 2026-09-15). The
    delegation prompt must therefore pin the spawn rule: agentId only,
    never an explicit model parameter.
    """
    delegation = _read(PROMPT_DELEGATION)
    review = _read(PROMPT_REVIEW)
    # Envelope model_ref row is metadata-only.
    assert "仅 ledger/审计元数据" in delegation
    assert "禁止作为 spawn 的 model 参数传递" in delegation
    # Spawn step pins the agentId-only rule.
    assert "绝不传递显式 model 参数" in delegation
    # Daily-review hindsight delegation (3a) aligns with the same rule.
    assert "不传显式" in review and "model 参数" in review
